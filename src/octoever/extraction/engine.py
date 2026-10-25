"""
智能提取执行引擎 —— 异步任务调度 + 并发 LLM 调用 + 进度跟踪。

设计：
  - asyncio 原生并发（Semaphore 控并发数）
  - 任务状态机：pending → running → partial/completed/failed
  - 暂停/继续/取消：通过内存标志位 + 游标断点
  - 结果实时写入 JSON（每条提取完成后立即 append）
  - SSE 进度回调（可选）
"""

from __future__ import annotations

import asyncio
import logging
import time as _time
from typing import Any, Callable

from .store import (
    ExtractionTask,
    ExtractionConfig,
    ModelConfig,
    get_extraction_store,
    _now,
)
from ..chain.store import get_chain_store
from .engine_review import _trigger_review, _apply_sampling_gate
from .engine_extract import _extract_one as _extract_one_impl
from .engine_sources import (
    _count_source as _count_source_impl,
    _read_source as _read_source_impl,
)
from .engine_persist import (
    _save_results_to_db as _save_results_to_db_impl,
    _recalc_stats as _recalc_stats_impl,
)
from ..utils.tracing import trace_context
from ..utils.tenant_features import is_enabled
from . import metrics as _metrics

logger = logging.getLogger(__name__)

# ── 常量 ──

MAX_LOGS = 500           # 每任务最多保留日志条数
MAX_FAILURE_ITEMS = 100  # 最多保留失败项
RESULT_FLUSH_INTERVAL = 1  # 每条 result 都刷一次（前端轮询可见进度）

# 运行中的任务控制（tenant_id → task_id → Control）
_RUNNING_TASKS: dict[str, dict[str, _TaskControl]] = {}

# 🔴 能力闸门放行集合（决策 D2）：这些 origin 是「**已进入系统的工作**」的续跑，
# 模块被关闭时**仍然放行**。详见 docs/archive/tenant-capability-design.md §6.2。
#
# "dequeue" —— **最容易漏的一个**：排队容量满时任务落成 pending 行
#   （_run_task_inner 里 sched.enqueue 返回 "queued"），靠 schedule/engine.py 的
#   executor 回调重新拉起。该任务**在入队那一刻就已进入系统** ——
#   漏掉 dequeue 会让「关闭前已排队的任务」永远卡在 pending。
# "resume"  —— 恢复暂停/中断的任务（含服务重启后重新拉起）。
# "retry"   —— 目前**没有调用方传**（retry_failed 直接走 _extract_one，不经过 run_task），
#   保留仅为将来新增调用方时不必再动闸门。
_GATE_EXEMPT_ORIGINS: frozenset[str] = frozenset({"resume", "dequeue", "retry"})


class _TaskControl:
    """任务运行时控制标志。"""
    def __init__(self):
        self.paused = False
        self.cancelled = False


# ── 引擎 ──

class ExtractionEngine:
    """智能提取执行引擎。"""

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id
        self._store = get_extraction_store(tenant_id)
        self._current_task: ExtractionTask | None = None
        self._active_store = self._store  # 当前任务所属 store（链任务为 ChainStore）
        self._is_chain_task = False

    def _emit_log(self, level: str, msg: str):
        """同时写入 Python logger 和当前任务 UI 日志缓冲区。"""
        prefix = "[Chain] " if self._is_chain_task else ""
        if level == "ERROR":
            logger.error(prefix + msg)
        elif level == "WARN":
            logger.warning(prefix + msg)
        else:
            logger.info(prefix + msg)
        if self._current_task:
            self._log(self._current_task, level, msg)

    def _get_store_for_task(self, task_id: str):
        """返回 task_id 对应的正确 store（ExtractionStore 或 ChainStore）。"""
        if self._store.get_task(task_id):
            return self._store
        try:
            chain_store = get_chain_store(self._tenant_id)
            if chain_store.get_task(task_id):
                return chain_store
        except Exception:
            pass
        return self._store  # fallback

    def _try_claim(self, task_id: str, task: ExtractionTask) -> _TaskControl | None:
        """尝试认领任务执行权（进程内去重）。

        单事件循环下「检查+写入」无 await，天然原子，无需加锁。
        认领失败返回 None，两种情况：
          1. 已有副本在运行（_RUNNING_TASKS 中已登记）→ 并发重复，调用方让出；
          2. 任务已终结（completed/cancelled）→ 队列里的陈旧副本，不再重复执行。
        成功则登记控制对象并返回，调用方必须在 finally 中注销（pop）。
        """
        if task_id in _RUNNING_TASKS.get(self._tenant_id, {}):
            return None
        if task.status in ("completed", "cancelled"):
            return None
        control = _TaskControl()
        _RUNNING_TASKS.setdefault(self._tenant_id, {})[task_id] = control
        return control

    def _claim_db(self, task_id: str) -> bool:
        """跨进程原子认领：DB 乐观锁（UPDATE ... WHERE status IN 可执行态）。

        与 _try_claim（进程内）叠加：进程内先拦同进程重复，DB 再拦跨进程重复
        （多 worker 部署下同一 pending 任务双份执行/双倍成本的根因）。
        返回 False = 另一 worker 已把任务置为 running，调用方让出并释放进程内登记。
        DB 异常时回退返回 True（退化为纯进程内去重，不阻断单机执行）。
        """
        try:
            return self._active_store.claim_task(task_id)
        except Exception as e:
            logger.warning(f"[提取] DB 认领失败（回退纯进程内去重）: {e}")
            return True

    # ── 公开 API ──

    async def run_task(
        self,
        task_id: str,
        on_event: Callable[[dict], None] | None = None,
        *,
        origin: str = "manual",
    ) -> None:
        """执行任务（主入口）。trace_id 贯通本轮全部模块日志（JSON 格式下自动带 trace_id 字段）。

        入队提前 return（queued）发生在 _run_task_inner 内，调度 executor 之后再次调用
        run_task 时是全新一次 scope，各自带 task-{task_id}。

        `origin`（按租户能力闸门，见 docs/archive/tenant-capability-design.md §6.2）：
        表示「这次执行是谁发起的」，决定模块被关闭时是否放行 —— 决策 D2 只放行
        **已进入系统的工作**的续跑，不放行新工作（见 _GATE_EXEMPT_ORIGINS）。
        **默认值 `"manual"`（最严）**：新增调用点若忘了传 origin，是**被拦**而不是被放行。
        """
        if origin not in _GATE_EXEMPT_ORIGINS and not is_enabled(self._tenant_id, "extraction"):
            logger.info("[提取] 租户未开通智能提取，拒绝启动: task=%s origin=%s",
                        task_id[:12], origin)
            # 返回而非抛：调用方几乎都是 asyncio.create_task，抛 = 未处理的任务异常
            return
        with trace_context(f"task-{task_id}"):
            await self._run_task_inner(task_id, on_event)

    async def _run_task_inner(
        self,
        task_id: str,
        on_event: Callable[[dict], None] | None = None,
    ) -> None:
        """执行任务（原 run_task 实现，已由外层 trace_context 包裹）。"""
        # 每次调用从默认 store 开始，如发现链任务再切换
        self._active_store = self._store
        self._is_chain_task = False
        task = self._store.get_task(task_id)
        # 如果提取 Store 找不到，尝试 ChainStore（链任务独立存储）
        is_chain_task = False
        if not task:
            try:
                chain_store = get_chain_store(self._tenant_id)
                task = chain_store.get_task(task_id)
                if task:
                    is_chain_task = True
                    self._active_store = chain_store
                    self._is_chain_task = True
                    logger.info(f"链任务已定位: id={task_id[:12]} name={task.name} status={task.status}")
            except Exception:
                pass
        if not task:
            self._emit(on_event, "error", "任务不存在")
            return

        if task.status == "running":
            self._emit(on_event, "warn", "任务已在运行中")
            return

        # 被暂停的任务（抢占恢复）：直接恢复执行
        if task.status == "paused":
            ctrl = _RUNNING_TASKS.get(self._tenant_id, {}).get(task_id)
            if ctrl:
                ctrl.paused = False
                self._active_store.update_task(task_id, {"status": "running"})
                self._emit(on_event, "resumed", "")
                return

        # 已终结的任务（completed/cancelled）不再执行：挡住队列里的陈旧副本。
        # 否则它在容量满时被派发，enqueue 返回 "queued" 会走下方 _update_status(task,"pending")
        # 把已终结任务重置回 pending，之后再被派发就会重复执行（顺序性双倍成本）。
        if task.status in ("completed", "cancelled"):
            self._emit(on_event, "warn", "任务已结束")
            return

        # ── 调度引擎容量检查（所有任务统一入口，含 DAG 任务链）──
        sched = None
        try:
            from ..schedule.engine import get_schedule_engine
            sched = await get_schedule_engine(self._tenant_id)
            is_scheduled = task.exec_settings.get("schedule_type", "once") != "once"
            task_pri = int(task.exec_settings.get("priority", 5) or 5)
            username = task.created_by or ""
            if not sched._executor:
                # origin="dequeue"：出队回调拉起的是**入队那刻就已进入系统**的任务（见 _GATE_EXEMPT_ORIGINS）
                sched.set_executor(lambda tid: self.run_task(tid, origin="dequeue"))
            result = await sched.enqueue(task_id, task.name, task_pri, is_scheduled, username=username)
            if result == "rejected":
                self._update_status(task, "cancelled", error="调度拒绝: 队列已满")
                return
            if result == "queued":
                self._update_status(task, "pending")
                self._emit(on_event, "queued", {"position": sched._queue.qsize()})
                return
            # result == "running" → 有容量，继续执行
        except Exception as e:
            logger.warning(f"[提取] 调度引擎调用失败，回退直接执行: {e}")

        # 检查是否关联了任务链策略（先查 ScheduleStore，再查 ChainStore）
        chain_policy_id = task.exec_settings.get("policy_id", "")
        if chain_policy_id:
            _policy = None
            try:
                from ..schedule.store import get_schedule_store
                _sstore = get_schedule_store(self._tenant_id)
                _policy = _sstore.get(chain_policy_id)
            except Exception:
                pass
            # 如果 ScheduleStore 找不到，尝试 ChainStore
            if not _policy:
                try:
                    _cstore = get_chain_store(self._tenant_id)
                    _chain_policy = _cstore.get_policy(chain_policy_id)
                    if _chain_policy and _chain_policy.enabled and (_chain_policy.config or {}).get("dag_nodes"):
                        _policy = _chain_policy  # dict-like adaptation for DAGExecutor
                        logger.info(f"DAG 策略已定位: {_policy.name} nodes={len(_policy.config.get('dag_nodes',[]))}")
                except Exception:
                    pass
            if _policy:
                # Normalize: DAGExecutor.run expects a dict with config
                policy_dict = {"config": _policy.config if hasattr(_policy, "config") else _policy.get("config", {})}
                if isinstance(_policy, dict):
                    policy_dict = {"config": _policy.get("config", {})}
                if _policy.enabled if hasattr(_policy, "enabled") else _policy.get("enabled", True) \
                        and (policy_dict.get("config", {}) or {}).get("dag_nodes"):
                    from .dag_engine import DAGExecutor
                    _chain_store = get_chain_store(self._tenant_id)
                    executor = DAGExecutor(self, store=_chain_store)
                    # 认领执行权（与标准路径一致的并发去重）
                    if self._try_claim(task_id, task) is None:
                        self._emit(on_event, "warn", "任务已在运行中")
                        if task_id not in _RUNNING_TASKS.get(self._tenant_id, {}):
                            try:
                                if sched:
                                    sched.task_done(task_id)
                            except Exception:
                                pass
                        return
                    # 跨进程乐观锁：DB 已被人认领（其他 worker 正在跑）→ 释放进程内登记并让出
                    if not self._claim_db(task_id):
                        _RUNNING_TASKS.get(self._tenant_id, {}).pop(task_id, None)
                        self._emit(on_event, "warn", "任务已在其他 worker 运行")
                        try:
                            if sched:
                                sched.task_done(task_id)
                        except Exception:
                            pass
                        return
                    self._current_task = task
                    self._update_status(task, "running", started_at=_now())
                    pname = _policy.name if hasattr(_policy, "name") else _policy.get("name", "")
                    pnodes = len(policy_dict.get("config", {}).get("dag_nodes", []))
                    pedges = len(policy_dict.get("config", {}).get("dag_edges", []))
                    self._emit_log("INFO", f"DAG 开始执行: policy={pname} nodes={pnodes} edges={pedges}")
                    self._emit(on_event, "init", {"config": "DAG 任务链: " + (pname or ""), "model": ""})
                    try:
                        await executor.run(policy_dict, task)
                        total_done = task.success_count + task.failed_count
                        if total_done > 0 and task.total_duration_ms:
                            task.avg_duration_ms = round(task.total_duration_ms / total_done, 1)
                        self._update_status(task, "completed", finished_at=_now(),
                                            pending_count=0, progress_pct=100)
                        self._emit_log("SUCCESS", f"DAG 执行完成: policy={pname} success={task.success_count} failed={task.failed_count}")
                        self._emit(on_event, "done", {"status": "completed", "total": task.total_count,
                                                       "success": task.success_count, "failed": task.failed_count})
                    except Exception as e:
                        logger.exception(f"DAG 执行异常: {task_id}")
                        self._update_status(task, "failed", error=str(e)[:500])
                        self._emit(on_event, "error", str(e)[:500])
                    finally:
                        _RUNNING_TASKS.get(self._tenant_id, {}).pop(task_id, None)
                        if sched:
                            try:
                                sched.task_done(task_id)
                            except Exception:
                                pass
                    return
            # DAG policy not found or invalid — log warning
            if chain_policy_id:
                logger.warning(f"[DAG] 策略 {chain_policy_id[:12]} 未找到或已禁用，回退标准流程")

        control = self._try_claim(task_id, task)
        if control is None:
            self._emit(on_event, "warn", "任务已在运行中")
            # _running 按 task_id 为键：并发重复时败者的 enqueue 覆盖了胜者条目（len 不变），
            # 调 task_done 反而会弹掉胜者的槽；只有「任务已终结」时败者才真正新增了条目需归还。
            if task_id not in _RUNNING_TASKS.get(self._tenant_id, {}):
                try:
                    if sched:
                        sched.task_done(task_id)
                except Exception:
                    pass
            return

        # 跨进程乐观锁：DB 已被人认领（其他 worker 正在跑）→ 释放进程内登记并让出。
        # 本 worker 的 enqueue 登记了自有调度槽，pop 后归还 task_done 不会误弹胜者。
        if not self._claim_db(task_id):
            _RUNNING_TASKS.get(self._tenant_id, {}).pop(task_id, None)
            self._emit(on_event, "warn", "任务已在其他 worker 运行")
            try:
                if sched:
                    sched.task_done(task_id)
            except Exception:
                pass
            return

        try:
            await self._execute(task, on_event, control)
        except asyncio.CancelledError:
            self._update_status(task, "cancelled")
            self._emit(on_event, "done", {"status": "cancelled"})
        except Exception as e:
            logger.exception(f"任务执行异常: {task_id}")
            self._update_status(task, "failed", error=str(e)[:500])
            self._emit(on_event, "error", str(e)[:500])
        finally:
            _RUNNING_TASKS.get(self._tenant_id, {}).pop(task_id, None)
            try:
                from ..schedule.engine import get_schedule_engine
                sched = await get_schedule_engine(self._tenant_id)
                sched.task_done(task_id)
            except Exception:
                pass

    async def pause_task(self, task_id: str) -> bool:
        """暂停任务。"""
        ctrl = _RUNNING_TASKS.get(self._tenant_id, {}).get(task_id)
        if ctrl and not ctrl.paused:
            ctrl.paused = True
            self._get_store_for_task(task_id).update_task(task_id, {"status": "paused"})
            return True
        return False

    async def resume_task(
        self,
        task_id: str,
        on_event: Callable[[dict], None] | None = None,
    ) -> bool:
        """继续暂停的任务。"""
        ctrl = _RUNNING_TASKS.get(self._tenant_id, {}).get(task_id)
        if ctrl:
            ctrl.paused = False
            self._get_store_for_task(task_id).update_task(task_id, {"status": "running"})
            return True
        # 不在内存中（服务重启等）→ 重新拉起
        task = self._get_store_for_task(task_id).get_task(task_id)
        if task and task.status in ("paused", "pending", "partial", "failed"):
            # origin="resume"：恢复已有任务，属 D2 放行范围
            asyncio.create_task(self.run_task(task_id, on_event, origin="resume"))
            return True
        return False

    async def cancel_task(self, task_id: str) -> bool:
        """取消任务。"""
        ctrl = _RUNNING_TASKS.get(self._tenant_id, {}).get(task_id)
        if ctrl:
            ctrl.cancelled = True
            self._get_store_for_task(task_id).update_task(task_id, {"status": "cancelled"})
            return True
        # 不在运行中 → 直接标记
        task = self._get_store_for_task(task_id).get_task(task_id)
        if task and task.status in ("pending", "paused"):
            self._get_store_for_task(task_id).update_task(task_id, {"status": "cancelled"})
            return True
        return False

    async def retry_failed(self, task_id: str) -> int:
        """重试任务中所有失败项。返回重试数量。"""
        store = self._get_store_for_task(task_id)
        task = store.get_task(task_id)
        if task_id in _RUNNING_TASKS.get(self._tenant_id, {}):
            logger.warning(f"重试失败项: 任务 {task_id[:12]} 正在运行，跳过（避免与执行中 pass 并发重试产生双倍成本）")
            return 0
        if not task or not task.failure_items:
            logger.warning(f"重试失败项: 无失败项 task_id={task_id[:12]}")
            return 0

        # 获取失败项对应的原始数据
        results = store.get_results(task_id, status="failed")
        if not results:
            return 0

        config = self._store.get_config(task.config_id) if task.config_id else None
        model = self._store.get_model(task.model_id) if task.model_id else None
        exec_settings = task.exec_settings
        concurrency = exec_settings.get("concurrency", 5) if exec_settings else 5
        max_retries = exec_settings.get("max_retries", 3) if exec_settings else 3

        sem = asyncio.Semaphore(concurrency)
        retried = 0

        async def _retry_one(r: dict) -> bool:
            nonlocal retried
            async with sem:
                try:
                    new_r = await self._extract_one(
                        r.get("source_content", ""),
                        r.get("source_ref", ""),
                        r.get("index", 0),
                        config, model,
                        max_retries,
                        _task=task,
                    )
                    # 更新结果
                    store.update_result(task_id, r.get("id", ""), new_r)
                    retried += 1
                    return new_r.get("status") == "success"
                except Exception as e:
                    return False

        await asyncio.gather(*[_retry_one(r) for r in results], return_exceptions=True)

        # 重新统计
        self._recalc_stats(task, store)
        logger.info(f"重试失败项完成: task={task_id[:12]} retried={retried}/{len(results)}")
        return retried

    # ── 内部：任务执行 ──

    async def _execute(
        self,
        task: ExtractionTask,
        on_event: Callable[[dict], None] | None,
        control: _TaskControl,
    ) -> None:
        """核心执行流程。"""
        t0 = _time.perf_counter()
        self._current_task = task

        # 1. 加载配置
        config = self._store.get_config(task.config_id) if task.config_id else None
        model = self._store.get_model(task.model_id) if task.model_id else None
        exec_s = task.exec_settings or {}
        concurrency = max(1, min(20, exec_s.get("concurrency", 5)))
        # 降级模式：内部并发数降到 1，注册可恢复信号量
        _degraded = False
        _orig_concurrency = concurrency
        try:
            from ..schedule.engine import get_schedule_engine, ResizableSemaphore
            sched = await get_schedule_engine(self._tenant_id)
            ri = sched._running.get(task.id)
            if ri and ri.degraded:
                concurrency = 1
                _degraded = True
                self._active_store.update_task(task.id, {"actual_concurrency": 1})
                self._emit_log("WARN", "降级执行: 内部并发数降至 1")
        except Exception:
            pass
        timeout = exec_s.get("timeout", 60)
        max_retries = exec_s.get("max_retries", 3)
        retry_interval = exec_s.get("retry_interval", 1)

        self._emit_log("INFO", f"开始执行: name={task.name} config={config.name if config else 'N/A'} model={model.name if model else 'N/A'} source_type={task.source.get('type')} concurrency={concurrency}")
        self._emit(on_event, "init", {"config": config.name if config else "",
                                       "model": model.name if model else "",
                                       "concurrency": concurrency})

        # 2. 快速预估算条目数
        try:
            estimated = await self._count_source(task)
            task.total_count = estimated
            task.pending_count = estimated
            self._emit(on_event, "counting", {"estimated": estimated})
            self._emit_log("INFO", f"预估条目数: {estimated}")
        except Exception:
            pass

        # 3. 读取数据源
        self._update_status(task, "running", started_at=_now())
        self._emit(on_event, "reading", "读取数据源...")
        try:
            items = await self._read_source(task)
        except Exception as e:
            self._emit_log("ERROR", f"读取数据源失败: {e}")
            self._update_status(task, "failed", error=f"读取数据源失败: {str(e)[:200]}")
            self._emit(on_event, "error", f"读取数据源失败: {str(e)[:200]}")
            self._current_task = None
            return
        total = len(items)
        self._emit_log("INFO", f"数据源读取完成: total={total}")

        if total == 0:
            self._emit_log("WARN", "数据源为空，任务完成")
            self._update_status(task, "completed", finished_at=_now(),
                                total_count=0, progress_pct=100)
            self._emit(on_event, "done", {"status": "completed", "total": 0})
            self._current_task = None
            return

        task.total_count = total
        task.pending_count = total
        self._emit(on_event, "read_done", {"total": total})
        # prepare 阶段观测（t0 = _execute 入口）：配置加载 + 预估算 + 读源
        _metrics.stage_duration(self._tenant_id, "prepare", _time.perf_counter() - t0)

        # 3. 初始化游标（断点续传）
        cursor = task.cursor or {}
        start_idx = cursor.get("last_idx", 0)
        if start_idx > 0:
            self._emit_log("INFO", f"断点续传：从第 {start_idx + 1}/{total} 条继续")

        # 4. 并发提取
        from ..schedule.engine import ResizableSemaphore as _RS
        sem = _RS(concurrency)
        if _degraded:
            try:
                sched.register_sem(task.id, sem, _orig_concurrency)
            except Exception:
                pass
        completed = start_idx
        success = task.success_count
        failed = task.failed_count
        total_model_ms = 0.0
        model_calls = 0
        sum_elapsed = 0.0

        # 清除已有结果（首次执行或重跑）
        if start_idx == 0:
            self._active_store.save_results(task_id=task.id, results=[])

        async def _process(idx: int, item: dict):
            nonlocal completed, success, failed, total_model_ms, model_calls, sum_elapsed, _degraded

            # 检查控制标志
            while control.paused and not control.cancelled:
                await asyncio.sleep(0.5)
            if control.cancelled:
                return

            async with sem:
                try:
                    source_content = item.get("content", "")
                    source_ref = item.get("ref", f"#{idx + 1}")
                    is_cloud_file = item.get("_cloud_file", False)

                    t_item = _time.perf_counter()
                    result = await self._extract_one(
                        source_content, source_ref, idx, config, model, max_retries, timeout, retry_interval,
                        _cloud_file=is_cloud_file,
                        _file_path=item.get("_file_path", ""),
                        _filename=item.get("_filename", ""),
                        _task=task,
                    )
                    elapsed = (_time.perf_counter() - t_item) * 1000
                    result["duration_ms"] = round(elapsed, 1)

                    # 实时写入
                    self._active_store.append_result(task.id, result)

                    completed += 1
                    if result.get("status") == "success":
                        success += 1
                        if completed % 20 == 0 or completed == total:
                            self._emit_log("SUCCESS", f"[{completed}/{total}] {source_ref} 提取成功 · {result['duration_ms']:.0f}ms · {len(result.get('extracted',{}))}字段")
                    else:
                        failed += 1
                        err_msg = result.get('error', '未知错误')
                        self._emit_log("ERROR" if result.get("status") == "failed" else "WARN", f"[{completed}/{total}] {source_ref} {err_msg[:120]}")
                        # 记录失败项
                        task.failure_items.append({
                            "index": idx,
                            "source_ref": source_ref,
                            "error": result.get("error", ""),
                            "raw_response": result.get("raw_response", "")[:500],
                        })
                        if len(task.failure_items) > MAX_FAILURE_ITEMS:
                            task.failure_items = task.failure_items[-MAX_FAILURE_ITEMS:]

                    if result.get("model_name"):
                        total_model_ms += result.get("duration_ms", 0)  # B6: 去掉 0.6 虚构系数 → 真实累计模型调用时长
                        model_calls += 1
                    sum_elapsed += elapsed

                    # 更新游标
                    task.cursor["last_idx"] = idx

                    # 更新进度
                    task.success_count = success
                    task.failed_count = failed
                    task.pending_count = total - completed
                    task.progress_pct = round(completed / total * 100, 1)
                    task.avg_duration_ms = round(sum_elapsed / completed, 1)
                    if model_calls > 0:
                        task.model_avg_ms = round(total_model_ms / model_calls, 1)

                    # 每处理完一条就持久化任务元数据（前端轮询可见）
                    if completed % RESULT_FLUSH_INTERVAL == 0:
                        self._active_store.update_task(task.id, {
                            "success_count": success,
                            "failed_count": failed,
                            # `total_count` 只在内存里设过、以前从不回写 ⇒ 库里恒为 0，
                            # 列表页会因此落进「待处理」兜底文案（不是真的在排队）。
                            "total_count": task.total_count,
                            "pending_count": task.pending_count,
                            "progress_pct": task.progress_pct,
                            "avg_duration_ms": task.avg_duration_ms,
                            "model_avg_ms": task.model_avg_ms,
                            "cursor": task.cursor,
                            "failure_items": task.failure_items,
                            "logs": task.logs,
                        })

                    # 检测并发恢复（降级 → 正常），每条都检查
                    if _degraded:
                        current_limit = sem.limit
                        if current_limit > 1:
                            self._active_store.update_task(task.id, {"actual_concurrency": current_limit})
                            self._emit_log("INFO", f"并发恢复: 内部并发数恢复至 {current_limit}")
                            _degraded = False  # 只触发一次

                    self._emit(on_event, "progress", {
                        "completed": completed, "total": total,
                        "success": success, "failed": failed,
                        "pct": task.progress_pct,
                        "last_ref": source_ref,
                    })

                except Exception as e:
                    self._emit_log("ERROR", f"提取异常 idx={idx} ref={item.get('ref','')}: {e}")
                    failed += 1
                    completed += 1

        # 创建协程任务
        _t_extract = _time.perf_counter()
        coros = [_process(i, items[i]) for i in range(start_idx, total)]
        await asyncio.gather(*coros, return_exceptions=True)
        # extract 阶段观测：并发逐条提取墙钟（含失败路径 return_exceptions 返回）
        _metrics.stage_duration(self._tenant_id, "extract", _time.perf_counter() - _t_extract)

        # 5. 抽样人工确认闸门（无条件执行，与落库独立——被抽中的结果不随任务完成落库，
        #    审批通过后由 routes_review 重存目标库）
        try:
            _sampled = await _apply_sampling_gate(task, self._active_store, self._emit_log)
            if _sampled:
                self._emit_log("INFO", f"抽样人工确认: {_sampled} 条进入审核，待人工核对后落库")
        except Exception as e:
            self._emit_log("WARN", f"抽样闸门执行失败: {e}")

        # 6. 完成
        total_duration = round((_time.perf_counter() - t0) * 1000, 1)
        final_status = "completed"
        if control.cancelled:
            final_status = "cancelled"
        elif failed == total and total > 0:
            final_status = "failed"
        elif failed > 0:
            final_status = "partial"

        self._emit_log("INFO", f"执行完成: status={final_status} success={success}/{total} failed={failed} duration={total_duration}ms")
        # 任务收尾观测：墙钟 Histogram + 结果分桶（仅达此处的有实际逐条执行路径；读源失败/空源早退不计）
        _metrics.task_finished(self._tenant_id, final_status, total_duration / 1000.0)

        # 7. 数据落库
        if exec_s.get("save_to_db") and success > 0:
            _t_save = _time.perf_counter()
            self._emit(on_event, "saving", "正在落库...")
            try:
                saved = await self._save_results_to_db(task)
                if saved:
                    self._emit_log("SUCCESS", f"落库完成: {saved} 条")
                else:
                    # 🔴 0 条**不是成功**：`success > 0` 才进来，却一条都没写进去 = 全被跳过或全写失败。
                    # 此前一律报 SUCCESS「落库完成: 0 条」—— 把「一条没写」说成「落库完成」，
                    # 用户据此以为数据在库里（实测 2026-10-25：skip 策略撞上已有 source_ref，写 0 条）。
                    self._emit_log(
                        "WARN",
                        "落库完成: 0 条 —— 本次一条都没写进去"
                        "（多半是目标表里已有同 source_ref 的行、冲突策略=跳过已有；"
                        "要覆盖请把任务的冲突策略改成「覆盖已有」再跑。写库报错见上方 WARN）")
                self._emit(on_event, "save_done", {"saved": saved})
            except Exception as e:
                self._emit_log("ERROR", f"落库失败: {e}")
                self._emit(on_event, "save_error", str(e)[:200])
            # save 阶段观测：成功/失败都记墙钟
            _metrics.stage_duration(self._tenant_id, "save", _time.perf_counter() - _t_save)

        self._update_status(task, final_status,
                            success_count=success, failed_count=failed,
                            total_count=total,
                            pending_count=0, progress_pct=100,
                            finished_at=_now(),
                            total_duration_ms=total_duration,
                            avg_duration_ms=task.avg_duration_ms,
                            model_avg_ms=task.model_avg_ms,
                            cursor=task.cursor,
                            failure_items=task.failure_items,
                            logs=task.logs)
        # 更新关联配置的最近调用时间
        if task.config_id:
            self._store.update_config(task.config_id, {"last_called_at": _now()})
        # 触发告警检查
        try:
            from ..alerts.trigger import check_and_trigger
            import asyncio as _asyncio
            _asyncio.create_task(check_and_trigger(task, self._tenant_id))
        except Exception:
            pass
        # 成本已在逐条 LLM 调用时实时记录，不再做任务级汇总
        # 触发审核检查（异步）
        try:
            _asyncio.create_task(_trigger_review(task, self._tenant_id))
        except Exception:
            pass
        self._emit_log("SUCCESS", f"任务完成: {success}/{total} 成功, {failed} 失败, 总耗时 {total_duration:.0f}ms")
        self._emit(on_event, "done", {"status": final_status, "total": total,
                                       "success": success, "failed": failed})
        self._current_task = None

    # ── 内部：单条提取 ──

    async def _extract_one(
        self,
        content: str,
        source_ref: str,
        index: int,
        config: ExtractionConfig | None,
        model: ModelConfig | None,
        max_retries: int = 3,
        timeout: int = 60,
        retry_interval: int = 1,
        _cloud_file: bool = False,
        _file_path: str = "",
        _filename: str = "",
        _task: Any = None,
    ) -> dict:
        """对单条数据调用 LLM 提取结构化字段。"""
        return await _extract_one_impl(
            self._store, self._emit_log,
            content, source_ref, index, config, model,
            max_retries, timeout, retry_interval,
            _cloud_file, _file_path, _filename, _task,
            tenant_id=self._tenant_id,
        )

    # ── 内部：数据源读取 ──

    async def _count_source(self, task: ExtractionTask) -> int:
        """快速估算数据源条目数（不加载全部数据）。"""
        return await _count_source_impl(task.source or {}, self._emit_log, tenant_id=self._tenant_id)

    async def _read_source(self, task: ExtractionTask) -> list[dict]:
        """读取数据源，返回 [{ref, content}, ...]。"""
        _model = self._store.get_model(self._current_task.model_id) if self._current_task else None
        return await _read_source_impl(task.source or {}, self._store, _model, self._emit_log, self._tenant_id)

    # ── 内部：日志与进度 ──

    def _log(self, task: ExtractionTask, level: str, msg: str) -> None:
        """记录任务日志。"""
        entry = {
            "time": _time.strftime("%H:%M:%S"),
            "level": level,
            "msg": msg,
        }
        task.logs.append(entry)
        if len(task.logs) > MAX_LOGS:
            task.logs = task.logs[-MAX_LOGS:]

    def _update_status(self, task: ExtractionTask, status: str, **kwargs) -> None:
        """更新任务状态并持久化（自动使用正确的 store）。"""
        data = {"status": status, **kwargs}
        self._active_store.update_task(task.id, data)

    def _emit(self, on_event: Callable[[dict], None] | None, event: str, data: Any) -> None:
        """发射 SSE 事件。"""
        if on_event:
            try:
                on_event({"stage": event, "data": data})
            except Exception:
                pass

    # ── 内部：数据落库 ──

    async def _save_results_to_db(self, task: ExtractionTask, result_ids: list[str] | None = None) -> int:
        """将成功的提取结果写入数据库。可指定 result_ids 仅落库部分结果。"""
        return await _save_results_to_db_impl(task, self._active_store, self._emit_log,
                                              result_ids=result_ids, tenant_id=self._tenant_id)

    def _recalc_stats(self, task: ExtractionTask, store=None) -> None:
        """重新统计任务成功/失败数。"""
        _recalc_stats_impl(task, store or self._store)

# ── 全局单例 ──

import threading

_engines: dict[str, ExtractionEngine] = {}
_engine_lock = threading.Lock()


def get_extraction_engine(tenant_id: str = "default") -> ExtractionEngine:
    with _engine_lock:
        if tenant_id not in _engines:
            _engines[tenant_id] = ExtractionEngine(tenant_id=tenant_id)
        return _engines[tenant_id]

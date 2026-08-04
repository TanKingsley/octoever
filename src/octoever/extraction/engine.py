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
import hashlib
import hmac
import json
import logging
import re
import time as _time
import traceback
from pathlib import Path
from typing import Any, AsyncGenerator, Callable

from ..config import settings
from ..llm.langchain_agent import _build_llm
from .store import (
    ExtractionStore,
    ExtractionTask,
    ExtractionConfig,
    ModelConfig,
    get_extraction_store,
    _hash_id,
    _now,
)

logger = logging.getLogger(__name__)

# ── 常量 ──

MAX_LOGS = 500           # 每任务最多保留日志条数
MAX_FAILURE_ITEMS = 100  # 最多保留失败项
RESULT_FLUSH_INTERVAL = 5  # 每 N 条 result 全量刷一次（兜底）

# 运行中的任务控制（task_id → Control）
_RUNNING_TASKS: dict[str, _TaskControl] = {}


class _TaskControl:
    """任务运行时控制标志。"""
    def __init__(self):
        self.paused = False
        self.cancelled = False


async def _trigger_review(task, tenant_id: str = "default") -> None:
    """任务完成后检查审核规则，匹配则创建审核记录（异步）。"""
    try:
        from ..review.store import get_review_store, ReviewRecord
        from ..extraction.store import get_extraction_store
        review_store = get_review_store(tenant_id)
        ext_store = get_extraction_store(tenant_id)
        rules = review_store.list_rules()
        if not rules:
            return
        results = ext_store.get_results(task.id, limit=99999)
        if not results:
            return
        for rule in rules:
            if not rule.enabled:
                continue
            # 作用域检查
            if rule.config_ids and rule.config_ids[0] != "all":
                if task.config_id not in rule.config_ids:
                    continue
            # 条件匹配
            for result in results:
                if result.get("status") not in ("success", "pending_review"):
                    continue
                if _match_review_conditions(rule, result):
                    record = ReviewRecord(
                        task_id=task.id, result_id=result.get("id", ""),
                        rule_id=rule.id, auditor_username=rule.primary_auditor,
                        status="pending",
                    )
                    review_store.add_record(record)
                    logger.info(f"[审核] 已创建审核记录: task={task.id} result={result.get('id','')} auditor={rule.primary_auditor}")
    except Exception as e:
        logger.warning(f"[审核] 创建审核记录失败: {e}")


def _match_review_conditions(rule, result: dict) -> bool:
    """检查单个结果是否满足审核规则的条件。"""
    conditions = rule.conditions or []
    if rule.trigger_mode == "none" or not conditions:
        return True
    extracted = result.get("extracted", {})
    confidence = result.get("confidence", {})

    def _check(c) -> bool:
        field = c.get("field", "")
        op = c.get("operator", "<")
        val = str(c.get("value", ""))
        if field == "confidence":
            conf_vals = [v for v in confidence.values() if isinstance(v, (int, float))]
            avg = sum(conf_vals) / len(conf_vals) if conf_vals else 0
            threshold = float(val) / 100 if val.replace(".", "").isdigit() else 0
            return _compare_val(avg, op, threshold)
        if field == "extracted_field":
            for k, v in extracted.items():
                sv = str(v).lower() if v else ""
                if op == "contains" and val.lower() in sv:
                    return True
                if op == "not_contains" and val.lower() not in sv:
                    return True
                if op == "is_empty" and not sv:
                    return True
                if op == "not_empty" and sv:
                    return True
            return False
        if field == "task_type":
            task_type = "extraction"
            return _compare_str(task_type, op, val)
        if field == "data_size":
            return _compare_val(result.get("source_content", ""), op, float(val) if val.isdigit() else 0)
        return True

    if rule.trigger_mode == "any":
        return any(_check(c) for c in conditions)
    return all(_check(c) for c in conditions)


def _compare_val(actual, op: str, expected) -> bool:
    try:
        a, e = float(actual), float(expected)
    except (ValueError, TypeError):
        return False
    if op == "<": return a < e
    if op == ">": return a > e
    if op == "<=": return a <= e
    if op == ">=": return a >= e
    if op == "=": return a == e
    if op == "!=": return a != e
    return False


def _compare_str(actual: str, op: str, expected: str) -> bool:
    if op == "=": return actual == expected
    if op == "!=": return actual != expected
    if op == "contains": return expected in actual
    return False


async def _record_task_cost(task, tenant_id: str = "default") -> None:
    """逐条记录每个 LLM 调用的成本（异步，不影响任务流程）。

    支持 Token 计量 / 多媒体混合 / 按请求 / 按推理时长 / 周期定额。
    """
    import logging
    logger = logging.getLogger(__name__)
    try:
        from ..cost.store import get_cost_store, CostRecord
        from ..extraction.store import get_extraction_store
        cost_store = get_cost_store(tenant_id)
        ext_store = get_extraction_store(tenant_id)
        results = ext_store.get_results(task.id, limit=99999)
        if not results:
            logger.debug(f"[成本] 提取任务 {task.id} 无结果，跳过")
            return
        models = {m.identifier: m for m in cost_store.list_models()}
        if not models:
            logger.debug(f"[成本] 提取任务 {task.id}: 无成本模型配置，跳过")
            return

        username = getattr(task, "created_by", "") or getattr(task, "username", "") or ""
        recorded = 0

        for r in results:
            model_name = (r.get("model_name") or "").strip().lower()
            if not model_name or model_name == "regex":
                continue
            model = models.get(model_name)
            if not model or not model.enabled:
                continue

            input_t = int(r.get("input_tokens") or r.get("token_usage", 0) or 0)
            output_t = int(r.get("output_tokens", 0) or 0)
            images = int(r.get("image_count", 0) or 0)
            duration = float(r.get("duration_ms", 0) or 0)
            status = r.get("status", "")

            if model.pricing_mode == "token":
                cost_val = (input_t / 1_000_000) * model.input_price + (output_t / 1_000_000) * model.output_price
            elif model.pricing_mode == "token_media":
                cost_val = (input_t / 1_000_000) * model.input_price + (output_t / 1_000_000) * model.output_price + images * model.image_price
            elif model.pricing_mode == "request":
                cost_val = model.request_price
            elif model.pricing_mode == "duration":
                cost_val = (duration / 1000) * model.duration_price
            else:
                cost_val = r.get("cost", 0) or 0  # periodic 由人工填写

            record = CostRecord(
                model_id=model.identifier,
                model_name=model.name,
                task_id=task.id,
                task_name=task.name,
                username=username,
                input_tokens=input_t,
                output_tokens=output_t,
                image_count=images,
                duration_ms=duration,
                cost=round(cost_val, 6),
                currency=model.currency,
                status=status,
            )
            cost_store.add_record(record)
            logger.info(f"[成本] model={model.identifier} input={input_t} output={output_t}"
                        f" images={images} duration={duration:.0f}ms"
                        f" cost={round(cost_val,6)} {model.currency}"
                        f" status={status} task={task.id}")
            recorded += 1

        if recorded > 0:
            logger.info(f"[成本] 任务 {task.id} 共记录 {recorded} 条调用")
    except Exception as e:
        logger.warning(f"[成本] 记录失败: {e}")


# ── 限流信号量（进程内共享）─
_throttle_semaphores: dict[str, asyncio.Semaphore] = {}
_throttle_lock = asyncio.Lock()


async def _get_throttle_sem(model_id: str) -> asyncio.Semaphore | None:
    """获取模型的限流信号量。已达限额的模型会受限。"""
    try:
        from .cost.store import get_cost_store
        store = get_cost_store()
        model = store.get_model(model_id)
        if not model or not model.enabled:
            return None
        if model.limit_action != "throttle":
            return None
        budget = model.budget_limit or 0
        if budget <= 0:
            return None
        period_cost = model.month_cost or 0
        warn_val = model.warn_value if model.warn_enabled else 0
        if period_cost / budget * 100 < warn_val:
            return None  # 未超预警，不限速

        rps = max(0.1, model.throttle_rps or 1.0)
        async with _throttle_lock:
            sem = _throttle_semaphores.get(model_id)
            if sem is None or abs(sem._value - rps) > 0.01:
                sem = asyncio.Semaphore(int(rps))
                _throttle_semaphores[model_id] = sem
        return sem
    except Exception:
        return None


async def _check_budget_blocked(model_id: str) -> str | None:
    """检查模型是否因预算超限被 block。返回 None = 放行，返回字符串 = 错误原因。"""
    try:
        from .cost.store import get_cost_store
        store = get_cost_store()
        m = store.get_model(model_id)
        if not m or not m.enabled:
            return None  # 已停用的模型由上层处理
        if m.limit_action != "block" or not m.limit_enabled:
            return None
        budget = m.budget_limit or 0
        if budget <= 0:
            return None
        period_cost = m.month_cost or 0
        limit_val = m.limit_value if m.limit_type == "percent" else (m.limit_value / budget * 100 if budget > 0 else 0)
        pct = period_cost / budget * 100 if budget > 0 else 0
        if pct >= limit_val:
            logger.warning(f"[预算] 模型 {model_id} 已达限额: {pct:.1f}%/{limit_val:.0f}% period_cost={period_cost:.2f} budget={budget}")
            return f"预算超限（{pct:.1f}%/{limit_val:.0f}%），模型调用已暂停，请等待下个预算周期"
    except Exception:
        pass
    return None


async def _check_budget_fallback(model_id: str) -> bool:
    """检查模型是否因预算超限应触发 fallback 降级。"""
    try:
        from .cost.store import get_cost_store
        store = get_cost_store()
        m = store.get_model(model_id)
        if not m or not m.enabled or not m.limit_enabled:
            return False
        if m.limit_action != "fallback":
            return False
        budget = m.budget_limit or 0
        if budget <= 0:
            return False
        period_cost = m.month_cost or 0
        limit_val = m.limit_value if m.limit_type == "percent" else (m.limit_value / budget * 100 if budget > 0 else 0)
        pct = period_cost / budget * 100 if budget > 0 else 0
        if pct >= limit_val:
            logger.warning(f"[预算] 模型 {model_id} 超限触发 fallback: {pct:.1f}%/{limit_val:.0f}% → 降为系统默认模型")
            return True
    except Exception:
        pass
    return False


# ── 引擎 ──

class ExtractionEngine:
    """智能提取执行引擎。"""

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id
        self._store = get_extraction_store(tenant_id)
        self._current_task: ExtractionTask | None = None

    def _emit_log(self, level: str, msg: str):
        """同时写入 Python logger 和当前任务 UI 日志缓冲区。"""
        if level == "ERROR":
            logger.error(msg)
        elif level == "WARN":
            logger.warning(msg)
        else:
            logger.info(msg)
        if self._current_task:
            self._log(self._current_task, level, msg)

    # ── 公开 API ──

    async def run_task(
        self,
        task_id: str,
        on_event: Callable[[dict], None] | None = None,
    ) -> None:
        """执行任务（主入口）。通过调度引擎管理优先级和并发。"""
        task = self._store.get_task(task_id)
        if not task:
            self._emit(on_event, "error", "任务不存在")
            return

        if task.status == "running":
            self._emit(on_event, "warn", "任务已在运行中")
            return

        # 被暂停的任务（抢占恢复）：直接恢复执行
        if task.status == "paused":
            ctrl = _RUNNING_TASKS.get(task_id)
            if ctrl:
                ctrl.paused = False
                self._store.update_task(task_id, {"status": "running"})
                self._emit(on_event, "resumed", "")
                return

        # 通过调度引擎排队
        try:
            from ..schedule.engine import get_schedule_engine
            sched = await get_schedule_engine(self._tenant_id)
            is_scheduled = task.exec_settings.get("schedule_type", "once") != "once"
            task_pri = int(task.exec_settings.get("priority", 5) or 5)
            username = task.created_by or ""
            result = await sched.enqueue(task_id, task.name, task_pri, is_scheduled, username=username)
            if result == "rejected":
                self._update_status(task, "cancelled", error="调度拒绝: 队列已满")
                return
            if result == "queued":
                self._update_status(task, "pending")
                self._emit(on_event, "queued", {"position": sched._queue.qsize()})
                return
        except Exception as e:
            logger.warning(f"[提取] 调度引擎调用失败，回退直接执行: {e}")

        # 任务链：DAG 执行（优先读取任务快照，向后兼容模板引用）
        dag_snapshot = task.exec_settings.get("dag_snapshot")
        chain_policy_id = task.exec_settings.get("policy_id", "")
        dag_config = None
        dag_name = ""

        if dag_snapshot and dag_snapshot.get("dag_nodes"):
            # 快照模式：任务创建时已固化 DAG，不受模板后续修改影响
            dag_config = {"dag_nodes": dag_snapshot["dag_nodes"], "dag_edges": dag_snapshot.get("dag_edges", [])}
            dag_name = dag_snapshot.get("template_name", "快照")
            logger.info(f"[DAG] 使用任务快照执行: {dag_name}")
        elif chain_policy_id:
            # 兼容模式：从策略存储加载最新模板
            try:
                from ..schedule.store import get_schedule_store
                _sstore = get_schedule_store(self._tenant_id)
                _policy = _sstore.get(chain_policy_id)
                if _policy and _policy.enabled and _policy.policy_type == "task_chain":
                    dag_config = _policy.config or {}
                    dag_name = _policy.name or ""
            except Exception as e:
                logger.warning(f"[DAG] 模板加载失败: {e}")

        if dag_config and dag_config.get("dag_nodes"):
            from .dag_engine import DAGExecutor
            executor = DAGExecutor(self, on_event)
            self._current_task = task
            self._update_status(task, "running", started_at=_now())
            self._emit(on_event, "init", {"config": "DAG 任务链: " + (dag_name or ""), "model": ""})
            await executor.run({"config": dag_config}, task)
            self._update_status(task, "completed", finished_at=_now(), pending_count=0, progress_pct=100)
            self._emit(on_event, "done", {"status": "completed", "total": task.total_count, "success": task.success_count, "failed": task.failed_count})
            try:
                _sched = await get_schedule_engine(self._tenant_id)
                _sched.task_done(task_id)
            except Exception:
                pass
            return

        control = _TaskControl()
        _RUNNING_TASKS[task_id] = control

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
            _RUNNING_TASKS.pop(task_id, None)
            try:
                from ..schedule.engine import get_schedule_engine
                sched = await get_schedule_engine(self._tenant_id)
                sched.task_done(task_id)
            except Exception:
                pass

    async def pause_task(self, task_id: str) -> bool:
        """暂停任务。"""
        ctrl = _RUNNING_TASKS.get(task_id)
        if ctrl and not ctrl.paused:
            ctrl.paused = True
            self._store.update_task(task_id, {"status": "paused"})
            return True
        return False

    async def resume_task(
        self,
        task_id: str,
        on_event: Callable[[dict], None] | None = None,
    ) -> bool:
        """继续暂停的任务。"""
        ctrl = _RUNNING_TASKS.get(task_id)
        if ctrl:
            ctrl.paused = False
            self._store.update_task(task_id, {"status": "running"})
            return True
        # 不在内存中（服务重启等）→ 重新拉起
        task = self._store.get_task(task_id)
        if task and task.status in ("paused", "pending", "partial", "failed"):
            asyncio.create_task(self.run_task(task_id, on_event))
            return True
        return False

    async def cancel_task(self, task_id: str) -> bool:
        """取消任务。"""
        ctrl = _RUNNING_TASKS.get(task_id)
        if ctrl:
            ctrl.cancelled = True
            self._store.update_task(task_id, {"status": "cancelled"})
            return True
        # 不在运行中 → 直接标记
        task = self._store.get_task(task_id)
        if task and task.status in ("pending", "paused"):
            self._store.update_task(task_id, {"status": "cancelled"})
            return True
        return False

    async def retry_failed(self, task_id: str) -> int:
        """重试任务中所有失败项。返回重试数量。"""
        task = self._store.get_task(task_id)
        if not task or not task.failure_items:
            return 0

        # 获取失败项对应的原始数据
        results = self._store.get_results(task_id, status="failed")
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
                    self._store.update_result(task_id, r.get("id", ""), new_r)
                    retried += 1
                    return new_r.get("status") == "success"
                except Exception as e:
                    return False

        await asyncio.gather(*[_retry_one(r) for r in results], return_exceptions=True)

        # 重新统计
        self._recalc_stats(task)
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
                self._store.update_task(task.id, {"actual_concurrency": 1})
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
            self._store.save_results(task_id=task.id, results=[])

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
                    self._store.append_result(task.id, result)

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
                        total_model_ms += result.get("duration_ms", 0) * 0.6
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
                        self._store.update_task(task.id, {
                            "success_count": success,
                            "failed_count": failed,
                            "pending_count": task.pending_count,
                            "progress_pct": task.progress_pct,
                            "avg_duration_ms": task.avg_duration_ms,
                            "model_avg_ms": task.model_avg_ms,
                            "cursor": task.cursor,
                            "failure_items": task.failure_items,
                        })

                    # 检测并发恢复（降级 → 正常），每条都检查
                    if _degraded:
                        current_limit = sem.limit
                        if current_limit > 1:
                            self._store.update_task(task.id, {"actual_concurrency": current_limit})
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
        coros = [_process(i, items[i]) for i in range(start_idx, total)]
        await asyncio.gather(*coros, return_exceptions=True)

        # 5. 完成
        total_duration = round((_time.perf_counter() - t0) * 1000, 1)
        final_status = "completed"
        if control.cancelled:
            final_status = "cancelled"
        elif failed == total and total > 0:
            final_status = "failed"
        elif failed > 0:
            final_status = "partial"

        self._emit_log("INFO", f"执行完成: status={final_status} success={success}/{total} failed={failed} duration={total_duration}ms")

        # 6. 数据落库
        if exec_s.get("save_to_db") and success > 0:
            self._emit(on_event, "saving", "正在落库...")
            try:
                saved = await self._save_results_to_db(task)
                self._emit_log("SUCCESS", f"落库完成: {saved} 条")
                self._emit(on_event, "save_done", {"saved": saved})
            except Exception as e:
                self._emit_log("ERROR", f"落库失败: {e}")
                self._emit(on_event, "save_error", str(e)[:200])

        self._update_status(task, final_status,
                            success_count=success, failed_count=failed,
                            pending_count=0, progress_pct=100,
                            finished_at=_now(),
                            total_duration_ms=total_duration,
                            cursor=task.cursor,
                            failure_items=task.failure_items)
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
        result = {
            "id": _hash_id(f"{source_ref}_{_time.time()}"),
            "task_id": "",
            "index": index,
            "source_ref": source_ref,
            "source_content": content[:50000],
            "extracted": {},
            "confidence": {},
            "raw_response": "",
            "status": "failed",
            "error": "",
            "duration_ms": 0.0,
            "model_name": (model.model_name or model.name) if model else "",
            "token_usage": 0, "input_tokens": 0, "output_tokens": 0, "image_count": 0,
            "saved_to_db": False,
            "created_at": _now(),
        }

        if not content or not content.strip():
            result["error"] = "输入内容为空"
            return result

        # 文件解析失败的占位项：直接标记失败，不调 LLM
        if content.startswith("[文件解析失败]"):
            result["error"] = content[8:200]  # 去掉前缀，保留原始错误
            result["status"] = "failed"
            return result

        # Regex 规则模式：直接正则提取，不调用 LLM
        if config and config.rule_type == "regex":
            return self._extract_by_regex(content, source_ref, index, config, model)

        # 判断是否有字段定义 → 决定输出格式
        has_fields = config and config.fields and len(config.fields) > 0

        # 预算检查：limit_action=block → 拦截；fallback → 降为默认模型
        _model_id = (model.model_name or model.name or "").strip().lower() if model else ""
        if _model_id:
            block_reason = await _check_budget_blocked(_model_id)
            if block_reason:
                result["error"] = block_reason
                result["status"] = "failed"
                self._emit_log("WARN", f"[预算] [{source_ref}] {block_reason}")
                return result
            if await _check_budget_fallback(_model_id):
                self._emit_log("WARN", f"[预算] [{source_ref}] 降为系统默认模型（fallback）")
                model = None  # _build_model_llm 将使用系统默认配置

        # 构建 prompt
        sys_prompt = config.system_prompt if config else (
            "你是一位专业的数据提取助手。请从以下内容中提取指定字段，以 JSON 格式返回。" if has_fields else "你是一位专业的数据提取助手。请处理以下内容并返回结果。")
        user_prompt = self._build_user_prompt(content, config)

        last_error = ""
        retry_interval = max(1, retry_interval or 1)

        for attempt in range(max_retries + 1):
            try:
                llm = self._build_model_llm(model)
                if llm is None:
                    raise RuntimeError("_build_model_llm 返回 None")
                # 限流检查：已达限额的模型在调用前获取信号量
                sem = await _get_throttle_sem((model.model_name or model.name or "").strip().lower()) if model else None
                if sem is not None:
                    await sem.acquire()
                uname = getattr(_task, "created_by", "") or "" if _task else ""
                if hasattr(llm, "set_task_context"):
                    llm.set_task_context(task_id=_task.id, task_name=_task.name, username=uname)
                elif hasattr(llm, "set_context"):
                    llm.set_context(label="extraction", username=uname)
                from langchain_core.messages import SystemMessage, HumanMessage

                # 云端模式：上传文件到 PA 平台
                chat_id = ""
                chatitem_id = ""
                if _cloud_file and isinstance(llm, _PowerAgentLLM):
                    import uuid as _uuid
                    chat_id = str(_uuid.uuid4())
                    chatitem_id = str(_uuid.uuid4())
                    filepath = _file_path
                    filename = _filename or (Path(filepath).name if filepath else "")
                    self._emit_log("INFO", f"[云端] [{source_ref}] 开始处理文件: {filename}")
                    if filepath:
                        ref = await llm.upload_file(chat_id, chatitem_id, filepath)
                        if ref:
                            self._emit_log("INFO", f"[云端] [{source_ref}] 文件上传PA成功: {filename}")
                        else:
                            self._emit_log("ERROR", f"[云端] [{source_ref}] 文件上传PA失败: {filename}")
                            result["error"] = f"文件上传到 PA 平台失败: {filename}"
                            result["status"] = "failed"
                            return result
                    # PA 平台自行解析上传的文件，prompt 无需传文件内容
                    user_prompt = self._build_user_prompt("", config)

                messages = [SystemMessage(content=sys_prompt), HumanMessage(content=user_prompt)]

                t0 = _time.perf_counter()
                if _cloud_file and isinstance(llm, _PowerAgentLLM):
                    self._emit_log("INFO", f"[提取] PA云端调用 [{source_ref}]: model={model.name if model else 'N/A'} prompt={user_prompt[:100]}...")
                    response = await asyncio.wait_for(llm.ainvoke(messages, chat_id, chatitem_id), timeout=timeout)
                else:
                    self._emit_log("INFO", f"[提取] LLM调用 [{source_ref}]: model={model.name if model else 'N/A'} prompt={user_prompt[:100]}...")
                    response = await asyncio.wait_for(llm.ainvoke(messages), timeout=timeout)
                raw = response.content if hasattr(response, "content") else str(response)
                elapsed = round((_time.perf_counter() - t0) * 1000, 1)
                self._emit_log("INFO", f"[提取] LLM返回 [{source_ref}]: {elapsed}ms content_len={len(raw)} preview={raw[:100]}...")
                # 判断输出类型
                try:
                    _test = json.loads(raw)
                    _out_type = "JSON" if isinstance(_test, dict) else "JSON(array)"
                except Exception:
                    _out_type = "Markdown/文本"
                self._emit_log("INFO", f"[提取] 输出类型 [{source_ref}]: {_out_type}")

                # 递增模型当日调用计数
                if model and model.id:
                    self._store.increment_model_call_count(model.id)

                # 无字段定义 → 直接返回原始输出
                if not has_fields:
                    result["raw_response"] = raw[:2000]
                    result["extracted"] = {"_raw_output": raw}
                    result["status"] = "success"
                    result["duration_ms"] = round((_time.perf_counter() - t0) * 1000, 1)
                    return result

                # 有字段定义 → JSON 解析 + 字段校验
                parsed = self._parse_json_response(raw)
                if parsed and isinstance(parsed, dict):
                    field_errors, has_blocking = self._validate_fields(parsed, config)
                    confidence = self._calc_confidence(parsed, config, raw)

                    result["extracted"] = parsed
                    result["confidence"] = confidence
                    result["raw_response"] = raw[:2000]
                    if has_blocking:
                        result["status"] = "failed"
                        result["error"] = "必填字段缺失: " + "; ".join(field_errors[:3])
                    else:
                        result["status"] = "pending_review" if field_errors else "success"
                        if field_errors:
                            result["error"] = "; ".join(field_errors[:3])
                    input_t, output_t, total_t = self._extract_token_count(response)
                    result["token_usage"] = total_t
                    result["input_tokens"] = input_t
                    result["output_tokens"] = output_t
                    result["image_count"] = 0
                    result["duration_ms"] = round((_time.perf_counter() - t0) * 1000, 1)
                    return result

                # JSON 解析失败 → 重试
                last_error = "模型输出非 JSON"
                self._emit_log("WARN", f"[提取] JSON解析失败 ref={source_ref} attempt={attempt}: {raw[:200]}")
                if attempt < max_retries:
                    user_prompt = self._build_retry_prompt(content, config, raw, "输出不是有效的 JSON 格式")

            except asyncio.TimeoutError:
                last_error = f"模型调用超时（>{timeout}s）"
            except Exception as e:
                last_error = str(e)[:200]
                # 检测限流错误 (429 / rate_limit / too many requests)
                err_lower = last_error.lower()
                is_rate_limit = any(kw in err_lower for kw in (
                    "429", "rate_limit", "rate limit", "too many requests",
                    "quota", "throttle", "ratelimit"
                ))
                if is_rate_limit and attempt < max_retries:
                    # 限流时加倍等待
                    retry_interval = min(retry_interval * 4, 60)

            # 指数退避重试（带随机抖动 ±20%）
            if attempt < max_retries:
                jitter = retry_interval * 0.2 * (2 * (hashlib.md5(str(_time.time()).encode()).digest()[0] / 255) - 1)
                wait = max(0.5, retry_interval + jitter)
                await asyncio.sleep(wait)
                retry_interval = min(retry_interval * 2, 30)  # 翻倍，上限 30s

        if last_error:
            self._emit_log("WARN", f"[提取] 最终失败 ref={source_ref}: {last_error}")
        result["error"] = last_error
        result["raw_response"] = result.get("raw_response", "")
        return result

    def _extract_by_regex(self, content: str, source_ref: str, index: int,
                          config: ExtractionConfig, model: ModelConfig | None) -> dict:
        """正则规则提取：不调用 LLM，直接用正则从原文提取字段。"""
        result = {
            "id": _hash_id(f"{source_ref}_{_time.time()}"),
            "index": index, "source_ref": source_ref,
            "source_content": content[:50000],
            "extracted": {}, "confidence": {}, "raw_response": "",
            "status": "success", "error": "",
            "duration_ms": 0.0, "model_name": "regex",
            "token_usage": 0, "input_tokens": 0, "output_tokens": 0, "image_count": 0,
            "saved_to_db": False, "created_at": _now(),
        }
        t0 = _time.perf_counter()
        extracted = {}
        confidence = {}
        errors = []
        has_blocking = False
        block_on_required = getattr(config, 'block_on_required', False)

        for f in config.fields or []:
            name = f.get("name", "")
            validation = f.get("validation", "")
            if not validation:
                continue
            # 使用 validation 规则作为正则提取
            try:
                m = re.search(validation, content)
                if m:
                    extracted[name] = m.group(1) if m.lastindex else m.group(0)
                    confidence[name] = 0.9
                elif f.get("required"):
                    errors.append(f"必填字段缺失: {f.get('label', name)}")
                    if block_on_required:
                        has_blocking = True
            except re.error:
                errors.append(f"正则无效: {f.get('label', name)}")

        result["extracted"] = extracted
        result["confidence"] = confidence
        result["status"] = "failed" if has_blocking else ("pending_review" if errors else "success")
        if errors:
            result["error"] = "; ".join(errors[:3])
        result["duration_ms"] = round((_time.perf_counter() - t0) * 1000, 1)
        return result

    def _build_model_llm(self, model: ModelConfig | None):
        """根据模型配置构建 LLM 实例。"""
        model_name = model.model_name if model and model.model_name else settings.light_model
        temperature = model.temperature if model else 0.1

        if model and model.mode == "poweragent" and model.base_url:
            # PowerAgent 模式：成本记录在 _PowerAgentLLM.ainvoke 内部处理
            return _PowerAgentLLM(model, temperature, log_cb=self._emit_log)
        elif model and model.mode == "fastgpt" and model.base_url:
            # FastGPT 模式：本地解析文件，内容直传
            return _FastGPTLLM(model, temperature, log_cb=self._emit_log)
        elif model and model.mode == "dify" and model.base_url:
            # Dify 模式：通过 dify_inputs 变量映射，内容直传
            return _DifyLLM(model, temperature, log_cb=self._emit_log)
        elif model and model.base_url:
            # 自定义 OpenAI 兼容 API
            import os
            orig_base = settings.openai_base_url
            orig_key = settings.openai_api_key
            try:
                settings.openai_base_url = model.base_url
                if model.api_key:
                    settings.openai_api_key = model.api_key
                llm = _build_llm(model=model_name, temperature=temperature)
                from ..cost.store import wrap_llm
                return wrap_llm(llm, label="extraction", use_main_store=True)
            finally:
                settings.openai_base_url = orig_base
                settings.openai_api_key = orig_key
        else:
            # 默认全局配置
            llm = _build_llm(model=model_name, temperature=temperature)
            from ..cost.store import wrap_llm
            return wrap_llm(llm, label="extraction", use_main_store=True)

    def _build_user_prompt(self, content: str, config: ExtractionConfig | None) -> str:
        """构建用户提示词。"""
        tpl = config.user_prompt if config else "{{content}}"
        field_defs = ""
        if config and config.fields:
            lines = []
            for f in config.fields:
                req = "（必填）" if f.get("required") else ""
                desc = f" // {f['description']}" if f.get("description") else ""
                lines.append(f'- "{f["name"]}": {f.get("label", f["name"])} ({f.get("type", "string")}){req}{desc}')
            field_defs = "\n".join(lines)
            # 追加：必须用以上 key 名
            field_defs += '\n\n⚠️ 必须严格按照以上 JSON key 名返回，不要使用中文 key。'

        output_example = config.output_example if config else ""

        if "{{content}}" in tpl:
            result = tpl.replace("{{content}}", content)
        else:
            # 模板未包含 {{content}} 占位符，将内容追加到末尾
            result = tpl + "\n\n" + content
        result = result.replace("{{field_definitions}}", field_defs)
        result = result.replace("{{output_example}}", output_example)
        return result

    def _build_retry_prompt(self, content: str, config: ExtractionConfig | None,
                            last_response: str, error_hint: str) -> str:
        """构建重试 prompt（携带上次输出和错误提示）。"""
        base = self._build_user_prompt(content, config)
        retry = (
            f"{base}\n\n"
            f"⚠️ 上次输出有问题：{error_hint}\n"
            f"上次输出：\n{last_response[:500]}\n\n"
            "请修正后重新输出 JSON。只返回 JSON，不要任何解释。"
        )
        return retry

    def _parse_json_response(self, raw: str) -> dict | None:
        """从 LLM 输出中提取 JSON。"""
        if not raw:
            return None
        raw = raw.strip()

        # 直接解析
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            pass

        # 尝试用 json_repair 修复后解析
        try:
            from json_repair import repair_json
            repaired = repair_json(raw)
            if repaired:
                return json.loads(repaired)
        except Exception:
            pass

        # 提取 ```json ... ``` 块
        m = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', raw, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(1))
            except json.JSONDecodeError:
                pass

        # 提取第一个 { ... } 对
        start = raw.find('{')
        if start >= 0:
            depth = 0
            for i in range(start, len(raw)):
                if raw[i] == '{': depth += 1
                elif raw[i] == '}':
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(raw[start:i + 1])
                        except json.JSONDecodeError:
                            break
        return None

    def _validate_fields(self, data: dict, config: ExtractionConfig | None) -> tuple[list[str], bool]:
        """校验必填字段和格式。返回 (错误列表, 是否有阻断性错误)。"""
        errors = []
        has_blocking = False
        if not config or not config.fields:
            return errors, False
        block_on_required = getattr(config, 'block_on_required', False)
        for f in config.fields:
            name = f.get("name", "")
            value = data.get(name)
            # 必填检查
            if f.get("required") and (value is None or value == ""):
                msg = f"必填字段缺失: {f.get('label', name)}"
                errors.append(msg)
                if block_on_required:
                    has_blocking = True
            # 格式校验
            if value and f.get("validation"):
                rule = f["validation"]
                if f.get("type") == "string" and not re.match(rule, str(value)):
                    errors.append(f"格式不匹配: {f.get('label', name)}")
                elif f.get("type") == "number":
                    try:
                        float(str(value).replace(",", "").replace("元", "").replace("万", "0000"))
                    except Exception:
                        errors.append(f"非数字: {f.get('label', name)}")
                elif f.get("type") == "enum":
                    allowed = [x.strip() for x in rule.replace("，", ",").split(",")]
                    if allowed and str(value) not in allowed:
                        errors.append(f"枚举越界: {f.get('label', name)}")
        return errors, has_blocking

    def _calc_confidence(self, data: dict, config: ExtractionConfig | None, raw: str) -> dict:
        """计算字段级置信度。"""
        scores = {}
        if not config or not config.fields:
            return scores
        for f in config.fields:
            name = f.get("name", "")
            score = 0.0
            if name in data and data[name] is not None and data[name] != "":
                score = 0.8  # 有值基础分
                # 格式校验通过 → 加分
                if f.get("validation") and f.get("type") == "string":
                    try:
                        if re.match(f["validation"], str(data[name])):
                            score = 0.95
                        else:
                            score = 0.5
                    except Exception:
                        pass
                # 原始输出中有明确对应 key → 加分
                if f'"{name}"' in raw or f"'{name}'" in raw:
                    score = min(1.0, score + 0.1)
            scores[name] = round(score, 2)
        return scores

    def _extract_token_count(self, response) -> tuple[int, int, int]:
        """从 LangChain 响应中提取 token 数。

        返回 (input_tokens, output_tokens, total_tokens)。
        兼容 OpenAI（input_tokens/output_tokens）和 DeepSeek（prompt_tokens/completion_tokens）。
        """
        try:
            meta = getattr(response, "response_metadata", {}) or {}
            usage = meta.get("token_usage", {}) or {}
            input_t = usage.get("input_tokens") or usage.get("prompt_tokens", 0)
            output_t = usage.get("output_tokens") or usage.get("completion_tokens", 0)
            total_t = usage.get("total_tokens", input_t + output_t)
            return input_t, output_t, total_t
        except Exception:
            return 0, 0, 0

    # ── 内部：数据源读取 ──

    async def _count_source(self, task: ExtractionTask) -> int:
        """快速估算数据源条目数（不加载全部数据）。"""
        source = task.source or {}
        src_type = source.get("type", "")
        if src_type == "db_field":
            from ..db.connector import DatabaseConnector
            import sqlalchemy as sa
            connector = DatabaseConnector()
            table = source.get("table_name", "")
            field = source.get("field_name", "")
            where = source.get("where_clause", "")
            if not table or not field:
                return 0
            sql = f"SELECT COUNT(*) FROM {table}"
            if where:
                sql += f" WHERE {where}"
            try:
                with connector.engine.connect() as conn:
                    result = conn.execute(sa.text(sql))
                    return result.scalar() or 0
            except Exception:
                return 0
        elif src_type in ("file_upload", "existing_files"):
            file_ids = source.get("file_ids", [])
            if not file_ids:
                return 0
            from ..utils.doc_store import get_doc_store
            ds = get_doc_store()
            count = 0
            table_types = ("xlsx", "xls", "csv")
            for fid in file_ids:
                entry = ds.get(fid)
                if not entry:
                    continue
                if entry.file_type in table_types:
                    # Excel/CSV: 直接读文件，取第一个 sheet 的数据行数（去掉表头）
                    try:
                        ext = entry.filename.rsplit(".", 1)[-1].lower() if "." in entry.filename else ""
                        fp = ds._files_dir / f"{fid}.{ext}"
                        self._emit_log("INFO", f"[预估] 表格文件: {entry.filename} ext={ext} fp={fp.exists()}")
                        if ext in ("xlsx", "xls") and fp.exists():
                            from io import BytesIO
                            import openpyxl
                            wb = openpyxl.load_workbook(BytesIO(fp.read_bytes()))
                            ws = wb.worksheets[0]
                            rows = list(ws.iter_rows(values_only=True))
                            # 过滤全空行
                            valid_rows = [r for r in rows if any(v is not None for v in r)]
                            row_count = max(0, len(valid_rows) - 1)
                            self._emit_log("INFO", f"[预估] Excel: {entry.filename} sheet={ws.title} total_rows={len(rows)} valid_rows={len(valid_rows)} estimated={row_count}")
                            count += row_count
                            wb.close()
                        elif ext == "csv" and fp.exists():
                            text = fp.read_text(encoding="utf-8", errors="replace")
                            lines = [l for l in text.strip().split("\n") if l.strip()]
                            count += max(0, len(lines) - 1)
                            self._emit_log("INFO", f"[预估] CSV: {entry.filename} lines={len(lines)} estimated={max(0, len(lines) - 1)}")
                        else:
                            self._emit_log("WARN", f"[预估] 文件不存在或格式不匹配: {entry.filename} ext={ext} exists={fp.exists()}")
                            count += 1
                    except Exception as e:
                        self._emit_log("WARN", f"[预估] 表格计数失败: {entry.filename} error={e}")
                        count += 1
                else:
                    count += 1
            return count
        elif src_type == "server_dir":
            from pathlib import Path
            dir_path = source.get("dir_path", "")
            pattern = source.get("file_pattern", "*")
            recursive = source.get("recursive", False)
            p = Path(dir_path)
            if not p.exists():
                return 0
            files = list(p.rglob(pattern)) if recursive else list(p.glob(pattern))
            return len([f for f in files if f.is_file()][:1000])
        return 0

    async def _read_source(self, task: ExtractionTask) -> list[dict]:
        """读取数据源，返回 [{ref, content}, ...]。"""
        source = task.source or {}
        src_type = source.get("type", "")

        if src_type == "db_field":
            return await self._read_db(source)
        elif src_type == "file_upload":
            return await self._read_files(source)
        elif src_type == "server_dir":
            return await self._read_dir(source)
        elif src_type == "existing_files":
            return await self._read_existing_files(source)
        else:
            raise ValueError(f"不支持的数据源类型: {src_type}")

    async def _read_db(self, source: dict) -> list[dict]:
        """从数据库字段读取数据。"""
        table = source.get("table_name", "")
        field = source.get("field_name", "")
        where = source.get("where_clause", "")
        batch_size = source.get("batch_size", 100)
        pk = source.get("pk_field", "id")

        if not table or not field:
            raise ValueError("数据库字段数据源需指定 table_name 和 field_name")

        from ..db.connector import DatabaseConnector
        connector = DatabaseConnector()
        engine = connector.engine

        limit = source.get("batch_size", 0)
        sql = f"SELECT {pk}, {field} FROM {table}"
        if where:
            sql += f" WHERE {where}"
        if limit and int(limit) > 0:
            sql += f" LIMIT {int(limit)}"

        self._emit_log("INFO", f"[DB读取] SQL: {sql}")
        import sqlalchemy as sa
        try:
            with engine.connect() as conn:
                result = conn.execute(sa.text(sql))
                rows = result.fetchall()
                items = []
                for row in rows:
                    pk_val = str(row[0]) if row[0] is not None else ""
                    content = str(row[1]) if row[1] is not None else ""
                    if content.strip():
                        items.append({"ref": f"db:{table}:{pk}:{pk_val}", "content": content})
                self._emit_log("INFO", f"[DB读取] 返回 {len(items)} 条数据")
                return items
        except Exception as e:
            self._emit_log("ERROR", f"[DB读取] 失败: SQL={sql} error={e}")
            raise RuntimeError(f"数据库读取失败: {e}") from e

    async def _read_files(self, source: dict) -> list[dict]:
        """从文件上传数据源读取（复用 DocStore）。

        Excel/CSV：按行分条，每行一条提取任务。
        PDF/DOCX/TXT 等：按整文件分条，一条就是整个文档内容。
        """
        file_ids = source.get("file_ids", [])
        if not file_ids:
            return []

        from ..utils.doc_store import get_doc_store
        ds = get_doc_store()
        items = []
        table_types = ("xlsx", "xls", "csv")
        parse_mode = source.get("parse_mode", "local")

        for fid in file_ids:
            entry = ds.get(fid)
            if not entry:
                continue

            # FastGPT 不支持云端文件上传 → 强制走本地解析
            _model = self._store.get_model(self._current_task.model_id) if self._current_task else None
            if parse_mode == "cloud" and _model and _model.mode in ("fastgpt", "dify"):
                self._emit_log("WARN", f"{_model.mode} 不支持云端解析，自动切换为本地解析模式")
                parse_mode = "local"
            # 云端模式：仍然本地解析文本（用于结果回溯），同时传文件路径供 PA 平台处理
            if parse_mode == "cloud":
                fp = None
                # 尝试多种扩展名查找文件
                for ext in [entry.file_type] + ["pdf", "docx", "doc", "txt", "md", "xlsx", "xls", "csv"]:
                    if not ext:
                        continue
                    candidate = ds._files_dir / f"{fid}.{ext}"
                    if candidate.exists():
                        fp = candidate
                        break

                if not fp or not fp.exists():
                    self._emit_log("WARN", f"[文件读取-云端] {entry.filename}: 文件未找到! fid={fid}")
                    items.append({"ref": f"file:{entry.filename}", "content": f"[文件不存在] {entry.filename}"})
                    continue

                # 尝试本地解析文本，用于 source_content 回溯
                local_content = ""
                try:
                    local_content = ds.get_content(fid) or ""
                except Exception as e:
                    self._emit_log("WARN", f"[文件读取-云端] {entry.filename}: 本地解析失败（不影响云端提取）: {e}")

                # 注：云端模式下所有文件类型均按整文件一条处理（PA 平台负责解析文件）
                # Excel/CSV 也不按行分条，避免同一文件被重复上传 N 次
                content = local_content or f"[云端解析] 文件: {entry.filename}"
                items.append({
                    "ref": f"file:{entry.filename}",
                    "content": content,
                    "_cloud_file": True,
                    "_file_path": str(fp),
                    "_filename": entry.filename,
                })
                self._emit_log("INFO", f"[文件读取-云端] {entry.filename}: 本地解析{len(local_content)}字符（用于回溯），文件路径: {fp}")
                continue

            try:
                content = ds.get_content(fid)
            except Exception as e:
                self._emit_log("ERROR", f"[文件读取] 文件解析失败: {entry.filename}: {e}")
                # 添加一条占位结果，标记为解析失败（不送 LLM）
                items.append({"ref": f"file:{entry.filename}", "content": f"[文件解析失败] {entry.filename}: {str(e)[:200]}"})
                continue
            if not content or not content.strip():
                continue
            if entry.file_type in table_types:
                # Excel/CSV: 按行分条
                chunks = ds.get_chunks(fid)
                if chunks:
                    for i, ch in enumerate(chunks):
                        text = ch.get("full", ch.get("text", ""))
                        if text.strip():
                            items.append({"ref": f"file:{entry.filename}:row{i}", "content": text})
                else:
                    items.append({"ref": f"file:{entry.filename}", "content": content})
            else:
                # PDF/DOCX/TXT 等：整文件一条
                items.append({"ref": f"file:{entry.filename}", "content": content})
                self._emit_log("INFO", f"[文件读取] {entry.filename}: 整文件作为1条，{len(content)}字符")
        self._emit_log("INFO", f"[文件读取] 共 {len(file_ids)} 个文件，产出 {len(items)} 条提取任务")
        return items

    async def _read_dir(self, source: dict) -> list[dict]:
        """从服务器目录读取文件。"""
        dir_path = source.get("dir_path", "")
        pattern = source.get("file_pattern", "*")
        recursive = source.get("recursive", False)

        if not dir_path:
            raise ValueError("服务器目录数据源需指定 dir_path")

        p = Path(dir_path)
        if not p.exists():
            raise ValueError(f"目录不存在: {dir_path}")

        from ..utils.doc_store import _parse_content
        import fnmatch

        items = []
        if recursive:
            files = list(p.rglob(pattern))
        else:
            files = list(p.glob(pattern))

        for fp in files[:1000]:  # 上限 1000 个文件
            if fp.is_file():
                try:
                    raw = fp.read_bytes()
                    text = _parse_content(fp.name, raw)
                    if text.strip():
                        items.append({"ref": f"dir:{fp.relative_to(p)}", "content": text})
                except Exception as e:
                    self._emit_log("WARN", f"读取文件失败: {fp}, {e}")
        return items

    async def _read_existing_files(self, source: dict) -> list[dict]:
        """从已有文件集读取（知识库已上传文件）。"""
        file_ids = source.get("file_ids", [])
        if not file_ids:
            return []
        return await self._read_files({"file_ids": file_ids})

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
        """更新任务状态并持久化。"""
        data = {"status": status, **kwargs}
        self._store.update_task(task.id, data)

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
        from ..db.connector import DatabaseConnector
        import sqlalchemy as sa

        connector = DatabaseConnector()
        engine = connector.engine
        config = self._store.get_config(task.config_id) if task.config_id else None
        exec_s = task.exec_settings or {}
        target_table = exec_s.get("target_table", "").strip()
        conflict_strategy = exec_s.get("conflict_strategy", "skip")
        source = task.source or {}

        if not target_table:
            # 自动命名：extract_result_{YYYYMMDD}
            date_suffix = _time.strftime("%Y%m%d")
            target_table = f"extract_result_{date_suffix}"

        results = self._store.get_results(task.id, status="success", limit=99999)
        if result_ids:
            results = [r for r in results if r.get("id") in result_ids]
        if not results:
            return 0

        # 收集所有字段名
        all_keys = set()
        for r in results:
            all_keys.update(r.get("extracted", {}).keys())
        field_names = sorted(all_keys)

        inspector = sa.inspect(engine)
        table_exists = target_table in inspector.get_table_names()

        with engine.connect() as conn:
            if not table_exists:
                # 建表：字段列 + 元数据列
                columns = [
                    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
                    sa.Column("task_id", sa.String(32)),
                    sa.Column("source_ref", sa.String(500)),
                    sa.Column("source_content", sa.Text),
                    sa.Column("model_name", sa.String(100)),
                    sa.Column("duration_ms", sa.Float),
                    sa.Column("confidence_avg", sa.Float),
                    sa.Column("status", sa.String(20)),
                    sa.Column("error", sa.Text),
                    sa.Column("created_at", sa.String(20)),
                ]
                for fn in field_names:
                    # 字段名转 snake_case 列名
                    col_name = re.sub(r'[^a-zA-Z0-9_]', '_', fn).lower() or f"f_{len(columns)}"
                    columns.append(sa.Column(col_name, sa.Text))

                table = sa.Table(target_table, sa.MetaData(), *columns)
                table.create(engine)
                self._emit_log("INFO", f"建表: {target_table} ({len(field_names)} 个字段)")

            # 写入数据
            meta = sa.MetaData()
            table = sa.Table(target_table, meta, autoload_with=engine)

            saved = 0
            for r in results:
                extracted = r.get("extracted", {})
                confidence = r.get("confidence", {})
                conf_values = [v for v in confidence.values() if isinstance(v, (int, float))]
                conf_avg = round(sum(conf_values) / len(conf_values), 2) if conf_values else 0.0

                row_data = {
                    "task_id": task.id,
                    "source_ref": r.get("source_ref", ""),
                    "source_content": r.get("source_content", ""),
                    "model_name": r.get("model_name", ""),
                    "duration_ms": r.get("duration_ms", 0),
                    "confidence_avg": conf_avg,
                    "status": r.get("status", ""),
                    "error": r.get("error", ""),
                    "created_at": r.get("created_at", ""),
                }
                for fn in field_names:
                    col_name = re.sub(r'[^a-zA-Z0-9_]', '_', fn).lower()
                    row_data[col_name] = str(extracted.get(fn, "")) if extracted.get(fn) is not None else ""

                try:
                    if conflict_strategy == "overwrite":
                        # 按 source_ref 覆盖
                        existing = conn.execute(
                            table.select().where(table.c.source_ref == row_data["source_ref"])
                        ).first()
                        if existing:
                            conn.execute(
                                table.update().where(table.c.id == existing.id).values(**row_data)
                            )
                        else:
                            conn.execute(table.insert().values(**row_data))
                        saved += 1
                    elif conflict_strategy == "append":
                        conn.execute(table.insert().values(**row_data))
                        saved += 1
                    else:  # skip
                        existing = conn.execute(
                            table.select().where(table.c.source_ref == row_data["source_ref"])
                        ).first()
                        if not existing:
                            conn.execute(table.insert().values(**row_data))
                            saved += 1
                except Exception as e:
                    self._emit_log("WARN", f"落库失败 [{r.get('source_ref','')}]: {e}")

            conn.commit()

        # 更新结果标记
        for r in results:
            self._store.update_result(task.id, r.get("id", ""), {"saved_to_db": True})

        # 关联回写：如果数据源是 db_field，将 extract_id 写回原表
        if source.get("type") == "db_field" and source.get("table_name") and source.get("pk_field"):
            pk_field = source["pk_field"]
            src_table = source["table_name"]
            try:
                src_meta = sa.MetaData()
                src_tbl = sa.Table(src_table, src_meta, autoload_with=engine)
                # 确保源表有 extract_id 列
                col_names = [c.name for c in src_tbl.columns]
                writeback_col = "extract_id"
                if writeback_col not in col_names:
                    conn.execute(sa.text(f"ALTER TABLE {src_table} ADD COLUMN {writeback_col} VARCHAR(32)"))
                    conn.commit()
                # 写回
                for r in results:
                    ref = r.get("source_ref", "")  # 格式: db:{table}:{pk}:{pk_val}
                    parts = ref.split(":")
                    if len(parts) >= 4:
                        pk_val = parts[3]
                        conn.execute(
                            sa.text(f"UPDATE {src_table} SET {writeback_col} = :rid WHERE {pk_field} = :pk"),
                            {"rid": task.id, "pk": pk_val}
                        )
                conn.commit()
                self._emit_log("INFO", f"关联回写完成: {src_table}.{writeback_col} ← {task.id}")
            except Exception as e:
                self._emit_log("WARN", f"关联回写失败: {e}")

        return saved

    def _recalc_stats(self, task: ExtractionTask) -> None:
        """重新统计任务成功/失败数。"""
        results = self._store.get_results(task.id, limit=99999)
        success = sum(1 for r in results if r.get("status") == "success")
        failed = sum(1 for r in results if r.get("status") == "failed")
        self._store.update_task(task.id, {
            "success_count": success,
            "failed_count": failed,
            "total_count": len(results),
            "pending_count": 0,
            "progress_pct": round(len(results) / max(task.total_count, 1) * 100, 1),
        })


# ── Dify LLM 适配器 ──

class _DifyLLM:
    """Dify 业务平台 LLM 适配器。

    仅支持本地文件解析，内容通过 dify_inputs 的 {{content}} 占位符传入。
    请求格式：POST {base_url}  body: {inputs, response_mode: "blocking", user}
    """

    class _FakeResponse:
        def __init__(self, content: str, tokens: int = 0):
            self.content = content
            self.response_metadata = {"token_usage": {"total_tokens": tokens}}

    def __init__(self, model: ModelConfig, temperature: float = 0.1, log_cb=None):
        self._model = model
        self._temperature = temperature
        self._client: Any = None
        self._log_cb = log_cb

    def set_task_context(self, task_id: str = "", task_name: str = "", username: str = ""):
        self._ctx_username = username or "octoever"

    def _plog(self, level: str, msg: str):
        if level == "ERROR": logger.error(msg)
        elif level == "WARN": logger.warning(msg)
        else: logger.info(msg)
        if self._log_cb:
            try: self._log_cb(level, f"[Dify] {msg}")
            except Exception: pass

    def _get_client(self):
        import httpx
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=float(self._model.timeout or 60))
        return self._client

    async def ainvoke(self, messages: list, chat_id: str = "", chatitem_id: str = "") -> _FakeResponse:
        """发送 Dify 请求。从 messages 提取内容，替换 dify_inputs 中的 {{content}}。"""
        import json as _json, time as _t
        user_content = ""
        for msg in messages:
            if hasattr(msg, "content"):
                user_content += str(msg.content)
            elif isinstance(msg, dict):
                user_content += str(msg.get("content", ""))

        inputs = {}
        try:
            inputs = _json.loads(self._model.dify_inputs or "{}")
        except Exception:
            inputs = {"input_content": "{{content}}"}

        for _k, _v in inputs.items():
            if isinstance(_v, str) and "{{content}}" in _v:
                inputs[_k] = _v.replace("{{content}}", user_content)
            elif isinstance(_v, str) and _v == "":
                inputs[_k] = user_content

        payload = {"inputs": inputs, "response_mode": "blocking", "user": getattr(self, "_ctx_username", "octoever")}
        headers = {"Authorization": self._model.authorization, "Content-Type": "application/json"}
        self._plog("INFO", f"调用 Dify: url={self._model.base_url} content_len={len(user_content)} inputs={_json.dumps(inputs, ensure_ascii=False)[:200]}")
        t0 = _t.perf_counter()
        client = self._get_client()
        resp = await client.post(self._model.base_url, json=payload, headers=headers)
        if resp.status_code >= 400:
            raw = resp.content
            try:
                err_body = raw.decode('utf-8', errors='replace')[:500]
            except Exception:
                err_body = str(raw)[:500]
            raise RuntimeError(f"HTTP {resp.status_code}: {err_body}")
        data = resp.json()
        elapsed = round((_t.perf_counter() - t0) * 1000, 1)
        outputs = data.get("data", {}).get("outputs", {})
        content = _json.dumps(outputs, ensure_ascii=False) if outputs else str(data)
        self._plog("INFO", f"Dify 返回: {elapsed}ms preview={content[:100]}")
        return self._FakeResponse(content, 0)


# ── FastGPT LLM 适配器 ──

class _FastGPTLLM:
    """FastGPT 业务平台 LLM 适配器。

    仅支持本地文件解析（内容直接拼入 messages），不支持云端文件上传。
    请求格式：POST {base_url}  body: {chatId, appId, messages, ...}
    """

    class _FakeResponse:
        def __init__(self, content: str, tokens: int = 0):
            self.content = content
            self.response_metadata = {"token_usage": {"total_tokens": tokens}}

    def __init__(self, model: ModelConfig, temperature: float = 0.1, log_cb=None):
        self._model = model
        self._temperature = temperature
        self._client: Any = None
        self._log_cb = log_cb

    def set_task_context(self, task_id: str = "", task_name: str = "", username: str = ""):
        self._ctx_task_id = task_id
        self._ctx_task_name = task_name
        self._ctx_username = username

    def _plog(self, level: str, msg: str):
        if level == "ERROR": logger.error(msg)
        elif level == "WARN": logger.warning(msg)
        else: logger.info(msg)
        if self._log_cb:
            try: self._log_cb(level, f"[FastGPT] {msg}")
            except Exception: pass

    def _get_client(self):
        import httpx
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=float(self._model.timeout or 60))
        return self._client

    async def ainvoke(self, messages: list, chat_id: str = "", chatitem_id: str = "") -> _FakeResponse:
        """发送 FastGPT 请求。chat_id / chatitem_id 为空时自动生成 UUID。"""
        import uuid as _uuid, time as _t
        user_content = ""
        for msg in messages:
            if hasattr(msg, "content"):
                user_content += str(msg.content)
            elif isinstance(msg, dict):
                user_content += str(msg.get("content", ""))

        payload = {
            "chatId": chat_id or str(_uuid.uuid4()),
            "stream": False,
            "detail": False,
            "responseChatItemId": chatitem_id or str(_uuid.uuid4()),
            "appId": self._model.app_id,
            "variables": {},
            "messages": [{"role": "user", "content": user_content}],
        }
        headers = {
            "Authorization": self._model.authorization,
            "Content-Type": "application/json",
        }
        self._plog("INFO", f"调用 FastGPT: url={self._model.base_url} appId={self._model.app_id} content_len={len(user_content)}")
        t0 = _t.perf_counter()
        client = self._get_client()
        resp = await client.post(self._model.base_url, json=payload, headers=headers)
        if resp.status_code >= 400:
            raw = resp.content
            try:
                err_body = raw.decode('utf-8', errors='replace')[:500]
            except Exception:
                err_body = str(raw)[:500]
            raise RuntimeError(f"HTTP {resp.status_code}: {err_body}")
        data = resp.json()
        elapsed = round((_t.perf_counter() - t0) * 1000, 1)
        content = ""
        choices = data.get("choices", [])
        if choices:
            content = choices[0].get("message", {}).get("content", "")
        tokens = data.get("usage", {}).get("total_tokens", 0)
        self._plog("INFO", f"FastGPT 返回: {elapsed}ms tokens={tokens} preview={content[:100]}")
        return self._FakeResponse(content, tokens)


# ── PowerAgent LLM 适配器 ──

class _PowerAgentLLM:
    """PowerAgent 业务平台 LLM 适配器。

    流程：AK/SK → /openapi/auth/v1/api-key/token 换 token → /openapi/engine/chat/v1/completions 推理。
    """

    class _FakeResponse:
        def __init__(self, content: str, tokens: int = 0):
            self.content = content
            self.response_metadata = {"token_usage": {"total_tokens": tokens, "prompt_tokens": tokens}}

    # ── Token 懒加载缓存（进程内共享）──
    _cached_token: str | None = None
    _token_expire_at: float = 0.0
    _token_lock: Any = None  # asyncio.Lock 实例

    @classmethod
    def _force_refresh_token(cls):
        """强制清除缓存 Token（用于鉴权失败时重新获取）。"""
        _PowerAgentLLM._cached_token = None
        _PowerAgentLLM._token_expire_at = 0.0

    @classmethod
    def _get_token_lock(cls):
        import asyncio
        if cls._token_lock is None:
            cls._token_lock = asyncio.Lock()
        return cls._token_lock

    def __init__(self, model: ModelConfig, temperature: float = 0.1, log_cb=None):
        self._model = model
        self._temperature = temperature
        self._client: Any = None
        self._log_cb = log_cb

    def set_task_context(self, task_id: str = "", task_name: str = "", username: str = ""):
        self._ctx_task_id = task_id
        self._ctx_task_name = task_name
        self._ctx_username = username

    def _plog(self, level: str, msg: str):
        """双写：控制台 + 任务 UI 日志。"""
        if level == "ERROR":
            logger.error(msg)
        elif level == "WARN":
            logger.warning(msg)
        else:
            logger.info(msg)
        if self._log_cb:
            try:
                self._log_cb(level, f"[PA] {msg}")
            except Exception:
                pass

    async def _get_token(self) -> str:
        """获取 PA Token（懒加载 + 提前 30 分钟刷新）。"""
        import asyncio as _asyncio
        import time as _t

        _REFRESH_WINDOW = 30 * 60   # 提前 30 分钟刷新
        lock = _PowerAgentLLM._get_token_lock()

        async with lock:
            now = _t.time()
            if (_PowerAgentLLM._cached_token is not None
                    and now < _PowerAgentLLM._token_expire_at - _REFRESH_WINDOW):
                return _PowerAgentLLM._cached_token

            # 需要刷新 token（最多重试 2 次）
            import httpx
            url = f"{self._model.base_url}/openapi/auth/v1/api-key/token"
            req_body = {"ak": self._model.access_key, "sk": self._model.secret_key}
            last_err = None
            for attempt in range(3):
                try:
                    client = self._get_client()
                    resp = await client.post(url, json=req_body, headers={"Content-Type": "application/json"})
                    resp.raise_for_status()
                    data = resp.json()
                    token_data = data.get("data")
                    if not token_data or not token_data.get("token"):
                        raise ValueError("返回结构异常，缺少 data.token")
                    _PowerAgentLLM._cached_token = token_data["token"]
                    _PowerAgentLLM._token_expire_at = _t.time() + 24 * 3600
                    self._plog("INFO", f"Token已刷新 (attempt={attempt+1})")
                    return _PowerAgentLLM._cached_token
                except Exception as e:
                    last_err = e
                    self._plog("WARN", f"Token获取失败 (attempt={attempt+1}/3): {e}")
                    if attempt < 2:
                        await _asyncio.sleep(1.0 * (attempt + 1))
            self._plog("ERROR", f"Token获取最终失败: {last_err}")
            raise last_err

    def _get_client(self):
        import httpx
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=float(self._model.timeout))
        return self._client

    async def upload_file(self, chat_id: str, chatitem_id: str, filepath: str) -> str:
        """上传文件到 PA 平台，返回文件引用标识。"""
        import httpx
        token = await self._get_token()
        url = f"{self._model.base_url}/openapi/agentflow/chat/v1/file/upload"
        from pathlib import Path
        fp = Path(filepath)
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                with open(filepath, "rb") as f:
                    resp = await client.post(url,
                        data={"chatId": chat_id, "chatItemId": chatitem_id,
                              "agentId": self._model.agent_id, "source": "1"},
                        files={"file": (fp.name, f)},
                        headers={"token": token})
                # Token 失效时强制刷新（重试由外层 Layer 3 统一处理）
                if resp.status_code == 401:
                    self._plog("WARN", "文件上传 Token 失效，强制刷新")
                    _PowerAgentLLM._force_refresh_token()
                resp.raise_for_status()
                result = resp.json()
                ref = result.get("message", "") or result.get("data", "")
                self._plog("INFO", f"文件上传成功: {fp.name}")
                return ref
        except Exception as e:
            self._plog("ERROR", f"文件上传异常: {e}")
            raise

    async def ainvoke(self, messages, chat_id: str = "", chatitem_id: str = "") -> _FakeResponse:
        import uuid, time
        token = await self._get_token()
        cid = chat_id or str(uuid.uuid4())
        ciid = chatitem_id or str(uuid.uuid4())
        pa_messages = []
        for m in (messages or []):
            role = "system" if m.__class__.__name__ == "SystemMessage" else "user"
            pa_messages.append({"content": m.content, "role": role})
        user_content = messages[-1].content if messages else ""
        body = {
            "chatId": cid, "chatItemId": ciid,
            "appId": self._model.agent_id,
            "messages": pa_messages, "variables": {},
            "detail": False, "stream": False,
        }
        url = f"{self._model.base_url}/openapi/engine/chat/v1/completions"
        self._plog("INFO", f"推理请求: agent={self._model.agent_id} prompt={user_content[:100]}...")
        t0 = time.time()
        try:
            resp = await self._get_client().post(url, json=body, headers={"Content-Type": "application/json", "token": token})
            elapsed = (time.time() - t0) * 1000
            if resp.status_code == 401:
                self._plog("WARN", "Token 失效，强制刷新")
                _PowerAgentLLM._force_refresh_token()
            self._plog("INFO", f"推理响应: status={resp.status_code}")
            resp.raise_for_status()
            data = resp.json()
            content = ""
            if "data" in data and isinstance(data["data"], dict):
                choices = data["data"].get("choices", [])
                if choices:
                    content = choices[0].get("message", {}).get("content", "")
            if not content:
                content = data.get("choices")[0]["message"]["content"] or data.get("content") or data.get("answer") or str(data)
            tokens = data.get("usage", {}).get("total_tokens", 0)
            response = _PowerAgentLLM._FakeResponse(content, tokens)
            self._record_cost(tokens, elapsed, "success")
            return response
        except Exception as e:
            elapsed = (time.time() - t0) * 1000
            self._plog("ERROR", f"推理失败: {e}")
            self._record_cost(0, elapsed, "failed")
            raise

    def _record_cost(self, tokens: int, duration_ms: float, status: str):
        """记录 PA 调用成本（成功/失败均记录）。"""
        try:
            from ..cost.store import CostRecord, get_cost_store
            store = get_cost_store()
            model_id = (self._model.model_name or self._model.name or "").strip().lower()
            cost_model = store.get_model(model_id)
            if not cost_model or not cost_model.enabled:
                return
            if cost_model.pricing_mode == "request":
                cost_val = cost_model.request_price
            elif cost_model.pricing_mode in ("token", "token_media"):
                cost_val = (tokens / 1_000_000) * cost_model.input_price
            else:
                cost_val = 0
            if cost_val > 0 or status == "failed":
                store.add_record(CostRecord(
                    model_id=cost_model.identifier, model_name=cost_model.name,
                    task_id=getattr(self, "_ctx_task_id", "extraction"),
                    task_name=getattr(self, "_ctx_task_name", "extraction"),
                    username=getattr(self, "_ctx_username", ""),
                    input_tokens=tokens, output_tokens=0,
                    duration_ms=round(duration_ms, 1),
                    cost=round(cost_val, 6), currency=cost_model.currency,
                    status=status))
                self._plog("INFO", f"[成本] {cost_model.identifier} tokens={tokens} dur={duration_ms:.0f}ms cost={round(cost_val,6)} status={status}")
        except Exception:
            pass

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None


# ── 全局单例 ──

import threading

_engine: ExtractionEngine | None = None
_lock = threading.Lock()


def get_extraction_engine(tenant_id: str = "default") -> ExtractionEngine:
    global _engine
    if _engine is None:
        with _lock:
            if _engine is None:
                _engine = ExtractionEngine(tenant_id=tenant_id)
    return _engine

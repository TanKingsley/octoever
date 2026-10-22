"""
智能提取定时调度器 —— asyncio 原生实现，每分钟检查一次。

支持的调度类型:
  - once: 仅执行一次（默认，不调度）
  - hourly: 每小时整点
  - daily: 每天指定时间（默认 08:00）
  - weekly: 每周一指定时间（默认 08:00）
  - cron: 支持标准 5 字段 cron 表达式

定时任务管理:
  - 启用/暂停：通过任务 exec_settings.schedule_enabled 控制
  - 历史执行记录：保存在 task.schedule_history
  - 重叠保护：默认跳过本次（任务仍在 running 时）
"""

from __future__ import annotations

import asyncio
import logging
import time as _time

from ..crawl.locks import (
    distributed_lock,  # B1：多实例调度器单 tick（与 crawl scheduler 同 GET_LOCK 范式）
)
from .engine import get_extraction_engine
from .store import ExtractionTask, get_extraction_store

logger = logging.getLogger(__name__)

# ── Cron 解析 ──


# 标准 5 字段 cron 匹配逻辑统一收口到 utils/cron.py（抽取/爬虫调度共用，防双实现漂移）。
from ..utils.cron import cron_match as _cron_match


def _next_cron(cron: str, now_ts: float) -> str:
    """计算 cron 表达式的下次执行时间（简化版，返回时间字符串）。"""
    # 最多找 366 天内的下一次匹配
    for offset in range(1, 366 * 24 * 60 + 1):
        ts = now_ts + offset * 60
        t = _time.localtime(ts)
        if _cron_match(cron, t):
            return _time.strftime("%Y-%m-%d %H:%M", t)
    return ""


# ── 调度器 ──


class ExtractionScheduler:
    """定时任务调度器。

    每分钟检查一次所有定时任务，触发满足条件的任务执行。
    """

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id
        self._store = get_extraction_store(tenant_id)
        self._engine = get_extraction_engine(tenant_id)
        self._running = False
        self._task: asyncio.Task | None = None
        self._last_cleanup_day = ""  # "YYYY-MM-DD"，每日最多一次 TTL 清理（B5-A④）

    async def start(self) -> None:
        """启动调度器（每分钟 tick 一次）。启动时补齐错过的调度。"""
        if self._running:
            return
        self._running = True
        # 启动时补齐：检查所有定时任务，如果上次应执行时间已过且今天还没执行过，触发一次
        await self._catch_up()
        self._task = asyncio.create_task(self._loop())
        logger.info("⏰ 智能提取定时调度器已启动 (每分钟检查)")

    async def _catch_up(self) -> None:
        """启动时补齐错过的调度。

        B1 生产加固（镜像 crawl scheduler）：多实例下同租户只有持分布式锁的实例补齐，
        防各 worker 启动时并发 create_task 双建「补齐」任务行。
        """
        async with distributed_lock(f"extraction:scheduler:{self._tenant_id}", timeout=0) as acquired:
            if not acquired:
                return  # 其他实例正在补齐（已覆盖本租户全部任务，无需再补）
            # 🔴 能力闸门（商业分层）：模块未开通 ⇒ 不补齐。
            # 必须在**建行之前**早退：本方法是先 create_task 建行（:113）再 run_task（:114），
            # 只靠 run_task 里的闸门拦的话，禁用租户**每次应用重启都会新增一条永远 pending 的
            # 「补齐」行**（每个定时任务一条），无人回收。
            from ..utils.tenant_features import is_enabled
            if not is_enabled(self._tenant_id, "extraction"):
                return
            now_str = _time.strftime("%Y-%m-%d %H:%M")
            tasks = self._store.list_tasks(limit=9999)
            caught = 0
            for task in tasks:
                exec_s = task.exec_settings or {}
                schedule_type = exec_s.get("schedule_type", "once")
                if schedule_type == "once" or not exec_s.get("schedule_enabled", True):
                    continue
                next_run = self.calc_next_run(task)
                if not next_run:
                    continue
                # 检查今天是否已经执行过（schedule_history 里有没有今天的记录）
                today = _time.strftime("%Y-%m-%d")
                already_ran = any(h.get("time", "").startswith(today) for h in (task.schedule_history or []))
                if already_ran:
                    continue
                # 如果下次执行时间已过（说明错过了），立即触发
                if next_run < now_str and task.status != "running":
                    logger.info(f"⏰ 补齐错过调度: [{task.name}] 应在 {next_run} 执行")
                    try:
                        new_task = ExtractionTask(
                            name=f"{task.name} (补齐 {now_str})",
                            config_id=task.config_id,
                            model_id=task.model_id,
                            source=task.source,
                            exec_settings={**exec_s, "schedule_type": "once"},
                            created_by=task.created_by,
                        )
                        new_task = self._store.create_task(new_task)
                        asyncio.ensure_future(self._engine.run_task(new_task.id))
                        task.schedule_history.append({"time": now_str, "task_id": new_task.id, "status": "caught_up"})
                        self._store.update_task(task.id, {"schedule_history": task.schedule_history[-50:]})
                        caught += 1
                    except Exception as e:  # noqa: BLE001 单任务补齐失败不阻断其余
                        logger.error(f"补齐失败 [{task.name}]: {e}")
            if caught > 0:
                logger.info(f"⏰ 启动补齐完成: 触发 {caught} 个定时任务")

    async def stop(self) -> None:
        """停止调度器。"""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("⏰ 智能提取定时调度器已停止")

    async def _loop(self) -> None:
        """主循环：每分钟检查一次。"""
        while self._running:
            try:
                await self._tick()
            except Exception as e:  # noqa: BLE001 单轮调度异常不让调度循环退出
                logger.warning(f"定时调度异常: {e}")
            await asyncio.sleep(60)

    async def _tick(self) -> None:
        """单次检查：找到所有应该触发的定时任务并执行。

        B1 生产加固（镜像 crawl scheduler 的 GET_LOCK 范式）：多 worker/--scale 下同租户
        每轮只让一个实例的 tick 生效——否则各实例同分钟各自 create_task 双建任务行，连带
        邮件/成本告警/备份各双发一份。timeout=0 非阻塞：拿不到锁 = 另有实例本轮已 tick。
        锁只串行化「重叠」tick；实例相位漂移造成「同分钟非重叠」的二次 tick，由下方
        schedule_history 同分钟标记兜底（该字段只有本调度器写入，读侧见 store 模型注释）。
        """
        async with distributed_lock(f"extraction:scheduler:{self._tenant_id}", timeout=0) as acquired:
            if not acquired:
                return  # 其他实例本轮已 tick（60s 后本实例再试）
            now_ts = _time.time()
            now = _time.localtime(now_ts)
            now_str = _time.strftime("%Y-%m-%d %H:%M")

            # B5-A④ 每日清理（租户级日闸，与 crawl scheduler _maybe_cleanup 同范式）：
            # 任务/结果台账 TTL + extract_result_* 自动表保留。整块 try 防单日失败拖死调度循环。
            try:
                self._maybe_cleanup(now)
            except Exception as e:  # noqa: BLE001
                logger.warning(f"⏰ 提取存储生命周期清理异常: {e}")

            # 🔴 能力闸门（商业分层）：模块未开通 ⇒ 本轮不触发任何定时任务。
            # **放在 _maybe_cleanup 之后** —— 清理是卫生工作，不是「新进入系统的工作」，
            # 停掉它会让禁用租户的数据无限增长，与「闸门只挡新进入系统的工作」这条不变式同向。
            from ..utils.tenant_features import is_enabled
            if not is_enabled(self._tenant_id, "extraction"):
                return

            tasks = self._store.list_tasks(limit=9999)
            for task in tasks:
                exec_s = task.exec_settings or {}
                schedule_type = exec_s.get("schedule_type", "once")
                if schedule_type == "once":
                    continue

                # 检查是否启用
                if not exec_s.get("schedule_enabled", True):
                    continue

                # 检查是否应该触发
                if not self._should_trigger(schedule_type, exec_s, now, now_ts):
                    continue

                # 跨实例同分钟去重：本分钟已触发过（schedule_history 由本调度器唯一写入）
                # → 跳过。覆盖「A 实例已触发、B 实例同分钟相位漂移后 tick」的双建行场景。
                if any(h.get("time") == now_str for h in (task.schedule_history or [])):
                    continue

                # 重叠保护：上次执行仍在 running 则不触发
                if task.status == "running":
                    overlap = exec_s.get("schedule_overlap", "skip")
                    if overlap == "skip":
                        logger.info(f"定时任务 [{task.name}] 上次仍在执行，跳过本次")
                        continue
                    elif overlap == "terminate":
                        await self._engine.cancel_task(task.id)
                        await asyncio.sleep(1)

                # 触发执行
                logger.info(f"⏰ 定时触发: [{task.name}] @ {now_str}")
                try:
                    # 创建新任务实例（基于原任务配置）
                    new_task = ExtractionTask(
                        name=f"{task.name} ({now_str})",
                        config_id=task.config_id,
                        model_id=task.model_id,
                        source=task.source,
                        exec_settings={**exec_s, "schedule_type": "once"},
                        created_by=task.created_by,
                    )
                    new_task = self._store.create_task(new_task)
                    asyncio.create_task(self._engine.run_task(new_task.id))

                    # 记录历史
                    task.schedule_history.append({
                        "time": now_str,
                        "task_id": new_task.id,
                        "status": "triggered",
                    })
                    if len(task.schedule_history) > 50:
                        task.schedule_history = task.schedule_history[-50:]
                    self._store.update_task(task.id, {"schedule_history": task.schedule_history})
                except Exception as e:  # noqa: BLE001 单任务触发失败不阻断本轮其余
                    logger.error(f"定时触发失败 [{task.name}]: {e}")

            # 联动消费（D2-b）：扫 landing 任务 → 合批 → CAS 认领 → 启动一次性子任务。
            # ⚠️ 放在能力闸门与分布式锁之内：提取模块关掉时**不消费**（与"不启动新工作"同向）；
            #   单模板失败只 WARN，不能让一条坏回执把整轮调度循环打断。
            try:
                from .handoff_consumer import consume_due
                started = await consume_due(self._tenant_id)
                if started:
                    logger.info("⏰ 联动消费触发: tenant=%s batches=%s",
                                self._tenant_id, started)
            except Exception as e:  # noqa: BLE001
                logger.warning(f"⏰ 联动消费异常: {e}")

    def _maybe_cleanup(self, now: _time.struct_time) -> None:
        """每日一次存储生命周期清理（B5-A④）：任务/结果台账 TTL + 自动结果表保留。

        只在跨自然日时跑一次（_last_cleanup_day 日闸）；配置 TTL=0 的项自动跳过。
        与 crawl scheduler 的 _maybe_cleanup 同范式（含日志），实现见 extraction/retention.py。
        """
        day = _time.strftime("%Y-%m-%d", now)
        if day == self._last_cleanup_day:
            return
        self._last_cleanup_day = day
        from .retention import run_daily

        result = run_daily(self._tenant_id)
        if result.get("tasks", {}).get("tasks"):
            logger.info("⏰ 任务台账 TTL 清理: tenant=%s, deleted=%s",
                        self._tenant_id, result["tasks"]["tasks"])
        if result.get("auto_tables"):
            logger.info("⏰ 自动表保留清理: tenant=%s, dropped=%s", self._tenant_id, result["auto_tables"])

    def _should_trigger(
        self, schedule_type: str, exec_s: dict,
        now: _time.struct_time, now_ts: float,
    ) -> bool:
        """判断当前时刻是否应该触发。"""
        if schedule_type == "hourly":
            return now.tm_min == 0

        if schedule_type == "daily":
            hour = exec_s.get("schedule_hour", 8)
            minute = exec_s.get("schedule_minute", 0)
            return now.tm_hour == hour and now.tm_min == minute

        if schedule_type == "weekly":
            hour = exec_s.get("schedule_hour", 8)
            minute = exec_s.get("schedule_minute", 0)
            return now.tm_wday == 0 and now.tm_hour == hour and now.tm_min == minute

        if schedule_type == "cron":
            cron = exec_s.get("schedule_cron", "")
            if not cron:
                return False
            return _cron_match(cron, now)

        return False

    def calc_next_run(self, task: ExtractionTask) -> str:
        """计算定时任务的下次执行时间。"""
        exec_s = task.exec_settings or {}
        schedule_type = exec_s.get("schedule_type", "once")
        now_ts = _time.time()

        if schedule_type == "hourly":
            t = _time.localtime(now_ts)
            # 下一个整点
            next_ts = now_ts + (3600 - t.tm_min * 60 - t.tm_sec)
            return _time.strftime("%Y-%m-%d %H:%M", _time.localtime(next_ts))

        if schedule_type == "daily":
            hour = exec_s.get("schedule_hour", 8)
            minute = exec_s.get("schedule_minute", 0)
            t = _time.localtime(now_ts)
            target = t.tm_hour * 60 + t.tm_min
            schedule_min = hour * 60 + minute
            if target < schedule_min:
                # 今天
                return _time.strftime("%Y-%m-%d", t) + f" {hour:02d}:{minute:02d}"
            else:
                # 明天
                next_day = now_ts + 86400 - t.tm_hour * 3600 - t.tm_min * 60 - t.tm_sec + schedule_min * 60
                return _time.strftime("%Y-%m-%d %H:%M", _time.localtime(next_day))

        if schedule_type == "weekly":
            hour = exec_s.get("schedule_hour", 8)
            minute = exec_s.get("schedule_minute", 0)
            t = _time.localtime(now_ts)
            days_until_mon = (7 - t.tm_wday) % 7
            if days_until_mon == 0:
                if t.tm_hour * 60 + t.tm_min < hour * 60 + minute:
                    return _time.strftime("%Y-%m-%d", t) + f" {hour:02d}:{minute:02d}"
                days_until_mon = 7
            next_ts = now_ts + days_until_mon * 86400 - t.tm_hour * 3600 - t.tm_min * 60 - t.tm_sec + hour * 3600 + minute * 60
            return _time.strftime("%Y-%m-%d %H:%M", _time.localtime(next_ts))

        if schedule_type == "cron":
            cron = exec_s.get("schedule_cron", "")
            if cron:
                return _next_cron(cron, now_ts)

        return ""


# ── 全局单例 ──

import threading

_schedulers: dict[str, ExtractionScheduler] = {}
_scheduler_lock = threading.Lock()


def get_extraction_scheduler(tenant_id: str = "default") -> ExtractionScheduler:
    with _scheduler_lock:
        if tenant_id not in _schedulers:
            _schedulers[tenant_id] = ExtractionScheduler(tenant_id=tenant_id)
        return _schedulers[tenant_id]

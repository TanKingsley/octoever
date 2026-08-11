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
from dataclasses import dataclass

from .store import ExtractionStore, ExtractionTask, get_extraction_store
from .engine import ExtractionEngine, get_extraction_engine

logger = logging.getLogger(__name__)

# ── Cron 解析 ──


def _cron_match(cron: str, now: _time.struct_time) -> bool:
    """检查当前时间是否匹配 cron 表达式（5字段: min hour dom month dow）。

    返回 True 表示此刻应该触发。
    """
    try:
        parts = cron.strip().split()
        if len(parts) != 5:
            return False
        minute, hour, dom, month, dow = parts

        def _match(field: str, value: int) -> bool:
            if field == "*":
                return True
            for item in field.split(","):
                if "/" in item:
                    base, step = item.split("/")
                    step = int(step)
                    if base == "*":
                        if value % step == 0:
                            return True
                    else:
                        rng = base.split("-")
                        lo = int(rng[0])
                        hi = int(rng[1]) if len(rng) > 1 else 59
                        if lo <= value <= hi and (value - lo) % step == 0:
                            return True
                elif "-" in item:
                    lo, hi = item.split("-")
                    if int(lo) <= value <= int(hi):
                        return True
                elif item.isdigit() and int(item) == value:
                    return True
            return False

        return (
            _match(minute, now.tm_min) and
            _match(hour, now.tm_hour) and
            _match(dom, now.tm_mday) and
            _match(month, now.tm_mon) and
            _match(dow, now.tm_wday + 1)  # tm_wday: 0=Mon → cron: 1=Mon
        )
    except Exception:
        return False


def _next_cron(cron: str, now_ts: float) -> str:
    """计算 cron 表达式的下次执行时间（简化版，返回时间字符串）。"""
    now = _time.localtime(now_ts)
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
        """启动时补齐错过的调度。"""
        now_ts = _time.time()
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
                except Exception as e:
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
            except Exception as e:
                logger.warning(f"定时调度异常: {e}")
            await asyncio.sleep(60)

    async def _tick(self) -> None:
        """单次检查：找到所有应该触发的定时任务并执行。"""
        now_ts = _time.time()
        now = _time.localtime(now_ts)
        now_str = _time.strftime("%Y-%m-%d %H:%M")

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
            except Exception as e:
                logger.error(f"定时触发失败 [{task.name}]: {e}")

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

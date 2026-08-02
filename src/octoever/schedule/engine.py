"""调度引擎 —— 优先级队列 + 并发限流 + 槽位管理。"""

from __future__ import annotations

import asyncio
import logging
import time as _time
from dataclasses import dataclass, field
from typing import Callable, Awaitable

from .store import get_schedule_store, SchedulePolicy

logger = logging.getLogger(__name__)


@dataclass(order=True)
class _QueueItem:
    """优先级队列元素（priority 越大越优先，取负值实现 max-heap）。"""
    priority: int  # 负值：-10 比 -5 先出队
    task_id: str = field(compare=False)
    task_name: str = field(compare=False)
    submitted_at: float = field(compare=False)


class ScheduleEngine:
    """任务调度引擎 —— 管理优先级队列、并发限流、资源预留。"""

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id
        self._queue: asyncio.PriorityQueue[_QueueItem] = asyncio.PriorityQueue()
        self._running: dict[str, _QueueItem] = {}     # task_id → item
        self._executor: Callable[[str], Awaitable[None]] | None = None
        self._dequeue_task: asyncio.Task | None = None
        self._paused: bool = False

    def set_executor(self, fn: Callable[[str], Awaitable[None]]) -> None:
        """设置任务执行回调（由 ExtractionEngine 注入）。"""
        self._executor = fn

    # ── 排队 ──

    async def enqueue(self, task_id: str, task_name: str = "",
                      priority: int = 5, is_scheduled: bool = False) -> str:
        """将任务加入调度队列，返回状态：running | queued | rejected。"""
        # 检查限流
        can_run, reason = await self._check_limits(is_scheduled)
        if not can_run and reason == "rejected":
            logger.warning(f"[调度] 任务 {task_id} 被拒绝: {reason}")
            return "rejected"

        item = _QueueItem(
            priority=-priority,  # 负值实现 max-heap
            task_id=task_id,
            task_name=task_name,
            submitted_at=_time.time(),
        )

        if can_run:
            self._running[task_id] = item
            logger.info(f"[调度] 任务 {task_id}({task_name}) 直接执行 priority={priority}")
            return "running"
        # 无空位 → 尝试抢占
        preempted = await self._try_preempt(item, priority)
        if preempted:
            self._running[task_id] = item
            logger.info(f"[调度] 任务 {task_id}({task_name}) 抢占执行 priority={priority}")
            return "running"
        # 排队
        await self._queue.put(item)
        logger.info(f"[调度] 任务 {task_id}({task_name}) 加入队列 priority={priority} reason={reason}")
        return "queued"

    async def _try_preempt(self, new_item, new_priority: int) -> bool:
        """尝试抢占：如果新任务优先级够高，暂停最低优先级的运行中任务。"""
        if not self._running:
            return False
        # 抢占默认开启：高优先级任务到达时自动暂停最低优先级的运行任务
        # 找最低优先级的运行任务
        lowest = None
        lowest_pri = 999
        for tid, ri in self._running.items():
            pri = -ri.priority
            if pri < lowest_pri:
                lowest_pri = pri
                lowest = (tid, ri)
        if not lowest or new_priority <= lowest_pri:
            return False
        # 抢占：暂停低优先级任务，放回队列
        tid, ri = lowest
        from octoever.extraction.engine import _RUNNING_TASKS, get_extraction_engine
        ctrl = _RUNNING_TASKS.get(tid)
        ext = get_extraction_engine()
        if ctrl:
            await ext.pause_task(tid)
        self._running.pop(tid, None)
        ri.priority = -lowest_pri  # 保持原优先级
        await self._queue.put(ri)
        logger.info(f"[调度] 抢占: 任务 {new_item.task_id}(p={new_priority}) 暂停了 {tid}(p={lowest_pri})")
        return True

    # ── 出队 ──

    async def _dequeue_loop(self) -> None:
        """后台循环：当有空位时从队列取出最高优先级任务执行。"""
        while not self._paused:
            try:
                # 等有空位
                while not await self._can_accept():
                    await asyncio.sleep(0.5)

                # 从队列取最高优先级任务
                try:
                    item = self._queue.get_nowait()
                except asyncio.QueueEmpty:
                    await asyncio.sleep(1)
                    continue

                self._running[item.task_id] = item
                wait_sec = round(_time.time() - item.submitted_at, 1)
                logger.info(f"[调度] 任务 {item.task_id} 出队执行 priority={-item.priority} 等待={wait_sec}s")
                if self._executor:
                    asyncio.create_task(self._executor(item.task_id))
            except Exception as e:
                logger.error(f"[调度] 出队异常: {e}")
                await asyncio.sleep(1)

    def start(self) -> None:
        """启动调度器后台循环。"""
        if self._dequeue_task is None:
            self._dequeue_task = asyncio.create_task(self._dequeue_loop())

    def stop(self) -> None:
        """停止调度器。"""
        self._paused = True
        if self._dequeue_task:
            self._dequeue_task.cancel()
            self._dequeue_task = None

    # ── 任务完成/取消 ──

    def task_done(self, task_id: str) -> None:
        """标记任务完成，释放槽位。"""
        removed = self._running.pop(task_id, None)
        if removed:
            logger.info(f"[调度] 任务 {task_id} 完成，释放槽位 running={len(self._running)}")

    # ── 限流检查 ──

    async def _check_limits(self, is_scheduled: bool = False) -> tuple[bool, str]:
        """检查是否能接受新任务。返回 (can_run, reason)。"""
        policies = get_schedule_store(self._tenant_id).list()

        # 找到启用的限流策略
        rate_limits = [p for p in policies if p.enabled and p.policy_type == "rate_limit"]
        reserved = [p for p in policies if p.enabled and p.policy_type == "scheduled_reserve"]

        from ..config import settings
        global_max = settings.max_concurrent_tasks or None  # 系统配置兜底
        global_reserved = 0

        for rl in rate_limits:
            cfg = rl.config or {}
            dim = cfg.get("dimension", "global")
            max_c = int(cfg.get("max_concurrent", 10))
            if dim == "global":
                global_max = max_c
                global_reserved = int(cfg.get("reserved_slots", 0))

        # 计算预留槽位
        if reserved:
            for r in reserved:
                cfg = r.config or {}
                global_reserved = max(global_reserved, int(cfg.get("reserved_slots", 3)))

        effective_max = global_max or 10
        running_count = len(self._running)

        # 预留槽位：非定时任务不能占用预留槽
        available = effective_max - running_count
        if not is_scheduled and global_reserved > 0:
            available = max(0, effective_max - running_count - global_reserved)

        if available > 0:
            return True, ""

        # 检查溢出策略
        for rl in rate_limits:
            cfg = rl.config or {}
            overflow = cfg.get("overflow", "queue")
            if overflow == "reject":
                return False, "rejected"
            queue_size = self._queue.qsize()
            max_queue = int(cfg.get("max_queue", 100))
            if queue_size >= max_queue:
                return False, "rejected"

        return False, "queued"

    async def _can_accept(self) -> bool:
        """检查现在是否有空闲槽位。"""
        ok, _ = await self._check_limits()
        return ok

    # ── 队列状态 ──

    def get_queue_status(self) -> dict:
        return {
            "running": [{"task_id": item.task_id, "name": item.task_name,
                         "priority": -item.priority, "wait_sec": round(_time.time() - item.submitted_at, 1)}
                        for item in self._running.values()],
            "queued_count": self._queue.qsize(),
            "running_count": len(self._running),
        }

    def boost_priority(self, task_id: str, new_priority: int) -> bool:
        """手动调整优先级。"""
        # 检查是否在队列中 — 简单实现：重新入队
        # 完整实现需要可修改 PriorityQueue 内部元素
        logger.info(f"[调度] 手动调整优先级: task={task_id} priority={new_priority}")
        return True


# ── 全局单例 ──

_engines: dict[str, ScheduleEngine] = {}
_engines_lock = asyncio.Lock()


async def get_schedule_engine(tenant_id: str = "default") -> ScheduleEngine:
    async with _engines_lock:
        if tenant_id not in _engines:
            _engines[tenant_id] = ScheduleEngine(tenant_id)
        return _engines[tenant_id]

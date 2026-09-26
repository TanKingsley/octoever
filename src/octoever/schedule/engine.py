"""调度引擎 —— 优先级队列 + 并发限流 + 槽位管理。"""

from __future__ import annotations

import asyncio
import collections
import logging
import time as _time
from dataclasses import dataclass, field
from typing import Callable, Awaitable

from .store import get_schedule_store, SchedulePolicy
from ..config import settings

logger = logging.getLogger(__name__)


class ResizableSemaphore:
    """可动态调整并发上限的信号量。

    用法与 asyncio.Semaphore 一致（支持 async with），
    额外提供 resize(new_limit) 来运行时调整上限。
    """

    def __init__(self, limit: int = 1) -> None:
        self._limit = max(1, min(20, limit))
        self._in_use = 0
        self._waiters: collections.deque = collections.deque()

    async def acquire(self) -> bool:
        while self._in_use >= self._limit:
            fut = asyncio.get_running_loop().create_future()
            self._waiters.append(fut)
            try:
                await fut
            except asyncio.CancelledError:
                fut.cancel()
                self._wake_up_next()
                raise
        self._in_use += 1
        return True

    def release(self) -> None:
        self._in_use = max(0, self._in_use - 1)
        self._wake_up_next()

    def resize(self, new_limit: int) -> None:
        new_limit = max(1, min(20, new_limit))
        old = self._limit
        if new_limit == old:
            return
        self._limit = new_limit
        if new_limit > old:
            # 上限变大 → 唤醒等待者
            for _ in range(new_limit - old):
                self._wake_up_next()
        # 上限变小：不强制释放，等当前持有者自然 release

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def in_use(self) -> int:
        return self._in_use

    def _wake_up_next(self) -> None:
        while self._waiters:
            w = self._waiters.popleft()
            if not w.done():
                w.set_result(None)
                break

    async def __aenter__(self) -> ResizableSemaphore:
        await self.acquire()
        return self

    async def __aexit__(self, *args: object) -> None:
        self.release()


@dataclass(order=True)
class _QueueItem:
    """优先级队列元素（priority 越大越优先，取负值实现 max-heap）。"""
    priority: int
    task_id: str = field(compare=False)
    task_name: str = field(compare=False)
    username: str = field(compare=False)
    submitted_at: float = field(compare=False)
    degraded: bool = field(default=False, compare=False)


class ScheduleEngine:
    """任务调度引擎 —— 管理优先级队列、并发限流、资源预留。"""

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id
        self._queue: asyncio.PriorityQueue[_QueueItem] = asyncio.PriorityQueue()
        self._running: dict[str, _QueueItem] = {}     # task_id → item
        #: 在 `_queue` 里排着的 task_id（`PriorityQueue` 自己不查重，这份集合是它的影子）。
        #: 🔴 只允许经 `_put_item` / `_get_item_nowait` 维护 —— 任何一处直接动 `_queue`
        #: 都会让影子漂移，症状是「有的任务永远排不进去」（影子说有、实际队列没有）。
        self._queued_ids: set[str] = set()
        self._sems: dict[str, tuple[ResizableSemaphore, int]] = {}  # task_id → (sem, original_concurrency)
        self._executor: Callable[[str], Awaitable[None]] | None = None
        self._dequeue_task: asyncio.Task | None = None
        self._paused: bool = False
        self._enqueue_lock = asyncio.Lock()

    def set_executor(self, fn: Callable[[str], Awaitable[None]]) -> None:
        """设置任务执行回调（由 ExtractionEngine 注入）。"""
        self._executor = fn

    # ── 队列读写（唯一入口，见 `_queued_ids` 的注释）──

    async def _put_item(self, item: _QueueItem) -> None:
        """入队并登记影子集合。`PriorityQueue` 无上限 ⇒ 此处 `put` 不会阻塞。"""
        self._queued_ids.add(item.task_id)
        await self._queue.put(item)

    def _get_item_nowait(self) -> _QueueItem:
        """出队并销掉影子登记。空队列时 `QueueEmpty` 原样抛出（调用方语义不变）。

        出队即销登记：**丢弃**（排队超时）与**执行**都不该留着影子，否则该 task_id
        再也排不进来。
        """
        item = self._queue.get_nowait()
        self._queued_ids.discard(item.task_id)
        return item

    # ── 排队 ──

    async def enqueue(self, task_id: str, task_name: str = "",
                      priority: int = 5, is_scheduled: bool = False,
                      username: str = "") -> str:
        """将任务加入调度队列，返回状态：running | queued | rejected。"""
        logger.info(f"[调度-入口] 收到入队请求: {task_id}({task_name}) priority={priority} user={username}")
        try:
            async with self._enqueue_lock:
                return await self._enqueue_locked(task_id, task_name, priority, is_scheduled, username)
        except Exception as e:
            logger.error(f"[调度-入口] 入队异常: {e}", exc_info=True)
            raise

    async def _enqueue_locked(self, task_id, task_name, priority, is_scheduled, username):
        # ── 去重：同一 task_id 只允许在系统里占一份 ──
        # `_running` 以 task_id 为键 ⇒ 重复入队会**覆盖**条目（`len(_running)` 不变 ⇒
        # 槽位计数低估、可击穿 max_concurrent_tasks）；`_queue` 不查重 ⇒ 同一 task_id
        # 排两份、被消费两次（各派发一次）。真正的去重 `_try_claim` 在 enqueue **之后**
        # （extraction/engine.py），那时败者已经覆盖过胜者条目了。
        # 🔴 沿用既有三值、不新增第四个：调用方把 "running" 当「有容量，继续执行」，
        # 重复入队照旧走到 `_try_claim` 被拦成既有的「任务已在运行中」警告。
        if task_id in self._running:
            logger.info(f"[调度] 任务 {task_id} 已在运行中，忽略重复入队")
            return "running"
        if task_id in self._queued_ids:
            logger.info(f"[调度] 任务 {task_id} 已在队列中，忽略重复入队")
            return "queued"

        can_run, reason = await self._check_limits(is_scheduled)
        if not can_run and reason == "rejected":
            logger.warning(f"[调度] 任务 {task_id} 被拒绝: {reason}")
            return "rejected"

        item = _QueueItem(
            priority=-priority,
            task_id=task_id,
            task_name=task_name,
            username=username,
            submitted_at=_time.time(),
        )

        if can_run:
            if reason == "degraded":
                item.degraded = True
                logger.info(f"[调度] 任务 {task_id}({task_name}) 降级执行（槽满放行） priority={priority}")
            else:
                logger.info(f"[调度] 任务 {task_id}({task_name}) 直接执行 priority={priority}")
            self._running[task_id] = item
            return "running"
        # 无空位 → 尝试抢占
        preempted = await self._try_preempt(item, priority)
        if preempted:
            self._running[task_id] = item
            logger.info(f"[调度] 任务 {task_id}({task_name}) 抢占执行 priority={priority}")
            return "running"
        # degrade 模式：槽位满时降级（占位，后续扩展）
        policies = get_schedule_store(self._tenant_id).list()
        max_queue = 0
        for p in policies:
            if p.enabled and p.policy_type == "rate_limit":
                mq = int((p.config or {}).get("max_queue", 0) or 0)
                if mq > 0: max_queue = mq; break
        if max_queue > 0 and self._queue.qsize() >= max_queue:
            logger.warning(f"[调度] 任务 {task_id}({task_name}) 被拒绝: 队列已满 ({self._queue.qsize()}/{max_queue})")
            return "rejected"
        await self._put_item(item)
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
        ctrl = _RUNNING_TASKS.get(self._tenant_id, {}).get(tid)
        ext = get_extraction_engine(self._tenant_id)
        if ctrl:
            await ext.pause_task(tid)
        self._running.pop(tid, None)
        ri.priority = -lowest_pri  # 保持原优先级
        await self._put_item(ri)
        logger.info(f"[调度] 抢占: 任务 {new_item.task_id}(p={new_priority}) 暂停了 {tid}(p={lowest_pri})")
        return True

    # ── 出队 ──

    async def _dequeue_loop(self) -> None:
        """后台循环：当有空位时从队列取出最高优先级任务执行。"""
        _last_status_log = 0.0
        while not self._paused:
            try:
                # 每 60 秒打印队列状态
                now = _time.time()
                if now - _last_status_log >= 60 and (self._queue.qsize() > 0 or len(self._running) > 0):
                    logger.info(f"[调度] 状态: running={len(self._running)} queued={self._queue.qsize()}")
                    _last_status_log = now

                while not await self._can_accept():
                    await asyncio.sleep(0.5)

                try:
                    item = self._get_item_nowait()
                except asyncio.QueueEmpty:
                    await asyncio.sleep(1)
                    continue

                # 排队超时检查
                queue_timeout = 0
                for p in get_schedule_store(self._tenant_id).list():
                    if p.enabled and p.policy_type == "rate_limit":
                        qt = int((p.config or {}).get("queue_timeout", 0) or 0)
                        if qt > 0: queue_timeout = qt; break
                if queue_timeout > 0:
                    wait_min = (_time.time() - item.submitted_at) / 60
                    if wait_min >= queue_timeout:
                        logger.info(f"[调度] 任务 {item.task_id} 排队超时 ({wait_min:.0f}min >= {queue_timeout}min)，取消")
                        continue  # 丢弃超时任务

                # 单用户并发限制：策略值 > 系统默认值
                per_user_max = settings.max_concurrent_tasks_per_user
                policies = get_schedule_store(self._tenant_id).list()
                for p in policies:
                    if p.enabled and p.policy_type == "rate_limit":
                        pm = int((p.config or {}).get("per_user_max", 0) or 0)
                        if pm > 0: per_user_max = pm
                        break
                if per_user_max > 0 and item.username:
                    running = len(self._running)
                    max_total = settings.max_concurrent_tasks or 999
                    if running >= max_total:
                        user_running = sum(1 for ri in self._running.values() if ri.username == item.username)
                        if user_running >= per_user_max:
                            # 检查队列里是否有其他用户
                            other_users = False
                            drained = []
                            while True:
                                try:
                                    oi = self._get_item_nowait()
                                    drained.append(oi)
                                    if oi.username != item.username:
                                        other_users = True
                                except asyncio.QueueEmpty:
                                    break
                            # 把取出的任务放回队列
                            for oi in drained:
                                await self._put_item(oi)
                            # 有其他用户 → 跳过当前任务，让给他人
                            if other_users:
                                await self._put_item(item)
                                await asyncio.sleep(0.5)
                                continue
                            # 无其他用户 → 队列全是该用户的，允许执行

                wait_sec = round(_time.time() - item.submitted_at, 1)
                # 出队不再预占槽位：槽位唯一由 run_task 的 enqueue 获取（enqueue 返回 "running" 才占槽）。
                # 此前这里先 self._running[task_id]=item 再 fire-and-forget 派发 run_task，而 run_task
                # 内部会再次 enqueue；并发满时 enqueue 返回 "queued"、run_task 提前 return 且不调 task_done
                # → 预占槽位永不归还、_running 只增不减、调度器逐步瘫痪。degrade 标记已由 _enqueue_locked
                # 在 reason=="degraded" 时对新建 item 重新派生，此处无需重复。
                logger.info(f"[调度] 任务 {item.task_id} 出队执行 priority={-item.priority} 等待={wait_sec}s user={item.username}")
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
        self._sems.pop(task_id, None)
        if removed:
            logger.info(f"[调度] 任务 {task_id} 完成，释放槽位 running={len(self._running)}")
            self._try_upgrade_degraded()

    # ── 降级恢复 ──

    def register_sem(self, task_id: str, sem: ResizableSemaphore, original_concurrency: int) -> None:
        """注册可调信号量，供槽位释放时恢复并发。"""
        self._sems[task_id] = (sem, original_concurrency)

    def _try_upgrade_degraded(self) -> None:
        """槽位释放后，检查是否有降级任务可以恢复并发数。"""
        policies = get_schedule_store(self._tenant_id).list()
        rate_limits = [p for p in policies if p.enabled and p.policy_type == "rate_limit"]
        global_max = settings.max_concurrent_tasks or 3
        for rl in rate_limits:
            cfg = rl.config or {}
            if cfg.get("dimension", "global") == "global":
                global_max = int(cfg.get("max_concurrent", global_max))

        running = len(self._running)
        if running >= global_max:
            return  # 系统仍满，暂不恢复

        for task_id, item in list(self._running.items()):
            if not item.degraded:
                continue
            entry = self._sems.get(task_id)
            if not entry:
                continue
            sem, orig_concurrency = entry
            if sem.limit < orig_concurrency:
                old_limit = sem.limit
                sem.resize(orig_concurrency)
                item.degraded = False
                logger.info(f"[调度] 任务 {task_id}({item.task_name}) 并发恢复: {old_limit} → {orig_concurrency}")

    # ── 限流检查 ──

    async def _check_limits(self, is_scheduled: bool = False) -> tuple[bool, str]:
        """检查是否能接受新任务。返回 (can_run, reason)。"""
        policies = get_schedule_store(self._tenant_id).list()

        # 找到启用的限流策略
        rate_limits = [p for p in policies if p.enabled and p.policy_type == "rate_limit"]
        reserved = [p for p in policies if p.enabled and p.policy_type == "scheduled_reserve"]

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
            if overflow == "degrade":
                return True, "degraded"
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
        # 预估等待时间：队列位置 / 当前运行数（粗略估算）
        running = len(self._running)
        est_wait = 0
        if running > 0:
            # 假设每个任务平均 60 秒
            est_wait = round(self._queue.qsize() / running * 60, 0)
        return {
            "running_count": running,
            "queued_count": self._queue.qsize(),
            "estimated_wait_sec": est_wait,
        }

# ── 全局单例 ──

_engines: dict[str, ScheduleEngine] = {}
_engines_lock = asyncio.Lock()


async def get_schedule_engine(tenant_id: str = "default") -> ScheduleEngine:
    async with _engines_lock:
        if tenant_id not in _engines:
            _engines[tenant_id] = ScheduleEngine(tenant_id)
        return _engines[tenant_id]

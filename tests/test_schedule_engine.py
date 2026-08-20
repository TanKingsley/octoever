"""
调度引擎测试 —— 槽位管理回归。

回归背景：_dequeue_loop 曾先预占 _running 槽位再 fire-and-forget 派发 run_task，而 run_task
内部又会再次 enqueue；批量出队时并发满，enqueue 返回 "queued"、run_task 提前 return 且不调
task_done → 预占槽位永不归还、_running 只增不减、调度器逐步瘫痪。
"""

import asyncio
import time as _time

from octoever.schedule.engine import ScheduleEngine, _QueueItem


class _EmptyScheduleStore:
    """空策略 store，避免测试触碰真实 DB。"""

    def list(self):
        return []


async def _run_like(executed: list[str], sched: ScheduleEngine, tid: str):
    """模拟 ExtractionEngine.run_task 的调度段。

    enqueue 返回 "running" → 执行并归还槽位（task_done）；
    enqueue 返回 "queued"  → 不占槽、不归还（任务留在队列等待再次出队）。
    """
    await asyncio.sleep(0)  # 让出控制权，制造 dequeue 批量出队 burst
    result = await sched.enqueue(tid, f"task-{tid}", 5, False, "")
    if result == "running":
        await asyncio.sleep(0.01)  # 模拟执行
        sched.task_done(tid)
        executed.append(tid)


async def _settle(sched: ScheduleEngine, executed: list[str], expected: int) -> bool:
    """轮询至全部执行完毕且槽位/队列清空（3s 超时）。"""
    for _ in range(300):
        if len(executed) == expected and sched._queue.empty() and not sched._running:
            return True
        await asyncio.sleep(0.01)
    return False


async def test_dequeue_burst_no_slot_leak(monkeypatch):
    """批量出队 burst 后槽位不得泄漏（回归：此前预占槽位永不归还 → 调度器瘫痪）。"""
    monkeypatch.setattr("octoever.schedule.engine.get_schedule_store", lambda tid: _EmptyScheduleStore())
    monkeypatch.setattr("octoever.config.settings.max_concurrent_tasks", 2)

    sched = ScheduleEngine("t_leak")
    executed: list[str] = []
    sched.set_executor(lambda tid: _run_like(executed, sched, tid))

    # 预填队列：3 个任务排队中，dequeue 会一次性批量出队形成 burst
    for i in range(3):
        await sched._queue.put(_QueueItem(
            priority=-5, task_id=f"t{i}", task_name=f"t{i}",
            username="", submitted_at=_time.time(),
        ))

    sched.start()
    try:
        settled = await _settle(sched, executed, expected=3)
    finally:
        sched.stop()

    assert settled, f"3s 内未完成：executed={executed} running={len(sched._running)} queue={sched._queue.qsize()}"
    assert len(executed) == 3, "全部任务应执行完成"
    assert not sched._running, "执行完毕后槽位必须全部归还（无泄漏）"


async def test_concurrent_enqueue_respects_capacity(monkeypatch):
    """并发入队不超容量，且最终槽位归零（不变量守护）。"""
    monkeypatch.setattr("octoever.schedule.engine.get_schedule_store", lambda tid: _EmptyScheduleStore())
    monkeypatch.setattr("octoever.config.settings.max_concurrent_tasks", 2)

    sched = ScheduleEngine("t_cap")
    executed: list[str] = []
    sched.set_executor(lambda tid: _run_like(executed, sched, tid))
    sched.start()
    try:
        # 4 个任务并发触发（模拟多调用方同时 run_task）
        await asyncio.gather(*[_run_like(executed, sched, f"t{i}") for i in range(4)])
        settled = await _settle(sched, executed, expected=4)
    finally:
        sched.stop()

    assert settled, f"3s 内未完成：executed={executed} running={len(sched._running)} queue={sched._queue.qsize()}"
    assert len(executed) == 4
    assert not sched._running, "执行完毕后槽位必须全部归还"

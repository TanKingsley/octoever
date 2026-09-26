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
    # ⚠️ 必须走 `_put_item`（唯一入队入口）：直接 `_queue.put` 会让影子集合漂移。
    for i in range(3):
        await sched._put_item(_QueueItem(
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


# ═══════════════════════════════════════════════════════════
# 入队去重 + 队列影子集合（`_queued_ids`）
#
# 回归背景：`_running` 以 task_id 为键 ⇒ 重复入队覆盖条目（len 不变 ⇒ 槽位低估、
# 可击穿 max_concurrent_tasks）；`_queue` 是 PriorityQueue、不查重 ⇒ 同一 task_id
# 排两份被消费两次。真正的去重 `_try_claim` 在 enqueue 之后，那时已覆盖过胜者。
# ═══════════════════════════════════════════════════════════


class _GlobalLimitStore:
    """返回一条 global 限流策略的假 store（避免测试触碰真实 DB）。"""

    def __init__(self, max_concurrent: int, per_user_max: int = 0):
        from octoever.schedule.store import SchedulePolicy
        self._policy = SchedulePolicy(
            id="p1", name="global", policy_type="rate_limit", enabled=True,
            config={"dimension": "global", "max_concurrent": max_concurrent,
                    "per_user_max": per_user_max},
        )

    def list(self):
        return [self._policy]


def _queued_ids_in_heap(sched: ScheduleEngine) -> set[str]:
    """从真实队列读取在排的 task_id（heapq 的底层 list，仅供测试断言用）。"""
    return {it.task_id for it in sched._queue._queue}


async def test_duplicate_enqueue_of_running_task_is_ignored(monkeypatch):
    """已在运行的 task_id 再次入队 ⇒ 放行但不重排、不重复占槽。"""
    monkeypatch.setattr("octoever.schedule.engine.get_schedule_store", lambda tid: _EmptyScheduleStore())
    monkeypatch.setattr("octoever.config.settings.max_concurrent_tasks", 1)

    sched = ScheduleEngine("t_dup_run")
    assert await sched.enqueue("low", "low", 1, False, "u") == "running"
    # 高优先级抢占：low 被放回队列、high 占槽
    assert await sched.enqueue("high", "high", 9, False, "u") == "running"
    assert set(sched._running) == {"high"} and sched._queue.qsize() == 1

    # 🔴 同一个已在运行的 task_id：沿用 "running"（调用方语义不变），且**不得**再排一份
    assert await sched.enqueue("high", "high", 9, False, "u") == "running"
    assert sched._queue.qsize() == 1, "重复入队不得再排一份"
    assert set(sched._queued_ids) == {"low"}, "影子集合只该有被抢占的 low"
    assert len(sched._running) == 1, "槽位不得重复占"


async def test_duplicate_enqueue_of_queued_task_is_ignored(monkeypatch):
    """已在队列里的 task_id 再次入队 ⇒ 仍答 "queued"，但只排一份。"""
    monkeypatch.setattr("octoever.schedule.engine.get_schedule_store", lambda tid: _EmptyScheduleStore())
    monkeypatch.setattr("octoever.config.settings.max_concurrent_tasks", 1)

    sched = ScheduleEngine("t_dup_queue")
    assert await sched.enqueue("low", "low", 1, False, "u") == "running"
    assert await sched.enqueue("high", "high", 9, False, "u") == "running"   # 抢占 low
    assert await sched.enqueue("mid", "mid", 5, False, "u") == "queued"      # 5 <= 9 ⇒ 不抢占
    assert sched._queued_ids == {"low", "mid"}

    assert await sched.enqueue("mid", "mid", 5, False, "u") == "queued"
    assert sched._queue.qsize() == 2, "重复入队不得再排一份"
    assert sched._queued_ids == _queued_ids_in_heap(sched), "影子集合与真实队列必须一致"


async def test_preempted_task_stays_visible_to_dedup(monkeypatch):
    """被抢占放回队列的任务必须登记影子（漏一处 ⇒ 该 task_id 可被重复排队）。"""
    monkeypatch.setattr("octoever.schedule.engine.get_schedule_store", lambda tid: _EmptyScheduleStore())
    monkeypatch.setattr("octoever.config.settings.max_concurrent_tasks", 1)

    sched = ScheduleEngine("t_preempt")
    assert await sched.enqueue("low", "low", 1, False, "u") == "running"
    assert await sched.enqueue("high", "high", 9, False, "u") == "running"   # 抢占：low 放回队列
    assert set(sched._queued_ids) == {"low"}, "被抢占的任务丢了影子 ⇒ 它还能再排一份"

    # 同一个 low 再入队：应被影子挡住（否则队列里会出现两份 low）
    assert await sched.enqueue("low", "low", 1, False, "u") == "queued"
    assert sched._queue.qsize() == 1
    assert sched._queued_ids == _queued_ids_in_heap(sched)


async def test_shadow_matches_real_queue_through_per_user_drain(monkeypatch):
    """per-user 让路会把整个队列抽干再放回 ⇒ 影子必须跟着一起收放（不能漂移）。"""
    monkeypatch.setattr("octoever.schedule.engine.get_schedule_store",
                        lambda tid: _GlobalLimitStore(max_concurrent=3, per_user_max=1))
    monkeypatch.setattr("octoever.config.settings.max_concurrent_tasks", 2)

    sched = ScheduleEngine("t_drain")
    executed: list[str] = []
    sched.set_executor(lambda tid: _run_like(executed, sched, tid))

    # 占满 3 个槽（策略上限 3 > settings 的 2，才能同时满足「可接受」与「达单用户上限」）
    assert await sched.enqueue("u1a", "u1a", 5, False, "u1") == "running"
    assert await sched.enqueue("u9a", "u9a", 5, False, "u9") == "running"
    assert await sched.enqueue("u9b", "u9b", 5, False, "u9") == "running"
    # 槽满 ⇒ 这两个只能排队；u1 的低优先级保证它每次都被先弹出（触发让路分支）
    assert await sched.enqueue("u1b", "u1b", 5, False, "u1") == "queued"
    assert await sched.enqueue("u2a", "u2a", 1, False, "u2") == "queued"
    # 腾一个槽出来：让路分支要求 len(_running) >= settings.max_concurrent_tasks
    sched.task_done("u9b")

    sched.start()
    try:
        for _ in range(120):
            assert sched._queued_ids == _queued_ids_in_heap(sched), "影子集合与真实队列漂移"
            await asyncio.sleep(0.01)
    finally:
        sched.stop()

    # 让路分支确实跑过：队列没被消费（u1b 每次都被放回、u2a 让给他人）
    assert sched._queue.qsize() == 2, f"队列应原样保留，实得 {sched._queue.qsize()}"
    assert sched._queued_ids == _queued_ids_in_heap(sched)
    assert executed == [], "u1 已到单用户上限 ⇒ 不得派发"


async def test_no_shadow_drift_after_burst(monkeypatch):
    """整轮 burst 跑完后影子集合必须清空（出队不销登记 ⇒ 该 task_id 永远排不进去）。"""
    monkeypatch.setattr("octoever.schedule.engine.get_schedule_store", lambda tid: _EmptyScheduleStore())
    monkeypatch.setattr("octoever.config.settings.max_concurrent_tasks", 2)

    sched = ScheduleEngine("t_shadow")
    executed: list[str] = []
    sched.set_executor(lambda tid: _run_like(executed, sched, tid))
    sched.start()
    try:
        await asyncio.gather(*[_run_like(executed, sched, f"t{i}") for i in range(4)])
        settled = await _settle(sched, executed, expected=4)
    finally:
        sched.stop()

    assert settled, f"3s 内未完成：executed={executed} queue={sched._queue.qsize()}"
    assert sorted(executed) == ["t0", "t1", "t2", "t3"], "每个 task_id 只该执行一次"
    assert sched._queued_ids == set(), "跑完后影子集合必须清空"
    assert sched._queued_ids == _queued_ids_in_heap(sched)


def test_queue_shadow_only_touched_by_helpers():
    """结构闸：`_queue` 的读写只允许出现在两个助手内（任何一处裸读写都会让影子漂移）。"""
    import ast
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "src" / "octoever" / "schedule" / "engine.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))

    owners: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for sub in ast.walk(node):
            if (isinstance(sub, ast.Call)
                    and isinstance(sub.func, ast.Attribute)
                    and sub.func.attr in ("put", "get_nowait")
                    and isinstance(sub.func.value, ast.Attribute)
                    and sub.func.value.attr == "_queue"):
                owners.add(node.name)

    assert owners == {"_put_item", "_get_item_nowait"}, (
        f"这些函数绕过了队列助手、会让影子集合漂移：{sorted(owners)}")

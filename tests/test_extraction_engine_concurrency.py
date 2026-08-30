"""
提取引擎并发去重测试 —— 同一任务并发 run_task 只执行一次。

回归背景：去重只靠 run_task 入口的进程内 status 检查，而写 "running" 状态发生在
_count_source / _read_source 等 IO 之后；两个调用方（如两个 SSE 订阅同一 pending 任务，
或 SSE + resume）可同时通过检查、都执行 _execute → 每条 LLM 调两遍（双倍成本）。
"""

import asyncio
import types

from octoever.extraction.engine import ExtractionEngine, _RUNNING_TASKS, _TaskControl
from octoever.extraction.store import ExtractionTask, get_extraction_store


class _FakeSched:
    """最小 ScheduleEngine 替身：enqueue 恒返回 running，槽位记录可查。"""

    def __init__(self):
        self._executor = None
        self._queue = types.SimpleNamespace(qsize=lambda: 0)
        self._running: dict = {}

    def set_executor(self, fn):
        self._executor = fn

    async def enqueue(self, task_id, *args, **kwargs):
        self._running[task_id] = types.SimpleNamespace(degraded=False)
        return "running"

    def task_done(self, task_id):
        self._running.pop(task_id, None)

    def register_sem(self, *args, **kwargs):
        pass


async def _noop_async(*args, **kwargs):
    return None


def _patch_schedule(monkeypatch, fake: _FakeSched):
    """把 run_task/_execute 内的 get_schedule_engine 指向假调度器。"""

    async def _fake_get_schedule_engine(_tenant_id, _fake=fake):
        return _fake

    monkeypatch.setattr("octoever.schedule.engine.get_schedule_engine", _fake_get_schedule_engine)
    # run_task/_execute 内部用局部 `from ..schedule.engine import get_schedule_engine` 取用，
    # 会命中上面 patch 后的模块属性；同时屏蔽执行末端的异步告警/审核钩子，避免碰真实 DB。
    monkeypatch.setattr("octoever.extraction.engine._trigger_review", _noop_async)
    monkeypatch.setattr("octoever.alerts.trigger.check_and_trigger", _noop_async)


def _arm_in_memory_store(monkeypatch, store):
    """把 ExtractionStore 变成纯内存 store，并注入任务。

    原因：SQLite meta 库的 DateTime 列只收 datetime，而 engine/store 全程用 _now() 字符串
    （create_task 的 created_at、_execute 的 started_at/finished_at、append_result 的 created_at
    都是字符串），真实落库路径在测试库上必然 TypeError。本测试只验证并发去重逻辑，
    不验证持久化，故将落库面全部抹平、任务直接注入 _tasks 内存表。
    """
    store._ensure_loaded()  # 先完成首次 DB 加载，避免后续 _load 覆盖注入

    def _update_task(task_id, data):
        t = store._tasks.get(task_id)
        if t is None:
            return None
        for k, v in data.items():
            if hasattr(t, k) and not k.startswith("_"):
                setattr(t, k, v)
        return t

    monkeypatch.setattr(store, "update_task", _update_task)
    monkeypatch.setattr(store, "append_result", lambda task_id, result: None)
    monkeypatch.setattr(store, "save_results", lambda task_id, results: None)
    # ④-4 DB 乐观锁：进程内去重测试聚焦 in-process 语义，认领桩恒成功
    #（跨进程锁在 test_db_optimistic_lock_* 用真实 DB 路径单独验证）
    monkeypatch.setattr(store, "claim_task", lambda task_id, started_at="": True)

    def _inject(task):
        store._tasks[task.id] = task
        return task

    return _inject


async def test_concurrent_run_task_dedup(monkeypatch):
    """两个并发 run_task 对同一任务只执行一次（回归：此前每条 LLM 调两遍）。"""
    _RUNNING_TASKS.clear()
    tenant = "t_dedup"

    fake = _FakeSched()
    _patch_schedule(monkeypatch, fake)

    store = get_extraction_store(tenant)
    inject = _arm_in_memory_store(monkeypatch, store)
    task = inject(ExtractionTask(
        id="task-dedup",
        name="并发去重测试",
        source={"type": "db_field", "table_name": "users", "field_name": "name"},
        exec_settings={"concurrency": 2, "save_to_db": False},
        created_by="alice",
    ))

    engine = ExtractionEngine(tenant)
    extract_calls: list[int] = []

    async def _slow_count(_task_obj):
        # 拉大入口 status 检查与实际写 "running" 之间的竞态窗口（模拟真实慢计数）
        await asyncio.sleep(0.05)
        return 1

    async def _read_source(_task_obj):
        return [{"content": "hello world", "ref": "#1"}]

    async def _extract_one(*args, **kwargs):
        extract_calls.append(1)
        return {
            "status": "success",
            "extracted": {"name": "hello"},
            "duration_ms": 1.0,
            "model_name": "stub",
            "error": "",
        }

    engine._count_source = _slow_count
    engine._read_source = _read_source
    engine._extract_one = _extract_one

    # 两个调用方同时触发同一任务（两个 SSE 订阅 / SSE+resume）
    await asyncio.gather(engine.run_task(task.id), engine.run_task(task.id))

    assert len(extract_calls) == 1, f"同一任务应只执行一次，实际调用了 {len(extract_calls)} 次"
    assert store.get_task(task.id).status == "completed"
    assert task.id not in _RUNNING_TASKS.get(tenant, {}), "执行完毕后认领必须注销"
    assert not fake._running, "执行完毕后槽位必须全部归还"


async def test_retry_failed_skips_when_running(monkeypatch):
    """任务运行中时 retry_failed 应跳过，不与执行中 pass 并发重试失败项。

    为使守卫「可证伪」：种入 failure_items + get_results 返回失败行，若没有运行中守卫，
    retry_failed 必然会走到 _extract_one；守卫生效则 n==0 且 _extract_one 不被调用。
    """
    _RUNNING_TASKS.clear()
    tenant = "t_retry"

    _patch_schedule(monkeypatch, _FakeSched())

    store = get_extraction_store(tenant)
    inject = _arm_in_memory_store(monkeypatch, store)
    task = inject(ExtractionTask(
        id="task-retry",
        name="重试守卫测试",
        source={"type": "db_field", "table_name": "users", "field_name": "name"},
        exec_settings={"concurrency": 1, "save_to_db": False},
        created_by="alice",
    ))
    task.failure_items = [{"index": 0, "source_ref": "#1", "error": "解析失败"}]
    # 种一条失败结果：若无运行中守卫，这里能支撑 _extract_one 被调用
    monkeypatch.setattr(store, "get_results", lambda task_id, status="", offset=0, limit=50: [{
        "id": "r1", "index": 0, "source_ref": "#1",
        "source_content": "hello", "status": "failed", "error": "解析失败",
    }])

    engine = ExtractionEngine(tenant)
    extract_calls: list[int] = []

    async def _extract_one(*args, **kwargs):
        extract_calls.append(1)
        return {"status": "success", "extracted": {}, "duration_ms": 1.0, "model_name": "stub"}

    engine._extract_one = _extract_one

    # 模拟任务正在运行：直接登记认领
    _RUNNING_TASKS.setdefault(tenant, {})[task.id] = _TaskControl()

    n = await engine.retry_failed(task.id)
    assert n == 0, "运行中的任务不应重试失败项"
    assert not extract_calls, "运行中不应触发任何 LLM 提取调用"

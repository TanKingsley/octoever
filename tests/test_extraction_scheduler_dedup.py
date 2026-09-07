"""extraction 定时调度器 B1 多副本去重回归。

背景：旧 _tick/_catch_up 无分布式锁——多 worker/--scale 下同租户多实例调度器同分钟各自
create_task 双建任务行（连带邮件/成本告警/备份各双发一份）。修复 = 镜像 crawl scheduler：
GET_LOCK 包住整轮 tick（串行化重叠 tick）+ schedule_history 同分钟标记兜底（防实例相位
漂移造成的「同分钟非重叠」二次建行）。

本测试不依赖 meta 库：用假 store/engine 直接替换 scheduler 实例属性（绕过 __init__ 的
单例 store），冻结时钟到固定分钟，模拟「两实例共享同一存储先后各 tick 一次」。
schedule_history 字段只有本调度器写入（见 store 模型注释），可放心当去重键。
"""

from __future__ import annotations

import asyncio
import time as _real_time

from octoever.extraction.scheduler import ExtractionScheduler

# 冻结时钟（秒级）：所有 _FrozenTime 实例共享此列表，测试可改写以模拟跨分钟。
_FROZEN = [_real_time.mktime((2026, 9, 7, 8, 0, 0, 0, 0, -1))]  # 周一 08:00


class _FrozenTime:
    """固定秒级时间替身：time/localtime/strftime 都从 _FROZEN[0] 推导，保证两次 tick 同分钟。"""

    def time(self) -> float:
        return _FROZEN[0]

    def localtime(self, ts=None):
        return _real_time.localtime(ts if ts is not None else _FROZEN[0])

    def strftime(self, fmt, t=None):
        return _real_time.strftime(fmt, t if t is not None else _real_time.localtime(_FROZEN[0]))


class _FakeStore:
    """最小 store 替身：任务行共享同一可变对象，list_tasks 读到的是更新后的历史。"""

    def __init__(self):
        self.tasks: list = []
        self.created: list[str] = []

    def list_tasks(self, limit=9999):
        return list(self.tasks)

    def create_task(self, new_task):
        new_task.id = f"child_{len(self.created) + 1}"
        self.created.append(new_task.id)
        return new_task

    def update_task(self, task_id, payload):
        for t in self.tasks:
            if getattr(t, "id", None) == task_id:
                for k, v in payload.items():
                    setattr(t, k, v)
                return


class _FakeEngine:
    """最小引擎替身：记录被派发的 run_task id。"""

    def __init__(self):
        self.ran: list[str] = []

    async def run_task(self, task_id):
        self.ran.append(task_id)

    async def cancel_task(self, task_id):
        return None


def _scheduler(store, engine) -> ExtractionScheduler:
    """绕过 __init__ 的单例 store/engine，直接拼一个调度器实例。"""
    s = ExtractionScheduler.__new__(ExtractionScheduler)
    s._tenant_id = "default"
    s._store = store
    s._engine = engine
    return s


def _scheduled_parent():
    """每分钟到点的定时父任务（cron `* * * * *`，重叠保护 skip）。"""
    from octoever.extraction.store import ExtractionTask

    return ExtractionTask(
        id="parent-1",
        name="每分钟导入",
        config_id="c1",
        model_id="m1",
        source={"type": "text"},
        exec_settings={
            "schedule_type": "cron",
            "schedule_cron": "* * * * *",
            "schedule_enabled": True,
            "schedule_overlap": "skip",
        },
        status="idle",
        created_by="tester",
        schedule_history=[],
    )


async def _run_tick(s) -> None:
    await s._tick()
    await asyncio.sleep(0)  # 让 create_task 派发的 run_task 跑完，避免挂起任务告警


def _freeze(monkeypatch, ts: float) -> None:
    import octoever.extraction.scheduler as mod

    _FROZEN[0] = ts
    monkeypatch.setattr(mod, "_time", _FrozenTime())


def test_two_instances_same_minute_create_single_row(monkeypatch):
    """同分钟两实例先后各 tick 一次 → 只建一行（schedule_history 同分钟标记兜底）。"""
    _freeze(monkeypatch, _real_time.mktime((2026, 9, 7, 8, 0, 0, 0, 0, -1)))
    store = _FakeStore()
    engine = _FakeEngine()
    parent = _scheduled_parent()
    store.tasks.append(parent)

    s1 = _scheduler(store, engine)
    s2 = _scheduler(store, engine)  # 第二实例：独立调度器对象，共享同一存储

    asyncio.run(_run_tick(s1))
    asyncio.run(_run_tick(s2))  # 旧实现：这里会再建一行 → 双发

    assert len(store.created) == 1  # 修复后：同分钟只触发一次
    assert len(engine.ran) == 1
    assert parent.schedule_history[-1]["time"].endswith("08:00")


def test_same_task_next_minute_triggers_again(monkeypatch):
    """跨分钟后应再次触发——去重键是「分钟」，不是永久抑制。"""
    _freeze(monkeypatch, _real_time.mktime((2026, 9, 7, 8, 0, 0, 0, 0, -1)))
    store = _FakeStore()
    engine = _FakeEngine()
    store.tasks.append(_scheduled_parent())

    s1 = _scheduler(store, engine)
    asyncio.run(_run_tick(s1))
    assert len(store.created) == 1  # 08:00 触发

    # 时钟拨到下一分钟 → 再触发一次
    _FROZEN[0] = _real_time.mktime((2026, 9, 7, 8, 1, 0, 0, 0, -1))
    s2 = _scheduler(store, engine)
    asyncio.run(_run_tick(s2))

    assert len(store.created) == 2  # 08:01 再次触发
    assert len(engine.ran) == 2

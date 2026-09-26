"""C 批 #4：`GET /tasks/{id}/progress` 改成**纯只读**（打开详情页不再隐式续跑）。

### 这一批修的是什么

`build_sse_event_stream` 此前对 `pending|paused` 两条状态都会
`asyncio.create_task(engine.run_task(..., origin="resume"))`
—— 也就是说**看进度这个动作会改状态**。真缺陷是 `paused`：它只由显式暂停端点写入
（没有任何崩溃恢复把它当载体），于是「点开一个已暂停的任务」= **静默解除暂停**。
本批把续跑**显式化**：`GET` 只轮询；前端在 `status === "pending"` 时先 `POST /resume`
再连流；`paused` 交还用户（UI 本来就有「继续」按钮）。

### ⚠️ 为什么必须同时有前端源级断言

后端改对了、前端却没补 `/resume` ⇒ 排队中的任务打开详情页永远停在「排队中」。
反过来前端补了、后端没改 ⇒ 行为照旧（只是多发一次 POST）。
两侧任意一侧单独看都「像是对的」⇒ 用例要两边都钉住。

### 每条用例的变异说明写在 docstring 里 —— 本仓铁律：**没红的用例是空用例**
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from octoever.api._shared import build_sse_event_stream

_REPO = Path(__file__).resolve().parents[1]


# ═══════════════════════════════════════════════════════════
#  脚手架
# ═══════════════════════════════════════════════════════════

class _Task:
    """够 `build_sse_event_stream` 读的最小任务对象。"""

    def __init__(self, status: str, total: int = 10, success: int = 3, failed: int = 1, pct: float = 40):
        self.status = status
        self.total_count = total
        self.success_count = success
        self.failed_count = failed
        self.progress_pct = pct


class _SeqStore:
    """按序列吐状态；**最后一个会一直重复**（否则无限轮询会先 IndexError 再失败）。"""

    def __init__(self, *statuses: str):
        self._s = list(statuses)
        self.reads = 0

    def get_task(self, task_id: str):
        self.reads += 1
        if len(self._s) > 1:
            return _Task(self._s.pop(0))
        return _Task(self._s[0])


class _MissingStore:
    def get_task(self, task_id: str):
        return None


@pytest.fixture
def fast_sleep(monkeypatch):
    """把 `_shared` 的 1 秒轮询 sleep 换成不等待的空协程（真实 asyncio 不受影响）。

    ⚠️ 同时提供 `create_task`（指向真货）：变异把 `create_task(run_task(...))` 加回来时，
    要让它**真被调度**、从而被 `AsyncMock.run_task` 记到，而不是抛 AttributeError
    —— 否则「红」是脚手架导致的，不是被测语义导致的。
    """
    import asyncio as _real_asyncio

    class _FakeAsync:
        @staticmethod
        async def sleep(_s):
            return None

        create_task = staticmethod(_real_asyncio.create_task)

    monkeypatch.setattr("octoever.api._shared.asyncio", _FakeAsync)


async def _drain(gen, limit: int = 8) -> list[str]:
    """把事件流读到自然结束（或上限），返回原始 `data:` 行。"""
    out: list[str] = []
    async for ev in gen:
        out.append(ev)
        if len(out) >= limit:
            break
    await gen.aclose()
    return out


def _engine():
    return SimpleNamespace(run_task=AsyncMock())


# ═══════════════════════════════════════════════════════════
#  后端：非终态一律只读轮询
# ═══════════════════════════════════════════════════════════

async def test_pending_task_is_polled_not_resumed(fast_sleep):
    """排队中（pending）：只轮询、**绝不** run_task。任务随后自己跑完 ⇒ 收到 done。

    变异：把 `asyncio.create_task(engine.run_task(task_id, origin="resume"))` 加回
    pending 分支 ⇒ `run_task.call_count == 0` 断言红。
    """
    store, engine = _SeqStore("pending", "pending", "completed"), _engine()
    events = await _drain(build_sse_event_stream(store, "t1", engine))

    assert engine.run_task.call_count == 0, "打开进度流不得续跑任务"
    assert '"stage": "progress"' in events[0], f"排队的任务要先给人看进度：{events}"
    assert '"completed": 4' in events[0] and '"total": 10' in events[0], events[0]
    assert '"stage": "done"' in events[-1] and '"status": "completed"' in events[-1], events[-1]


async def test_paused_task_is_polled_not_resumed(fast_sleep):
    """🔴 头号回归：已暂停的任务被点开时**不得**静默解除暂停。

    变异：让 `paused` 走续跑分支（旧行为）⇒ `run_task.call_count == 0` 断言红。
    """
    store, engine = _SeqStore("paused", "paused", "cancelled"), _engine()
    events = await _drain(build_sse_event_stream(store, "t1", engine))

    assert engine.run_task.call_count == 0, "暂停是用户主动的，点开进度不得替他恢复"
    assert '"stage": "progress"' in events[0], events[0]
    assert '"stage": "done"' in events[-1] and '"status": "cancelled"' in events[-1], events[-1]


async def test_running_task_polls_progress(fast_sleep):
    """运行中：只轮询（口径不变），数字来自每次重读的 store。

    ⚠️ 首次 `get_task` 是开流前的顶层判定、也会消耗一个状态 ⇒ 序列要写两遍 running。
    """
    store, engine = _SeqStore("running", "running", "completed"), _engine()
    events = await _drain(build_sse_event_stream(store, "t1", engine))

    assert engine.run_task.call_count == 0
    assert '"stage": "progress"' in events[0] and '"stage": "done"' in events[1], events
    assert store.reads >= 3, "运行中必须反复重读状态（不是读一次就报完）"


async def test_terminal_task_closes_immediately(fast_sleep):
    """终态：一条 done 就收流，既不轮询也不续跑（口径不变）。"""
    store, engine = _SeqStore("completed"), _engine()
    events = await _drain(build_sse_event_stream(store, "t1", engine))

    assert len(events) == 1 and '"stage": "done"' in events[0], events
    assert '"success": 3' in events[0] and '"failed": 1' in events[0], events[0]
    assert engine.run_task.call_count == 0 and store.reads == 1


async def test_missing_task_reports_error(fast_sleep):
    """任务不存在：一条 error 收流（文案取自调用方传入的 `missing_msg`）。

    ⚠️ 这条分支用的是不带 `ensure_ascii=False` 的 `json.dumps` ⇒ 中文在线上是
    `\\uXXXX` 转义（前端 JSON.parse 后照常还原）。断言按转义后的串比，别拿明文比。
    """
    engine = _engine()
    events = await _drain(build_sse_event_stream(_MissingStore(), "t1", engine, missing_msg="任务链不存在"))

    assert len(events) == 1 and '"stage": "error"' in events[0], events
    assert json.dumps("任务链不存在") in events[0], events[0]
    assert engine.run_task.call_count == 0


def test_shared_stream_module_has_no_write_side_effect():
    """结构闸：`_shared.py` 的**可执行行**里不得出现 `run_task` / `create_task`。

    （注释里当然会提到这两个名字 —— 那正是本批修复的说明文字，所以先剥注释行。）
    这条与上面几条是同一次变异的两面（把 create_task 加回去 ⇒ 两边同时红），
    留在这里是为了让「以后有人又加一条隐式续跑」在第一眼就被挡下。
    """
    src = (_REPO / "src" / "octoever" / "api" / "_shared.py").read_text(encoding="utf-8")
    code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
    assert "run_task(" not in code, "GET 进度流里不许出现 run_task"
    assert "create_task(" not in code, "GET 进度流里不许 fire-and-forget 任何东西"


# ═══════════════════════════════════════════════════════════
#  前端：pending 必须**先显式续跑**再连流
# ═══════════════════════════════════════════════════════════

def _line_with(path: Path, needle: str) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        if needle in line:
            return line
    raise AssertionError(f"{path.name} 里找不到含 {needle!r} 的行")


def test_tasks_view_resumes_pending_before_connecting_sse():
    """提取任务列表：`openDetail` 必须先 `resumeIfQueued` 再 `connectSSE`。

    变异：把 `await resumeIfQueued(id)` 挪到 `connectSSE(id)` 之后 ⇒ 顺序断言红；
    去掉调用 ⇒ 「行里没有它」AssertionError 红。
    """
    path = _REPO / "frontend-extraction" / "src" / "views" / "TasksView.vue"
    line = _line_with(path, "async function openDetail(")

    assert "resumeIfQueued(id)" in line, "openDetail 必须显式续跑排队的任务"
    assert line.index("resumeIfQueued(id)") < line.index("connectSSE(id)"), \
        "必须先续跑再连流（反了就还是会停在「排队中」）"

    helper = _line_with(path, "async function resumeIfQueued(")
    assert "status!=='pending'" in helper, "只有 pending 才自动续跑"
    assert "/resume" in helper, "续跑走 POST /resume（唯一的续跑入口）"
    assert "paused" not in helper, "🔴 paused 不得自动续跑 —— 那是用户主动暂停的"


def test_dag_view_resumes_pending_before_connecting_sse():
    """任务链：`openTaskDetail` 同样先续跑再连流，且**不复用** `chainCtrl`（会递归）。

    变异：把续跑挪到 `connectChainSSE` 之后 ⇒ 顺序断言红。
    """
    path = _REPO / "frontend-extraction" / "src" / "views" / "DagView.vue"
    src = path.read_text(encoding="utf-8")
    start = src.index("async function openTaskDetail(")
    body = src[start:src.index("function closeDetail(", start)]

    assert "status==='pending'" in body, "只有 pending 才自动续跑"
    assert "'/resume'" in body, "续跑走 POST /chains/{id}/resume"
    assert body.index("'/resume'") < body.index("connectChainSSE(id)"), "必须先续跑再连流"
    assert "chainCtrl" not in body, \
        "⛔ 别复用 chainCtrl：它成功后会回调 openTaskDetail ⇒ 任务仍在排队时无限递归"

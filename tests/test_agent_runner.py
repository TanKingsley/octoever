"""阶段 2 的后台执行体（`agent/runner.py`）—— 登记 / 心跳 / 终态 / 启动对账 / 排干。

这个文件守四件事，**彼此不重叠**：

1. **执行期间装着暂停信号、跑完解绑**（与 `agent/control.py` 的引用共享是同一件事的
   两端：装错了，步骤 4 的暂停**永不生效**；不解绑，信号会串到下一个任务）。
2. **降级路径不许丢答案**：任务行建不出来（缺表 / DB 抖）时照常跑完并回 `done`。
3. **挂起/终止的终局不是 `done`**：落 `paused`/`failed` + 发 `paused` 阶段，
   且**不丢已生成的部分答案**。
4. 🔴 **启动对账的判据是「或」不是「与」**（本批写代码时改了计划稿的地方，见
   `runner.reconcile_on_startup` docstring）：`租约空` 或 `心跳老` 各自都足够。
   写成「与」会让**正常关机后快速重启**（宽限期内）的残留行永远收敛不掉。

🔴 每条标了「变异」的用例都做过变异验证 —— 本仓铁律：**没红的用例是空用例**。
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest

from octoever.agent import control, runner
from octoever.agent.registry import ToolCtx, ToolSpec
from octoever.agent.runner import (
    INSTANCE_ID,
    Job,
    drain_agent_tasks,
    lease_name,
    reconcile_on_startup,
    start_task,
)
from octoever.agent.task_store import (
    CONTROL_PAUSE,
    CONTROL_STOP,
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_PAUSED,
    STATUS_RUNNING,
    AgentTaskStore,
)

TENANT = "default"


@pytest.fixture(autouse=True)
def _clean_process_state():
    """进程内登记与心跳引用都是**模块级全局** —— 用例之间必须互不串味。"""
    tasks, beats = dict(runner._TASKS), set(runner._HEARTBEATS)
    runner._TASKS.clear()
    try:
        yield
    finally:
        runner._TASKS.clear()
        runner._TASKS.update(tasks)
        runner._HEARTBEATS.clear()
        runner._HEARTBEATS.update(beats)


def _store(user: str = "alice") -> AgentTaskStore:
    return AgentTaskStore(TENANT, user)


def _task(user: str = "alice", *, conversation: str = "c00000000001",
          owner: str = "ghost") -> tuple[AgentTaskStore, str]:
    st = _store(user)
    return st, st.create(conversation, "问句", owner=owner)


def _job(store: AgentTaskStore | None = None, user: str = "alice",
         conversation_id: str = "c00000000001", **kw) -> Job:
    """最小 `Job`：`conv_store`/`request` 留空 ⇒ 跳过落轮次与审计（它们各自有用例）。"""
    return Job(store=store or _store(user), conversation_id=conversation_id,
               question="问句", ctx=ToolCtx(tenant_id=TENANT, username=user), **kw)


def _out(**kw) -> dict:
    base = {"answer": "答", "agent_trace": [], "tools_available": ["sql_query"],
            "note": "", "unfinished": "", "iters": 1, "elapsed_ms": 3, "max_iters": 5,
            # 🔴 `total_timeout_ms` 刻意取一个**与 `settings.agent_total_timeout`
            # (300s) 不同**的值：相同的话，"读侧回落 settings"与"读侧用落库值"
            # 会得出同一个数 ⇒ 那条用例是空用例（假绿陷阱）。
            # ⚠️ 这个值被迫改过一次：原本是 300_000，正好等于 2026-09-28 抬上去的
            # 新默认 ⇒ 又变成空用例。以后调那个默认值时，**先回来看一眼这里**。
            "total_timeout_ms": 270_000,
            # 🆕 每轮模型正文。这里给一条**非空**的：`done` 帧与 `append_turn`
            # 都读它，空列表的话"读到了"与"读了个空"长得一样。
            "rounds": [{"iter": 0, "text": "先查知识库"}],
            # 🆕 批 13 每一轮用的技能版本。**同样必须非空**，理由与 `rounds` 逐字相同；
            # 而且这个值是判"`runner` 有没有把它传下去"的**唯一**信号 —— 不传的话
            # `out.get(...)` 得 `None`，与"本来就没有"长得一样（见那条用例的变异）。
            "skill_versions": {"data_qa": "1.2.0"}}
    base.update(kw)
    return base


#: 给「真跑一次执行体」的用例用的最小工具集 —— 存在的唯一理由是
#: **别让循环因为「一个工具都没有」而提前返回**（那样它就永远走不到 K0，
#: 那条用例会因为"什么都没发生"而假绿）。
_DUMMY_SPEC = ToolSpec(name="noop", description="", input_schema={}, readonly=True,
                       handler=lambda *a, **kw: "")


class _DummyLLM:
    """够 `run_agent` 装配用即可 —— K0 在**第一次模型调用之前**就抛了，它不会被调到。"""

    model_name = "dummy"

    def bind_tools(self, tools):
        return self

    async def astream(self, messages, **kw):   # pragma: no cover —— 见 docstring
        if False:
            yield None


def _fake_llm(monkeypatch, *, gate: asyncio.Event | None = None, **result) -> list[int]:
    """把 `run_agent` 换掉，返回调用计数器（列表当可变单元格用）。"""
    calls: list[int] = []

    # ⚠️ 形参表必须与 `run_agent` 的**真实签名**同步（含 `resume_from` /
    # `await_outcome`）：签名漂了不会静默通过，会当场 `TypeError`
    # （加 `resume_from` 时红过一次，加 `await_outcome` 时又红了一次 ——
    #  两次都说明「签名变了而假实现没跟上」不会被静默吞掉）。
    async def _fake(question, ctx, *, history=None, on_event=None,
                 store=None, task_id="", resume_from=None,
                 await_outcome=None):
        calls.append(1)
        if gate is not None:
            await gate.wait()
        return _out(**result)

    monkeypatch.setattr(runner, "run_agent", _fake)
    return calls


# ═══════════════════════════════════════════════════════════
# 1. 信号与心跳的装 / 解
# ═══════════════════════════════════════════════════════════

async def test_start_task_binds_the_pause_signal_while_it_runs(monkeypatch):
    """🔴 执行期间必须装着暂停信号 —— 步骤 4 的 `pause_hit()` 全靠这次 `bind`。

    变异：去掉 `control.bind(signal)` ⇒ 执行期间读不到信号 ⇒ 变红
    （线上形态：暂停**永不生效**，且没有任何报错）。
    """
    seen: list[control.PauseSignal | None] = []

    async def _fake(question, ctx, *, history=None, on_event=None,
                 store=None, task_id="", resume_from=None,
                 await_outcome=None):
        seen.append(control.current())
        return _out()

    monkeypatch.setattr(runner, "run_agent", _fake)

    tid = await start_task(_job(), lambda _e: None)

    assert tid, "正常路径应当建出任务行"
    assert seen == [seen[0]] and seen[0] is not None, (
        "执行期间上下文里没有暂停信号 —— `bind` 漏了，暂停会静默失效")
    assert control.pause_hit() is False


async def test_the_bound_signal_is_the_very_object_the_terminal_path_reads(monkeypatch):
    """🔴 **本批最危险的一处静默失效**：`bind` 装进 contextvar 的那个对象，
    必须与 `_emit_terminal` 本地拿到的 `signal` 是**同一个**。

    为什么光断言「装了个非 None 的信号」不够（本条的存在理由）：步骤 4 的循环里
    翻标记走的是 `control.current().hit = True`（contextvar 那一路），而终局判定
    读的是 `start_task` 的**局部变量**。两处**长得都对**，只要对象不是同一个，
    暂停就会落成 `completed` —— 界面显示「答完了」，而真相是任务被停住了、
    可以恢复。这种失效**不报任何错**，只有把身份钉死才拦得住。

    变异：`control.bind(signal)` → `control.bind(control.new_signal())` ⇒ 变红
    （只断言「非 None」的写法在这个变异下**仍然是绿的** —— 那才是空用例）。
    """
    events: list[dict] = []

    async def _fake(question, ctx, *, history=None, on_event=None,
                 store=None, task_id="", resume_from=None,
                 await_outcome=None):
        # 模拟循环里的检查点：从 contextvar 取信号并翻标记
        control.current().hit = True
        return _out()

    monkeypatch.setattr(runner, "run_agent", _fake)

    await start_task(_job(), events.append)

    # 🆕 `start_task` 现在会先发一帧 `task`（把 id 交给前端，见 `runner.STAGE_TASK`）。
    # 🔴 这里断言的是**终止帧恰好一个、且是 `paused`** —— 首帧与这条判据无关，
    # 但**不能**顺手改成 `events[-1] == paused`：那样「多出第二个终止帧」
    # （客户端会挂在永不结束的流上）就漏过去了。
    assert [e["stage"] for e in events if e["stage"] != runner.STAGE_TASK] == [runner.STAGE_PAUSED], (
        "循环翻的是 contextvar 里那个对象，而终局读的是局部变量 —— "
        "两者不是同一个 ⇒ 暂停被落成了 `done`")
    assert events[-1]["task_status"] == STATUS_PAUSED


async def test_start_task_restores_the_outer_signal_afterwards(monkeypatch):
    """跑完必须**还原**而不是清空 —— 执行体可能套在另一层信号之内。

    变异：`finally` 里去掉 `control.unbind(token)` ⇒ 断言读到 None ⇒ 变红
    （线上形态：信号泄漏到后续任务，一个任务的暂停标记影响另一个）。
    """
    outer = control.new_signal()
    token = control.bind(outer)
    _fake_llm(monkeypatch)
    try:
        await start_task(_job(), lambda _e: None)
        assert control.current() is outer
    finally:
        control.unbind(token)


async def test_heartbeat_ticks_while_the_task_runs(monkeypatch):
    """🔴 心跳要**独立于工具调用**地跳 —— 长工具调用期间它才最有价值。

    变异：去掉 `asyncio.create_task(_heartbeat_loop(...))` ⇒ 一次都没跳 ⇒ 变红
    （线上形态：任务在跑但看起来「从未心跳」，重启对账会把它判死）。
    """
    monkeypatch.setattr(runner, "heartbeat_interval_seconds", lambda: 0.01)
    gate = asyncio.Event()
    _fake_llm(monkeypatch, gate=gate)
    ticks: list[str] = []
    monkeypatch.setattr(AgentTaskStore, "touch_heartbeat",
                        lambda self, tid: (ticks.append(tid), True)[1])

    task = asyncio.create_task(start_task(_job(), lambda _e: None))
    try:
        for _ in range(50):
            await asyncio.sleep(0.01)
            if ticks:
                break
        assert ticks, "执行期间心跳一次都没跳"
    finally:
        gate.set()
        await task


async def test_heartbeat_stops_when_the_task_ends(monkeypatch):
    """跑完必须停跳：否则每个已结束的任务都在后台无限写 DB。

    变异：`finally` 里去掉 `hb.cancel()` ⇒ 计数继续涨 ⇒ 变红。
    """
    monkeypatch.setattr(runner, "heartbeat_interval_seconds", lambda: 0.01)
    _fake_llm(monkeypatch)
    ticks: list[str] = []
    monkeypatch.setattr(AgentTaskStore, "touch_heartbeat",
                        lambda self, tid: (ticks.append(tid), True)[1])

    await start_task(_job(), lambda _e: None)
    settled = len(ticks)
    await asyncio.sleep(0.08)
    assert len(ticks) == settled, "任务结束了心跳还在跳 —— 心跳循环没被取消"


# ═══════════════════════════════════════════════════════════
# 2. 降级路径：建不出任务行也要把答案交出去
# ═══════════════════════════════════════════════════════════

async def test_a_broken_task_row_does_not_lose_the_answer(monkeypatch):
    """🔴 建行失败 ⇒ 记 warning、`task_id=""`、**照常跑完并发 `done`**。

    变异：去掉 `create` 外面那个 try/except（让异常冒泡）⇒ 抛异常、没有 `done`
    ⇒ 变红（线上形态：一次 DB 抖动让用户丢掉一整段已经生成好的答案）。
    """
    st = _store()
    monkeypatch.setattr(st, "create", lambda *_a, **_kw: (_ for _ in ()).throw(
        RuntimeError("meta 库挂了")))
    calls = _fake_llm(monkeypatch)
    events: list[dict] = []

    tid = await start_task(_job(store=st), events.append)

    assert tid == "", "降级路径应当没有 task_id"
    assert calls, "建行失败就把整次提问丢了"
    assert events and events[-1]["stage"] == "done", "降级路径也必须发终止事件"
    assert events[-1]["answer"] == "答"
    assert events[-1]["task_id"] == "" and events[-1]["task_status"] == "", (
        "没有任务行时不许编一个状态 —— 如实说是空的")


async def test_a_failure_inside_the_loop_lands_failed_and_propagates(monkeypatch):
    """执行体自己炸了 ⇒ 落 `failed` 并**原样抛**（由端点翻成流内 `error`）。

    变异：去掉那个 `except Exception` 里的 `finish(...)` ⇒ 任务永远停在 `running`
    ⇒ 变红（界面永远转圈，且对账要等下次重启才收敛）。
    """
    st = _store()
    created: list[str] = []
    _real_create = st.create
    # ⚠️ 拿 task_id 只能靠这个 spy：`start_task` 是抛出去的，`active()` 又**刻意**
    # 不返回终态行（终态不该出现在「活跃任务」列表里）。
    monkeypatch.setattr(st, "create",
                        lambda *a, **kw: created.append(_real_create(*a, **kw)) or created[-1])

    async def _boom(question, ctx, *, history=None, on_event=None,
                 store=None, task_id="", resume_from=None,
                 await_outcome=None):
        raise RuntimeError("上游炸了")

    monkeypatch.setattr(runner, "run_agent", _boom)
    with pytest.raises(RuntimeError):
        await start_task(_job(store=st), lambda _e: None)

    assert created, "没建出任务行"
    row = st.get(created[0])
    assert row is not None and row["status"] == STATUS_FAILED
    assert "失败" in row["unfinished"]


# ═══════════════════════════════════════════════════════════
# 3. 终局：挂起 / 终止 / 完成
# ═══════════════════════════════════════════════════════════

async def test_a_pause_lands_paused_and_never_emits_done():
    """挂起 ⇒ `paused` + 新阶段 `paused`，**绝不发 `done`**（没答案，只是停住了）。

    变异：把终局写成 `STATUS_COMPLETED` / 发 `done` ⇒ 变红
    （线上形态：前端在没有答案的流上渲染成一个空回答，用户以为答完了）。
    """
    st, tid = _task(owner=INSTANCE_ID)
    sig = control.new_signal()
    sig.hit, sig.kind = True, CONTROL_PAUSE
    events: list[dict] = []

    await runner._emit_terminal(_job(store=st), events.append, tid,
                                _out(answer="半截答案"), 0.0, sig)

    assert [e["stage"] for e in events] == ["paused"], events
    assert events[0]["task_status"] == STATUS_PAUSED
    row = st.get(tid)
    assert row["status"] == STATUS_PAUSED
    assert "暂停" in row["unfinished"]
    assert row["answer"] == "半截答案", "已经推给前端的那半截答案不许在库里丢掉"


async def test_a_stop_lands_failed_without_a_checkpoint():
    """终止 ⇒ `failed`（**没有断点可恢复**）—— 与挂起是两条不同的终局。

    变异：`stopped` 分支也写成 `paused` ⇒ 变红
    （线上形态：界面给用户一个「恢复」按钮，而那条任务根本没有断点）。
    """
    st, tid = _task(owner=INSTANCE_ID)
    sig = control.new_signal()
    sig.hit, sig.kind = True, CONTROL_STOP
    events: list[dict] = []

    await runner._emit_terminal(_job(store=st), events.append, tid,
                                _out(), 0.0, sig)

    assert [e["stage"] for e in events] == ["paused"]
    assert events[0]["task_status"] == STATUS_FAILED
    row = st.get(tid)
    assert row["status"] == STATUS_FAILED
    assert "终止" in row["unfinished"]
    assert st.has_checkpoint(tid) is False, "终止不该留断点"


async def test_a_real_stop_leaves_no_checkpoint_end_to_end(monkeypatch):
    """🔴 **实测**：真跑一次执行体 + 真终止 ⇒ 终止后 `has_checkpoint()` 为假。

    为什么这条与上面那条**不重复**：上面那条**直接构造 `signal`** 调 `_emit_terminal`，
    它证明的是「任务层读到 STOP 之后怎么做」—— 而「快照是谁落的」它一个字都没说。
    落快照的是**循环层**（`loop.py` 的 `except control._Paused`，**不按 `p.kind` 分叉**）
    ⇒ 「终止会留下一条没人要的孤儿快照」这件事此前只是**静态推断**（方案稿
    `agent-task-trace-replay-design.md` §5.2 明写「未实测」）。本用例把它实测掉。

    ## 为什么这条以前不可能被发现（本例的方法学要点）

    上面那条用例的**假 `run_agent`** 从不落快照 ⇒ 无论 `runner` 清不清，「没断点」都会通过。
    ⇒ 本用例**不替换 `run_agent`**（真循环真落快照），只把**控制信号那一列**拨到 STOP
    ——`store.control_of` 正是 `request_control` 写进去、K0 读出来的那一列，
    所以「用户按了终止」这件事走的是**与线上同一个输入面**。

    变异：去掉 `runner._emit_terminal` 里 `CONTROL_STOP` 分支的 `clear_checkpoint`
    ⇒ 本条变红（而上面那条仍然全绿 —— 那正是两条用例分工的证据）。
    """
    import octoever.agent.loop as L

    st = _store()
    # 只把最内层的 LLM 换掉（照 `test_agent_pause.py` 的 env 夹具）；循环本身是真的。
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")
    monkeypatch.setattr(L, "empty_toolset_reason", lambda tid: "")
    monkeypatch.setattr(L, "build_tools", lambda tid, ctx: [_DUMMY_SPEC])
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", lambda **kw: _DummyLLM())
    # 轮询要快：默认 500ms 会让这条用例白等
    monkeypatch.setattr("octoever.config.settings.agent_task_poll_ms", 20)
    # 🆕 控制信号的输入面：与真实「用户点了终止」写进同一列。
    monkeypatch.setattr(st, "control_of", lambda task_id: CONTROL_STOP)

    events: list[dict] = []
    tid = await start_task(_job(store=st), events.append)

    row = st.get(tid)
    assert row["status"] == STATUS_FAILED, (
        f"任务落成了 {row['status']!r} —— 这一条是**防空转**的守卫：若循环压根没跑到 K0"
        "（比如没有工具就提前返回），下面那条「没有断点」会因为**什么都没发生**而通过")
    assert st.has_checkpoint(tid) is False, (
        "🔴 真终止之后留下了孤儿快照 —— 这张表就是「按任务维度回放」要读的那张"
        "（`GET /tasks/{id}/trace`）⇒ 它会让一个**已终止**的任务回吐一份"
        "`interrupted_snapshot`，而 `runner` 明说终止没有断点可恢复：端点在替一个矛盾作证")


async def test_the_turn_row_carries_the_task_link_and_the_iters_cap(monkeypatch):
    """🔴 轮次行必须带上 `task_id` 与**本轮实际**的 `max_iters` / `total_timeout_ms`
    以及 🆕 每轮模型正文 `rounds`。

    变异：`_finish_after_answer` 里把 `task_id=task_id` 写成 `task_id=""`，
    或 `max_iters=out.get("max_iters", 0)` 写成 `max_iters=0`，
    或 `total_timeout_ms=out.get("total_timeout_ms", 0)` 写成 `total_timeout_ms=0`，
    或把 `rounds=out.get("rounds") or []` 整行删掉（列退回 NULL ⇒ 刷新后
    面板上每轮的说明全没了）⇒ 变红。
    线上形态：`stats.py` 的「触顶 / 超时」两个数值判据退回读时现取 `settings`，
    配置一改历史判定全错 —— 而「该加轮次」与「模型有故障」的**处置方向相反**。

    ⚠️ 本条与下面那条 `_emit_terminal` 的用例分工不同：那条只看**事件载荷**，
    本条的判据落在**数据库里的 turn 行**（`append_turn` 的实参），两者不重叠。
    """
    from octoever.agent.conversation_store import AgentConversationStore
    from octoever.models.agent import AgentTurn as TurnModel
    from octoever.models.base import get_meta_session

    conv_store = AgentConversationStore(TENANT, "alice")
    conv_id = conv_store.create()
    _fake_llm(monkeypatch)          # `_out()` 里 `max_iters=5`

    st = _store()
    tid = await start_task(
        _job(store=st, conv_store=conv_store, conversation_id=conv_id),
        lambda _e: None)

    session = get_meta_session()
    try:
        row = (session.query(TurnModel)
               .filter(TurnModel.conversation_id == conv_id).one())
        assert row.task_id == tid, "轮次行没有指向任务行（复盘时无法从轮次找回任务）"
        assert row.max_iters == 5, (
            "轮次行没记下本轮实际用的轮次上限 —— 「触顶」分桶会退回读时配置")
        assert row.total_timeout_ms == 270_000, (
            "轮次行没记下本轮实际用的总预算（毫秒）—— 「超时」判据会退回读时配置")
        assert row.rounds == [{"iter": 0, "text": "先查知识库"}], (
            "轮次行没记下每轮模型正文 —— 刷新后 Trace 面板每轮的说明全没了"
            "（实时那一遍显示、刷新那一遍不显示，是最难查的一种不一致）")
        # 🆕 批 13：`run_agent` 算出来的版本必须**穿过 `runner` 这一跳**落到列上。
        # ⚠️ 判据只能是"这一串非空值原样到了"，⛔ 不能是 `is None` ——
        # `runner` 把这一行整个删掉时 `out.get(...)` 也得 `None`，与"本来就没有"
        # 长得**逐字一样**（"值接上了 ≠ 这一跳会去传它"）。
        assert row.skill_versions == {"data_qa": "1.2.0"}, (
            "轮次行没记下这一轮用的技能版本 —— `run_agent` 算对了、`append_turn` 也接得住，"
            "却在 runner 这一跳被丢掉；历史任务从此答不出「当时跑的是哪一版」")
    finally:
        session.close()


async def test_a_normal_finish_writes_completed_and_keeps_the_stage1_done_payload():
    """正常跑完 ⇒ `completed` + `done` 里**只追加** `task_id`/`task_status`。

    变异：`done` 里去掉 `answer`（或改掉 `iters`）⇒ 变红 —— 那是阶段 1 既有的载荷。
    """
    st, tid = _task(owner=INSTANCE_ID)
    events: list[dict] = []

    await runner._emit_terminal(_job(store=st), events.append, tid,
                                _out(iters=3), 0.0, control.new_signal())

    assert [e["stage"] for e in events] == ["done"]
    ev = events[0]
    assert ev["answer"] == "答" and ev["iters"] == 3
    assert ev["task_id"] == tid and ev["task_status"] == STATUS_COMPLETED
    assert ev["total_elapsed_ms"] >= 0
    # 🆕 实时那一遍的来源：前端 `done` 分支读的就是这个键，与刷新后读
    # `agent_turns.rounds` 的**必须是同一份形状**（否则两种到达方式长得不一样）。
    assert ev["rounds"] == [{"iter": 0, "text": "先查知识库"}]
    assert st.get(tid)["status"] == STATUS_COMPLETED


async def test_the_done_frame_carries_an_empty_rounds_list_when_the_run_has_none():
    """🔴 `out` 里**没有** `rounds` 键时，`done` 帧发 `[]` —— 不是 `KeyError`。

    为什么这条必须有：`run_agent` 的返回确实带这个键，但**手搓 `out` 的调用方
    真实存在**（本文件的 `_fake_llm`、`test_agent_resume.py` 里脚本化的那段都一样）。
    直取 `out["rounds"]` 在线上永远不会炸，只在用例里炸 —— 而那时人的第一反应是
    「用例该改了」，于是把一条**接口约定**当成测试噪音抹掉。本仓既有约定是
    新增键一律 `.get(...)`（`max_iters` / `total_timeout_ms` 就是这么写的）。

    变异：`"rounds": out.get("rounds") or []` 改成 `out["rounds"]` ⇒ 本用例 KeyError ⇒ 红。
    """
    st, tid = _task(owner=INSTANCE_ID)
    events: list[dict] = []
    out = {k: v for k, v in _out().items() if k != "rounds"}

    await runner._emit_terminal(_job(store=st), events.append, tid,
                                out, 0.0, control.new_signal())

    assert events[0]["rounds"] == []


# ═══════════════════════════════════════════════════════════
# 4. 🔴 启动对账：判据是「或」，两个方向各有一条
# ═══════════════════════════════════════════════════════════

def _age_heartbeat(task_id: str, seconds: int = 3600) -> None:
    """把心跳改老（直接写模型 —— `touch_heartbeat` 只会写 now）。"""
    from octoever.models.agent import AgentTask as TaskModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        # ⚠️ 裸 `datetime.now()` 是**对的**：全仓的 `DateTime` 列都是 naive 秒级
        # （模型侧写的就是 `datetime.now()`），这里必须是同一个口径 ——
        # 加 tz 会让 naive 列的写入在 MySQL 上按会话时区解释，差值算出来是错的。
        session.query(TaskModel).filter(TaskModel.id == task_id).update(
            {"heartbeat_at": datetime.now() - timedelta(seconds=seconds)},  # noqa: DTZ005
            synchronize_session=False)
        session.commit()
    finally:
        session.close()


async def test_reconcile_converges_a_free_lease_even_with_a_fresh_heartbeat():
    """🔴 「或」判据的**主判据**：租约空了就是没人管它了。

    这正是**正常关机后快速重启**（宽限期内）的形态：执行体被取消、连接关闭 ⇒
    租约立刻释放，而心跳停在最后一次 tick（还新鲜）。
    变异：改成计划稿原本的「与」（`taken and not stale` 的反面）⇒
    两个信号都不满足 ⇒ 这行永远收敛不掉 ⇒ 变红。
    """
    st, tid = _task(owner="ghost")          # create() 已把心跳写成「刚刚」

    stats = await reconcile_on_startup(held=lambda _n: False)

    assert st.get(tid)["status"] == STATUS_FAILED
    assert stats == {"checked": 1, "paused": 0, "failed": 1, "kept": 0}


async def test_reconcile_converges_when_the_heartbeat_is_stale_though_the_lock_holds():
    """「或」的另一半：**半开 TCP** 下探针恒说「有人持着」，只有心跳看得见死活。

    变异：去掉 `or stale` ⇒ 这一行被判成「有活执行体」留下来 ⇒ 变红
    （线上形态：崩溃过的任务永远停在 `running`，界面上永远转圈）。
    """
    st, tid = _task(owner="ghost")
    _age_heartbeat(tid)

    stats = await reconcile_on_startup(held=lambda _n: True)   # 探针说「有人持」

    assert st.get(tid)["status"] == STATUS_FAILED
    assert stats["failed"] == 1


async def test_reconcile_keeps_a_task_another_replica_is_running():
    """另一个副本真的在跑（租约在 + 心跳新鲜）⇒ **一个字节都不许动**。

    变异：去掉 `if taken and not stale: continue` ⇒ 变红
    （线上形态：B 副本一启动就把 A 正在跑的任务判死）。
    """
    st, tid = _task(owner="other:123")

    stats = await reconcile_on_startup(held=lambda _n: True)

    assert st.get(tid)["status"] == STATUS_RUNNING
    assert stats == {"checked": 1, "paused": 0, "failed": 0, "kept": 1}


async def test_reconcile_keeps_a_checkpointed_task_resumable():
    """有断点 ⇒ 收敛成 `paused`（可恢复），不是 `failed` —— 这是暂停的价值所在。

    变异：`mark_stranded` 的两条腿都写 `failed` ⇒ 变红。
    """
    st, tid = _task(owner="ghost")
    st.save_checkpoint(tid, {"messages": [], "steps": [], "tool_names": []})

    stats = await reconcile_on_startup(held=lambda _n: False)

    assert st.get(tid)["status"] == STATUS_PAUSED
    assert st.has_checkpoint(tid) is True
    assert stats["paused"] == 1


async def test_reconcile_survives_a_broken_probe_and_changes_nothing():
    """探针出错 ⇒ **保留**这一行（宁可不收敛，也不误杀）。

    变异：去掉每行那个 try/except ⇒ 异常冒泡、对账整个中断 ⇒ 变红。
    """
    st, tid = _task(owner="ghost")

    def _boom(_name: str) -> bool:
        raise RuntimeError("探针炸了")

    stats = await reconcile_on_startup(held=_boom)

    assert stats["checked"] == 1 and stats["kept"] == 0
    assert st.get(tid)["status"] == STATUS_RUNNING, "探针出错时不许改状态"


async def test_reconcile_clears_the_previous_process_registry():
    """`_TASKS` 里是**上一个进程**的遗留（本进程刚起，不可能还认得那些 task 对象）。

    变异：去掉 `_TASKS.clear()` ⇒ 排干会去 cancel 早已失效的对象 ⇒ 变红。
    """
    runner._TASKS["zombie"] = object()      # type: ignore[assignment]

    await reconcile_on_startup(held=lambda _n: True)

    assert runner._TASKS == {}


async def test_reconcile_is_a_noop_on_a_clean_boot():
    """没有残留 `running` ⇒ 什么都不做（但也不许抛）——启动路径上它是必经的一步。"""
    stats = await reconcile_on_startup(held=lambda _n: False)
    assert stats == {"checked": 0, "paused": 0, "failed": 0, "kept": 0}


# ═══════════════════════════════════════════════════════════
# 5. 租约名的口径 + 排干
# ═══════════════════════════════════════════════════════════

async def test_the_injected_probe_sees_a_real_lease_under_the_same_name():
    """🔴 对账不误杀**真持锁**的任务 —— 用真 `distributed_lock` 走一遍（计划验证 #11）。

    ⚠️ 这条同时钉住「租约名的折叠只能有一份」：`lease_name` 只给名字，
    折叠在 `crawl/locks.py::_lock_key`。自己再写一份 `IS_USED_LOCK` 查询
    = 两处折叠各说各话 ⇒ 探针去问一个**没人持有的名字** ⇒ 对账判死活任务。
    变异：把 `lease_name` 的前缀改掉（如 `crawl:task:`）⇒ 真锁在手上也探不到 ⇒ 变红。
    """
    from octoever.crawl.locks import distributed_lock, lock_is_held

    st, tid = _task(owner="other:123")

    async with distributed_lock(lease_name(tid)):
        assert lock_is_held(lease_name(tid)) is True, "同一把锁自己探不到自己"
        stats = await reconcile_on_startup(held=lock_is_held)

    assert st.get(tid)["status"] == STATUS_RUNNING, "真持着租约的任务被对账判死了"
    assert stats["kept"] == 1


async def test_drain_cancels_what_does_not_finish_in_time():
    """排干超时 ⇒ 取消剩下的（返回被取消的条数）。

    变异：去掉 `t.cancel()` 循环 ⇒ 任务没被取消 ⇒ 变红。
    ⚠️ 等待必须**有界**（`asyncio.wait` 带 timeout）：没被取消的任务永远不会结束，
    写成 `await gather(t)` 的话变异下这条用例是**挂住**而不是红 ——
    挂住虽然也算红，但它把「哪条不变式破了」这件事藏进了一次超时里。
    """
    async def _forever() -> None:
        await asyncio.sleep(3600)

    t = asyncio.create_task(_forever())
    runner._TASKS["t1"] = t

    dropped = await drain_agent_tasks(0.05)

    assert dropped == 1
    await asyncio.wait({t}, timeout=2)
    assert t.cancelled(), "超时的任务没被取消"
    t.cancel()      # 变异下它还在跑，收掉免得污染事件循环


async def test_drain_leaves_the_task_row_running_for_the_next_boot(monkeypatch):
    """🔴 关机时**不写终态** —— 留给下次启动的对账（与爬虫那条有意不同）。

    ⚠️ 这条必须用**真的执行体**（`start_task` 起的那个 task），不能用裸 `sleep` 任务：
    待验证的不变式住在 `start_task` 的 `except asyncio.CancelledError` 分支里，
    裸任务根本走不到那条分支 —— 那样的写法是**空用例**（实测：怎么改都红不了）。

    变异：在 `start_task` 的 `except asyncio.CancelledError` 分支里补一个
    `finish(failed)` ⇒ 变红。线上形态：与「下次启动的对账」抢同一行
    （本仓已吃过「陈旧副本盲写覆盖接管方」的亏）。
    """
    monkeypatch.setattr(runner, "heartbeat_interval_seconds", lambda: 0.01)
    gate = asyncio.Event()
    _fake_llm(monkeypatch, gate=gate)
    st = _store()

    running = asyncio.create_task(start_task(_job(store=st), lambda _e: None))
    for _ in range(200):                    # 等执行体登记进 `_TASKS`（建行走 to_thread）
        if runner._TASKS:
            break
        await asyncio.sleep(0.01)
    assert runner._TASKS, "执行体没登记进 `_TASKS` —— 排干会漏掉它"
    tid = next(iter(runner._TASKS))

    assert await drain_agent_tasks(0.05) == 1
    await asyncio.wait({running}, timeout=2)

    assert st.get(tid)["status"] == STATUS_RUNNING, (
        "关机时抢写终态 —— 该留给下次启动的对账收敛")


async def test_drain_is_a_noop_when_nothing_is_running():
    """没有在跑的任务 ⇒ 立刻返回 0（启动/关机路径上会被无条件调用）。"""
    assert await drain_agent_tasks(0.05) == 0


# ═══════════════════════════════════════════════════════════
# 变异清单（本仓铁律：**没红的用例是空用例**）
# ═══════════════════════════════════════════════════════════
#
#     .venv/bin/python scripts/mutate.py tests/test_agent_runner.py
#
MUTATIONS = [
    # `run_agent` 那一侧全绿，只有这一跳把值丢了 ⇒ 历史行永远答不出用的是哪一版
    ("R1 runner 丢掉 skill_versions（不往轮次行传）", "src/octoever/agent/runner.py",
     '            skill_versions=out.get("skill_versions"),\n',
     ''),
]

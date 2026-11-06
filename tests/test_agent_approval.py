"""阶段 2（HITL 接线）：**人工确认闸门** —— 决定的产生、落库、以及决定之后接着跑。

分三层，彼此不重叠：

1. **循环层**（`loop.run_agent`）：K1′ 的位置、待决行与 `awaiting` 标记的落点、
   批准 ⇒ 重放 / 拒绝 ⇒ 换条路 / 读不到决定 ⇒ fail-closed。
2. **任务层**（`task_store`）：`claim_after_decision` 的第二把 CAS、
   `abandon_unclaimed` 的安全条件、`decision_statuses` 的读面。
3. **端点层**（`routes_agent._decide`）：决定落了之后**把执行体接回去**这件事
   真的发生了，且只发生一次。

🔴 本文件与 `test_agent_resume.py` 的分工：那边管的是**平台自己**停下来的任务
（`pause` ⇒ `paused` ⇒ `resume`），这边管的是**等人点头**停下来的任务
（`needs_approval` ⇒ `waiting_human` ⇒ `approve`/`reject`）。
两者**出口不同**（`claim_resume` 的谓词写死 `paused`），所以不能互相冒充 ——
本文件第七节的端点用例钉的正是「拿恢复端点放行一条待决任务必须 409」。

🔴 本仓铁律：**没红的用例是空用例** —— 每条 docstring 里写明变异。

⚠️ 循环层用例必须 `control.bind(...)`：`raise_for_approval` 靠**翻那个共享信号对象的
标记**告诉 `runner._emit_terminal`「这一次是等人点头」（判据不是返回值里的
`paused`）。没绑的话 `mark_hit` 是 no-op，`waiting_human` 就永远落不下来 ——
那种红看起来像实现坏了，其实是用例没装好。
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict
from datetime import datetime

import pytest
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    messages_to_dict,
)

import octoever.agent.loop as L
from octoever.agent import control, runner
from octoever.agent.registry import ToolCtx, ToolSpec
from octoever.agent.task_store import (
    DECISION_APPROVED,
    DECISION_PENDING,
    DECISION_REJECTED,
    STATUS_FAILED,
    STATUS_PAUSED,
    STATUS_RUNNING,
    STATUS_WAITING_HUMAN,
    AgentTaskStore,
)
from octoever.config import settings

TENANT = "default"
_CHUNK = 30


# ═══════════════════════════════════════════════════════════
#  脚手架（与 `test_agent_pause.py` / `test_agent_resume.py` 同一形状）
# ═══════════════════════════════════════════════════════════

def _ctx(**kw) -> ToolCtx:
    return ToolCtx(**{"tenant_id": "t_hitl", "username": "alice", **kw})


def _say(text: str) -> list[AIMessageChunk]:
    return [AIMessageChunk(content=text[i:i + _CHUNK])
            for i in range(0, len(text), _CHUNK)] or [AIMessageChunk(content="")]


def _call(name: str, index: int = 0, args: dict | None = None) -> list[AIMessageChunk]:
    raw = json.dumps(args or {}, ensure_ascii=False)
    return [
        AIMessageChunk(content="", tool_call_chunks=[
            {"name": name, "args": raw[: len(raw) // 2],
             "id": f"c_{name}_{index}", "index": index}]),
        AIMessageChunk(content="", tool_call_chunks=[
            {"name": None, "args": raw[len(raw) // 2:], "id": None, "index": index}]),
    ]


class _ScriptedLLM:
    """脚本化假 LLM：第 N 次 `astream` 吐第 N 轮，超出则重复最后一轮。

    🔴 `seen` 记下每次实际收到的 `messages` —— 恢复路径的产物是「喂给模型的那份
    上下文」，它不出现在返回值里；只断言答案的话，一个把拒绝文案拼错的实现对它是
    **完全透明**的。`calls` 则是「有没有发出请求」的唯一观察点（fail-closed 用例靠它）。
    """

    model_name = "hitl-model"

    def __init__(self, rounds: list[list[AIMessageChunk]]):
        self.rounds = rounds
        self.calls = 0
        self.seen: list[list] = []

    def bind_tools(self, tools):
        return self

    async def astream(self, messages, **kw):
        self.seen.append(list(messages))
        idx = min(self.calls, len(self.rounds) - 1)
        self.calls += 1
        for chunk in self.rounds[idx]:
            await asyncio.sleep(0)
            yield chunk


class _Tools:
    """假工具集：调用计数 + 可选的 `needs_approval` 旗标。"""

    def __init__(self, *, needs_approval: bool = True):
        self.n: dict[str, int] = {}
        self.needs_approval = needs_approval

    def spec(self, name: str) -> ToolSpec:
        async def _handler(_args, _ctx):
            self.n[name] = self.n.get(name, 0) + 1
            return f"{name} 的结果"

        return ToolSpec(name=name, description=f"测试工具 {name}",
                        input_schema={"type": "object", "properties": {}},
                        readonly=True, handler=_handler,
                        needs_approval=self.needs_approval)


class _FakeStore:
    """循环层会碰的四个方法，**只**这四个。

    🔴 刻意不实现 `create`/`finish`/`decide`：任务行与决定是 `runner` 与端点的
    职责，循环层一旦去碰它们，用例会 `AttributeError` 而不是**安静地**多改一行状态
    （同 `test_agent_pause.py::FakeStore` 的取舍）。

    `decisions` 是**手搓的决定表**（`decision_id → status`）。真实现读的是
    `agent_task_decisions` 表，形状与这里逐字一致（`decision_statuses` 的返回）。
    """

    def __init__(self, *, control: str = "", decisions: dict[str, str] | None = None,
                 decision_writable: bool = True):
        self.req = control
        self.decisions = dict(decisions or {})
        self.decision_writable = decision_writable
        self.checkpoints: list[dict] = []
        self.added: list[dict] = []
        #: 🆕 批 11：每次 `add_decision` 收到的 `(reason_code, reason)` ——
        #: 本文件的用例都不传 ⇒ 全是 `("", "")`，那就是"不写政策原因"的机器化陈述。
        self.reasons: list[tuple[str, str]] = []
        self.status_reads = 0
        #: 🆕 挂起唤醒批：批准一个 `awaits_event` 工具之后要落「在等什么」三列。
        self.await_rows: list[dict] = []

    def control_of(self, task_id: str) -> str:
        return self.req

    def save_checkpoint(self, task_id: str, payload: dict) -> bool:
        self.checkpoints.append(payload)
        return True

    def set_awaited(self, task_id: str, *, kind: str, ref: str, deadline) -> bool:
        self.await_rows.append({"task_id": task_id, "kind": kind, "ref": ref,
                                "deadline": deadline})
        return True

    def add_decision(self, task_id: str, *, tool: str, args: dict,
                     reason_code: str = "", reason: str = "") -> dict | None:
        if not self.decision_writable:
            return None
        # 🆕 批 11：两个 `needs_approval` 路径的用例**都不传**这两项 ⇒ 断言它们为空即可
        # 钉住「工具自带的闸门不写政策原因」（⛔ 别给这条闸门也编一个理由：
        # 那会让审批界面上分不出"工具高危"与"政策升级"）。
        # 返回值形状与真身**逐字一致**（真身也只回 id/grant_id/tool/args）。
        self.reasons.append((reason_code, reason))
        did = f"dec{len(self.added) + 1:09d}"[:12]
        rec = {"id": did, "grant_id": "grant-" + did, "tool": tool,
               "args": {k: str(v) for k, v in (args or {}).items()}}
        self.added.append(rec)
        self.decisions[did] = DECISION_PENDING
        return rec

    def decision_statuses(self, task_id: str) -> dict[str, str]:
        self.status_reads += 1
        return dict(self.decisions)

    @property
    def ckpt(self) -> dict:
        assert self.checkpoints, "循环没有落快照 —— 这次暂停之后恢复不了"
        return self.checkpoints[-1]


@pytest.fixture
def signal():
    """绑定暂停信号（模拟 `runner.start_task` 做过的那次 `bind`）。"""
    sig = control.new_signal()
    token = control.bind(sig)
    yield sig
    control.unbind(token)


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(L, "empty_toolset_reason", lambda tid: "无工具")
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")
    monkeypatch.setattr(settings, "agent_task_poll_ms", 20)

    class _Env:
        def install(self, llm, specs):
            monkeypatch.setattr(L, "build_tools", lambda tid, ctx: specs)
            monkeypatch.setattr("octoever.llm.langchain_agent._build_llm",
                                lambda **kw: llm)

    return _Env()


def _snapshot(calls: list[tuple[str, str]], states: list[str], *,
              decision_ids: dict[str, str] | None = None,
              outs: dict[str, str] | None = None,
              ctx: ToolCtx | None = None, iters: int = 1) -> dict:
    """手搓一份快照 —— 形状**逐字**照 `L._snapshot_payload`。

    ⚠️ 只有**尾部**可以缺 `ToolMessage`（`done` 必须排在最前）：那是快照唯一合法的
    形态，`_missing_rows` 会拒绝别的排列。
    `decision_ids` 给 `awaiting` 行补上 `decision_id`（那是恢复时唯一的线索）。
    """
    outs = outs or {}
    decision_ids = decision_ids or {}
    msgs: list = [SystemMessage(content="SYS"), HumanMessage(content="问题"),
                  AIMessage(content="", tool_calls=[
                      {"name": n, "args": {}, "id": i} for n, i in calls])]
    for (n, i), st in zip(calls, states):
        if st == L.STEP_DONE:
            msgs.append(ToolMessage(content=outs.get(i, f"{n} 的结果"),
                                    tool_call_id=i, name=n))
    steps = [
        {"iter": 0, "slot": k, "id": i, "tool": n, "args": {},
         "state": st,
         "out_final": outs.get(i, f"{n} 的结果") if st == L.STEP_DONE else "",
         **({"ok": True, "elapsed_ms": 1} if st == L.STEP_DONE else {}),
         **({"decision_id": decision_ids[i]} if i in decision_ids else {})}
        for k, ((n, i), st) in enumerate(zip(calls, states))
    ]
    return {
        "messages": messages_to_dict(msgs),
        "steps": steps,
        "tool_names": [n for n, _ in calls],
        "iters": iters,
        "question": "问题",
        "ctx": asdict(ctx or _ctx()),
    }


async def _run(env, store, llm, specs, *, question="问题") -> dict:
    env.install(llm, specs)
    return await asyncio.wait_for(
        L.run_agent(question, _ctx(), store=store, task_id="t1"), timeout=5)


async def _resume(env, store, llm, specs, payload) -> dict:
    env.install(llm, specs)
    return await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=store, task_id="t1",
                    resume_from=payload), timeout=5)


def _tool_msgs(messages: list) -> list[ToolMessage]:
    return [m for m in messages if isinstance(m, ToolMessage)]


# ═══════════════════════════════════════════════════════════
#  1. K1′ —— 闸门的位置
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_the_gate_stops_before_the_high_risk_call_is_sent(env, signal):
    """🔴 `needs_approval` 的工具 ⇒ **一个字节都没发出去**，任务停下来等人点头。

    变异（三条，都必须红）：
    - 删掉主循环里 `_needs_approval` 那一支 ⇒ 工具被照常执行（`t.n == {"danger": 1}`）
      ⇒ 红。线上形态：用户给一个会改对方系统数据的工具加了闸门，
      **它照样被调了** —— 而用户以为自己按住了它；
    - 把 `row["state"] = STEP_AWAITING` 那行删掉（仍是 `pending`）⇒ 快照断言红。
      线上形态：批准之后那次调用**不会被执行**，模型被告知「未执行，请重新发起」；
    - 把 `row["decision_id"] = ...` 那行删掉 ⇒ 决定找到了也无法与这一步对上 ⇒
      恢复时 `SnapshotCorrupt`（fail-closed），任务白挂一次。

    🔴 断言 `signal.kind == KIND_APPROVAL`（**不是** `paused`）：`runner._emit_terminal`
    正是靠它落 `waiting_human`。落错的话界面给用户的是一个「恢复」按钮，
    而恢复端点在 `waiting_human` 上必然 409 —— 用户点一个永远点不动的按钮。
    """
    store = _FakeStore()
    t = _Tools(needs_approval=True)
    llm = _ScriptedLLM([_call("danger")])

    out = await _run(env, store, llm, [t.spec("danger")])

    assert out["paused"] is True and out["pause_kind"] == control.KIND_APPROVAL
    assert t.n == {}, (
        f"被闸门拦下的调用还是发出去了：{t.n} —— 这是**真实副作用**，不是纸面问题"
    )
    assert signal.hit is True and signal.kind == control.KIND_APPROVAL, (
        f"共享信号上的 kind 是 {signal.kind!r} —— `runner._emit_terminal` 读的正是它，"
        "读到 pause 就会把「等人点头」落成 `paused`（用户得到一个点不动的恢复按钮）"
    )
    assert out["iters"] == 1, "闸门在第 1 轮就该停下，不该多跑一轮模型"
    row = store.ckpt["steps"][0]
    assert row["state"] == L.STEP_AWAITING, (
        f"停在人工确认上的调用记成了 {row['state']!r} —— 记成 `pending` 会让批准之后的"
        "那一次调用不被执行（模型被告知「未执行，请重新发起」）"
    )
    assert row["decision_id"] == store.added[0]["id"], (
        "快照里的 `decision_id` 与待决行对不上 —— 恢复时读不到决定 ⇒ fail-closed"
    )
    assert [d["tool"] for d in store.added] == ["danger"], (
        f"待决行不对：{store.added} —— 审批人看不到他到底在批什么"
    )
    # 🆕 批 11 · V3 的**反面**：工具自带的这道闸门**不是**政策升级出来的
    # ⇒ 两列都必须是**空串**（⛔ 不是"编一句像事实的默认值"）。
    # ⚠️ 这一条同时钉住"把 `reason_code` 默认成 'needs_approval' 之类"的改法：
    #    那会让界面把每一次普通高危确认都标成「政策拦截」，而它根本不是。
    assert store.reasons == [("", "")], (
        f"工具自带闸门写下了政策理由 {store.reasons!r} —— 这条路没有政策原因，"
        "空串才是如实的取值（理由见 `models.AgentTaskDecision` 那段）"
    )
    assert "人工确认" in out["unfinished"], (
        f"未完成原因没说清是在等确认：{out['unfinished']!r}"
    )


@pytest.mark.asyncio
async def test_the_gate_sits_after_the_pause_check(env, signal):
    """🔴 已经请求暂停的任务**不该**再产生一条待决行（K1 在 K1′ 之前）。

    变异：把 K1′ 挪到 K1（`raise_if_requested`）**之前** ⇒ `store.added` 多一条 ⇒ 红。

    线上形态：用户先点了暂停、又（或者在此之前）撞上闸门 —— 他会收到一条
    「要不要批准这个调用？」的待决卡片，而任务其实**已经停住了**、
    他真正想按的是「恢复」。两个请求互相矛盾，用户无法判断该先点哪个。

    ⚠️ 用 `pause_after_the_model_returns` 这个桩（模型刚返回就把信号列写成 `pause`）
    才有判别力：闸门与 K1 之间**没有任何 `await`**，靠调度顺序构造不出两种结果，
    只能在那个位置把请求塞进去。若用「进循环前就设 `store.req`」，K0 会先把任务
    拦下、工具一次都不会轮到 —— 那样本用例在**任何**排列下都是绿的（空用例）。
    """
    store = _FakeStore()
    t = _Tools(needs_approval=True)
    real = L._stream_round

    async def _spy(llm, messages, on_delta):
        out = await real(llm, messages, on_delta)
        store.req = control.CONTROL_PAUSE
        return out

    llm = _ScriptedLLM([_call("danger")])
    env.install(llm, [t.spec("danger")])

    import unittest.mock as _mock
    with _mock.patch.object(L, "_stream_round", _spy):
        out = await asyncio.wait_for(
            L.run_agent("问题", _ctx(), store=store, task_id="t1"), timeout=5)

    assert out["paused"] is True and out["pause_kind"] == control.CONTROL_PAUSE, (
        f"这一次应当停在暂停上，实际 {out['pause_kind']!r}"
    )
    assert store.added == [], (
        f"暂停请求之后还产生了待决行：{store.added} —— 用户会收到一张"
        "「要不要批准」的卡片，而任务其实早就停住了"
    )
    assert [s["state"] for s in store.ckpt["steps"]] == [L.STEP_PENDING]
    assert t.n == {}


@pytest.mark.asyncio
async def test_a_tool_that_does_not_need_approval_is_not_gated(env, signal):
    """默认（`needs_approval=False`）的工具**照常执行**，一条待决行都不产生。

    变异：`_needs_approval` 改成恒 `True` ⇒ 所有工具都被拦下 ⇒ `t.n` 为空 ⇒ 红。

    ⚠️ 与「模型编了一个不存在的工具名」是**两条**独立的早退（下面那条用例）：
    这条管的是旗标默认值，那条管的是「注册表里查无此人」。
    """
    assert ToolSpec(name="x", description="", input_schema={}, readonly=True,
                    handler=None).needs_approval is False, (
        "`needs_approval` 默认值被改成了 True —— 那等于给每个工具（含只读的）都加了闸门"
    )
    store = _FakeStore()
    t = _Tools(needs_approval=False)
    llm = _ScriptedLLM([_call("safe"), _say("答完了")])

    out = await _run(env, store, llm, [t.spec("safe")])

    assert t.n == {"safe": 1}, "不加闸门的工具被拦下了"
    assert store.added == [] and store.checkpoints == []
    assert out["answer"] == "答完了" and out["paused"] is False


@pytest.mark.asyncio
async def test_an_unknown_tool_name_is_not_gated(env, signal):
    """🔴 注册表里查不到的工具名 ⇒ **不产生待决行**（那是模型的错，不是高危调用）。

    变异：`_needs_approval` 去掉 `spec is not None` 那半 → 改成「查不到就当作需要
    批准」⇒ `store.added` 多一条 ⇒ 红。

    线上形态：用户收到一条「要不要批准 `mcp__ghost__tool`？」的卡片，
    而那个工具**根本不存在** —— 他批了半天，什么都不会发生，
    也永远不会有人告诉他这个调用从一开始就不可能成功。
    """
    store = _FakeStore()
    t = _Tools(needs_approval=True)
    llm = _ScriptedLLM([_call("ghost"), _say("答完了")])

    out = await _run(env, store, llm, [t.spec("real")])

    assert store.added == [], f"给一个不存在的工具产生了待决行：{store.added}"
    assert t.n == {}
    assert out["paused"] is False
    assert "没有名为" in _tool_msgs(llm.seen[1])[0].content


@pytest.mark.asyncio
async def test_an_unwritable_decision_fails_closed(env, signal):
    """🔴 待决行写不下去 ⇒ `ApprovalUnavailable`，**绝不继续执行**。

    变异：`_stop_for_approval` 里那句 `raise ApprovalUnavailable(...)` 改成
    「记一条日志、继续往下走」⇒ 工具被调用（`t.n == {"danger": 1}`）⇒ 红。

    线上形态：用户给一个会改对方系统数据的工具加了闸门，而某次 DB 抖动让待决行写不进去
    —— 「写不下就问不成，算了直接执行吧」等于把用户自己加的那道闸门**静默拆掉**。
    代价（这次任务落 `failed`）与收益（一次**没人批过**的高危调用）不对等。
    """
    store = _FakeStore(decision_writable=False)
    t = _Tools(needs_approval=True)
    llm = _ScriptedLLM([_call("danger")])

    with pytest.raises(L.ApprovalUnavailable):
        await _run(env, store, llm, [t.spec("danger")])

    assert t.n == {}, "待决行写不下去却还是把高危调用发出去了"


# ═══════════════════════════════════════════════════════════
#  2. 决定回来之后：批准 ⇒ 重放 / 拒绝 ⇒ 换条路
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_an_approved_call_is_replayed_exactly_once(env, signal):
    """🔴 批准 ⇒ 那一次调用**真的执行**，且**恰好一次**。

    变异（两条，都必须红）：
    - `awaiting` 那一支改成「补一句文案、不调 `_run_one_tool`」⇒ `t.n` 为空 ⇒ 红。
      线上形态：用户点了批准，而那次调用**从来没发生过** —— 任务照常跑完，
      产出一个基于「没有这个数据」的答案；
    - 重放写成两次（比如顺手把 `interrupted` 那一支也走一遍）⇒ `t.n == {"danger": 2}`
      ⇒ 红。对写工具来说那是**双写**。

    🔴 三条断言缺一不可：计数（把它发出去）、`ToolMessage` 里是真结果
    （发出去的那次结果进了上下文）、trace 里有它（审计与驾驶舱复盘靠它）。
    """
    store = _FakeStore(decisions={"d1": DECISION_APPROVED})
    t = _Tools(needs_approval=True)
    payload = _snapshot([("danger", "c_danger")], [L.STEP_AWAITING],
                        decision_ids={"c_danger": "d1"})
    llm = _ScriptedLLM([_say("答完了")])

    out = await _resume(env, store, llm, [t.spec("danger")], payload)

    assert out["answer"] == "答完了" and out["paused"] is False
    assert t.n == {"danger": 1}, (
        f"批准的调用被执行了 {t.n.get('danger', 0)} 次（应为 1）—— "
        "0 次 = 用户点了批准而什么也没发生；2 次 = 对可能有副作用的外部服务双写"
    )
    got = {m.tool_call_id: m.content for m in _tool_msgs(llm.seen[0])}
    assert got["c_danger"] == "danger 的结果", (
        f"批准之后喂给模型的不是真结果：{got} —— 模型会以为这次调用没成功"
    )
    assert [x["tool"] for x in out["agent_trace"]] == ["danger"], (
        "批准的调用没进 trace —— 审计与驾驶舱里看不到这次真的发生过的调用"
    )


@pytest.mark.asyncio
async def test_a_rejected_call_is_reported_and_never_executed(env, signal):
    """🔴 拒绝 ⇒ **不执行**，并且如实告诉模型「别重试」。

    变异（两条，都必须红）：
    - 拒绝那一支也去执行（把两个分支合并）⇒ `t.n == {"danger": 1}` ⇒ 红；
    - 用 `_MSG_NOT_EXECUTED`（「未执行，请重新发起」）代替 `_MSG_REJECTED` ⇒
      文案断言红。线上形态：模型**再发一次**同样的调用 ⇒ 用户被拿同一件事再问一遍，
      除了重新拒绝没有别的出路（而每问一次就多一条待决行）。

    ⚠️ 拒绝不是失败：任务要**继续跑**（这里跑出了「答完了」）。
    把拒绝做成 `failed` 会白白丢掉整条上下文 —— 用户拒的是**一次调用**，不是这个问题。
    """
    store = _FakeStore(decisions={"d1": DECISION_REJECTED})
    t = _Tools(needs_approval=True)
    payload = _snapshot([("danger", "c_danger")], [L.STEP_AWAITING],
                        decision_ids={"c_danger": "d1"})
    llm = _ScriptedLLM([_say("答完了")])

    out = await _resume(env, store, llm, [t.spec("danger")], payload)

    assert t.n == {}, f"被拒绝的调用还是执行了：{t.n}"
    assert out["answer"] == "答完了" and out["paused"] is False, (
        "拒绝之后任务没有继续 —— 用户拒的是一次调用，不是这个问题"
    )
    got = {m.tool_call_id: m.content for m in _tool_msgs(llm.seen[0])}
    assert "被用户明确拒绝" in got["c_danger"], (
        f"拒绝的文案不对：{got['c_danger']!r}"
    )
    assert "不要重试" in got["c_danger"], (
        "没劝住模型别重试 —— 它会拿同一个问题再问用户一遍（每问一次多一条待决行）"
    )
    assert out["agent_trace"] == [], "被拒绝的调用不该进 trace（它从未发生）"


@pytest.mark.asyncio
async def test_a_pending_or_missing_decision_fails_closed(env, signal):
    """🔴 停在人工确认上、却读不到（或还没）决定 ⇒ `SnapshotCorrupt`，**不发请求**。

    变异：`awaiting` 那一支的 `else: raise SnapshotCorrupt(...)` 改成
    「当作批准」⇒ 工具被执行（`t.n == {"danger": 1}`）⇒ 红。
    线上形态：**一次没有人批准过的高危调用被执行了** —— 这正是整道闸门要防的事。

    ⚠️ `llm.calls == 0` 比「抛了异常」更重要：那个调用的处置在执行**之前**就必须定下来。
    也钉一下 `pending`（人还没点）与「表里根本没有这条 id」（快照被改动过）是**同一档**：
    两者都答不出「人有没有点头」，而两个方向的猜测各是一次静默的谎。
    """
    t = _Tools(needs_approval=True)
    payload = _snapshot([("danger", "c_danger")], [L.STEP_AWAITING],
                        decision_ids={"c_danger": "d1"})

    for decisions, label in (({"d1": DECISION_PENDING}, "还没决定"),
                             ({}, "读不到这条决定")):
        store = _FakeStore(decisions=decisions)
        llm = _ScriptedLLM([_say("答完了")])
        with pytest.raises(L.SnapshotCorrupt):
            await _resume(env, store, llm, [t.spec("danger")], payload)
        assert llm.calls == 0, f"（{label}）快照读不出处置却还是把请求发出去了"
    assert t.n == {}, f"没有人批准过的调用被执行了：{t.n}"


@pytest.mark.asyncio
async def test_a_plain_pause_does_not_read_the_decision_table(env, signal):
    """🔴 与人工确认无关的普通暂停快照**不去读决定表**。

    变异：`run_agent` 里那句 `store.decision_statuses(...)` 从
    `if resume_from is not None and controllable` 改成无条件 →
    老路径（无任务行）也会去碰任务表 ⇒ `status_reads` 变 1 ⇒ 红
    （而它会在一台**没有** `agent_task_decisions` 表的老库上抛 `AttributeError`
    —— 那把这个「只在有任务行时才读」的护栏的真实作用说清楚了）。

    ⚠️ 顺带钉住「快照里没有 `awaiting` 行时，读不读得到决定都不影响处置」：
    这一档的处置完全由 `steps` 决定，正是它让这道读面**可以**容忍读失败。
    """
    store = _FakeStore()
    t = _Tools(needs_approval=True)
    payload = _snapshot([("a", "c_a")], [L.STEP_INTERRUPTED])
    llm = _ScriptedLLM([_say("答完了")])

    out = await _resume(env, store, llm, [t.spec("a")], payload)

    assert store.status_reads == 1, (
        f"读了 {store.status_reads} 次决定表 —— 恢复路径上有且只有一次（在 `run_agent` 里）"
    )
    assert out["answer"] == "答完了"

    # 老路径（无任务行）：一次都不该读
    store2 = _FakeStore()
    env.install(_ScriptedLLM([_say("答")]), [])
    await L.run_agent("你好", _ctx(), store=store2, task_id="")
    assert store2.status_reads == 0, "无任务行却去读了决定表"


def test_a_read_failure_on_the_decision_table_does_not_raise():
    """🔴 `decision_statuses` 读失败**不抛**（返回空 dict）—— fail-closed 由**遇到
    `awaiting` 行**那一步决定，不牵连普通暂停。

    变异：`except Exception` 那一支改成 `raise`（或干脆不接）⇒ 这里抛 ⇒ 红。
    线上形态：一次 DB 抖动让**所有**暂停任务都恢复不了 —— 而它们中的绝大多数
    与人工确认毫无关系。

    ⚠️ 这里是**真** store（`AgentTaskStore`）配一个坏会话，不是替身：
    要验的正是「真的抛出来时怎么办」。
    ⚠️ 坏的是**查询**而不是 `get_meta_session()` 本身：那个调用在本文件里
    （以及 `task_store` 的每一个方法里）都在 `try` **之外** —— 起会话失败是配置级
    问题，不属于这一档。本用例钉的是「查询抛了」这唯一被接住的边界。
    """
    import unittest.mock as _mock

    st = AgentTaskStore(TENANT, "alice")

    class _BadSession:
        def query(self, *a, **kw):
            raise RuntimeError("DB 抖了")

        def close(self):
            return None

    with _mock.patch("octoever.models.base.get_meta_session",
                     return_value=_BadSession()):
        assert st.decision_statuses("t1") == {}, (
            "读决定表失败时抛了 —— 一次 DB 抖动会让所有暂停任务都恢复不了"
        )


# ═══════════════════════════════════════════════════════════
#  3. 任务层：第二把 CAS 与它的安全条件
# ═══════════════════════════════════════════════════════════

def _store(user: str = "alice") -> AgentTaskStore:
    return AgentTaskStore(TENANT, user)


def _waiting_task(*, with_checkpoint: bool = True, owner: str = "replica-a",
                  user: str = "alice") -> tuple[AgentTaskStore, str, dict]:
    """建一条 `waiting_human` 的任务行（+ 一条待决行 + 可选快照）。

    ⚠️ `owner` 默认**非空**：真实的 `waiting_human` 行是执行体自己落的终态，
    那时 `owner_instance` 上写着它的名字。由 `decide` 清空它 —— 本文件第四节
    钉的正是这件事（清空的谓词是 `claim_after_decision` 能赢的**唯一**前提）。
    """
    st = _store(user)
    tid = st.create("c00000000001", "问题", owner=owner)
    dec = st.add_decision(tid, tool="danger", args={"x": 1})
    assert dec is not None
    if with_checkpoint:
        # ⚠️ 快照里那个 `decision_id` 必须是**真实**的那一条：恢复时按它查决定，
        # 查不到就是 `SnapshotCorrupt`（fail-closed）—— 用占位串播种的话，
        # 端到端的那条链路会在一个与被测行为无关的地方红。
        st.save_checkpoint(tid, _snapshot([("danger", "c_d")], [L.STEP_AWAITING],
                                          decision_ids={"c_d": dec["id"]}))
    st.finish(tid, status=STATUS_WAITING_HUMAN, owner=owner, answer="半截答案",
              unfinished="任务在等待人工确认，批准后会从断点继续。")
    return st, tid, dec


def test_claim_after_decision_only_wins_on_an_unowned_running_row():
    """🔴 `claim_after_decision` 的谓词 = `running` **且** `owner_instance=''`。

    变异（两条，都必须红）：
    - 去掉 `owner_instance == ""` ⇒ 第二次调用也赢 ⇒ 红。线上形态：一个晚到的批准
      请求把**另一个副本正在执行**的任务抢过来 ⇒ 同一轮工具调用跑两遍，
      有副作用的外部工具被调两次；
    - 把 `status == RUNNING` 改成 `status == WAITING_HUMAN` ⇒ 第一次就赢不了 ⇒ 红
      （`decide` 已经把它放回 `running` 了，这里再按 `waiting_human` 找永远找不到）。

    ⚠️ 三条断言缺一不可：赢一次、**不能**赢第二次、`resume_count` 只涨一格。
    只断言「赢了」的话，一个恒返回 `True` 的实现照样绿。
    """
    st, tid, dec = _waiting_task()
    assert st.decide(tid, dec["id"], approve=True, username="alice") == "ok"
    row = st.get(tid)
    assert row["status"] == STATUS_RUNNING, "批准没把任务放回 running"
    assert "owner_instance" not in row, (
        "`_task_dict` 把 `owner_instance` 暴露了出去 —— 它是副本内部状态，"
        "回吐给前端只会诱使谁拿它做判断"
    )

    assert st.claim_after_decision(tid, owner="replica-b") is True
    assert st.claim_after_decision(tid, owner="replica-c") is False, (
        "无主判定失效 —— 第二个执行体也认领成功了，任务会被跑两遍"
    )
    assert st.get(tid)["resume_count"] == 1


def test_claim_after_decision_never_steals_a_claimed_row():
    """🔴 另一个副本**已经认领**（owner 非空）⇒ 后来的认领必须**什么都没改到**。

    变异：`.filter(owner_instance == "")` 那一行删掉 ⇒ 第二个副本抢走 ⇒ 红。

    ⚠️ 与上一条分开写是有意的：上一条是「同一条路径连着调两次」，
    这条是「两个副本真的并发」（模拟接管方已经在跑）。判据是
    **状态与 owner 都还是接管方那一份** —— 只断言返回值的话，
    一个「先改再判、判不过再改回来」的实现也能绿（而它在中间那个窗口里
    已经让接管方失去所有权了：接管方的 `finish` 是 CAS on owner，会静默失效）。
    """
    st, tid, dec = _waiting_task()
    assert st.decide(tid, dec["id"], approve=True, username="alice") == "ok"
    assert st.claim_after_decision(tid, owner="replica-b") is True

    assert st.claim_after_decision(tid, owner="replica-c") is False
    # 接管方那一份必须原封不动（`_task_dict` 不回吐 owner，所以直接读模型）
    from octoever.models.agent import AgentTask as TaskModel
    from octoever.models.base import get_meta_session
    s = get_meta_session()
    try:
        got = s.query(TaskModel).filter(TaskModel.id == tid).first()
        assert got.owner_instance == "replica-b", (
            f"owner 被改成了 {got.owner_instance!r} —— 接管方会因此失去所有权"
            "（它的终态写入是 CAS on owner，会静默失效）"
        )
        assert got.status == STATUS_RUNNING
    finally:
        s.close()


def test_abandon_unclaimed_is_guarded_by_the_same_predicate():
    """🔴 `abandon_unclaimed` 只在**无主**时生效（绝不抢先打死正在跑的副本）。

    变异：去掉 `owner_instance == ""` ⇒ 一条正在跑的 running 行被置成 `failed` ⇒ 红。

    线上形态：快照读取与这次 UPDATE 之间，另一个副本认领了这条任务并开始跑；
    我们这边因为「读不到断点」就把它打死 —— 而那个副本还在跑，
    它的终态写入会因为 CAS 失败而静默落空，用户看到一条**没有原因**的失败。

    ⚠️ 这一档只在一种情形下调（人工决定已落、断点却不见了）。留着的 `running` + 无主
    是一个纯粹的谎：界面显示「运行中」而没有任何人在跑它，`stop` 也只能往
    没人读的信号列里写请求 —— 所以落 `failed` 才是诚实的收敛。
    """
    st, tid, dec = _waiting_task()
    assert st.decide(tid, dec["id"], approve=True, username="alice") == "ok"

    # 先模拟「另一个副本已经接手」
    assert st.claim_after_decision(tid, owner="replica-b") is True
    assert st.abandon_unclaimed(tid, reason="断点没了") is False, (
        "把一条已经被接管、正在跑的任务打死了"
    )
    assert st.get(tid)["status"] == STATUS_RUNNING

    # 无主时才行 —— 且要落成 failed + 原因（用户要能看懂为什么失败）
    from octoever.models.agent import AgentTask as TaskModel
    from octoever.models.base import get_meta_session
    s = get_meta_session()
    try:
        s.query(TaskModel).filter(TaskModel.id == tid).update({"owner_instance": ""})
        s.commit()
    finally:
        s.close()
    assert st.abandon_unclaimed(tid, reason="断点没了") is True
    row = st.get(tid)
    assert row["status"] == STATUS_FAILED
    assert row["unfinished"] == "断点没了", (
        "收敛成 failed 却没说原因 —— 用户在界面上只会看到一条没有解释的失败"
    )


def test_decision_statuses_reads_by_task_only_and_in_scope():
    """`decision_statuses` 是 `{decision_id: status}` 的读面（作用域按租户收窄）。

    变异：把 `tenant_id` 过滤去掉 ⇒ 另一租户的决定被读进来 ⇒ 红。
    ⚠️ 诱饵行必须**直接插模型**（`task_id` 与我的完全相同、`tenant_id` 是别人的）：
    走 `add_decision` 造不出来 —— 它按本次 store 的租户写，而任务 id 也天然属于
    那一个租户。所以这个谓词**没有可达的触发路径**，它是纵深防御：
    真触发点只有「库被外部改动 / 将来某条跨租户的写入」。
    但这正是 `WHERE` 里该有的那一半，删掉它等于把这个读面降级成
    「只要拿到 task_id 就能读别人的决定」—— 而 task_id 会出现在 URL 里。
    ⚠️ 它**刻意不带 `username`**（同 `load_checkpoint`）：调用它的那一步
    （恢复前给 `awaiting` 行取决定）作用域已经由外层钉死了，
    多一层过滤只会让「同一个任务、不同的读法」出现两套口径。
    """
    import octoever.models.agent as _M
    from octoever.models.base import get_meta_session

    st, tid, dec = _waiting_task()
    other = _store("bob")
    oid = other.create("c00000000002", "别人的问题", owner="x")
    odec = other.add_decision(oid, tool="t", args={})
    assert odec is not None
    assert other.decide(oid, odec["id"], approve=True, username="bob") == "ok"

    s = get_meta_session()
    try:
        s.add(_M.AgentTaskDecision(
            id="decoy0000001", tenant_id="some_other_tenant", task_id=tid,
            grant_id="g-decoy", tool="danger", args={}, status=DECISION_APPROVED,
            decided_by="eve", decided_at=None,
            # 固定 naive 值，与实现同口径（`task_store._now()` 也是 naive 秒级）
            created_at=datetime(2026, 9, 24, 12, 0, 0)))  # noqa: DTZ001
        s.commit()
    finally:
        s.close()

    got = st.decision_statuses(tid)
    assert got == {dec["id"]: DECISION_PENDING}, (
        f"读到的决定不对：{got} —— 它必须只看本租户、本任务的"
        "（多出 `decoy0000001` ⇒ 别的租户的决定被读进了恢复路径，"
        "而恢复路径会按它决定「这一次调用要不要执行」）"
    )


# ═══════════════════════════════════════════════════════════
#  4. 端点层：决定落了之后**把执行体接回去**
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-agent-hitl-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _api_user(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("agent_user", "Agent@12345", TENANT, role="analyst")


def _api(user: str = "agent_user", role: str = "analyst"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.main import app

    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(user, TENANT, role)}"})


def _open_the_gate(monkeypatch):
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features",
                        lambda _tid: {"agent": True, "nl2sql": True})


@pytest.fixture
def _body_handed_over(monkeypatch):
    """把 `_resume` 换成立即结束的桩，**并记下被交出去的任务 id**。

    🔴 端点层要验的是「受理 + 交棒」，真跑循环是前面三节的事，而且 HTTP 请求里
    等不到它（`_resume` 是 `create_task` 出来的）。不桩的话会去调真模型 ——
    用例要么不稳，要么在没有 API key 的机器上必红。
    """
    started: list[str] = []

    async def _stub(job, task_id, emit, payload, lease,
                       await_outcome=None):
        started.append(task_id)
        await lease.release()

    monkeypatch.setattr(runner, "_resume", _stub)
    return started


class _Lock:
    """假租约（默认抢得到）—— 形状照 `test_agent_resume.py::_Lock`。"""

    def factory(self, name: str, timeout: float):
        return self

    async def __aenter__(self) -> bool:
        return True

    async def __aexit__(self, *exc) -> None:
        return None


@pytest.fixture
def _lease(monkeypatch):
    from octoever.crawl import locks
    monkeypatch.setattr(locks, "distributed_lock", _Lock().factory)


def test_approving_hands_the_task_over_to_the_runner(_api_user, monkeypatch,
                                                     _body_handed_over, _lease):
    """🔴 批准 ⇒ 200 + `resumed: True`，执行体**真的被起起来了**。

    变异：`_decide` 里 `runner.begin_after_decision(...)` 那一句删掉（决定照落、
    不接执行体）⇒ `_body_handed_over` 为空 ⇒ 红。

    线上形态：用户点了批准，界面显示「已批准」，而任务行是 `running` + **无主** ——
    没有任何人在跑它，用户也控制不了它（`stop` 只往没人读的信号列里写请求）。
    要等到**下次进程重启**的对账才会收敛，而界面上没有任何地方提示这一点。

    ⚠️ 同时钉「二次确认的入口是 409」：批准一个**不是** `waiting_human` 的任务
    （比如刚才那条已经跑起来的）必须是 409，不能是 200 —— 否则一个重复的
    批准请求会再起一个执行体。
    """
    _open_the_gate(monkeypatch)
    st, tid, dec = _waiting_task(user="agent_user")
    c = _api()

    r = c.post(f"/api/v1/agent/tasks/{tid}/decisions/{dec['id']}/approve")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "approved" and body["decision_id"] == dec["id"]
    assert body["resumed"] is True, f"批准了却没有接回执行体：{body}"
    assert body["note"] == "", f"成功路径不该带 note：{body}"
    assert _body_handed_over == [tid], (
        f"受理了批准却没有把任务交给执行体：{_body_handed_over}"
    )
    assert st.get(tid)["status"] == STATUS_RUNNING

    # 再点一次批准 ⇒ 409（已经在跑了，不是 waiting_human）
    r2 = c.post(f"/api/v1/agent/tasks/{tid}/decisions/{dec['id']}/approve")
    assert r2.status_code == 409
    assert _body_handed_over == [tid], "重复的批准又起了一个执行体"


def test_a_decision_without_a_checkpoint_is_reported_honestly(
        _api_user, monkeypatch, _body_handed_over, _lease):
    """🔴 决定生效了、但断点没了 ⇒ **200 + `resumed: False` + `failed`**，不是 5xx。

    变异：`begin_after_decision` 的 `unclaimed_dead_end` 去掉（没有断点时什么都不做）
    ⇒ 任务停在 `running` ⇒ 红。

    线上形态（这一档真的会发生：`loop._save_checkpoint` 写失败时**刻意不抛**，
    所以 `waiting_human` 与「没有断点」是可以同时为真的）：
    用户点了批准，而那条行留在 `running` + 无主 —— 界面说「运行中」，
    没有任何人在跑它，用户也停不掉它。

    🔴 **不能把它做成 5xx**：决定是真的生效了，报错会让用户以为要再点一次 ——
    而再点一次只会拿到 409「已经决过了」。那才是最难查的形态。
    ⚠️ 文案也必须是这一句（「决定已生效，但本次未能接回执行体」）而不是
    `_RESUME_DETAIL` 里那句「无法恢复」：后者读起来像「重试一下」，
    而这里重试是没用的。
    """
    _open_the_gate(monkeypatch)
    st, tid, dec = _waiting_task(with_checkpoint=False, user="agent_user")
    c = _api()

    r = c.post(f"/api/v1/agent/tasks/{tid}/decisions/{dec['id']}/reject")
    assert r.status_code == 200, (
        f"决定已经生效却回了 {r.status_code} —— 用户会以为要再点一次（而那是 409）"
    )
    body = r.json()
    assert body["status"] == "rejected"
    assert body["resumed"] is False, f"没有断点却说接回去了：{body}"
    assert "决定已生效" in body["note"], f"文案不对：{body['note']!r}"
    assert _body_handed_over == [], "没有断点也把执行体起了起来（它会立刻抛）"
    row = st.get(tid)
    assert row["status"] == STATUS_FAILED, (
        f"没有断点的任务停在 {row['status']!r} —— 界面上是一条「运行中」的谎"
    )
    assert "断点" in row["unfinished"], "失败原因没说清是没有断点"


def test_the_resume_endpoint_can_not_release_a_waiting_task(
        _api_user, monkeypatch, _body_handed_over, _lease):
    """🔴 **恢复端点不是人工确认的出口** —— `waiting_human` 上必须 409。

    变异：`claim_resume` 的谓词放宽成 `IN ('paused','waiting_human')`（或恢复端点
    改走 `claim_after_decision`）⇒ 这条变成 202 ⇒ 红。

    线上形态：**一次没有人批准过的高危调用被执行了**。用户看到一条等人点头的任务，
    手边只有一个「恢复」按钮，点一下就把那道闸门放行了 ——
    而闸门存在的全部理由就是「这个调用在有人点头之前不许发出去」。

    ⚠️ `waiting_human` 与 `paused` 在界面上都表现为「停住了」，所以这两条出口
    在 UI 上**看起来可以合并** —— 这正是本用例必须存在的原因。
    """
    _open_the_gate(monkeypatch)
    st, tid, dec = _waiting_task(with_checkpoint=True, user="agent_user")

    r = _api().post(f"/api/v1/agent/tasks/{tid}/resume")
    assert r.status_code == 409, (
        f"恢复端点放行了一条等人点头的任务（{r.status_code}）—— "
        "那次被拦下的高危调用在没有人批准的情况下被重放了"
    )
    assert _body_handed_over == [], "没有批准却把执行体接回去了"
    row = st.get(tid)
    assert row["status"] == STATUS_WAITING_HUMAN, (
        f"被拒的恢复改动了任务状态（现在是 {row['status']!r}）"
    )
    assert st.decision_statuses(tid)[dec["id"]] == DECISION_PENDING, (
        "待决项被恢复请求顺手决掉了"
    )
    assert st.get(tid)["status"] != STATUS_PAUSED


# ═══════════════════════════════════════════════════════════
#  5. §11.3：确认卡片的 `replayable` —— **读时解析，不入库**
# ═══════════════════════════════════════════════════════════
#
# 卡片的说明文案原来**无条件**写着「且不可撤销」。对幂等的写工具
# （`schema_reindex`，①面 `mcp/server.py:119` 甚至**刻意**没给它挂确认卡）
# 那是假描述，而假描述的代价是**训练用户对着真·不可撤销的调用也照点**
# —— 那个反射最后会用在 `crawl_run` 上（`docs/archive/agent-crawl-run-tool-design.md` §11.3）。

def _task_with_decisions(tools: list[str], user: str = "agent_user"):
    """建一条任务 + N 条待决行（工具名逐一指定）。"""
    st = _store(user)
    tid = st.create("c00000000009", "问题", owner="replica-a")
    ids = []
    for i, tool in enumerate(tools):
        dec = st.add_decision(tid, tool=tool, args={"i": i})
        assert dec is not None, tool
        ids.append(dec)
    st.finish(tid, status=STATUS_WAITING_HUMAN, owner="replica-a", answer="")
    return st, tid, ids


def test_get_task_sends_replayable_per_decision(_api_user, monkeypatch):
    """🔴 每条待决行都带上 `replayable`，且**按工具名现算**。

    三档一起钉（缺任何一档，这个特性就有一半是空的）：

    | 工具 | 期望 | 为什么 |
    |---|---|---|
    | `schema_reindex` | `True` | 内置、幂等（重调只是白重建一次） |
    | `crawl_run` | `False` | 内置、🔴 **非幂等**（重放 = 再烧一份配额） |
    | `danger`（名字不认识） | `False` | fail-closed —— 见下一条用例 |

    变异 ①：`routes_agent::get_task` 里不送这个键 ⇒ 红
      （前端 `d.replayable` 恒 `undefined` ⇒ 卡片恒显示"不可撤销"）。
    变异 ②：把解析写成 `replayable=True` 的常量 ⇒ `crawl_run` 那档红。
    """
    _open_the_gate(monkeypatch)
    _, tid, ids = _task_with_decisions(["schema_reindex", "crawl_run", "danger"])

    body = _api().get(f"/api/v1/agent/tasks/{tid}").json()

    got = {d["tool"]: d for d in body["pending_decisions"]}
    assert set(got) == {"schema_reindex", "crawl_run", "danger"}, got
    assert got["schema_reindex"]["replayable"] is True, got["schema_reindex"]
    assert got["crawl_run"]["replayable"] is False, (
        "非幂等的写工具被标成了可重放 —— 卡片会说「重复执行结果相同」，"
        f"而它其实会再烧一份配额：{got['crawl_run']}")
    assert got["danger"]["replayable"] is False, got["danger"]
    # ⚠️ 顺带守住那条红线：`grant_id` 仍然不许出现在待决行里
    assert all("grant_id" not in d for d in body["pending_decisions"]), body


def test_get_task_sends_prior_approved_counts(_api_user, monkeypatch):
    """🔴 每条待决行带上「本轮这个工具已经批准过几次」—— 审批卡靠它答「这是第几份」。

    用户报障「问一次出两份」：模型先导一版、发现数字/图表问题后又导一版，
    而两次审批卡的标题都只写工具名，看不出第二次会**再产生**一份新文件。

    判据钉两件事：
    ① **只数 `approved`** —— 被拒的那次没有产生文件，算进去会把第 2 份说成第 3 份；
    ② 计数按**任务**（一轮问答及其所有恢复）收口，⛔ 不是按会话/全空间。
    """
    _open_the_gate(monkeypatch)
    st, tid, ids = _task_with_decisions(["file_export", "file_export", "file_export"])
    assert st.decide(tid, ids[0]["id"], approve=True, username="u") == "ok"
    assert st.decide(tid, ids[1]["id"], approve=False, username="u") == "ok"

    body = _api().get(f"/api/v1/agent/tasks/{tid}").json()

    pending = body["pending_decisions"]
    assert len(pending) == 1 and pending[0]["id"] == ids[2]["id"], pending
    assert pending[0]["prior_approved"] == 1, (
        "被拒的那一次也被算进了「已生成」—— 卡片会把第 2 份说成第 3 份："
        f"{pending[0]}")


def test_an_unresolvable_tool_name_fails_closed_to_not_replayable(
        _api_user, monkeypatch):
    """🔴 **认不出来 ⇒ `False`**（说更重的那一档）—— 本批最有价值的一个方向。

    "认不出来"是真会发生的：包被删/改名、平台配置读不到 —— 而这些时刻
    **恰好**是"用户正对着一个历史待决项"的时刻。

    ⚠️ 反方向的代价不对称：把不可撤销的**说轻了**，用户会以为可以随便点
    （真实后果 = 又烧一次配额）；说重了只是多一句提醒。所以默认值必须是
    "不可撤销"那一档，与后端 `tool_replayable`、前端 `canReplay` 三处同向。

    变异：把默认值改成 `True` / 改成 `spec.get("replayable", True)` ⇒ 红。
    ⚠️ 也要防"名字里有 `mcp__` 前缀就当外部包回 True"那种写法 ⇒ 下一条用例管。
    """
    _open_the_gate(monkeypatch)
    fake = ["mcp__nope__gone", "danger", "", "mcp__"]
    _, tid, _ = _task_with_decisions(fake)

    body = _api().get(f"/api/v1/agent/tasks/{tid}").json()

    for d in body["pending_decisions"]:
        assert d["replayable"] is False, (
            f"认不出的工具名 {d['tool']!r} 被判成了可重放：{d}")
    assert len(body["pending_decisions"]) == len(fake)


def test_replayable_is_resolved_at_read_time_not_stored(monkeypatch):
    """🔴 解析发生在**读**的时候：`tool_replayable` 是唯一实现，且它不落库。

    ⚠️ 这条测的是**结构**而不是输出，理由是它要防的失效形态没有别的观测面：
    哪天有人为了"省一次解析"把 `replayable` 写进 `agent_task_decisions` 的新列，
    输出**完全一样**（甚至更快），但会多出一个"什么时候写的、之后改没改"的歧义
    —— 而那一列要一条迁移（本批明文拒绝，§11.3）。

    变异：把 `_task_with_decisions` 里那条待决行的 `replayable` 预写进 args ⇒ 红
    （args 是**模型的提议**，⛔ 不许混进服务端事实）。

    🔴 **顺带记一条实测事实，它本身就是"别往 args 里塞"的实证**：
    `add_decision` 会把 args 的每个值 **`str(v)[:200]`**（`task_store.py:481`
    明文：「入参是给**审批人**看的，原样存不下就截断成一句可读的说明」）。
    ⇒ 塞进去的 `False` 会变成**字符串 `"False"`**，而 `bool("False") is True`
    —— 一个比原问题更坏的坑，且它会以"所有工具都显示可重放"的形式静默生效。
    """
    from octoever.agent import tools as T

    _, tid, ids = _task_with_decisions(["schema_reindex"])
    # ① 落库的 args 只有模型给的那一个键（没有偷偷塞进去的 replayable），
    #    且它**确实**被 `str(v)` 加工过（`0` ⇒ `'0'`）—— 见上面那段
    assert ids[0]["args"] == {"i": "0"}, ids[0]["args"]
    assert "replayable" not in ids[0]["args"], "服务端事实被写进了模型的 args"
    # ② 判据只有一处实现，且它对四类输入都给出确定答案
    assert T.tool_replayable("schema_reindex") is True
    assert T.tool_replayable("crawl_run") is False
    assert T.tool_replayable("no_such_tool") is False
    assert T.tool_replayable("") is False


# ═══════════════════════════════════════════════════════════
#  6. §9.1 头条：**批准之前，那个端点一次都没被调到**
# ═══════════════════════════════════════════════════════════
#
# 上面第 1 节的闸门用例用的是**假工具**（`_Tools`）—— 它证明的是循环层的行为。
# 这一节把**真的 `CRAWL_RUN` 规格 + 真的 handler** 接上去，只把回环传输换成假的
# （照 `test_agent_loopback.py` 的理由：真回环会打到用户正在跑的 :8000 上，
# **真的发起一轮采集、真的烧掉配额**）。
#
# 它多证明的那一件事：**规格上的 `needs_approval` 与循环层读到的那个旗标是同一次读**
# —— 两边接错（比如装配表里挂的是另一个 spec）在上面那些用例里是完全透明的。

class _FakeClient:
    """只记请求、不发出去（形状照 `loopback.fetch_json` 的唯一用法）。"""

    def __init__(self, calls: list[dict], status: int, text: str, **_kw):
        self._calls, self._status, self._text = calls, status, text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def request(self, method, url, params=None, json=None, headers=None):
        import httpx
        self._calls.append({"method": method, "url": url,
                            "params": params, "headers": dict(headers or {})})
        return httpx.Response(self._status, text=self._text,
                              request=httpx.Request(method, url))


def _fake_wire(monkeypatch, *, text='{"status":"started","run_id":77}') -> list[dict]:
    from octoever.agent import loopback

    calls: list[dict] = []
    monkeypatch.setattr(loopback.httpx, "AsyncClient",
                        lambda **kw: _FakeClient(calls, 200, text, **kw))
    return calls


@pytest.fixture
def _alice_exists(_jwt_secret):
    """回环签令牌会**查库确认这个用户存在**（`loopback.py:111`）。

    ⚠️ 不建的话，handler 会在**发请求之前**就失败（日志：「用户 'alice' 不存在」）
    ⇒ 用例红在一个与被测行为无关的地方（批准之后 0 次调用），
    而人很容易把它读成"闸门坏了"。这条 fixture 本身不是断言，是**把噪声挪走**。
    """
    from octoever.auth.user_store import UserStore

    UserStore().create("alice", "Dummy@12345", "t_hitl", role="analyst")


@pytest.mark.asyncio
async def test_crawl_run_is_not_sent_until_someone_approves(
        env, signal, monkeypatch, _alice_exists):
    """🔴 第一次跑：**零次**网络调用 + 一条待决行；批准之后**恰好一次**。

    变异（两条，都必须红）：
    - 把 `CRAWL_RUN.needs_approval` 改成 `False` ⇒ 第一次就有 1 条调用 ⇒ 红。
      线上形态：用户问一句「帮我跑一轮采集」，agent **当场真的发起采集、
      当场烧掉当日配额**，而用户以为自己还有一次点头的机会；
    - handler 里改成"先打一次看看"（比如为了拿源名）⇒ 第一次就非零 ⇒ 红
      （那条纪律写在 `_crawl_run` 的 docstring 里，理由：第二次调用**失败**时
      handler 只能报"失败"，而那一轮采集**其实已经真的启动了**）。
    """
    from octoever.agent.tools import CRAWL_RUN

    calls = _fake_wire(monkeypatch)
    store = _FakeStore()
    llm = _ScriptedLLM([_call("crawl_run", args={"source_id": "src_abc"})])

    out = await _run(env, store, llm, [CRAWL_RUN])

    assert out["paused"] is True and out["pause_kind"] == control.KIND_APPROVAL
    assert calls == [], (
        f"批准之前就把请求发出去了（{calls}）—— 那是**真的发起了一轮采集**，"
        "而且真的烧掉了当日配额，不是纸面问题")
    assert [d["tool"] for d in store.added] == ["crawl_run"], store.added
    assert store.added[0]["args"] == {"source_id": "src_abc"}, (
        f"审批人看到的入参与模型提的不一致：{store.added[0]['args']}")
    assert store.ckpt["steps"][0]["state"] == L.STEP_AWAITING

    # ── 批准之后：**恰好**一次，且打的是那条真实端点 ──
    approved = store.added[0]["id"]
    store.decisions[approved] = DECISION_APPROVED
    payload = store.ckpt
    llm2 = _ScriptedLLM([_say("好，已经在跑了。")])

    out2 = await _resume(env, store, llm2, [CRAWL_RUN], payload)

    assert len(calls) == 1, f"批准之后应当恰好打一次，实得 {calls}"
    assert (calls[0]["method"], calls[0]["url"].split("/api/v1")[-1]) == (
        "POST", "/crawl/sources/src_abc/run"), calls[0]
    assert calls[0]["headers"][loopback_header()] == "crawl_run", calls[0]

    # 🆕 挂起唤醒批：批准之后**必须挂起去等那轮采集**，而不是"接着往下跑"。
    # 🔴 这一段是本文件里**唯一**用真 `CRAWL_RUN`（真闸门 + 真 handler + 真
    # `_crawl_run_ref` 解析）跑完整条「批准 ⇒ 挂起」链路的地方，
    # 而它正是用户报的那个 bug 的真实形态。逐条判据与变异见
    # `test_agent_await_event.py::test_a12_an_approved_await_tool_suspends_on_the_resume_entry`。
    assert out2["paused"] is True and out2["pause_kind"] == control.KIND_AWAIT, (
        f"批准后落成了 {out2['pause_kind']!r} —— 采集才刚在后台开始跑，"
        "任务却已经往下走了（界面会立刻显示「任务已完成」）")
    assert llm2.calls == 0, "挂起发生在进主循环之前 ⇒ 不该有任何一次模型调用"
    assert store.await_rows and store.await_rows[-1]["ref"] == "77", (
        f"没有把「在等哪条采集」落库（{store.await_rows}）—— 收敛器扫不到这条任务，"
        "它会一直挂在等待态直到超期")


def loopback_header() -> str:
    from octoever.agent import loopback
    return loopback.AGENT_TOOL_HEADER


@pytest.mark.asyncio
async def test_a_rejected_crawl_run_is_never_sent(env, signal, monkeypatch, _alice_exists):
    """拒绝 ⇒ **零次**网络调用，且喂给模型的那句话含「被拒绝」。

    🔴 与上一条**分开**：上一条证明"批准才发"，这条证明"拒绝**永远**不发"。
    只有上一条的话，一个"拒绝也发、只是把结果丢掉"的实现是绿的
    —— 而它的后果是**配额白烧**、且用户在界面上看到的是"已拒绝"。

    变异：`_prepare_resume` 里 `rejected` 那一支改成走 `_run_one_tool` ⇒ 红。
    """
    from octoever.agent.tools import CRAWL_RUN

    calls = _fake_wire(monkeypatch)
    store = _FakeStore()
    llm = _ScriptedLLM([_call("crawl_run", args={"source_id": "src_abc"})])
    await _run(env, store, llm, [CRAWL_RUN])

    refused = store.added[0]["id"]
    store.decisions[refused] = DECISION_REJECTED
    llm2 = _ScriptedLLM([_say("好的，不跑。")])

    await _resume(env, store, llm2, [CRAWL_RUN], store.ckpt)

    assert calls == [], f"被拒绝的采集还是发出去了：{calls}"
    fed = json.dumps([_plain(m) for m in llm2.seen[0]], ensure_ascii=False)
    assert "被拒绝" in fed or "拒绝" in fed, (
        f"模型没被告知那一步是被拒绝的：{fed[:300]}")


def _plain(msg) -> str:
    content = getattr(msg, "content", "")
    return content if isinstance(content, str) else str(content)


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
# 🆕 批 11 · V9 补的：这条分支**早就有判据**（`test_a_pending_or_missing_decision_fails_closed`），
# 但它的 docstring 里那句「变异：改成当作批准 ⇒ 红」**从来没被登记过** —— 全仓零命中
# （`grep "decided == DECISION_APPROVED" tests/` 空），也就是说这条判据**红没红过没人验**。
# ⚠️ 这正是本仓第 24 条陷阱的形状：判据写了、装置没接，红不红全靠运气。
MUTATIONS = [
    # 🔴 打**方向的默认值**：把"读不到决定"塞进"已批准"那一支。
    #    ⚠️ 这个改法**不抛异常、不报错**，恰恰相反 —— 它让流程"顺畅"地往下走：
    #       pending（人还没点）与"表里根本没这条 id"两种情形都会被当成点头了，
    #       于是**一次没有人批准过的高危调用被真的执行了**。
    #    ⛔ 别改成 `elif False:` 之类（那会落进 NameError，红的是别的句子）。
    ("A1 读不到决定就当成已批准（没人点头的高危调用被执行）",
     "src/octoever/agent/loop.py",
     "            if decided == DECISION_APPROVED:\n",
     "            if decided != DECISION_REJECTED:\n",
     "tests/test_agent_approval.py::test_a_pending_or_missing_decision_fails_closed"),

    # 🔴 审批卡靠 `prior_approved` 答「这是本轮第几份文件」。两种改法都会让卡片
    #    说错数，而且都**不报错**：界面显示「这将是第 1 份」而其实是第 3 份。
    ("A2 get_task 不送本轮已批准计数（卡片永远说「这是第 1 份」）",
     "src/octoever/api/routes_agent.py",
     "    approved = store.approved_tool_counts(task_id)",
     "    approved = {}",
     "tests/test_agent_approval.py::test_get_task_sends_prior_approved_counts"),
    # ⚠️ 只删过滤条件、不动分组：被拒的那次也算进「已生成」。
    ("A3 被拒的那次也算进已生成（第 2 份被说成第 3 份）",
     "src/octoever/agent/task_store.py",
     "                        DecModel.tenant_id == self._tenant_id,\n"
     "                        DecModel.status == DECISION_APPROVED)",
     "                        DecModel.tenant_id == self._tenant_id)",
     "tests/test_agent_approval.py::test_get_task_sends_prior_approved_counts"),
]


# ═══════════════════════════════════════════════════════════
#  8. P1-9：任务控制与人工确认必须进审计
# ═══════════════════════════════════════════════════════════

def _capture_audit(monkeypatch):
    """把 `audit()` 换成记录器（`routes_agent` 在函数内懒导入 ⇒ 改模块属性即可）。"""
    import octoever.utils.audit_log as AuditMod
    seen: list[tuple] = []
    monkeypatch.setattr(AuditMod, "audit",
                        lambda user, action, detail, ip="": seen.append((user, action, detail, ip)))
    return seen


def test_approve_is_audited_and_a_repeat_is_not(_api_user, monkeypatch,
                                                _body_handed_over, _lease):
    """🔴 批准进审计；**重复的 409 不进**（审计只记已经生效的动作）。

    变异：① 去掉 `_decide` 里那句 `_audit_control(...)` ⇒ `seen` 为空 ⇒ 红；
    ② 把它挪到 CAS 之前（连冲突也记）⇒ 第二条也会出现 ⇒ 红。
    """
    _open_the_gate(monkeypatch)
    _st, tid, dec = _waiting_task(user="agent_user")
    seen = _capture_audit(monkeypatch)
    c = _api()

    r = c.post(f"/api/v1/agent/tasks/{tid}/decisions/{dec['id']}/approve")
    assert r.status_code == 200, r.text
    assert len(seen) == 1, f"批准没进审计：{seen}"
    user, action, detail, _ip = seen[0]
    assert user == "agent_user"
    assert action == "批准智能调度人工确认"
    assert tid in detail and dec["id"] in detail and "接回执行体=是" in detail

    r2 = c.post(f"/api/v1/agent/tasks/{tid}/decisions/{dec['id']}/approve")
    assert r2.status_code == 409
    assert len(seen) == 1, "被拒的重复批准进了审计（它什么都没改）"


def test_reject_is_audited_under_its_own_action(_api_user, monkeypatch,
                                                _body_handed_over, _lease):
    """🔴 拒绝也进审计，且动作名与批准**分开** —— 合成一条就读不出"谁放行过"。

    变异：两处共用同一个 action 串 ⇒ 本用例与上一条必有一条红。
    """
    _open_the_gate(monkeypatch)
    _st, tid, dec = _waiting_task(user="agent_user")
    seen = _capture_audit(monkeypatch)
    c = _api()
    r = c.post(f"/api/v1/agent/tasks/{tid}/decisions/{dec['id']}/reject")
    assert r.status_code == 200, r.text
    assert [a for _u, a, _d, _i in seen] == ["拒绝智能调度人工确认"]
    assert tid in seen[0][2]


def test_pause_is_audited_but_a_terminal_409_is_not(_api_user, monkeypatch):
    """🔴 暂停进审计；对**已结束**的任务再暂停 ⇒ 409 且不进审计。

    变异：① 去掉 `_request_control` 里那句 `_audit_control(...)` ⇒ 第一条红；
    ② 挪到 `request_control` 之前（404/409 也记）⇒ 第二条红。
    """
    _open_the_gate(monkeypatch)
    st = _store("agent_user")
    tid = st.create("c00000000002", "问题", owner="replica-a")
    seen = _capture_audit(monkeypatch)
    c = _api()

    r = c.post(f"/api/v1/agent/tasks/{tid}/pause")
    assert r.status_code == 202, r.text
    assert [a for _u, a, _d, _i in seen] == ["暂停智能调度任务"]
    assert tid in seen[0][2]

    st.finish(tid, status=STATUS_FAILED, owner="replica-a")
    r2 = c.post(f"/api/v1/agent/tasks/{tid}/pause")
    assert r2.status_code == 409, r2.text
    assert len(seen) == 1, "被拒的控制请求进了审计"

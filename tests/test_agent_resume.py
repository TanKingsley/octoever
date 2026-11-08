"""阶段 2 步骤 5：**恢复**（断点重建 / 幂等 CAS / 快照口径合并）。

与被测对象一起分三层，彼此不重叠：

1. **循环层**（`loop.run_agent(resume_from=...)`）：快照 → 可继续的上下文。
   守的是那条**网关结构约束**（每个 `tool_call.id` 恰好一条 `ToolMessage`、
   顺序一致）与三种状态各自的处置（`interrupted` 真重放 / `interrupted_unknown`
   说「结果未知」/ `pending` 说「未执行」）。
2. **任务层**（`runner.begin_resume`）：**抢租约 → CAS → 建 ctx → 起执行体**。
   🔴 幂等是这一层的核心：并发只有一次能赢，其余**零状态变更**。
3. **端点层**：状态码映射（404 / 409 / 202）与「越权 = 404」。

🔴 本仓铁律：**没红的用例是空用例** —— 每条 docstring 里写明变异。

⚠️ 循环层用例**不需要 `control.bind`**：恢复路径不读信号（暂停信号只影响
「跑起来之后能不能停」，那是 `test_agent_pause.py` 的事）。唯一的例外是
`test_a_second_pause_keeps_the_previous_partial_answer` —— 它要验的正是
「恢复那次又挂起了」，而终态由信号决定 ⇒ 假 LLM 里翻 `control.current()`。
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict

import pytest
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    messages_from_dict,
    messages_to_dict,
)

import octoever.agent.loop as L
from octoever.agent import control, runner
from octoever.agent.registry import ToolCtx, ToolSpec
from octoever.agent.task_store import (
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_PAUSED,
    STATUS_RUNNING,
    STATUS_WAITING_HUMAN,
    AgentTaskStore,
)

TENANT = "default"
_CHUNK = 30


# ═══════════════════════════════════════════════════════════
#  脚手架：假 LLM / 假工具集 / 手搓快照
# ═══════════════════════════════════════════════════════════

def _ctx(**kw) -> ToolCtx:
    return ToolCtx(**{"tenant_id": "t_resume", "username": "alice", **kw})


def _say(text: str) -> list[AIMessageChunk]:
    return [AIMessageChunk(content=text[i:i + _CHUNK])
            for i in range(0, len(text), _CHUNK)] or [AIMessageChunk(content="")]


class _ScriptedLLM:
    """脚本化假 LLM，**记下每次实际收到的 messages**。

    🔴 `seen` 是本文件大部分用例的唯一判别力来源：恢复路径的产物是
    「喂给模型的那份上下文」，它不出现在返回值里 —— 只断言返回的答案，
    一个把 `ToolMessage` 拼错的实现对它是**完全透明**的。
    """

    model_name = "resume-model"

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
    """假工具集：每次调用计数，返回 `"<名> 的结果"`。"""

    def __init__(self, *, names=(), replayable: bool = False,
                 untrusted: bool = False):
        self.n: dict[str, int] = {}
        self.names = set(names)
        self.replayable = replayable
        self.untrusted = untrusted

    def spec(self, name: str) -> ToolSpec:
        async def _handler(_args, _ctx):
            self.n[name] = self.n.get(name, 0) + 1
            return f"{name} 的结果"

        return ToolSpec(name=name, description=f"测试工具 {name}",
                        input_schema={"type": "object", "properties": {}},
                        readonly=True, handler=_handler,
                        replayable=self.replayable,
                        untrusted_output=self.untrusted)


class _FakeTaskStore:
    """任务 store 的最小替身（循环层只碰 `control_of` / `save_checkpoint` /
    `decision_statuses`）。

    ⚠️ **不实现 `create`/`finish`/`decide`** —— 任务行与决定是 `runner` 与端点的
    职责，循环层一旦去碰它们，用例会 `AttributeError` 而不是**安静地**多改一行状态
    （同 `test_agent_pause.py`）。

    🆕 `decision_statuses` 是阶段 2 的 HITL 接线段加进来的**第三个**读面
    （`run_agent` 恢复前读一次人工决定）。这里恒返回空 dict，正好是本文件需要的语义：
    它的快照里**没有** `awaiting` 行（人工确认那一档在 `test_agent_approval.py`），
    所以读不读得到决定都不影响处置 —— 反过来，一旦将来有人在
    `test_agent_resume.py` 里造出 `awaiting` 行，这里会立刻 `SnapshotCorrupt`（红），
    而不是静默地按「没决定」处置。
    """

    def __init__(self, control: str = ""):
        self.req = control
        self.checkpoints: list[dict] = []

    def control_of(self, task_id: str) -> str:
        return self.req

    def save_checkpoint(self, task_id: str, payload: dict) -> bool:
        self.checkpoints.append(payload)
        return True

    def decision_statuses(self, task_id: str) -> dict[str, str]:
        return {}

    @property
    def ckpt(self) -> dict:
        assert self.checkpoints, "循环没有落快照 —— 这一次暂停没有留下断点"
        return self.checkpoints[-1]


@pytest.fixture
def env(monkeypatch):
    """只换最内层的 `_build_llm`（与 `test_agent_loop.py` 同一套装配）。"""
    monkeypatch.setattr(L, "empty_toolset_reason", lambda tid: "无工具")
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")

    class _Env:
        def install(self, llm, specs):
            monkeypatch.setattr(L, "build_tools", lambda tid, ctx: specs)
            monkeypatch.setattr("octoever.llm.langchain_agent._build_llm",
                                lambda **kw: llm)

    return _Env()


def _snapshot(calls: list[tuple[str, str]], states: list[str], *,
              outs: dict[str, str] | None = None, ctx: ToolCtx | None = None,
              tool_names: list[str] | None = None, iters: int = 1,
              decision_ids: dict[str, str] | None = None) -> dict:
    """手搓一份快照 —— 形状**逐字**照 `L._snapshot_payload`。

    ⚠️ 只有**尾部**可以缺 `ToolMessage`（`states` 里 `done` 必须排在最前）——
    这正是快照唯一合法的形态，`_missing_rows` 会拒绝别的排列。
    `decision_ids` 给 `awaiting` 行补上 `decision_id`（HITL 那一档的必填字段，
    本文件只在「批准端点把执行体接回去」那条端到端用例里用一次）。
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
    # ⚠️ `done` 行必须连 `ok`/`elapsed_ms` 一起给：`_append_trace` 会读它们，
    # 缺了会读成「失败」—— 那是**编造**出来的一个成功/失败结论（`_snapshot_payload`
    # 的字段表里，`done` 行的 `ok`/`elapsed_ms` 是必有的）。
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
        "tool_names": tool_names if tool_names is not None else [n for n, _ in calls],
        "iters": iters,
        "question": "问题",
        "ctx": asdict(ctx or _ctx()),
    }


async def _resume(env, llm, specs, payload, *, ctx=None, store=None) -> dict:
    env.install(llm, specs)
    return await asyncio.wait_for(
        L.run_agent("问题", ctx or _ctx(), store=store or _FakeTaskStore(),
                    task_id="t1", resume_from=payload), timeout=5)


def _tool_msgs(messages: list) -> list[ToolMessage]:
    return [m for m in messages if isinstance(m, ToolMessage)]


# ═══════════════════════════════════════════════════════════
#  1. 三种状态的处置（恢复路径的核心）
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_resume_replays_only_the_replayable_call(env):
    """🔴 `interrupted` 真重放 / `interrupted_unknown` 说未知 / `pending` 说未执行。

    变异（三条，各自都会红）：
    - 重放那一支改成不调 `_run_one_tool`（只补一句文案）⇒ `t.n` 为空 ⇒ 红；
    - `interrupted_unknown` 与 `pending` 合成一档 ⇒ 断言文案不同 ⇒ 红；
    - 补 `ToolMessage` 时丢掉 `tool_call_id` ⇒ 结构断言红。

    🔴 为什么 `pending` **不许**替模型补跑一次：那一轮模型要的四份结果只回来了一份，
    我们替它决定「把剩下的补完」等于**替模型编排** —— 它可能早就不需要那个结果了。
    如实说「未执行」，让它下一轮自己决定（代价是一次模型调用，换的是不做主张）。
    """
    t = _Tools(replayable=True)
    payload = _snapshot([("a", "c_a"), ("b", "c_b"), ("c", "c_c")],
                        [L.STEP_INTERRUPTED, L.STEP_INTERRUPTED_UNKNOWN, L.STEP_PENDING])
    llm = _ScriptedLLM([_say("答完了")])

    out = await _resume(env, llm, [t.spec("a"), t.spec("b"), t.spec("c")], payload)

    assert out["answer"] == "答完了"
    assert t.n == {"a": 1}, (
        f"只有**可重放**的那一条该被重跑一次，实际调用：{t.n} —— "
        "多调一次 = 对一个可能有副作用的外部服务重放；少调一次 = 白丢一次可用结果")
    got = {m.tool_call_id: m.content for m in _tool_msgs(llm.seen[0])}
    assert got["c_a"] == "a 的结果", "可重放的调用没有拿到真结果"
    assert "结果未知" in got["c_b"], (
        "被中断且不可重放的调用必须如实说「结果未知」—— 说「没发生」会让模型假定"
        "那个写操作没生效（可能已经生效了）；说「已执行」同样是在编")
    assert "没有被执行" in got["c_c"], (
        "从未发出过的调用是**确定**没执行，要说「未执行」而不是「未知」—— "
        "后者会让模型对一件确定的事保持没必要的谨慎")


@pytest.mark.asyncio
async def test_every_tool_call_id_gets_exactly_one_result_in_order(env):
    """🔴 网关的结构约束：每个 `tool_call.id` **恰好一条** `ToolMessage`，顺序一致。

    变异：`_prepare_resume` 里 `messages.append(ToolMessage(...))` 那行删掉 ⇒
    缺一条 ⇒ 红（线上形态：恢复的那一次请求被网关 **400** 顶回来，
    而日志里只有一句「模型调用失败」，看起来像模型故障）。

    ⚠️ 顺序断言也是必须的：数量对但顺序错，OpenAI 兼容网关同样拒绝
    （它按 `tool_calls` 的下标逐个匹配结果）。
    """
    t = _Tools(replayable=True)
    calls = [("a", "c_a"), ("b", "c_b"), ("c", "c_c")]
    payload = _snapshot(calls, [L.STEP_INTERRUPTED, L.STEP_INTERRUPTED_UNKNOWN,
                                L.STEP_PENDING])
    llm = _ScriptedLLM([_say("答")])

    await _resume(env, llm, [t.spec(n) for n, _ in calls], payload)

    ai = [m for m in llm.seen[0] if getattr(m, "tool_calls", None)]
    want = [tc["id"] for tc in ai[-1].tool_calls]
    got = [m.tool_call_id for m in _tool_msgs(llm.seen[0])]
    assert got == want, (
        f"喂给模型的工具结果与请求里的 id 不对齐或顺序不对：\n  请求 {want}\n  结果 {got}\n"
        "OpenAI 兼容网关会直接 400，而现象只是「模型调用失败」")


@pytest.mark.asyncio
async def test_a_second_pause_records_the_skipped_rows_as_settled(env):
    """🔴 补过「未执行」的 `pending` 行必须落成 `skipped`，不能再被补第二遍。

    变异：`_prepare_resume` 里 `row["state"] = STEP_SKIPPED` 那行删掉 ⇒ **新**快照里
    它还是 `pending` ⇒ 下一次恢复会**再补一条** `ToolMessage`（同一 id 两条）⇒ 红。

    线上形态：暂停 → 恢复 → 又暂停 → 再恢复。第二次恢复的请求里同一个
    `tool_call.id` 有两条结果，网关 400 —— 手工点不出来，只有反复暂停的任务会撞上。

    ⚠️ 断言对象必须是**这一次恢复写下的新快照**（`store.ckpt`），不是传进去的那份
    payload：`_prepare_resume` 里 `steps = [dict(r) for r in raw_steps]` 是**拷贝**，
    内存里那份入参根本不会被改。断言入参等于什么都没测（本用例第一版就是这么写的，
    在变异下**依然是绿的**）。
    ⚠️ 让恢复的这一轮落在 K0（`control_of` 恒返回 `pause`）⇒ 它必然写下新快照。
    """
    store = _FakeTaskStore(control="pause")
    t = _Tools(replayable=True)
    payload = _snapshot([("a", "c_a"), ("b", "c_b")], [L.STEP_DONE, L.STEP_PENDING],
                        outs={"c_a": "a 的结果"})
    llm = _ScriptedLLM([_say("答")])

    out = await _resume(env, llm, [t.spec("a"), t.spec("b")], payload, store=store)

    assert out["paused"] is True, "恢复的这一轮没停在 K0 —— 本用例的前提不成立"
    steps = store.ckpt["steps"]
    assert steps[0]["state"] == L.STEP_DONE
    assert steps[1]["state"] == L.STEP_SKIPPED, (
        f"补过的 `pending` 行在新快照里还是 {steps[1]['state']!r} —— "
        "下一次恢复会再补一条 `ToolMessage`，同一个 id 两条结果 ⇒ 网关 400")
    ids = [m.tool_call_id for m in _tool_msgs(
        messages_from_dict(store.ckpt["messages"]))]
    assert ids == ["c_a", "c_b"], f"新快照里的结果条数与调用对不上：{ids}"


# ═══════════════════════════════════════════════════════════
#  2. 孤儿快照 fail-closed
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_a_corrupt_snapshot_fails_closed_without_any_request(env):
    """🔴 结构不合法的快照 ⇒ 抛 `SnapshotCorrupt`，且**一个模型请求都没发**。

    变异：`_prepare_resume` 的 `_missing_rows(...)` 调用删掉（不校验）⇒ 异常不抛、
    模型被调一次 ⇒ 红。

    ⚠️ `llm.calls == 0` 是**本用例的重点**，比「抛了异常」更重要：这一档的存在意义
    就是「与其发一个注定被 400 的请求（然后把 400 当模型故障去查），不如在这里停住」。
    只断言异常类型的话，一个「先发请求、失败了再抛」的实现照样绿。
    """
    t = _Tools()
    payload = _snapshot([("a", "c_a"), ("b", "c_b")], [L.STEP_DONE, L.STEP_PENDING],
                        outs={"c_a": "a 的结果"})
    # 让快照「少一条 steps 行」：模型要求了 b，但记账里查无此人
    payload["steps"] = payload["steps"][:1]
    llm = _ScriptedLLM([_say("答")])

    with pytest.raises(L.SnapshotCorrupt):
        await _resume(env, llm, [t.spec("a"), t.spec("b")], payload)
    assert llm.calls == 0, "快照坏了却还是把请求发出去了 —— fail-closed 的意义就没了"


@pytest.mark.asyncio
async def test_a_duplicate_result_in_the_snapshot_is_rejected(env):
    """同一条 `ToolMessage` 出现两次同样是坏快照（网关会拒），必须 fail-closed。

    变异：`_missing_rows` 里「重复 id」那道检查删掉 ⇒ 不抛 ⇒ 红。

    ⚠️ 与「少一条」是**两个不同的坏法**：一个是快照被截断，一个是它被写了两遍
    （比如将来有人给 `_prepare_resume` 加一条「先全补一遍再重放」的循环）。
    """
    t = _Tools()
    payload = _snapshot([("a", "c_a")], [L.STEP_DONE], outs={"c_a": "结果"})
    msgs = messages_from_dict(payload["messages"])
    msgs.append(ToolMessage(content="又一次", tool_call_id="c_a", name="a"))
    payload["messages"] = messages_to_dict(msgs)
    llm = _ScriptedLLM([_say("答")])

    with pytest.raises(L.SnapshotCorrupt):
        await _resume(env, llm, [t.spec("a")], payload)
    assert llm.calls == 0


# ═══════════════════════════════════════════════════════════
#  3. 快照里的口径与工具集
# ═══════════════════════════════════════════════════════════

def test_the_snapshot_keeps_business_ctx_and_the_request_keeps_auth():
    """🔴 业务口径来自**快照**，认证事实来自**本次请求** —— 顺序反了就是提权。

    变异：`ctx_from_snapshot` 里 `data.update(...)` 与 `ToolCtx(**data)` 换位
    （先覆盖再过滤）⇒ 断言红。

    线上形态（两个方向都危险）：
    - 反过来取 ⇒ 恢复用的是**旧租户/旧用户**：一个已经离职的账号在快照里，
      恢复时带着旧权限复活；
    - 业务口径不取快照 ⇒ 答案**静默换了数据源**（用户以为在看 A 库，实际算了 B 库），
      没有任何地方会报错。
    """
    old = _ctx(tenant_id="t_old", username="bob", role="super_admin",
               datasource_id="ds9", db_name="biz", enable_masking=True, max_rows=7)
    auth = ToolCtx(tenant_id="t_new", username="alice", role="analyst")
    payload = {"ctx": asdict(old)}

    merged = L.ctx_from_snapshot(payload, auth)

    assert (merged.tenant_id, merged.username, merged.role) == ("t_new", "alice", "analyst"), (
        "认证事实取自快照 —— 一次恢复就等于用旧快照里的身份复活（提权面）")
    assert (merged.datasource_id, merged.db_name) == ("ds9", "biz")
    assert (merged.enable_masking, merged.max_rows) == (True, 7), (
        "业务口径没从快照恢复 —— 答案静默换了脱敏/行数口径")


def test_a_snapshot_without_ctx_is_corrupt():
    """快照里没有 `ctx`（本批之前写的旧快照）⇒ fail-closed，不按空口径跑。

    变异：`raise SnapshotCorrupt(...)` 改成 `return auth` ⇒ 断言红。
    ⚠️ 这一档**存在的理由**正是「旧快照」：字段是后加的，而库里可能已经有
    没写它的快照。不拦的话表现是「恢复成功但口径全空」—— 比失败难查得多。
    """
    with pytest.raises(L.SnapshotCorrupt):
        L.ctx_from_snapshot({"messages": []}, _ctx())


@pytest.mark.asyncio
async def test_resume_does_not_rewrap_untrusted_output(env):
    """🔴 重放出来的结果仍然**只有一层**不可信块（后处理链不许跑两遍）。

    变异：`_prepare_resume` 里重放那一支改成「拿 `row["out_final"]` 再包一次」
    ⇒ 计数变 2 ⇒ 红。

    线上面貌：`<untrusted_document>` 双层嵌套，外层标记里的「以下是外部内容」
    变成对**另一段标记文本**的说明 —— 极端情况下（截断切在标记中间）标记只出现半个，
    外部内容被当成可信内容读进去。这是提示词注入的入口。
    """
    t = _Tools(replayable=True, untrusted=True)
    payload = _snapshot([("ext", "c_ext")], [L.STEP_INTERRUPTED])
    llm = _ScriptedLLM([_say("答")])

    await _resume(env, llm, [t.spec("ext")], payload)

    content = _tool_msgs(llm.seen[0])[0].content
    assert content.count("<untrusted_document") == 1, (
        f"不可信块包了 {content.count('<untrusted_document')} 层（应为 1）—— "
        "恢复路径把后处理链跑了两遍")


@pytest.mark.asyncio
async def test_resume_tells_the_model_which_tools_went_missing(env):
    """恢复时工具集可能已经变了 ⇒ 消失的工具要**如实说**，且只此一处。

    变异：`_note_gone_tools(...)` 调用删掉 ⇒ 断言红。

    ⚠️ 判别力落在「拼进了第一条 System message」而不是「新增了一条」：
    多 system message 在各家 OpenAI 兼容网关上的接受度不一，所以实现是拼进去的
    （见 `_note_gone_tools` 的取舍）。只断言「出现过」的话，两种实现都绿。
    ⚠️ 没有消失的工具时**一个字符都不加**（第二条断言）—— 恢复出来的请求体与
    「根本没暂停过」那一轮越像越好。
    """
    t = _Tools()
    payload = _snapshot([("a", "c_a")], [L.STEP_DONE], outs={"c_a": "结果"},
                        tool_names=["a", "mcp__gone__tool"])
    llm = _ScriptedLLM([_say("答")])

    await _resume(env, llm, [t.spec("a")], payload)

    heads = [m for m in llm.seen[0] if isinstance(m, SystemMessage)]
    assert len(heads) == 1, f"system message 变成 {len(heads)} 条 —— 应当拼进第一条"
    assert "mcp__gone__tool" in heads[0].content and "已不可用" in heads[0].content, (
        "消失的工具没告诉模型 —— 它会去调一个这次没绑进请求的工具名，"
        "换来一句「没有名为 X 的工具」，再花一轮理解发生了什么")


@pytest.mark.asyncio
async def test_resume_does_not_ask_the_same_question_again(env):
    """🔴 恢复**不许**再追加一条 `HumanMessage(question)`、也不许灌历史。

    变异：`if resume_from is None:` 那圈护栏去掉 ⇒ 多一条 Human ⇒ 红。

    线上面貌：同一句话在上下文里出现两次，模型会把「同一个需求」当**第二次**
    要求（要么重复劳动、要么反过来问「你是想让我再做一次吗」）。
    历史同理：快照里已经是完整上下文，再灌一遍就是逐字重复的对话。
    """
    t = _Tools()
    payload = _snapshot([("a", "c_a")], [L.STEP_DONE], outs={"c_a": "结果"})
    llm = _ScriptedLLM([_say("答")])

    await _resume(env, llm, [t.spec("a")], payload)

    humans = [m for m in llm.seen[0] if isinstance(m, HumanMessage)]
    assert len(humans) == 1, (
        f"恢复后的上下文里有 {len(humans)} 条 Human —— 问句被重复问了")


# ═══════════════════════════════════════════════════════════
#  4. trace 回填（审计口径）
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_the_trace_is_back_filled_from_the_snapshot(env):
    """🔴 上一次执行里真跑过的调用**必须**出现在 trace 里。

    变异：`_prepare_resume` 里那段「回填 `done` 行」的循环删掉 ⇒ `agent_trace`
    只剩恢复之后跑的那些（本用例里是 0）⇒ 红。

    线上面貌：`agent_turns` 与审计里看起来「这个任务只调了 1 个工具」，
    与它实际干的活对不上 —— 而复盘（驾驶舱）正是靠 trace 回答「模型当时在干嘛」。
    ⚠️ `interrupted_unknown` 的行**不进** trace（第二条断言）：它到底有没有在远端
    执行过不可知，记成一次「成功/失败的工具调用」都是编的。
    """
    t = _Tools(replayable=True)
    payload = _snapshot([("a", "c_a"), ("b", "c_b"), ("c", "c_c")],
                        [L.STEP_DONE, L.STEP_INTERRUPTED, L.STEP_INTERRUPTED_UNKNOWN],
                        outs={"c_a": "a 的结果", "c_b": "b 的结果"})
    llm = _ScriptedLLM([_say("答")])

    out = await _resume(env, llm, [t.spec("a"), t.spec("b"), t.spec("c")], payload)

    assert [x["tool"] for x in out["agent_trace"]] == ["a", "b"], (
        f"trace 与真实调用对不上：{out['agent_trace']} —— "
        "已完成的两次要回填（上一次真的跑了），可重放的重放后也算一次，"
        "而「结果未知」那条两边都不记（第一次暂停时它也没进 trace）")
    assert out["agent_trace"][0]["ok"] is True


# ═══════════════════════════════════════════════════════════
#  5. 任务层：begin_resume 的幂等与早退
# ═══════════════════════════════════════════════════════════

class _Lock:
    """假租约：默认抢得到；`busy=True` 时抢不到。记下 `release` 的次数。"""

    def __init__(self, *, busy: bool = False):
        self.busy = busy
        self.acquired = 0
        self.released = 0

    def factory(self, name: str, timeout: float):
        self.name, self.timeout = name, timeout
        return self

    async def __aenter__(self) -> bool:
        self.acquired += 1
        return not self.busy

    async def __aexit__(self, *exc) -> None:
        self.released += 1


def _store(user: str = "alice") -> AgentTaskStore:
    return AgentTaskStore(TENANT, user)


def _paused_task(*, with_checkpoint: bool = True, answer: str = "半截答案",
                 ctx: ToolCtx | None = None,
                 user: str = "alice") -> tuple[AgentTaskStore, str]:
    """建一条 `paused` 的任务行（+ 一份快照）。

    ⚠️ `user` 必须与打端点的那张 JWT 对上 —— 作用域在 `WHERE` 里，
    对不上就是 404，而那种红看起来像「端点坏了」。
    """
    st = _store(user)
    tid = st.create("c00000000001", "问题", owner="ghost")
    if with_checkpoint:
        st.save_checkpoint(tid, _snapshot([("a", "c_a")], [L.STEP_INTERRUPTED],
                                          ctx=ctx))
    st.finish(tid, status=STATUS_PAUSED, owner="ghost", answer=answer,
              unfinished="任务已暂停，可以恢复继续。")
    return st, tid


def _job(st: AgentTaskStore, *, ctx: ToolCtx | None = None) -> runner.Job:
    return runner.Job(store=st, conversation_id="c00000000001", question="问题",
                      ctx=ctx or _ctx())


@pytest.fixture
def _no_real_execution(monkeypatch):
    """把 `_resume` 换成一个立即结束的桩 —— 端点/幂等用例不该真的跑循环。"""
    started: list[str] = []

    async def _stub(job, task_id, emit, payload, lease,
                       await_outcome=None):
        started.append(task_id)
        await lease.release()

    monkeypatch.setattr(runner, "_resume", _stub)
    return started


async def test_begin_resume_claims_the_row_and_starts_exactly_one_body(
        _no_real_execution):
    """🔴 幂等：第二次恢复（此时状态已是 `running`）**抢不到就是抢不到**。

    变异：`claim_resume` 的谓词放宽成 `IN ('paused','running')` ⇒ 第二次也返回
    `'started'`、`_resume` 被起两次 ⇒ 红（线上形态：连点两次恢复，
    任务跑两遍、有副作用的外部工具被调两次）。
    """
    st, tid = _paused_task()
    lock = _Lock()

    first = await runner.begin_resume(_job(st), tid, lambda _e: None,
                                      lock=lock.factory)
    second = await runner.begin_resume(_job(st), tid, lambda _e: None,
                                       lock=lock.factory)
    await asyncio.sleep(0)      # 让第一个执行体跑完

    assert first == "started"
    assert second == "conflict", (
        f"第二次恢复返回 {second!r} —— 状态已经不在 `paused` 了，"
        "必须由 `WHERE status='paused'` 挡住（零状态变更）")
    assert _no_real_execution == [tid], (
        f"执行体起了 {len(_no_real_execution)} 次 —— 幂等被打穿")
    row = st.get(tid)
    assert row["status"] == STATUS_RUNNING
    assert row["resume_count"] == 1, (
        "`resume_count` 涨了不止一次 —— 说明有两次 CAS 都赢了")


async def test_begin_resume_conflicts_while_the_task_is_running():
    """任务**正在跑**（`running`）时点恢复 ⇒ 也是 409。

    变异：同上的谓词放宽 ⇒ 红。⚠️ 与上一条分开写是有意的：上一条是「恢复过一次」，
    这条是「恢复过、正跑着、又点了一次」，两条写死的是**同一条谓词**
    （`WHERE status='paused'`），但是两个都能点出来的用户故事。

    ⚠️ 这条任务**必须有断点**才是有效用例：`begin_resume` 的**第一步**是读断点
    （没有就 `'no_checkpoint'`，零状态变更），所以「running 但没有断点」这一格
    走的根本不是 CAS 那条路。这不是漏洞 —— 它对用户的回答是诚实的
    （「没有可恢复的起点」），且这一格在界面上不可达（前端只在 `paused` 行上给
    「恢复」按钮）。
    """
    st, tid = _paused_task()
    # 模拟「恢复过、正在跑」：CAS 已经赢了（状态 running + owner 是本副本）
    assert st.claim_resume(tid, owner=runner.INSTANCE_ID) is True
    lock = _Lock()

    out = await runner.begin_resume(_job(st), tid, lambda _e: None, lock=lock.factory)

    assert out == "conflict", "正在跑的任务被允许再恢复一次"
    assert lock.released == 1, "CAS 没赢却没有还锁 —— 这个任务再也恢复不了了"


async def test_begin_resume_without_a_checkpoint_changes_nothing():
    """没有断点 ⇒ `'no_checkpoint'`，**状态一个字节都不改**（仍 `paused`）。

    变异：`if not payload: return "no_checkpoint"` 删掉（继续往下走）⇒
    任务被置成 `running` 却没有可跑的上下文 ⇒ 永远卡住 ⇒ 红。

    ⚠️ 为什么不是 `'conflict'`/409 之外的第三档错误码：这两件事对用户的意义不同 ——
    「状态不对，再点一次也没用」与「这个任务没有可恢复的起点」。
    前端要据此给不同的话（前者是「已恢复过了」，后者是「无法恢复，请重新提问」）。
    """
    st, tid = _paused_task(with_checkpoint=False, user="agent_user")
    lock = _Lock()

    out = await runner.begin_resume(_job(st), tid, lambda _e: None, lock=lock.factory)

    assert out == "no_checkpoint"
    assert st.get(tid)["status"] == STATUS_PAUSED, "没断点却改了状态"
    assert lock.acquired == 0, "没断点就不该去抢租约（抢了还得还）"


async def test_begin_resume_is_busy_when_another_replica_holds_the_lease():
    """🔴 另一个副本正在恢复它 ⇒ `'busy'`，**零状态变更**（连 CAS 都不做）。

    变异：把抢租约那一步放到 `claim_resume` **之后** ⇒ 状态先被改掉 ⇒ 红
    （线上形态：请求返回 409，但任务行已经变成 `running` 了 —— 界面上它卡在
    「正在跑」，而**没有任何执行体**在跑它）。
    """
    st, tid = _paused_task()
    lock = _Lock(busy=True)

    out = await runner.begin_resume(_job(st), tid, lambda _e: None, lock=lock.factory)

    assert out == "busy"
    assert st.get(tid)["status"] == STATUS_PAUSED, (
        "抢不到租约却改了状态 —— 任务行变成 running 而没人跑它")
    assert st.get(tid)["resume_count"] == 0


async def test_a_corrupt_ctx_snapshot_is_parked_as_failed():
    """🔴 快照里的 `ctx` 坏了 ⇒ 任务落 `failed`，**不留在 `paused`**。

    变异：`except SnapshotCorrupt` 那一支改成 `return "conflict"` ⇒ 断言红。

    线上形态：一条永远点不动的暂停行 —— 每次点恢复都 409，用户只能放弃它。
    `failed` 才是诚实的收敛（和启动对账「无断点 ⇒ failed」同一条处置）。
    ⚠️ 落 `failed` 必须在 `claim_resume` **之后**：`finish` 是 CAS on
    `owner_instance`，而 owner 正是 CAS 写进去的那个值（写在前面会 `rowcount=0`，
    表现是「置 failed 静默没生效」，任务行仍是 `paused`）。
    """
    st, tid = _paused_task(ctx=ToolCtx(tenant_id="t", username="u"))
    payload = st.load_checkpoint(tid)
    payload.pop("ctx")                      # 旧快照没有这一项
    st.save_checkpoint(tid, payload)
    lock = _Lock()

    out = await runner.begin_resume(_job(st), tid, lambda _e: None, lock=lock.factory)

    assert out == "corrupt"
    row = st.get(tid)
    assert row["status"] == STATUS_FAILED, (
        f"坏快照的任务停在 {row['status']!r} —— 界面上是一条永远点不动的暂停行")
    assert lock.released == 1, "早退路径没还锁"


async def test_a_second_pause_keeps_the_previous_partial_answer(monkeypatch):
    """🔴 恢复后又挂起，且这次一个字都没生成 ⇒ **上一次的半截答案必须留住**。

    变异：`_execute` 里那段 `if resume_from is not None and prior_answer and not ...`
    删掉 ⇒ 库里的 `answer` 变成空串 ⇒ 红。

    线上形态：用户刷新后看到一条**没有答案**的暂停任务 —— 而他在第一次的流里
    明明已经看见模型说了一半，会以为平台把内容弄丢了（也就不敢点恢复了）。

    ⚠️ 这里必须走**真的** `_execute`：那条兜底在它里面。
    （初版用 `_no_real_execution` fixture 把 `_resume` 桩掉了 —— 那等于把被测的
    那一段一起桩掉，于是任务永远停在 `running`，断言必然红。桩只能桩到
    `run_agent` 这一层，恢复链路剩下的必须真跑。）
    """
    st, tid = _paused_task(answer="半截答案")

    async def _fake_agent(question, ctx, *, history=None, on_event=None,
                          store=None, task_id="", resume_from=None,
                          await_outcome=None):
        assert resume_from is not None, "这一次是恢复，必须带着快照进去"
        # 🔴 把信号翻起来才是「又挂起了一次」的**唯一**判据：`_emit_terminal` 读的是
        # `signal.hit`，不读返回值里的 `paused`。少了这一行，终态就是 `done`。
        control.current().hit = True
        control.current().kind = control.CONTROL_PAUSE
        return {"answer": "", "agent_trace": [], "tools_available": ["a"],
                "note": "", "unfinished": "任务已暂停，可以恢复继续。",
                "iters": 1, "elapsed_ms": 1, "max_iters": 5, "paused": True,
                "pause_kind": "pause"}

    monkeypatch.setattr(runner, "run_agent", _fake_agent)

    out = await runner.begin_resume(_job(st), tid, lambda _e: None,
                                    lock=_Lock().factory)
    assert out == "started"
    for _ in range(50):
        await asyncio.sleep(0.01)
        if st.get(tid)["status"] == STATUS_PAUSED:
            break

    row = st.get(tid)
    assert row["status"] == STATUS_PAUSED
    assert row["answer"] == "半截答案", (
        f"上一次的半截答案被抹成了 {row['answer']!r} —— 用户刷新后看到一条空白任务")


# ═══════════════════════════════════════════════════════════
#  6. 端点层：状态码 / 越权 = 404 / 剥掉 grant
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-agent-resume-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _api_user(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("agent_user", "Agent@12345", TENANT, role="analyst")


def _api(user: str = "agent_user", role: str = "analyst"):
    """带 JWT 的测试客户端（与 `test_agent_api._client` 同一形状）。"""
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.main import app

    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(user, TENANT, role)}"})


def _open_the_gate(monkeypatch):
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features",
                        lambda _tid: {"agent": True, "nl2sql": True})


def _task_for_api(user: str = "agent_user", *,
                  status: str = STATUS_RUNNING) -> str:
    """建一条归 `user` 的任务行（终态用 `finish` 落）。"""
    st = _store(user)
    tid = st.create("c00000000001", "问题", owner="ghost")
    if status != STATUS_RUNNING:
        assert st.finish(tid, status=status, owner="ghost", answer="答"), (
            f"没能把 {tid} 落成 {status} —— 后续断言的前提不成立")
    return tid


def test_another_users_task_is_404_on_every_endpoint(_api_user, monkeypatch):
    """🔴 越权一律 **404**（不是 403）—— 403 等于承认「这条 id 存在」，可被枚举。

    变异：把端点里的 `_require_task` 换成不带作用域的直查 ⇒ 别人的任务被读出来，
    这里变成 200 ⇒ 红。（作用域写在 `AgentTaskStore._scoped` 的 `WHERE` 里，
    所以「别人的行」从来**没有被读进过进程**，不是读进来再比对。）

    ⚠️ 七个端点**逐个**点名（不写成参数化循环里的一个字符串列表）：漏挂一个
    作用域检查就是一条越权通道，而参数化只能证明「我列出来的那些对」——
    将来加了第八个端点，这个用例不会提醒任何人。
    """
    _open_the_gate(monkeypatch)
    tid = _task_for_api("alice")          # 属于 alice，不是 agent_user
    c = _api()

    assert c.get(f"/api/v1/agent/tasks/{tid}").status_code == 404
    assert c.post(f"/api/v1/agent/tasks/{tid}/pause").status_code == 404
    assert c.post(f"/api/v1/agent/tasks/{tid}/stop").status_code == 404
    assert c.post(f"/api/v1/agent/tasks/{tid}/resume").status_code == 404
    assert c.post(
        f"/api/v1/agent/tasks/{tid}/decisions/d1/approve").status_code == 404
    assert c.post(
        f"/api/v1/agent/tasks/{tid}/decisions/d1/reject").status_code == 404
    # 列表也必须看不见它 —— 否则 id 就从列表里泄出去了
    listed = [t["id"] for t in c.get("/api/v1/agent/tasks").json()["tasks"]]
    assert tid not in listed, "别人的任务出现在我的列表里"


def test_a_task_that_never_existed_is_also_404(_api_user, monkeypatch):
    """「不存在」与「不归你」在调用方看来必须是**同一件事**。

    变异：`_require_task` 取不到时抛 403 / 500 ⇒ 红。
    """
    _open_the_gate(monkeypatch)
    assert _api().get("/api/v1/agent/tasks/nosuchtask00").status_code == 404


def test_the_task_list_returns_only_non_terminal_tasks(_api_user, monkeypatch):
    """🔴 列表**只回非终态**。

    变异：`active()` 去掉 `~status.in_(TERMINAL_STATUSES)` ⇒ 终态任务也回来 ⇒ 红。
    线上形态：终态任务随时间无限增长，而「刷新后找回还在跑的那个」这个用途
    **只需要那几条**；全量回来的话，用户第一眼看到的是历史垃圾，
    真正在跑的那条被挤到后面（列表还有 100 条硬上限，会被历史挤爆）。
    """
    _open_the_gate(monkeypatch)
    live = _task_for_api("agent_user", status=STATUS_RUNNING)
    waiting = _task_for_api("agent_user", status=STATUS_WAITING_HUMAN)
    _task_for_api("agent_user", status=STATUS_COMPLETED)
    _task_for_api("agent_user", status=STATUS_FAILED)

    ids = [t["id"] for t in _api().get("/api/v1/agent/tasks").json()["tasks"]]
    assert set(ids) == {live, waiting}, f"列表里混进了终态任务：{ids}"


def test_pending_decisions_never_leak_the_grant_id(_api_user, monkeypatch):
    """🔴 待决行回吐时**必须剥掉 `grant_id`**。

    变异：`get_task` 里那行字典推导去掉（原样回吐）⇒ 红。
    `grant_id` 是服务端签发的一次性凭证；把它交给客户端，
    就等于提供了一个「我说我已确认」的 bearer 值 —— 而本批的红线正是
    **绝不让客户端自称已确认**（客户端批准用 `decision_id`，永远不需要 grant）。
    """
    _open_the_gate(monkeypatch)
    tid = _task_for_api("agent_user", status=STATUS_WAITING_HUMAN)
    d = _store("agent_user").add_decision(tid, tool="mcp__x__do", args={"a": 1})
    assert d is not None and d["grant_id"], "播种失败：待决行没有签发 grant"

    body = _api().get(f"/api/v1/agent/tasks/{tid}").json()
    assert body["pending_decisions"], "待决行没出现在任务详情里"
    for row in body["pending_decisions"]:
        assert "grant_id" not in row, f"grant_id 泄给了客户端：{row}"
        # 入参是给审批人看的，必须照回（否则审批人在盲批）。
        # ⚠️ 值被 `add_decision` **逐字段 `str()` 过**（`{"a": 1}` → `{"a": "1"}`）——
        # 这是给审批人看的"定格文本"的既定口径，不是丢信息：模型给的 args 形状
        # 不可控（可能是嵌套对象/超大串），原样存不下就得截断，而**截断必须发生在
        # 存的那一刻**，否则审批人看到的与工具真收到的可以不一致。
        assert row["tool"] == "mcp__x__do" and row["args"] == {"a": "1"}


def test_pause_writes_the_control_column_and_answers_202(_api_user, monkeypatch):
    """暂停 ⇒ **202** + 信号列真的写进去了。

    变异（两条独立的）：① 路由去掉 `status_code=202` ⇒ 回到 200 ⇒ 红；
    ② 端点不写信号列 ⇒ `control_of` 为空 ⇒ 红。

    🔴 为什么必须是 202 而不是 200：200 的语义是「做完了」，而这里执行体
    **还没处理**（不可重放的工具在途时最坏要等它自己的超时上限）。
    前端据此必须有第三态「暂停中…」，状态码给成 200 就是在骗它。
    ⚠️ 202 只代表**请求已受理**，不代表已暂停 —— 这正是下面只断言信号列、
    不假设状态已经变成 `paused` 的原因。
    """
    _open_the_gate(monkeypatch)
    tid = _task_for_api("agent_user", status=STATUS_RUNNING)
    c = _api()

    r = c.post(f"/api/v1/agent/tasks/{tid}/pause")
    assert r.status_code == 202, f"暂停回的是 {r.status_code}，前端会当成已完成"
    assert r.json()["status"] == "signalled"
    assert _store("agent_user").control_of(tid) == "pause", (
        "端点回了 202，但信号列没写进去 —— 执行体永远不会停下来")

    # 任务本身此刻仍是 running（执行体还没轮询到）—— 断言这不是实现漏了
    assert _store("agent_user").get(tid)["status"] == STATUS_RUNNING


def test_stopping_a_finished_task_is_409_not_202(_api_user, monkeypatch):
    """终态任务上的暂停/终止 ⇒ **409**（这是「状态不允许」，不是「没找到」）。

    变异：`_request_control` 把 `'terminal'` 也当成 202/200 ⇒ 红。
    线上形态：用户对着一条早就跑完的任务点终止，界面回「已受理」，
    而实际什么都没发生 —— 他会一直等一个永远不会来的状态变化。
    """
    _open_the_gate(monkeypatch)
    tid = _task_for_api("agent_user", status=STATUS_COMPLETED)
    c = _api()

    assert c.post(f"/api/v1/agent/tasks/{tid}/pause").status_code == 409
    assert c.post(f"/api/v1/agent/tasks/{tid}/stop").status_code == 409


def test_stop_on_a_paused_task_lands_the_terminal_state_right_away(
        _api_user, monkeypatch):
    """`paused` 上的终止**当场**落终态（那两个状态下没有人在读信号列）。

    变异：去掉 `request_control` 里那段 `paused`/`waiting_human` 的分支
    （一律只写信号列）⇒ 状态仍是 `paused` ⇒ 红。
    线上形态：用户点了终止，界面还是「已暂停」，他会以为按钮坏了 ——
    而那条任务**永远不会**变成 failed（没有执行体在读那一列）。
    """
    _open_the_gate(monkeypatch)
    tid = _task_for_api("agent_user", status=STATUS_PAUSED)

    r = _api().post(f"/api/v1/agent/tasks/{tid}/stop")
    assert r.status_code == 202
    assert r.json()["status"] == "stopped"
    assert _store("agent_user").get(tid)["status"] == STATUS_FAILED


def test_resume_without_a_checkpoint_is_409(_api_user, monkeypatch):
    """没有断点的 `paused` 任务 ⇒ 恢复 **409** + 一句说得清的原因。

    变异：`begin_resume` 里去掉 `if not payload: return "no_checkpoint"`
    直接往下走 ⇒ 空快照被当成损坏 ⇒ 任务被置成 `failed`（**状态被改了**，
    而正确行为是**一字节都不动**）⇒ 红。

    🔴 这里必须钉**两句**：① 状态码 409；② **任务行没被改过**。
    只钉状态码是不够的 —— `'corrupt'` 分支也是 409，而它的后果完全不同
    （把一条本来还能救的任务打成终态）。文案断言是第三条钉子，
    免得将来有人把两种 409 合并成一句「无法恢复」。
    """
    _open_the_gate(monkeypatch)
    st, tid = _paused_task(with_checkpoint=False, user="agent_user")

    r = _api().post(f"/api/v1/agent/tasks/{tid}/resume")
    assert r.status_code == 409
    assert "没有可用的断点" in r.json()["detail"], (
        f"409 的两种原因被混成了一句：{r.json()['detail']}")
    assert st.get(tid)["status"] == STATUS_PAUSED, "被拒的恢复不该改动任务状态"


def test_resume_answers_202_and_hands_the_body_over_to_the_runner(
        _api_user, monkeypatch, _no_real_execution):
    """恢复 ⇒ **202**，且真的把执行体起起来了（不是「已受理但忘了跑」）。

    变异：路由 `status_code` 去掉 ⇒ 200 ⇒ 红；`begin_resume` 不调 ⇒
    `_no_real_execution` 那个列表为空 ⇒ 红。

    🔴 这里**桩掉 `_resume`**：端点层要验的是「受理 + 状态码 + 交棒」，
    真跑循环是 `test_agent_resume.py` 前五节的事（而且 HTTP 请求里没法等它）。
    """
    _open_the_gate(monkeypatch)
    st, tid = _paused_task(user="agent_user")

    r = _api().post(f"/api/v1/agent/tasks/{tid}/resume")
    assert r.status_code == 202, f"恢复回的是 {r.status_code}"
    assert r.json()["status"] == "started"
    assert _no_real_execution == [tid], (
        f"受理了 202 却没有把任务交给执行体：{_no_real_execution}")
    assert st.get(tid)["status"] == STATUS_RUNNING, "CAS 没把行交出去"


def test_a_decision_is_404_for_a_missing_or_mismatched_pair(
        _api_user, monkeypatch):
    """`decision_id` 与 `task_id` **必须同时匹配**，且「不匹配」要回 404 而不是 409。

    变异（两条独立的）：
    ① `decide` 的 `WHERE` 去掉 `DecModel.task_id == task_id` ⇒ 拿别的任务的决定 id
       就能批准我这个任务上的高危调用 ⇒ 第二条断言变 200 ⇒ 红；
    ② 失败路径不做探测、一律回 `'conflict'` ⇒ 第一条断言变 409 ⇒ 红
       （线上形态：调用方把 id 写错了，而界面告诉他「已经决过了」——
       他会去找那条不存在的记录，而不是去查自己的 id）。

    线上形态：① 是一个能用**别的任务**的待决项去换自己任务通行证的越权。
    """
    _open_the_gate(monkeypatch)
    tid = _task_for_api("agent_user", status=STATUS_WAITING_HUMAN)
    other = _task_for_api("agent_user", status=STATUS_WAITING_HUMAN)
    d = _store("agent_user").add_decision(other, tool="t", args={})
    c = _api()

    assert c.post(
        f"/api/v1/agent/tasks/{tid}/decisions/nosuchid00/approve"
    ).status_code == 404
    assert c.post(
        f"/api/v1/agent/tasks/{tid}/decisions/{d['id']}/approve"
    ).status_code == 404, "别的任务上的待决项被拿来批准了这个任务"


def test_a_decision_can_only_be_made_once(_api_user, monkeypatch,
                                          _no_real_execution):
    """待决项**只能决一次**：第二次 ⇒ 409。

    变异：`decide` 的谓词去掉 `DecModel.status == DECISION_PENDING` ⇒
    第二次也返回 `'ok'` ⇒ 红。线上形态：批准被重放，
    而同一条待决项背后是一次**有副作用**的工具调用。

    🆕 HITL 接线之后这条任务**必须有断点**：批准除了落决定，还会由端点把执行体接回去
    （`runner.begin_after_decision`），而那一步的第一步就是读断点 ——
    没有断点会被当场收敛成 `failed`（「已决定但接不回去」是一个纯粹的谎：
    界面显示「运行中」而没有任何人在跑它）。本用例要验的是 `decide` 的 CAS 与
    它那句「放回 running」，所以照真实形态播一份快照；
    `_no_real_execution` 把 `_resume` 桩掉，免得 HTTP 请求里真去跑循环。
    """
    _open_the_gate(monkeypatch)
    tid = _task_for_api("agent_user", status=STATUS_WAITING_HUMAN)
    st = _store("agent_user")
    # ⚠️ 快照里的 `decision_id` 要用**真实**那一条 —— 它是恢复时唯一的线索
    d = st.add_decision(tid, tool="t", args={})
    st.save_checkpoint(tid, _snapshot([("t", "c_t")], [L.STEP_AWAITING],
                                      decision_ids={"c_t": d["id"]}))
    c = _api()
    url = f"/api/v1/agent/tasks/{tid}/decisions/{d['id']}/approve"

    assert c.post(url).status_code == 200
    assert c.post(url).status_code == 409, "同一条待决项被批准了两次"
    assert _no_real_execution == [tid], (
        f"批准没有把执行体接回去：{_no_real_execution}")
    assert st.get(tid)["status"] == STATUS_RUNNING, (
        "批准之后任务没被放回 running —— 执行体在那个边界上没有东西可接")


# ═══════════════════════════════════════════════════════════
#  7. 🔴 断点快照与「模型看到的历史」之间的那道墙
# ═══════════════════════════════════════════════════════════

_MARKER = "SNAPSHOT-TOOL-OUTPUT-9f3a7c"


async def test_a_checkpoint_never_reaches_the_model_history(monkeypatch):
    """🔴 断点快照**永不进** `history()` —— 它是恢复用的，不是复盘用的。

    变异：`conversation_store.history()` 顺带读 `agent_task_checkpoints`
    （或恢复路径把快照里的 `ToolMessage` 塞进某条轮次的 `answer`）⇒
    下面两处断言都会看到 `_MARKER` ⇒ 红。

    🔴 为什么这条值得单独立一个用例，而不是靠「那张表里没存这些」这句话：
    `history()` 的产物是**回灌给模型的上下文**，而快照里存的是工具结果的**原文**
    （`<untrusted_document>` 块、外部接口返回的业务数据）。
    它们一旦混进去，模型会把「上一轮发生过的一次工具调用」当成**既定事实**继续推
    —— 这正是 `models/agent.py::AgentTurn` 那段建模决定（不存工具轮次）
    要避免的东西，而阶段 2 新加的这张表**有能力**把那道墙拆掉。

    ⚠️ 顺带钉死冒烟判据 ③：**挂起 → 恢复跑完，`agent_turns` 只有一行**。
    落两行的话上下文与会话复盘都会翻倍（`history()` 一次回灌两遍同一问一答）。
    """
    from octoever.agent.conversation_store import AgentConversationStore

    conv_store = AgentConversationStore(TENANT, "alice")
    conv_id = conv_store.create()
    st = _store()
    tid = st.create(conv_id, "问题", owner="ghost")
    # 快照里带着一段**一眼认得出**的工具结果（`done` 行 ⇒ 它有 out_final）
    st.save_checkpoint(tid, _snapshot([("a", "c_a")], [L.STEP_DONE],
                                      outs={"c_a": f"<untrusted_document>{_MARKER}"}))
    st.finish(tid, status=STATUS_PAUSED, owner="ghost", answer="半截答案",
              unfinished="任务已暂停，可以恢复继续。")

    # ① 挂起那一轮**根本没有轮次行**（半截答案不是答案）
    assert conv_store.history(conv_id) == [], "挂起的那一次落了轮次"
    assert _MARKER not in repr(conv_store.history(conv_id))

    async def _fake_agent(question, ctx, *, history=None, on_event=None,
                          store=None, task_id="", resume_from=None,
                          await_outcome=None):
        assert resume_from is not None
        return {"answer": "答完了", "agent_trace": [], "tools_available": [],
                "note": "", "unfinished": "", "iters": 2, "elapsed_ms": 1,
                "max_iters": 5}

    monkeypatch.setattr(runner, "run_agent", _fake_agent)
    job = runner.Job(store=st, conversation_id=conv_id, question="问题",
                     ctx=_ctx(), conv_store=conv_store)

    assert await runner.begin_resume(job, tid, lambda _e: None,
                                     lock=_Lock().factory) == "started"
    for _ in range(50):
        await asyncio.sleep(0.01)
        if st.get(tid)["status"] == STATUS_COMPLETED:
            break

    # ② 恰好一行轮次 —— 挂起那次不落，恢复跑完落
    # （`task_id` 那个子链接由 `test_agent_runner.py::test_the_turn_row_carries_the_task_link_
    #  and_the_iters_cap` 直接读模型钉死；`turns()` 的读面**故意不暴露**它 ——
    #  前端拿它没用，多一个字段就多一个将来会被误用的形状。）
    turns = conv_store.turns(conv_id)
    assert len(turns) == 1, (
        f"轮次行有 {len(turns)} 条，冒烟判据是**一条**：{[t['answer'] for t in turns]}")

    # ③ 历史里只有「问 + 答」，快照那段原文一个字都没混进来
    hist = conv_store.history(conv_id)
    assert hist == [("问题", "答完了")], hist
    assert _MARKER not in repr(hist), "快照里的工具结果混进了模型上下文"
    assert "untrusted_document" not in repr(hist), (
        "不可信块的原文进了模型上下文 —— 模型会把它当成既定事实")


# ═══════════════════════════════════════════════════════════
#  总耗时**跨尝试累计**（2026-11-08 用户报障「计算不对」）
# ═══════════════════════════════════════════════════════════

def test_snapshot_payload_带着累计墙钟():
    """快照里必须存**到这次暂停为止、跨所有尝试**的毫秒数。

    变异：把 `_snapshot_payload` 里那个键删掉（或改成 `int(elapsed_ms)` 不夹负）
    ⇒ 恢复时前面的时间整段丢失，总耗时报小一个数量级。
    """
    p = L._snapshot_payload([], [], [], 3, "问题", _ctx(), elapsed_ms=4321)
    assert p["elapsed_ms"] == 4321, "快照没带累计墙钟 —— 恢复之后总耗时只剩最后一段"
    # ⚠️ 负数/垃圾值一律夹成 0：恢复侧拿它做加法，负数会让总耗时**静默变小**
    assert L._snapshot_payload([], [], [], 3, "问题", _ctx(),
                               elapsed_ms=-5)["elapsed_ms"] == 0


@pytest.mark.asyncio
async def test_resume_reports_prior_attempts_elapsed(env):
    """恢复跑完的 `elapsed_ms` = 快照里的累计 + 这一次的墙钟。

    🔴 为什么这是**终局数字的判据**：`file_export` 这类 `needs_approval` 的工具
    每次都先暂停、批准后走恢复 ⇒ 用户看到的「总耗时」几乎总是这条路的产物。
    变异：把 `run_agent` 里 `prior_elapsed_ms` 恒置 0 ⇒ 下面那个 `>= 5000` 变红。
    """
    payload = _snapshot([], [])
    payload["elapsed_ms"] = 5000
    out = await _resume(env, _ScriptedLLM([_say("答完了")]), [], payload)
    assert out["elapsed_ms"] >= 5000, (
        f"恢复后的总耗时 {out['elapsed_ms']}ms 掉了暂停前那 5000ms —— "
        "用户看到的就是「跑了很久，显示 5 秒」")

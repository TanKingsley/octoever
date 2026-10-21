"""挂起唤醒（C 批）：**挂起点 / 终局谓词 / 第三把 CAS / 超期 / 终止 / 409 / 并发**。

被测对象是「让一条调度任务等采集跑完再继续」这条链路，与 `test_agent_task_notice.py`
（通知那一半）**刻意分开**：两半的失效方向完全不同 —— 这一半错了是「任务永远挂着」
或「模型拿到一个不存在的采集结果」，那一半错了是「该推的不推 / 不该推的推了」。
合成一个文件的话，「修好了哪一半」在读测试报告时看不出来。

分四层，彼此不重叠：

1. **循环层**（`loop.run_agent`）：挂起点在 K3′（工具**结果拿到之后**）、ref 从
   注册表声明的纯函数里取、`replayable=False` 的那一步**不被重放**。
2. **收敛器层**（`awaiter.decide_outcome` / `sweep_awaited`）：终局谓词表 ——
   四类「不能唤醒」与一条「必须唤醒」。
3. **任务层**（`task_store.request_control` / `runner.begin_awaited`）：
   等待期的终止当场落终态、第三把 CAS 的幂等。
4. **端点层**：`/resume` 在 `waiting_event` 上必须 409。

🔴 本仓铁律：**没红的用例是空用例** —— 每条 docstring 里写明变异。

⚠️ 假 store / 假 LLM 的脚手架与 `test_agent_resume.py` **同一形状**（那两条路
共用同一段恢复主体，脚手架漂开的话两边测的就不是同一件事了）。
"""

from __future__ import annotations

import asyncio
import copy
from dataclasses import asdict
from datetime import timedelta

import pytest
from langchain_core.messages import AIMessageChunk, ToolMessage

import octoever.agent.loop as L
from octoever.agent import awaiter, control, runner
from octoever.agent.registry import ToolCtx, ToolSpec
from octoever.agent.task_store import (
    AWAIT_KIND_CRAWL_RUN,
    CONTROL_STOP,
    DECISION_APPROVED,
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_RUNNING,
    STATUS_WAITING_EVENT,
    AgentTaskStore,
    now,
)

# 🔴 **用真解析器**（不是本文件自己写一个 `split("run_id=")`）：挂起能不能发生，
# 全靠 `_crawl_run` 的返回文本与这个函数**共用同一个标记**（`_AWAIT_REF_TAG`）。
# 在用例里另写一份解析 = 把这条耦合从被测范围里挪走，而它正是最容易漂的一处
# （漂了的表现不是报错，是**任务从此不再挂起**）。
from octoever.agent.tools import _SNAPSHOT_BLOCK_TAG, _crawl_run_ref

TENANT = "default"
_CHUNK = 30


# ═══════════════════════════════════════════════════════════
#  脚手架（形状照 `test_agent_resume.py`）
# ═══════════════════════════════════════════════════════════

def _ctx(**kw) -> ToolCtx:
    return ToolCtx(**{"tenant_id": "t_await", "username": "alice", **kw})


def _say(text: str) -> list[AIMessageChunk]:
    return [AIMessageChunk(content=text[i:i + _CHUNK])
            for i in range(0, len(text), _CHUNK)] or [AIMessageChunk(content="")]


def _call(name: str, index: int = 0) -> list[AIMessageChunk]:
    """一次工具调用的分块流（`args` 分两片，模拟真实流式）。"""
    raw = "{}"
    return [
        AIMessageChunk(content="", tool_call_chunks=[
            {"name": name, "args": raw[: len(raw) // 2],
             "id": f"c_{name}_{index}", "index": index}]),
        AIMessageChunk(content="", tool_call_chunks=[
            {"name": None, "args": raw[len(raw) // 2:], "id": None, "index": index}]),
    ]


class _ScriptedLLM:
    """脚本化假 LLM，**记下每次实际收到的 messages**。

    🔴 `seen` 是「注入的正文对不对」唯一的判别力来源 —— 那段正文不出现在返回值里，
    只断言 `paused` / 状态列的话，一个把「状态未知」写成「已完成」的实现
    对它是**完全透明**的（而那正是本批最贵的失效：模型据此编一份采集结果）。
    """

    model_name = "await-model"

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
    """假工具集：`crawl_run` 的 handler 回一段**带 `run_id=` 标记**的文本。

    🔴 文本里带**调用序号**是有意的：A2 的判据是「这一步有没有被重放」，
    而「重放一次」除了调用计数之外，还应该在**喂给模型的那条 `ToolMessage`**
    里看得出来。只靠 `n` 一个判据的话，`n` 的读法写错（清空时机、初始值）
    就会静默变绿 —— 两个独立判据指向同一件事才算钉住。
    """

    def __init__(self, *, ref: str = "run_0001", with_tag: bool = True):
        self.ref = ref
        self.with_tag = with_tag
        self.n: dict[str, int] = {}

    def spec(self, name: str, *, needs_approval: bool = False) -> ToolSpec:
        async def _handler(_args, _ctx):
            self.n[name] = self.n.get(name, 0) + 1
            if not self.with_tag:
                # `_crawl_run` 的**三个「说不清」出口**（格式不认识 / 状态不是 started
                # / 没给 run_id）返回的都是这种失败文案 —— 里面没有那个标记。
                return f"{name} 的结果（第 {self.n[name]} 次）"
            # 🔴 这段文本与 `tools._crawl_run` 的**成功返回值同形**（尤其：`run_id=`
            # 后面紧跟的是 `。`）。`_crawl_run_ref` 的停止符集合是
            # 「空白 + `。，；、）」』】`」—— 中间插一个中文左括号之类的字符，
            # 解析出来的 ref 就会带上尾巴，而**用例里的假文本若比真文本宽松**，
            # 这里就是绿的而线上是坏的。
            return (f"已开始采集：源 `s1`，任务号 run_id={self.ref}。"
                    f"（这是第 {self.n[name]} 次调用）抓取在**后台**进行、不等它抓完。")

        return ToolSpec(name=name, description=f"测试工具 {name}",
                        input_schema={"type": "object", "properties": {}},
                        readonly=True, handler=_handler,
                        # 🔴 `replayable=False` 是**前提**，不是巧合：
                        # `crawl_run` 重放一次 = 再烧一次不可撤销的当日配额。
                        replayable=False,
                        # 🔴 真 `CRAWL_RUN` 就是 `needs_approval=True`
                        # （[tools.py:1296](src/octoever/agent/tools.py#L1296)）⇒
                        # 默认 False 只是为了让 A1/A2 那些用例直接跑主循环；
                        # 「批准 + 挂起」这条**真实**组合由 A12 点名。
                        needs_approval=needs_approval,
                        awaits_event=AWAIT_KIND_CRAWL_RUN,
                        await_ref_of=_crawl_run_ref)

    def plain(self, name: str) -> ToolSpec:
        """一个**不声明** `awaits_event` 的普通工具（对照物）。

        ⚠️ 它是**带 `await_ref_of` 的**，这不是手滑：A1c 的变异正是「忘了看
        `awaits_event`、只看了那个纯函数在不在」—— 若这条工具连纯函数都没有，
        那个变异就打不红它，用例等于没有判别力（本仓的空用例陷阱之一）。
        """
        async def _handler(_args, _ctx):
            self.n[name] = self.n.get(name, 0) + 1
            return f"{name} 的结果 run_id=run_0001。"

        return ToolSpec(name=name, description=f"普通工具 {name}",
                        input_schema={"type": "object", "properties": {}},
                        readonly=True, handler=_handler, replayable=True,
                        await_ref_of=_crawl_run_ref)


class _FakeTaskStore:
    """循环层的最小替身（`control_of` / `save_checkpoint` / `decision_statuses`）
    **加上本批新增的 `set_awaited`**。

    ⚠️ 仍然**不实现** `create`/`finish`：任务行是 `runner` 的职责，循环层一旦去碰
    它们，用例会 `AttributeError` 而不是**安静地**多改一行状态。

    🆕 `add_decision` / `decisions` 只给 A12 用（「批准 + 挂起」那条真实组合）——
    它必须**真经过 K1′ 闸门**才有意义：手搓一份 `awaiting` 快照能测恢复，
    但测不到闸门当初有没有真的拦下那一次调用。
    """

    def __init__(self, control_req: str = ""):
        self.req = control_req
        self.checkpoints: list[dict] = []
        self.await_rows: list[dict] = []
        #: 手搓的决定表（`decision_id → status`），形状与
        #: `test_agent_approval.py::_FakeStore` 逐字一致。A12 要用它造出「批准」。
        self.decisions: dict[str, str] = {}
        self.added: list[dict] = []

    def control_of(self, task_id: str) -> str:
        return self.req

    def save_checkpoint(self, task_id: str, payload: dict) -> bool:
        self.checkpoints.append(payload)
        return True

    def add_decision(self, task_id: str, *, tool: str, args: dict,
                     reason_code: str = "", reason: str = "") -> dict | None:
        # 🆕 批 11：真身多了这两个形参（政策原因码/理由）。⚠️ 替身**必须收下** ——
        # 不收的表现是 `TypeError: got an unexpected keyword argument`，
        # 而它发生在 `_stop_for_approval` 里 ⇒ **整条审批路径**都跑不起来
        # （不是"少断言一条"，是"这条用例测的东西根本没执行"）。
        # 本文件只用 `needs_approval` 那条闸门，⛔ 不传这两项 ⇒ 不记也无碍。
        did = f"dec{len(self.added) + 1:09d}"[:12]
        rec = {"id": did, "tool": tool,
               "args": {k: str(v) for k, v in (args or {}).items()}}
        self.added.append(rec)
        self.decisions[did] = "pending"
        return rec

    def decision_statuses(self, task_id: str) -> dict[str, str]:
        return dict(self.decisions)

    def set_awaited(self, task_id: str, *, kind: str, ref: str, deadline) -> bool:
        self.await_rows.append({"task_id": task_id, "kind": kind, "ref": ref,
                                "deadline": deadline})
        return True

    @property
    def ckpt(self) -> dict:
        assert self.checkpoints, "循环没有落快照 —— 这次挂起没有留下断点"
        return self.checkpoints[-1]


@pytest.fixture
def env(monkeypatch):
    """与 `test_agent_resume.py` 同一套装配：只换最内层的 `_build_llm`。"""
    monkeypatch.setattr(L, "empty_toolset_reason", lambda tid: "无工具")
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")

    class _Env:
        def install(self, llm, specs):
            monkeypatch.setattr(L, "build_tools", lambda tid, ctx: specs)
            monkeypatch.setattr("octoever.llm.langchain_agent._build_llm",
                                lambda **kw: llm)

    return _Env()


async def _run(env, llm, specs, *, store=None, question="问", resume_from=None,
               await_outcome=None) -> dict:
    env.install(llm, specs)
    return await asyncio.wait_for(
        L.run_agent(question, _ctx(), store=store or _FakeTaskStore(), task_id="t1",
                    resume_from=resume_from, await_outcome=await_outcome),
        timeout=5)


def _tool_msgs(messages: list) -> list[ToolMessage]:
    return [m for m in messages if isinstance(m, ToolMessage)]


# ═══════════════════════════════════════════════════════════
#  1. 循环层：挂起点在 K3′（结果拿到之后）
# ═══════════════════════════════════════════════════════════

async def test_a1_a_successful_await_tool_suspends_after_the_call(env):
    """🔴 A1：调 `crawl_run` 成功后 ⇒ 挂起，且**端点只被调 1 次**。

    这里同时钉三件事，它们在实现里是三个不同的位置：

    1. **挂起真的发生了**（`pause_kind == 'await'`）—— 不是「接口存在但没人调」；
    2. **`await_kind` / `await_ref` / `await_deadline` 三列都落了**，且 ref 是从
       工具**返回的文本**里解析出来的（用的是真解析器 `_crawl_run_ref`）
       —— 漏一个的后果是收敛器永远扫不到这条任务（它按 `await_ref` 去问 probe），
       任务**永久停在等待态**，界面永远转圈；
    3. **快照里那一步是 `done`** —— 它是 A2（不重放）成立的全部前提。

    ## 变异（两条，都已实测打红）

    - **把 K3′ 那个 `await _suspend_for_await(...)` 提到 `for slot` 循环之前**
      （即 K1，调用发出前）⇒ 那一刻 `row["ok"]` 还没写、`out_final` 是空串 ⇒
      ref 取不到 ⇒ **不挂起**、`paused` 为 False ⇒ 红（并连带打红 A2 / A2b）
      —— 这正是本设计最反直觉的一处：直觉上「等」该发生在调用**之前**才干净，
      但那样采集**压根没启动**，用户批准之后什么也不会发生；
    - **把 K3 那一行的 `row["state"] = STEP_DONE` 改成 `STEP_INTERRUPTED`**
      ⇒ 快照里那一步不再是「已跑完」⇒ 状态断言红。
      ⚠️ 它**只**打红本条、打不红 A2（见 A2 的 docstring：重放与否由
      `_missing_rows` 按 `ToolMessage` 在不在判，不由这一列判）。
    """
    t = _Tools(ref="run_0001")
    store = _FakeTaskStore()
    llm = _ScriptedLLM([_call("crawl_run"), _say("好的，我等你")])

    out = await _run(env, llm, [t.spec("crawl_run")], store=store)

    assert t.n == {"crawl_run": 1}, (
        f"那个『调一次就产生一条后台采集』的端点被调了 {t.n} 次 —— "
        "0 次是挂起点挪到了 K1（采集没启动），≥2 次是重放（再烧一次当日配额）")
    assert out["paused"] is True and out["pause_kind"] == control.KIND_AWAIT
    assert llm.calls == 1, "挂起之后**不该**再有下一轮模型调用（挂起点在轮与轮之间）"

    assert store.await_rows, "没有落「在等什么」—— 收敛器永远扫不到这条任务"
    got = store.await_rows[-1]
    assert got["task_id"] == "t1"
    assert got["kind"] == AWAIT_KIND_CRAWL_RUN
    assert got["ref"] == "run_0001", (
        f"`await_ref` 是 {got['ref']!r} —— 它不是从工具返回的文本里解析出来的，"
        "收敛器会拿它去问一条不相干的 run")
    assert got["deadline"] is not None, (
        "没给截止时间 ⇒ `await_expired` 判它已超期（`NULL` 那一档）⇒ 下一轮"
        "扫描就会把它当成「状态未知」叫醒")
    assert got["deadline"] > now(), "截止时间必须是**将来**"

    steps = store.ckpt["steps"]
    assert [s["state"] for s in steps] == [L.STEP_DONE], (
        f"快照里这一轮的状态是 {[s['state'] for s in steps]} —— "
        "只有 `done` 才会在恢复时**回放结果文本**而不是重跑那一步")


async def test_a1b_a_tool_that_cannot_produce_a_ref_does_not_suspend(env):
    """🔴 A1b：拿不到 ref ⇒ **不挂起**，退化成今天的行为（如实告诉用户去看采集界面）。

    `_crawl_run` 有三个「说不清」的出口（格式不认识 / 状态不是 started /
    没给 run_id），它们的返回文本里都没有那个标记。这一条钉的是
    `_await_ref_of` 最后那句「空 ref = 不等」。

    变异：把空 ref 也当成可等 ⇒ 任务挂起去等一个**空 id** ⇒
    收敛器拿 `''` 去问 probe（恒查不到）⇒ 一直挂到 deadline 才醒 ⇒ 红。
    ⚠️ 这条不是「防御性」的：它对应的是真实端点行为 —— 采集源被停用 / 配额耗尽时
    `_crawl_run` 走的就是这几个失败出口。
    """
    t = _Tools(with_tag=False)
    store = _FakeTaskStore()
    llm = _ScriptedLLM([_call("crawl_run"), _say("那就先不分析了")])

    out = await _run(env, llm, [t.spec("crawl_run")], store=store)

    assert t.n == {"crawl_run": 1}
    assert out["paused"] is False, (
        "端点没给出 run_id，任务却挂起了 —— 它会去等一个空 id，直到 deadline 才醒")
    assert store.await_rows == [], "不该落「在等什么」"
    # 正常走完 ⇒ 第二轮模型调用真的发生了（挂起那条路上它不该发生）
    assert llm.calls == 2


async def test_a1c_an_ordinary_tool_never_suspends(env):
    """🔴 A1c：**判据在注册表里，不在循环里**（`spec.awaits_event` 为空 ⇒ 不等）。

    ## 变异（实测打红本条**与** A1b）

    ⚠️ 我原先写的是「把 `_await_ref_of` 的守卫缩掉 `not spec.awaits_event`
    那一段」—— 实测**全绿**：`_suspend_for_await` 的 `if not kind: continue`
    是**第二个**独立的执行点，只看纯函数在不在根本撑不到挂起。⇒ 换成一个
    **真的绕过判据**的单点变异：把挂起循环里那三行
    （`kind, ref = _await_ref_of(specs, row)` + `if not kind: continue`）
    换成按结果正文现猜
    （`kind, ref = AWAIT_KIND_CRAWL_RUN, str(row.get("out_final") or "")`），
    此时**任何**返回非空文本的工具都会被当成「在等采集」⇒ 红。

    推论（本条真正要钉的东西）：判据必须能从注册表**逐条读出来**
    （与 `replayable` / `needs_approval` / `write_op` 同一族纪律），
    ⛔ 不许按工具名特判、更不许看正文内容现猜 —— 纯函数在不在**不足以**当判据。
    ⚠️ 也正因如此，下面 `t.plain("sql_query")` **刻意仍然带着 `await_ref_of`**
    （模拟「照着 `crawl_run` 那行抄了个 spec、忘了清掉纯函数」这种真实的抄写失误）：
    它证明的正是「有纯函数也不够、得 `awaits_event` 说了算」。
    """
    t = _Tools()
    store = _FakeTaskStore()
    llm = _ScriptedLLM([_call("sql_query"), _say("查完了")])

    out = await _run(env, llm, [t.plain("sql_query")], store=store)

    assert out["paused"] is False
    assert store.await_rows == []
    assert store.checkpoints == [], "普通工具跑完不该落快照"


# ═══════════════════════════════════════════════════════════
#  2. 恢复：`replayable=False` 的那一步**绝不重放**（本批最贵的误伤面）
# ═══════════════════════════════════════════════════════════

async def test_a2_waking_never_replays_the_non_replayable_call(env):
    """🔴 A2：唤醒后**零再次调用端点**，且模型拿到的是**如实**的终局正文。

    这是本批最贵的一条：`crawl_run` 重放一次 = 再消耗一次**不可撤销的当日配额**。
    它之所以天然正确，是因为挂起发生在**结果拿到之后** ⇒ 快照里那一步是 `done`
    ⇒ 恢复时按 `done` 回放**结果文本**（见 A1 的状态断言）。

    🔴 断言有两把独立的尺子：`t.n`（端点被调了几次，**单调累计、中途不清零**）
    与喂给模型的 `ToolMessage` 正文（里面带调用序号）。只看其中一个的话，另一处的
    读法写错就会静默变绿 —— 而「清空计数器」正是那种写错（清空之后重放一次
    也只会显示「第 1 次」）。

    ## 变异（实测，且**只**打红第一把尺子）

    `_snapshot_payload` 里把 `messages_to_dict(messages)` 改成只存非工具消息
    （`[m for m in messages if m.type != "tool"]`）⇒ 快照里那一步的**结果文本丢了**
    ⇒ `_missing_rows` 判它「没答过」⇒ 回放给模型的是 `工具 crawl_run 未执行`
    ⇒ 第一把尺子红。⚠️ 此时 `t.n` **仍是 1**（没有真的二次调用）—— 见下。

    🔴 **必须先说清楚「为什么单点变异做不出真的重放」**（我原本把这条写成
    「`runner._resume` 丢 `resume_from`」，实测**全绿**：A2 直接驱动
    `L.run_agent(..., resume_from=payload)`，压根不走 runner ⇒ 那是**空用例**，已删）：

    重放需要**两道独立闸门同时失守** —— ① `_missing_rows` 按 `ToolMessage` 在不在
    选「哪些调用要处置」（[loop.py:706](src/octoever/agent/loop.py#L706)）；
    ② 处置时按 `steps[].state` 派发，只有 `interrupted` / `awaiting` 两档会去
    调 `_run_one_tool`，`done` 落到 `else`（[loop.py:851-853](src/octoever/agent/loop.py#L851-L853)）。
    两道都由本批的挂起点位置保证（结果拿到**之后**才挂 ⇒ 状态 `done` ∧ ToolMessage 已在）。
    ⇒ **没有单点变异能造出第二次端点调用**，所以本条证的是**可观测后果**
    （模型拿到的是快照那一份、而不是任何重新得来的文本），⛔ 不是「调用次数」这个成因；
    成因那一半由 A1 的状态断言（第②道闸门）与 `test_agent_resume.py` 的既有重放用例覆盖。
    """
    t = _Tools(ref="run_0007")
    store = _FakeTaskStore()
    first = _ScriptedLLM([_call("crawl_run"), _say("我等着")])
    out1 = await _run(env, first, [t.spec("crawl_run")], store=store)
    assert out1["paused"] is True, "播种失败：第一段没有挂起，后面的断言全部无意义"
    payload = store.ckpt

    # ── 唤醒（与收敛器扫到终局时走的是同一份 outcome 形状）────────────
    second = _ScriptedLLM([_say("数据到手了，我来分析")])
    out2 = await _run(env, second, [t.spec("crawl_run")], store=store,
                      resume_from=payload,
                      await_outcome={"kind": AWAIT_KIND_CRAWL_RUN, "ref": "run_0007",
                                     "outcome": "success", "reason": "",
                                     "detail": {"fetched": 12, "produced": 9,
                                                "target_table": "crawl_data_x"}})

    assert t.n == {"crawl_run": 1}, (
        f"端点一共被调了 {t.n} 次（挂起前 1 次、唤醒之后再调就 >1）—— "
        "唤醒时的第二次是一次**不可撤销**的当日配额消耗（`replayable=False` 的全部含义）")
    assert out2["paused"] is False, "拿到终局之后不该再挂起"

    msgs = second.seen[0]
    got = {m.tool_call_id: m.content for m in _tool_msgs(msgs)}
    assert "第 1 次调用" in got["c_crawl_run_0"], (
        f"回放给模型的结果文本变成了 {got['c_crawl_run_0']!r} —— "
        "它是**重新调用**一次端点得来的，不是快照里那一份")
    sys0 = str(msgs[0].content)
    assert "已经跑完" in sys0 and "12" in sys0, (
        "唤醒时没有把「它等的那件事最后怎么了」注入给模型 —— "
        "模型会**凭空猜**，而它几乎必然猜「抓完了」")
    assert "状态未知" not in sys0, "结果已知就不能说未知（两个方向都不许编）"


async def test_a2b_an_expired_wait_says_unknown_and_never_done(env):
    """🔴 A6：超期唤醒时注入的正文**含「状态未知」、不含「已完成」**。

    超期是**兜底**，不是正常出口：它把任务叫醒，但**不许假装知道结果**
    —— 同 `interrupted_unknown` 那条既有纪律（不可知的事就说不可知）。

    变异：把超期那一档写成成功（`outcome="success"`）⇒ 正文变成
    「已经跑完：抓取 0 条、产出 0 条」⇒ 模型据此宣布分析完成 ⇒ 红。
    这个变异是最坏的一种：它不是报错，是让**整个功能的价值反过来**
    （用户拿到一份看起来正常的分析，而数据从来没有被采过）。
    """
    t = _Tools(ref="run_0009")
    store = _FakeTaskStore()
    first = _ScriptedLLM([_call("crawl_run"), _say("我等着")])
    await _run(env, first, [t.spec("crawl_run")], store=store)
    payload = store.ckpt

    second = _ScriptedLLM([_say("那我说清楚现在的状态")])
    await _run(env, second, [t.spec("crawl_run")], store=store, resume_from=payload,
               await_outcome={"kind": AWAIT_KIND_CRAWL_RUN, "ref": "run_0009",
                              "outcome": "unknown", "reason": "deadline",
                              "detail": {}})

    sys0 = str(second.seen[0][0].content)
    assert "状态未知" in sys0, "超期了却说不出「状态未知」—— 模型只能自己编一个"
    assert "已经跑完" not in sys0, (
        "超期被说成了「已完成」—— 这是本设计里最坏的一档：界面上什么都正常，"
        "而模型正在分析一批**根本不存在**的采集数据")
    assert "不要假定它已经完成" in sys0, (
        "少了那句明确的反假定指令 ⇒ 模型会按「应该做完了吧」往下走")
    assert t.n == {"crawl_run": 1}, "超期唤醒同样不许重放那一次调用"


async def test_a14_a_wait_without_a_result_lands_in_unfinished(env):
    """🔴 A14：被一个**没结果**的等待唤醒 ⇒ 这一轮必须**落库**成「残缺」。

    起因是 2026-09-28 的用户报障：界面上出现「你问「x」的那条任务已完成」。
    `await_outcome` 的 `outcome="unknown"` 在本批之前**只注入模型上下文**、
    **一个字节都不落库** ⇒ 这一轮在库里与「正常答完」逐字同形，
    三个读面（对话屏小结 / 站内通知标题 / 站外推送标题）都只能拿 `status` 猜 ——
    而 `status='completed'` 的唯一含义是「**模型把话说完了**」，
    它诚实地回答「我没等到，状态未知」时**照样为真**。

    ## 变异（两条，各自都会红）

    - **删掉 `unfinished = _await_unfinished(await_outcome)` 那一行**
      ⇒ 第一条断言红 —— 那正是改动前的原状，也就是这条守的东西；
    - **把 `_await_unfinished` 的 `!= "unknown"` 改成 `== "unknown"`**
      ⇒ 第二条断言红（有结果的一轮被标成残缺，方向相反的同一个错）。

    ⚠️ 第二条**不是凑数**：`success` / `error` / `cancelled` 给的**都是已知事实**
    （「跑完了，N 条」「失败了，因为…」），模型据此能给出**完整**回答。
    把它们也标成残缺，`conversation_store.history()` 就会把**完整的好轮次**
    挡在上下文之外 —— 那是个**静默的记忆缺失**（用户只会觉得「它怎么忘了」）。
    """
    t = _Tools(ref="run_0014")
    store = _FakeTaskStore()
    first = _ScriptedLLM([_call("crawl_run"), _say("我等着")])
    await _run(env, first, [t.spec("crawl_run")], store=store)
    payload = store.ckpt

    def _wake(outcome: str, reason: str = "") -> dict:
        return {"kind": AWAIT_KIND_CRAWL_RUN, "ref": "run_0014",
                "outcome": outcome, "reason": reason, "detail": {}}

    async def _resume(outcome: str, reason: str = "") -> dict:
        # ⚠️ 每跑一次都拿一份**新** payload：恢复会就地整理 `steps`（`_missing_rows`），
        # 复用同一份等于让后一次跑在前一次的整理结果上 —— 那不是生产里的形状。
        return await _run(env, _ScriptedLLM([_say("那我说清楚现在的状态")]),
                          [t.spec("crawl_run")], store=store,
                          resume_from=copy.deepcopy(payload),
                          await_outcome=_wake(outcome, reason))

    empty = await _resume("unknown", "user_skip")
    assert empty["unfinished"].startswith("等待的采集没有结果"), (
        f"「等了个没结果的等待」没有落库（拿到 {empty['unfinished']!r}）—— "
        "这一轮在库里又与「正常答完」同形了，于是三个读面只能各自编一个「已完成」出来")

    # 「跳过等待，继续」与「超期」是**两种**未知（跟用户解释时说法不一样）⇒ 两档都得分开落，
    # 合并成一句的后果是他明明自己点的按钮、却被说成等到超时。
    assert "不等" in empty["unfinished"], (
        f"「跳过等待，继续」那一档的文案丢了（拿到 {empty['unfinished']!r}）—— "
        "两档未知被合并成一句，用户读到的是「已超过等待时限」")
    deadline = await _resume("unknown", "deadline")
    assert "等待时限" in deadline["unfinished"], (
        f"超期那一档的文案丢了（拿到 {deadline['unfinished']!r}）—— "
        "模型与用户都分不清这次是等的超时了还是自己点了不等")

    known = await _resume("success")
    assert known["unfinished"] == "", (
        f"有结果的一轮被标成了残缺（拿到 {known['unfinished']!r}）—— "
        "完整的回答会被 `history()` 挡在上下文之外，表现是「它怎么忘了刚问过的事」")


# ── 🆕 A13：唤醒正文里那三句「数据在哪儿」（`loop._note_awaited` 的 tail）──
#
# 🔴 这一组用例存在的原因是**结构性**的：那句正文在本批之前**没有任何断言**
# （全仓 `你等的采集任务` 零命中，只有 `detail["target_table"]` 那一处，
# 而它根本不看正文）⇒ 三句话随时可以静默消失，而**功能照样"能跑"**：
# 模型顶多回一句"请去爬虫界面看" —— 没有红灯、没有报错、用户只是再也问不出内容。
#
# 判据全部落在**注入给模型的那条 SystemMessage** 上（真正生效的那份文本），
# 而不是 `_note_awaited` 的返回值 —— 后者可以是对的而接线掉了。


async def test_a13_an_unlanded_wake_note_points_at_the_snapshot_tool(env, monkeypatch):
    """🔴 本轮**没落库** ⇒ 唤醒正文要点名 `crawl_run_snapshot` 和那个 run_id。

    起因（用户 2026-09-28 点头要补）：源配成 `output.mode = none|file` 时，
    这一轮的明细**只存在于快照里**，而问答面（NL2SQL 的 schema 索引）只覆盖业务库。
    不点名的话，模型拿到"跑完了、产出 9 条"之后**没有任何通路**能读到那 9 条，
    它只能回一句"请去爬虫界面看"（而那个工具就在它的工具列表里）。

    变异：把那一整支删掉 ⇒ 红；把 `ref` 去掉 ⇒ 红（拼不出 run_id，工具没法用）。
    """
    t = _Tools(ref="run_0013")
    store = _FakeTaskStore()
    first = _ScriptedLLM([_call("crawl_run"), _say("我等着")])
    await _run(env, first, [t.spec("crawl_run")], store=store)
    payload = store.ckpt
    # 🆕 2026-10-05：恢复前那一次**服务端预读**走真回环 ⇒ 必须打桩（见 `_stub_loopback`）。
    # 这一条要的是「预读**没读到**」那一支的措辞（`ref` 在这里不是数字，真 handler 会拒），
    # 所以桩成"回环炸了"。
    _stub_loopback(monkeypatch, boom=True)

    second = _ScriptedLLM([_say("我去读这一轮的明细")])
    await _run(env, second, [t.spec("crawl_run")], store=store, resume_from=payload,
               await_outcome={"kind": AWAIT_KIND_CRAWL_RUN, "ref": "run_0013",
                              "outcome": "success", "reason": "",
                              "detail": {"fetched": 12, "produced": 9, "target_table": ""}})

    sys0 = str(second.seen[0][0].content)
    assert "没有落库" in sys0, (
        "没落库这一支没进正文 —— 模型不知道数据在哪儿，只能让用户自己去看界面")
    assert "crawl_run_snapshot" in sys0, "正文没有点名那个工具（工具名写错等于没有）"
    # 🔴 **必须断言 `run_id=` 这个形态**，不能只断言 `run_0013`：正文头部本来就写着
    # `（crawl_run \`run_0013\`）`（`who` 那一段）⇒ 裸串断言**被那一行顺带满足**，
    # 去掉 run_id 的变异照样绿（本仓第 1 条空用例形态，我自己在这里踩了一次）。
    assert "run_id=run_0013" in sys0, "正文没有带上 run_id —— 模型拼不出调用参数"
    # 🆕 2026-10-05：**光说"数据在哪儿"不够**（那正是报障那一轮的原文），必须带一句
    # 「下一步做什么」。⚠️ 这条断言与上面那条**不重复**：上面钉的是"参数拼得出来"，
    # 这条钉的是"它被告知要去做"—— 前者对一份**只读不给**的回执照样为真。
    assert "下一步就是把它读出来再回答" in sys0, (
        "正文只说了数据在快照里、没说下一步要做什么 ⇒ 模型可以（事实上确实）交回一份"
        "「已发出、后台在跑」的回执，用户什么都没拿到")
    assert "数据已写入" not in sys0, (
        "没落库却说「数据已写入」—— 模型会转述一个不存在的表名")


async def test_a13b_a_landed_wake_note_never_says_the_data_was_not_landed(env):
    """🔴 配对：**已落库**时正文只说落库、不许同时说"没有落库"（两支必须互斥）。

    同时出现两句话的正文是自相矛盾的 —— 模型无论转述哪一句都会有一半是假的。

    变异：把那一支的 `elif` 改成 `if` ⇒ 两支同时命中 ⇒ 红。
    """
    t = _Tools(ref="run_0014")
    store = _FakeTaskStore()
    first = _ScriptedLLM([_call("crawl_run"), _say("我等着")])
    await _run(env, first, [t.spec("crawl_run")], store=store)
    payload = store.ckpt

    second = _ScriptedLLM([_say("我去查那张表")])
    await _run(env, second, [t.spec("crawl_run")], store=store, resume_from=payload,
               await_outcome={"kind": AWAIT_KIND_CRAWL_RUN, "ref": "run_0014",
                              "outcome": "success", "reason": "",
                              "detail": {"fetched": 12, "produced": 9,
                                         "target_table": "crawl_data_x"}})

    sys0 = str(second.seen[0][0].content)
    assert "数据已写入" in sys0 and "crawl_data_x" in sys0, (
        "落库了却不告诉模型表名 ⇒ 它没法用 sql_query（本批的主分析通路）")
    assert "crawl_run_snapshot" not in sys0, "已落库还邀请它去读快照（那条路是给未落库的）"
    assert "没有落库" not in sys0, "两支同时命中 ⇒ 正文自相矛盾"


async def test_a13c_a_zero_produced_wake_note_never_invites_an_empty_snapshot(env):
    """🔴 产出 0 ⇒ **不许**邀请模型去读快照（那会白跑一次并写"没有数据"）。

    `empty` 档的 `produced` 必然是 0，所以这一条同时钉住 `produced` 这个守卫 ——
    没有它的话，模型被叫去读一份**空的**快照，然后如实汇报"没有数据"，
    而真正该说的是"本轮源上没有新内容"。

    变异：去掉 `d.get("produced")` 这个守卫 ⇒ 红。
    """
    t = _Tools(ref="run_0015")
    store = _FakeTaskStore()
    first = _ScriptedLLM([_call("crawl_run"), _say("我等着")])
    await _run(env, first, [t.spec("crawl_run")], store=store)
    payload = store.ckpt

    second = _ScriptedLLM([_say("那就不必读了")])
    await _run(env, second, [t.spec("crawl_run")], store=store, resume_from=payload,
               await_outcome={"kind": AWAIT_KIND_CRAWL_RUN, "ref": "run_0015",
                              "outcome": "empty", "reason": "",
                              "detail": {"fetched": 1, "produced": 0, "target_table": ""}})

    sys0 = str(second.seen[0][0].content)
    assert "0 产出" in sys0, "播种失败：这条正文不是 empty 那一档，后面的断言无意义"
    assert "crawl_run_snapshot" not in sys0, (
        "产出 0 还邀请模型去读快照 ⇒ 它会白跑一次并在正文里写「没有数据」")


# ── 🆕 A16~A18：**服务端预读** + 「等到了内容却没读出来」这一档（2026-10-05 报障）──
#
# 报障原话：「他确实找到对应采集源，并且跑了采集任务，问题在于跑完了之后就跑完了，
# **没有任何反馈**，只有一个任务已完成」。当天 16:38 那一轮（run 254，浙江）实测：
# 唤醒正文**逐字**写着「已经跑完 + 没有落库 + 可用 `crawl_run_snapshot` 读
# （run_id=254）」，而模型**一次工具都没调** —— 它上一条上下文是 `crawl_run` 那句
# 「抓取在**后台**进行、不等它抓完」，于是照着它交回一份"已发出、后台在跑"的**回执**。
# ⇒ 三条一起上：① 正文带"下一步"指令（形态由 A13 钉住，A16 钉住措辞分岔）；
# ② **服务端替它把内容读出来**放进正文（A16/A17）；③ 真读不出来时这一轮在库里
# **不许**长得跟「正常答完」一样（A18）。
#
# 🔴 全组必须**打桩 `loopback.fetch_json`**：预读走的是真回环，而本机跑测试时平台
# 服务正在 :8000 上（本仓的常驻开发形态）⇒ 不打桩这些用例会真的以假 ctx 的身份去
# 签令牌、打一次 `/api/v1/crawl/tasks/N/snapshot`，结果随"服务开没开 / 那个 run 在不在"
# 漂 —— 而**红了也看不出是桩漏了还是真坏了**。


def _stub_loopback(monkeypatch, *, rows=None, boom=False) -> list[tuple]:
    """把 `loopback.fetch_json` 换成假的，并**记下每次入参**（返回那个列表）。

    形状照 `tools._crawl_run_snapshot` 里**唯一**那一种用法
    （`fetch_json(ctx, "GET", path, tool=…, params=…)`）。
    """
    calls: list[tuple] = []

    async def _f(_ctx, method, path, *, tool="", params=None, json_body=None):
        calls.append((method, path, dict(params or {}), tool))
        if boom:
            raise RuntimeError("回环不可达（用例桩）")
        return True, {"available": True, "total": 2,
                      "rows": rows if rows is not None else [],
                      "columns": ["title", "url"], "source_name": "浙江省公安厅"}

    monkeypatch.setattr("octoever.agent.loopback.fetch_json", _f)
    return calls


def _snapshot_reader_spec() -> ToolSpec:
    """只有名字对的 `crawl_run_snapshot` 替身：返回**带真块标记**的文本。

    🔴 它拼的那个标记必须来自**生产侧那个常量**（`tools._SNAPSHOT_BLOCK_TAG`）——
    A18 判据③问的就是「上下文里有没有出现过这一轮的明细行」，在用例里手写一遍
    那个字面量 = 判据自己造了一个形状，生产侧改一个字它照样绿。
    """
    async def _handler(_args, _ctx):
        return (f'{_SNAPSHOT_BLOCK_TAG} run_id=254">\n  title=浙江省公安厅\n'
                "</untrusted_document>")

    return ToolSpec(name="crawl_run_snapshot", description="读某一轮的快照（用例替身）",
                    input_schema={"type": "object", "properties": {}},
                    readonly=True, handler=_handler, replayable=True)


#: 唤醒载荷里那一份「有结果、没落库、产出 9 条」的 detail（三档共用）。
_WAKE_DETAIL = {"fetched": 12, "produced": 9, "target_table": ""}


async def _woken_run(env, monkeypatch, *, detail=None, rows=None, boom=False,
                     second_rounds=None, extra_specs=()):
    """跑一次「挂起 → 唤醒恢复」，返回 `(second_llm, loopback_calls, out)`。

    ⚠️ `ref="254"` 是**数字**：真 handler 拿 `int(...)` 解析 run_id（真路径上
    `_crawl_run_ref` 取到的就是纯数字）—— 用 `run_0013` 那种假 id 的话，预读会被
    handler 当场拒掉，测出来的就不是预读这条路了。
    """
    t = _Tools(ref="254")
    store = _FakeTaskStore()
    specs = [t.spec("crawl_run"), *extra_specs]
    await _run(env, _ScriptedLLM([_call("crawl_run"), _say("我等着")]), specs, store=store)
    calls = _stub_loopback(monkeypatch, rows=rows, boom=boom)
    second = _ScriptedLLM(second_rounds or [_say("我看到了这一轮的明细")])
    out = await _run(env, second, specs, store=store, resume_from=store.ckpt,
                     await_outcome={"kind": AWAIT_KIND_CRAWL_RUN, "ref": "254",
                                    "outcome": "success", "reason": "",
                                    "detail": dict(detail if detail is not None else _WAKE_DETAIL)})
    return second, calls, out


async def test_a16_a_wake_pre_reads_the_snapshot_into_the_prompt(env, monkeypatch):
    """🔴 A16：唤醒时**服务端自己**把这一轮的快照读进正文（⛔ 不再等模型自觉去调）。

    起因见上面那段：模型不调工具时，正文里"可用 `crawl_run_snapshot` 读（run_id=254）"
    是一句**它可以选择不照做**的提示 ⇒ 用户什么都拿不到。改成服务端先读一段放进去，
    "手里有东西可答"就不再由模型决定。

    变异（两条，都已实测打红）：
    ① 把渲染那一段的 `if _prime.get("ok") and _prime.get("text"):` 改成 `if False:`
       ⇒ 预读到的行没进上下文 ⇒ 红；
    ② 把 tail 那一支的 `if primed:` 改成 `if False:` ⇒ 明明已经摆在眼前还叫它去调一次
       工具（`下一步就是把它读出来再回答` 出现在正文里）⇒ 红。
    """
    second, calls, out = await _woken_run(
        env, monkeypatch, rows=[{"title": "浙江省公安厅", "url": "https://a.b/c"}])

    assert calls == [("GET", "/api/v1/crawl/tasks/254/snapshot", {"offset": 0, "limit": 10},
                      "crawl_run_snapshot")], (
        f"预读没有以 `crawl_run_snapshot` 的形状打出那一次回环（拿到 {calls!r}）—— "
        "自己重写一遍参数拼装就是第二份实现")

    sys0 = str(second.seen[0][0].content)
    assert "浙江省公安厅" in sys0, "预读读到的行没有进正文（服务端白读一次，用户照样什么都没有）"
    assert "crawl_run_snapshot run_id=254" in sys0, (
        "预读回来那段没有带块标记 ⇒ 下一档「这一轮到底读没读出来」的判据也一起断了")
    assert "不必再为它调一次工具" in sys0, (
        "预读段没有自己的标题 —— 模型会把它当成自己此前读过的内容")
    assert "以下块内是" in sys0, (
        "第三方内容的边界声明没有跟着进 System message：同一段文本在工具结果里有包装，"
        "挪进系统提示词里就只剩这一句了")
    assert "下一步就是把它读出来再回答" not in sys0, (
        "内容已经在手上了还叫它去读 —— 措辞没有跟着 `primed` 分岔（两句话各错一半）")
    assert out["unfinished"] == "", (
        "预读成功却被判成「没读出来」⇒ 这一轮会被 `history()` 踢出上下文（模型忘了刚做过的事）")


async def test_a17_a_failed_pre_read_is_reported_and_still_sends_the_model_to_read(env, monkeypatch):
    """🔴 A17：预读**自己炸了**（回环不可达 / 超时）⇒ 如实说这一件事 + 退回"你去读"。

    ⚠️ 这一条的判据只能落在**那句自报**上：`下一步就是把它读出来再回答` 在"预读没读到"
    的正常分支里也有（那是 `primed=False` 的默认措辞）⇒ 拿它当判据的变异是**打不红**的。

    变异：把 `elif _prime.get("error"):` 改成 `elif False:` ⇒ 那一次失败在正文里
    一个字都不留，模型既不知道服务端试过、也不知道该自己补一次 ⇒ 红。
    """
    second, _, out = await _woken_run(env, monkeypatch, boom=True)

    sys0 = str(second.seen[0][0].content)
    assert "服务端尝试替你预读这一轮的明细" in sys0, (
        "预读失败没有自报 —— 模型会以为服务端根本没试过")
    assert "回环不可达（用例桩）" in sys0, "预读失败没带上原因（排障时只剩一句「没成功」）"
    assert "crawl_run_snapshot" in sys0 and "run_id=254" in sys0, (
        "退回了「你自己去读」却没说读哪个号 —— 模型拼不出调用参数")
    assert out["unfinished"].startswith("等待的采集有结果"), (
        "预读失败 + 模型没读 ⇒ 这一轮在库里又长得跟「正常答完」一样了")


async def test_a18_a_wake_that_read_nothing_lands_in_unfinished(env, monkeypatch):
    """🔴 A18：等到了内容、而 `messages` 里**从头到尾没出现过这一轮的明细** ⇒ 落 `unfinished`。

    这一档治的就是报障那一轮的**静默**：run 254 的全部事实都落了库（`success` / 113 条 /
    任务 `completed` / 有答案文本），唯一没落库的是「**这一轮的内容压根没读出来**」
    ⇒ 三个读面（对话屏 / 通知 / 统计）只能各自把 `completed` 渲染成「✅ 任务已完成」。

    三个分量**必须一起钉**（少任何一个，判据都会滑向"模型有没有调那个工具"那个**错口径**）：

    ① 预读没读到 + 模型自己也没读 ⇒ 落那一档（判据本体）；
    ② 预读**读到了** ⇒ **不落**：那一段进的是**第一条 System message**（⛔ 不是 ToolMessage）
       —— 模型一次工具都不调也算读到了，那正是预读存在的意义；
    ③ 预读没读到、但**模型自己去读了**并拿到块（ToolMessage 那一侧）⇒ 不落。

    变异：把扫描收窄成只看 `ToolMessage` ⇒ ②红（这一条踩过一次：最初判据里另写着
    `if prime.get("ok"): return ""`，那条**打不红** —— 它是冗余的，拿掉它上面那条
    照样命中；而"打不红的判据"正是本仓要清掉的东西）；把 `if any(tag ...)` 整支删掉 ⇒ ③红。
    """
    unread = "等待的采集有结果，但这一轮的数据没有被读出来"

    # ① 预读炸了 + 模型没调工具
    _, _, out = await _woken_run(env, monkeypatch, boom=True)
    assert out["unfinished"].startswith(unread), (
        f"「等到了内容却一个字没读」没有落库（拿到 {out['unfinished']!r}）—— "
        "这一轮又与「正常答完」同形了，用户拿到的就是「只有一个任务已完成」")

    # ② 预读成功（模型照样没调工具）⇒ 不能标
    _, _, out2 = await _woken_run(env, monkeypatch,
                                  rows=[{"title": "浙江省公安厅", "url": "https://a.b/c"}])
    assert out2["unfinished"] == "", (
        f"预读已经把内容摆进上下文了却仍被判成没读出来（拿到 {out2['unfinished']!r}）—— "
        "判据滑到了「模型有没有调那个工具」上，而误报会让 `history()` 丢掉这一轮")

    # ③ 预读没读到，但模型自己去读了并拿到块 ⇒ 也不能标
    _, _, out3 = await _woken_run(
        env, monkeypatch, boom=True, extra_specs=[_snapshot_reader_spec()],
        second_rounds=[_call("crawl_run_snapshot"), _say("读到了，我按这一轮的明细回答")])
    assert out3["unfinished"] == "", (
        f"模型自己把这一轮读出来了却仍被标成没读（拿到 {out3['unfinished']!r}）—— "
        "判据只看预读那一半")


async def test_a15_a_terminated_wait_says_it_is_over_and_where_the_data_is(env):
    """🔴 A15：**被终止**那一档要说清两件事 —— 它到此为止了、已经抓到的部分在哪儿。

    起因是 2026-09-28 的用户报障（`data/logs/octoever.log` 里 `run_id=244` 那一轮）：
    他点了「终止采集」、后台确实停了（`已手动终止 … fetched=76`），而模型的回答是
    「已经对X发起了采集，任务号 run_id=244，**后台执行中**……等它跑完，我按老规矩
    把前几条明细整理给你」。两处成因**都在注入的正文里**：

    ① 原文把 `cancelled` 并进 `error`/`unknown` 那句「不要假定它已经完成，**也不要假定
       它没有发生**」—— 上一句刚说"被终止了"、下一句又说"不要假定它没有发生"；
       而模型上下文里最后一条 `ToolMessage` 恰好是「抓取在**后台**进行、不等它抓完」
       ⇒ 两句话一凑，读出来的就是"它还在跑"。
    ② 这一档**不在**「数据在哪儿」那两支里 ⇒ 已经抓到的部分（本轮 76 抓 / 37 产、
       快照已记录）对模型**不存在**，它只剩"等它跑完"这一句可说 —— 而那是个
       **永远不会兑现**的承诺（用户既等不到东西、也不知道自己等不到）。

    ⚠️ 判据全部落在**注入给模型的那条 System message** 上（真正生效的那份文本）：
    只断言 `_note_awaited` 的返回值的话，写得对而接线掉了照样绿（同 A13 那组）。

    变异（四条各打一处）：**M34** 删掉终止告白那一句 ⇒ 红；**M35** 把 `cancelled`
    从「没落库」那一支去掉 ⇒ 红（模型读不到 run_id）；**M36** 把 `cancelled` 从
    「已落库」那一支去掉 ⇒ 已落库的反而落进下一支、正文说成「没有落库」（假话）⇒ 红；
    **M37** 去掉头部的条数 ⇒ 红。
    """
    t = _Tools(ref="run_244")
    store = _FakeTaskStore()
    first = _ScriptedLLM([_call("crawl_run"), _say("我等着")])
    await _run(env, first, [t.spec("crawl_run")], store=store)
    payload = store.ckpt

    async def _wake(**detail) -> str:
        # ⚠️ 每次一份**新** payload（同 A14 的理由：恢复会就地整理 `steps`，
        # 复用同一份等于让后一次跑在前一次的整理结果上 —— 那不是生产里的形状）。
        second = _ScriptedLLM([_say("那我说清楚现在的状态")])
        await _run(env, second, [t.spec("crawl_run")], store=store,
                   resume_from=copy.deepcopy(payload),
                   await_outcome={"kind": AWAIT_KIND_CRAWL_RUN, "ref": "run_244",
                                  "outcome": "cancelled", "reason": "", "detail": detail})
        return str(second.seen[0][0].content)

    unlanded = await _wake(fetched=76, produced=37, target_table="")
    assert "被终止了" in unlanded, f"播种失败：这条正文不是 cancelled 那一档（{unlanded!r}）"
    assert "不会有任何后续结果" in unlanded, (
        "终止那一档没有明说「它不会再有后续」—— 模型会顺着上下文里那句"
        "「抓取在**后台**进行」续一句**永远不会兑现**的承诺（用户原话就是这句）")
    assert "也不要假定它没有发生" not in unlanded, (
        "「被终止了」与「不要假定它没有发生」同时出现在一条正文里 = 自相矛盾，"
        "而模型从这句读到的恰恰是「它可能还在跑」")
    assert "76" in unlanded and "37" in unlanded, (
        "已经抓到的 / 产出的条数没进正文 ⇒ 模型说不出「已经拿到的东西还在」")
    assert "crawl_run_snapshot" in unlanded and "run_id=run_244" in unlanded, (
        "被终止的这一轮同样要把「数据在哪儿」说清（它就是 `partial` 的形状）—— "
        "不说就只能承诺'等它跑完'，而那件事不会有")

    landed = await _wake(fetched=76, produced=37, target_table="crawl_data_x")
    assert "数据已写入" in landed and "crawl_data_x" in landed, (
        "被终止但已落库 ⇒ 必须点名那张表，否则已经拿到的数据模型读不到")
    assert "没有落库" not in landed, (
        "已落库却落进了「没落库」那一支 —— 正文在说假话（两支必须互斥）")


async def test_a12_an_approved_await_tool_suspends_on_the_resume_entry(env):
    """🔴🔴 A12：**「批准」那条路也必须挂起** —— 用户 2026-09-28 报的正是它。

    ## 症状与成因（这条用例是那个 bug 的墓碑）

    用户点批准之后界面立刻显示「任务已完成」，而 `crawl_run` 的返回文本明明写着
    「抓取在**后台**进行、不等它抓完」。成因是**位置**：被批准的那次调用由
    `_prepare_resume` 执行，而 `_prepare_resume` 跑在 `run_agent` 的主循环
    **之外** ⇒ 主循环里那处 K3′·await 判据**盖不到它** ⇒ 没人看这一步要不要等
    ⇒ 直接进下一轮 ⇒ 模型按工具原话回一句「已开始采集，稍后自己去看」⇒ `completed`。

    🔴 **这不是边角情况，而是真实链路上唯一的到达方式**：真 `CRAWL_RUN` 是
    `needs_approval=True`（[tools.py:1296](src/octoever/agent/tools.py#L1296)）
    ⇒ 每一次调它都必然先进 K1′ 闸门等人点头 ⇒ 每一次都从 `_prepare_resume` 里
    被放出来。A1（不经确认的挂起）覆盖的是**另一条路**，两条都必须在。

    ## 判据

    第一段（K1′）：闸门拦下、零次端点调用、快照里那一步是 `awaiting`。
    第二段（批准后的恢复）：端点**恰好**一次、`paused=True` + `pause_kind='await'`、
    三列落库且 ref 是工具返回文本里那一个、**`llm2.calls == 0`**。

    最后一条是决定性的：`calls == 0` 说明**主循环压根没进去**（挂起发生在进循环
    之前）。少了它，一个「先让模型跑一轮、跑完再挂起」的实现也能给
    `paused=True`，但那一轮模型已经在没有采集数据的情况下**编了一段分析**。

    ## 变异（各自实测打红）

    - **把恢复入口那段 `_suspend_for_await` 删掉**（回到改动前的行为）⇒
      `paused` 为 False、`pause_kind` 为 None、`llm2.calls == 1` ⇒ 红（**三条全红**）；
    - **`iters = start_iter` 改回 `iters = 0`** ⇒ 重新落的快照里 `iters` 变成 0，
      而它在中断前是 1 ⇒ 界面显示「第 0 轮被平台中断」⇒ 断言红
      （线上形态：一条等采集的任务被叫醒一次就**丢掉**自己的轮次号，
      与 `agent_turns` / Trace 面板上的进度对不上）；
    - **把 `executed.append(row)` 从 `awaiting` 那一支挪到 `interrupted` 那一支**
      ⇒ `resumed` 收不到被批准的那一行 ⇒ 不挂起 ⇒ 红（这条钉的是「回传的行
      必须是**真跑过**的那些」，而不是「函数返回了个列表」）。
    """
    t = _Tools(ref="run_0012")
    store = _FakeTaskStore()
    specs = [t.spec("crawl_run", needs_approval=True)]

    # ── 第一段：K1′ 闸门拦下（零次端点调用）──────────────────────────
    first = _ScriptedLLM([_call("crawl_run"), _say("好的，我等你")])
    out1 = await _run(env, first, specs, store=store)

    assert out1["pause_kind"] == control.KIND_APPROVAL, (
        "真 `CRAWL_RUN` 是 `needs_approval=True` ⇒ 第一段必须先停在人工确认上")
    assert t.n == {}, f"批准之前就把采集发出去了：{t.n}"
    payload = store.ckpt
    assert payload["steps"][0]["state"] == L.STEP_AWAITING, (
        "快照里那一步不是 `awaiting` ⇒ 恢复时读不到 `decision_id` ⇒ fail-closed")
    iters_before = payload["iters"]

    # ── 第二段：批准 ⇒ **必须挂起**，而不是"接着往下跑"────────────────
    store.decisions[store.added[0]["id"]] = DECISION_APPROVED
    second = _ScriptedLLM([_say("数据到手了，我来分析")])
    out2 = await _run(env, second, specs, store=store, resume_from=payload)

    assert t.n == {"crawl_run": 1}, (
        f"批准之后端点被调了 {t.n} 次（应当恰好 1 次）—— 0 次是没执行，"
        "≥2 次是重放（`replayable=False`：再烧一次不可撤销的当日配额）")
    assert out2["paused"] is True, (
        "🔴 批准之后任务**没有挂起**—— 这正是用户报的那个 bug：界面立刻显示"
        "「任务已完成」，而采集其实才刚在后台开始跑")
    assert out2["pause_kind"] == control.KIND_AWAIT, (
        f"挂起的原因是 {out2['pause_kind']!r} —— 它必须是 「等采集」，"
        "否则用户看到的按钮是「恢复」（点一下就把没跑完的采集放行了）")
    assert second.calls == 0, (
        "🔴 挂起之前**不该**有任何一次模型调用 —— 有的话说明那次调用跑在主循环里，"
        "而它拿不到采集数据，只会按工具原话编一段「已开始采集，稍后自己去看」")
    assert [s["state"] for s in store.ckpt["steps"]] == [L.STEP_DONE], (
        "挂起时快照里那一步必须是 `done`（结果已拿到）—— 留 `awaiting`/`interrupted` "
        "会让唤醒时**重放**那一次调用，也就是再烧一次配额")
    assert store.ckpt["iters"] == iters_before, (
        f"重新落的快照把轮次号从 {iters_before} 改成了 {store.ckpt['iters']} —— "
        "恢复入口那次挂起**没有进过主循环**，它不该动轮次号")

    got = store.await_rows[-1]
    assert got["kind"] == AWAIT_KIND_CRAWL_RUN
    assert got["ref"] == "run_0012", (
        f"`await_ref` 是 {got['ref']!r} —— 它必须与端点返回文本里那个 run_id 一致，"
        "否则收敛器会拿它去问一条不相干的采集")
    assert got["deadline"] > now(), "截止时间必须是**将来**（否则下一轮扫描就超期唤醒）"


# ═══════════════════════════════════════════════════════════
#  3. 收敛器：终局谓词表（这一层就是本模块的判据本体）
# ═══════════════════════════════════════════════════════════

def _waiting_row(ref: str = "7", *, deadline_in: float = 600.0,
                 kind: str = AWAIT_KIND_CRAWL_RUN) -> dict:
    return {"id": "t_await_1", "tenant_id": TENANT, "username": "alice",
            "await_kind": kind, "await_ref": ref,
            "await_deadline": now() + timedelta(seconds=deadline_in)}


def _probe(row: dict | None):
    return lambda _tenant, _ref: row


async def test_a3_a_terminal_run_wakes_the_task():
    """✅ 正常出口：`success` ⇒ 唤醒，且给模型的 `detail` 带上「抓了多少、产出多少」。

    变异：把 `success` 从 `_CRAWL_TERMINAL` 里去掉 ⇒ 恒不唤醒 ⇒ 红
    （线上形态：采集真的跑完了，而任务一直挂着，直到 deadline 才醒 ——
    用户等了 15 分钟，等来一句「状态未知」，而他明明已经采到了数据）。
    """
    row = _waiting_row(ref="42")
    out = await awaiter.decide_outcome(
        row, _probe({"id": 42, "status": "success", "fetched": 12, "produced": 9,
                     "target_table": "crawl_data_x", "continuous": 0,
                     "next_retry_at": ""}))

    assert out is not None, "采集已经跑完了，收敛器却没醒它"
    assert out["outcome"] == "success"
    assert out["ref"] == "42"
    assert out["detail"]["fetched"] == 12 and out["detail"]["produced"] == 9
    assert out["detail"]["target_table"] == "crawl_data_x", (
        "没带上目标表 ⇒ 模型没法在正文里说出「数据已写入哪张表」")


async def test_a4_a_run_that_will_retry_is_not_a_terminal(env):
    """🔴 A4：`error` **且已布防重试** ⇒ **不唤醒**（它几分钟后会自己再跑一轮）。

    变异：只判 `status == 'error'` 就唤醒 ⇒ 红。
    线上形态：模型拿到一份**马上要过期**的失败结论，据此宣布"采集失败了、
    换条路吧" —— 而那条采集其实正在重试、下一轮就成功。
    """
    row = _waiting_row()
    assert await awaiter.decide_outcome(
        row, _probe({"id": 7, "status": "error", "error": "连接超时",
                     "next_retry_at": "2026-09-27 10:05:00", "continuous": 0})) is None, (
        "这条 run 已经布防了重试（`next_retry_at` 非空）—— `_apply_retry_schedule` "
        "还会再跑一轮，现在唤醒等于让模型基于一份**马上要过期**的结果做分析")


async def test_a4b_a_failed_run_with_an_empty_retry_cell_is_terminal():
    """🔴 A4b：`error` 且 `next_retry_at` 是 **`''`** ⇒ **唤醒**（重试用尽就是结局）。

    ## 🔴 这条用例存在的理由只有一条：`''` 与 `None` 的区别

    注入进来的那份行是 `crawl/runs_store.py::_row_to_dict` 造的，它把**没布防重试**
    的行写成 **`''`**：

        "next_retry_at": str(r.next_retry_at) if r.next_retry_at else "",

    ⇒ 判 `is not None` 的写法会让**每一条 `error` 都永远不唤醒**（连正常失败也醒不了），
    表现是「任务挂着直到 deadline」，而真实探测器上的 `''` 与 `None` 长得**都像
    「有空值」** —— 这是本模块最容易写错、又最难在别的用例里发现的一处。

    变异：`if row.get("next_retry_at")` → `if row.get("next_retry_at") is not None`
    ⇒ 本条红（A4 在同一个变异下**仍然是绿的** —— 所以两条必须都在）。
    """
    row = _waiting_row()
    out = await awaiter.decide_outcome(
        row, _probe({"id": 7, "status": "error", "error": "源站 502",
                     "next_retry_at": "", "continuous": 0}))

    assert out is not None, (
        "重试用尽的失败是**终局** —— 不唤醒它，任务只会一直挂着直到 deadline，"
        "用户拿不到「采集失败了」这条事实（而它正是模型最需要知道的）")
    assert out["outcome"] == "error"
    assert "502" in out["detail"]["error"], "失败原因必须原样带给模型"


async def test_a5_a_paused_crawl_run_is_not_a_terminal(env):
    """🔴 A5：爬虫那一侧的 `paused` ⇒ **继续等**（它不是终局）。

    爬虫的「任务暂停」与 agent 的 `paused` **同名不同命**：那边的暂停**可以再继续**
    （任务历史能点「继续」，`models/crawl.py` 的收尾表里没有它）⇒ 现在唤醒等于
    在一条随时会接着跑的采集上宣布结论。

    变异：把 `paused` 算进 `_CRAWL_TERMINAL` ⇒ 红。
    兜底是 `await_deadline`：真的一直暂停着，15 分钟后照样会醒（并如实说「状态未知」）。
    """
    row = _waiting_row()
    assert await awaiter.decide_outcome(
        row, _probe({"id": 7, "status": "paused", "continuous": 0})) is None


async def test_a6a_a_continuous_parent_row_never_wakes(env):
    """⛔ 持续任务的父行**没有终局**（`rounds` 每轮 +1、永不收尾）⇒ 只能靠 deadline。

    ⚠️ **防御性**用例：今天 `crawl_run` 工具打的是 manual 端点 ⇒ 恒 `continuous=0`。
    但这一条不能省 —— 真遇到时它不是「等一会儿就好」，而是「等**一辈子**都不会醒」。
    判据必须在读 `status` **之前**：一条持续父行也可能带着 `success` 之类的状态。

    变异：去掉 `continuous` 那一段 ⇒ 一条 `success` 的持续父行会让任务立刻醒来、
    并被告知「采集已完成」—— 而那条采集**还在累加**，模型分析的是一个移动靶。
    """
    row = _waiting_row()
    assert await awaiter.decide_outcome(
        row, _probe({"id": 7, "status": "success", "continuous": 1,
                     "fetched": 3, "produced": 3})) is None


async def test_a11_a_missing_probe_row_is_not_a_terminal(env):
    """🔴 A11：**行查不到 ⇒ 不唤醒**（记 warning，由 deadline 兜底）。

    变异：把 `probe` 回 `None` 当成「终局 / 状态未知」⇒ 红。
    线上形态：一次库抖动/连接重置就把**所有**等待中的任务当场叫醒，
    并给每个模型注入一句「它现在的状态未知」—— 明明那一刻采集还在正常跑，
    下一个 15s 的回扫就能拿到真实的终局。**查不到 ≠ 结束了。**
    """
    row = _waiting_row()
    assert await awaiter.decide_outcome(row, _probe(None)) is None, (
        "探测回 `None` 只是「这一次没查到」，不是「那件事结束了」")


async def test_a11b_an_unknown_event_kind_never_wakes(env):
    """🔴 将来加了新的 `kind` 却忘了在收敛器里加分支 ⇒ **绝不猜**，只记一条。

    变异：`else` 分支里回一个 `unknown` 结果（"不知道就当超期"）⇒ 红。
    线上形态：新增的等待种类（比如「等提取任务」）在实现之前就已经能唤醒任务了，
    而模型会收到一句与那个事件**毫无关系**的「你等的采集任务状态未知」
    （`kind` 都不一样，正文却写成采集）。
    """
    row = _waiting_row(kind="some_future_event")
    assert await awaiter.decide_outcome(
        row, _probe({"id": 7, "status": "success"})) is None

    # ⚠️ 但**超期仍然是出口** —— 未知种类的兜底不能是「永远挂着」
    expired = _waiting_row(kind="some_future_event", deadline_in=-1)
    out = await awaiter.decide_outcome(expired, _probe(None))
    assert out is not None and out["outcome"] == "unknown", (
        "未知种类 + 已超期 ⇒ 必须醒（否则任务在新种类上线前永久挂住）")


async def test_a6b_an_expired_wait_wakes_with_an_explicit_unknown():
    """✅ 超期 ⇒ `outcome="unknown"` + `reason="deadline"`（**不是** success）。

    变异：超期那一档复制成 `success` ⇒ 红（A2b 断言注入的正文，这条断言判据本身）。
    ⚠️ `await_deadline` 为 `None` 的行**也算超期**（`await_expired` 的 docstring：
    那种行没有别的唤醒路径）—— 这一条与「给了 deadline 但已经过了」是同一档。
    """
    out = await awaiter.decide_outcome(_waiting_row(deadline_in=-1), _probe(None))
    assert out == {"kind": AWAIT_KIND_CRAWL_RUN, "ref": "7", "outcome": "unknown",
                   "reason": "deadline", "detail": {}}
    # 没有截止时间的存量行（`NULL`）同样必须醒
    null_row = _waiting_row()
    null_row["await_deadline"] = None
    assert await awaiter.decide_outcome(null_row, _probe(None)) is not None, (
        "没有截止时间的行没有别的唤醒路径 —— 不醒就是永久挂起")


# ═══════════════════════════════════════════════════════════
#  4. 任务层：第三把 CAS 与等待期的终止
# ═══════════════════════════════════════════════════════════

class _Lock:
    """假租约：默认抢得到；记下 `acquire` 次数。"""

    def __init__(self, *, busy: bool = False):
        self.busy = busy
        self.acquired = 0
        self.released = 0

    def factory(self, name: str, timeout: float):
        return self

    async def __aenter__(self) -> bool:
        self.acquired += 1
        return not self.busy

    async def __aexit__(self, *exc) -> None:
        self.released += 1


def _store(user: str = "alice") -> AgentTaskStore:
    return AgentTaskStore(TENANT, user)


def _owner_of(tid: str) -> str:
    """直接读 `owner_instance` —— `_task_dict`（`get()` 的返回）刻意不带它。"""
    from octoever.models.agent import AgentTask as TaskModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        r = session.query(TaskModel.owner_instance).filter(
            TaskModel.id == tid).first()
        return (r[0] or "") if r else ""
    finally:
        session.close()


def _waiting_task(*, user: str = "alice", ref: str = "7", owner: str = "ghost",
                  with_checkpoint: bool = True) -> tuple[AgentTaskStore, str]:
    """建一条 `waiting_event` 的任务行（+ 一份最小快照）。

    ⚠️ 最小快照只需要 `ctx`：`ctx_from_snapshot` 唯一读的就是它，
    而本文件把 `runner._resume` 换成了桩（循环层的行为由 A1/A2 覆盖）。
    """
    st = _store(user)
    tid = st.create("c00000000001", "问题", owner=owner)
    if with_checkpoint:
        st.save_checkpoint(tid, {"ctx": asdict(_ctx())})
    assert st.set_awaited(tid, kind=AWAIT_KIND_CRAWL_RUN, ref=ref,
                          deadline=now() + timedelta(seconds=600))
    assert st.finish(tid, status=STATUS_WAITING_EVENT, owner=owner,
                     answer="半截答案", unfinished="任务正在等待采集完成，采集结束后会自动继续。")
    return st, tid


@pytest.fixture
def _no_real_execution(monkeypatch):
    """把 `_resume` 换成立即结束的桩（记下被起了几次）。"""
    started: list[str] = []

    async def _stub(job, task_id, emit, payload, lease, await_outcome=None):
        started.append(task_id)
        await lease.release()

    monkeypatch.setattr(runner, "_resume", _stub)
    return started


async def test_a7_stopping_a_waiting_task_lands_failed_on_the_spot():
    """🔴 A7：`waiting_event` 上的 `stop` ⇒ **当场 `failed`**（不写信号列）。

    等待期**没有执行体**在读 `control_req` ⇒ 写信号就是一条永远没人消费的请求
    （症状：「点了终止，状态还是等待中」，而用户只能等到超期）。

    变异：把 `STATUS_WAITING_EVENT` 从那个 `if` 的状态元组里去掉 ⇒ 走
    `signalled` 分支、状态一字不改 ⇒ 红。
    """
    st, tid = _waiting_task(ref="7")

    assert st.request_control(tid, CONTROL_STOP) == "stopped"
    row = st.get(tid)
    assert row["status"] == STATUS_FAILED, (
        f"点了终止之后状态是 {row['status']!r} —— 等待期没有执行体读信号列，"
        "写进去的请求永远不会被消费")
    assert row["await_kind"] == "" and row["await_ref"] == "", (
        "落终态时必须同时清空 `await_*` 三列（不变式：`await_kind != ''` "
        "⟺ `status == 'waiting_event'`）—— 不清的话界面与收敛器都会看到"
        "「它在等 X」这个**已经不成立**的事实")


async def test_a7b_a_stop_that_lost_the_race_is_not_reported_as_stopped():
    """🔴 `stop` 那条路也是 CAS：状态在读到写之间变了 ⇒ 回 `'terminal'`，不硬写。

    变异：把那个 CAS 换成盲写（去掉 `TaskModel.status == row.status` 的谓词）
    ⇒ 一条**已经被唤醒、正在跑**的任务会被这次陈旧写入打死 ⇒ 红。
    ⚠️ 这不是理论上的竞态：用户点「终止」的同一瞬间采集刚好跑完、收敛器也醒了它，
    而两者都在 15s 的窗口里。
    """
    st, tid = _waiting_task(ref="7")
    # 模拟「读到行之后、写入之前，它被别人唤醒并跑完了」
    assert st.claim_awaited(tid, owner="other-instance")
    assert st.finish(tid, status=STATUS_COMPLETED, owner="other-instance",
                     answer="真答案")

    assert st.request_control(tid, CONTROL_STOP) == "terminal", (
        "状态已经不在 waiting_event 了，这次终止不该落任何状态")
    row = st.get(tid)
    assert row["status"] == STATUS_COMPLETED, (
        f"一次迟到的终止把已经跑完的任务改成了 {row['status']!r} —— 用户看到的答案被抹掉")
    assert row["answer"] == "真答案"


async def test_a9_only_one_converger_wins_the_wake(env, _no_real_execution):
    """🔴 A9：两个收敛器**同时**唤醒 ⇒ 只有一个起执行体（`resume_count` 只 +1）。

    幂等靠 `claim_awaited` 的 `rowcount == 1`，**不靠**「只有一个副本在跑」
    —— 本函数刻意不加分布式锁（见 `sweep_awaited` 的 docstring：加锁反而会引入
    「锁没拿到就不唤醒」的静默漏醒）。

    变异：把 `claim_awaited` 的谓词去掉（或改成「先 `get()` 判状态再写」）⇒
    两个都赢 ⇒ `_resume` 被起两次、任务跑两遍、`resume_count` 涨到 2 ⇒ 红。

    ⚠️ 这一次走的是**真 `runner.begin_awaited`**（只把 `_resume` 换成桩）：
    CAS 那一段必须真跑，桩掉它这条用例就只是「我调了两次我自己的函数」。
    """
    st, tid = _waiting_task(ref="42", owner="ghost")
    lock = _Lock()
    outcome = {"kind": AWAIT_KIND_CRAWL_RUN, "ref": "42", "outcome": "success",
               "reason": "", "detail": {"fetched": 1, "produced": 1}}
    job = runner.Job(store=st, conversation_id="c00000000001", question="问题",
                     ctx=_ctx())

    first, second = await asyncio.gather(
        runner.begin_awaited(job, tid, lambda _e: None, outcome=outcome,
                             lock=lock.factory),
        runner.begin_awaited(job, tid, lambda _e: None, outcome=outcome,
                             lock=lock.factory))
    await asyncio.sleep(0)      # 让赢家那个执行体跑完

    assert sorted([first, second]) == ["conflict", "started"], (
        f"两个并发唤醒返回了 {[first, second]} —— 必须恰好一个 `started`")
    assert _no_real_execution == [tid], (
        f"执行体起了 {len(_no_real_execution)} 次 —— 幂等被打穿（任务会跑两遍）")
    row = st.get(tid)
    assert row["status"] == STATUS_RUNNING
    assert row["resume_count"] == 1, (
        f"`resume_count` 是 {row['resume_count']} —— 说明有两次 CAS 都赢了")
    assert row["await_kind"] == "" and row["await_ref"] == ""
    assert _owner_of(tid) == runner.INSTANCE_ID, (
        "唤醒方必须把 owner 换成自己 —— 留着上一任的名字会让 `finish` 的"
        "CAS 指向一个已经不在的执行体（终态永远写不进去）")


async def test_a9b_the_converger_wakes_through_the_real_entry_point(env,
                                                                   _no_real_execution):
    """🔴 A3：`sweep_awaited` 扫到终局 ⇒ 走**真 `begin_awaited`** 把任务推回 `running`。

    与 A9 的分工：A9 钉的是「并发只有一个赢家」，这条钉的是
    「**收敛器到执行体那一段是接上的**」—— 扫到该醒的任务之后要真的把它推走，
    而不是只算出一个 outcome 就完事（那种形态的线上表现是「收敛器每 15s 记一条
    『该唤醒了』的日志，而任务一直挂在界面上」）。

    变异：`sweep_awaited` 里 `wake_fn(...)` 那一步不调用（只 `woken += 1`）⇒ 红。
    """
    st, tid = _waiting_task(ref="42", owner="ghost")
    probe_rows = {"42": {"id": "42", "status": "success", "fetched": 5, "produced": 4,
                         "continuous": 0, "next_retry_at": ""}}

    woken = await awaiter.sweep_awaited(
        probe=lambda _t, ref: probe_rows.get(ref),
        role_of=lambda _t, _u: "analyst",
        lock=_Lock().factory)
    await asyncio.sleep(0)

    assert woken >= 1, "扫到了终局却一条都没唤醒"
    row = st.get(tid)
    assert row["status"] == STATUS_RUNNING, (
        f"任务还是 {row['status']!r} —— 收敛器没把它推回 running")
    assert row["resume_count"] == 1
    assert _no_real_execution == [tid]
    assert row["await_ref"] == "", "唤醒后必须清空 await 三列"


async def test_a9c_a_role_lookup_failure_still_wakes_with_the_lowest_privilege(
        env, _no_real_execution):
    """🔴 `role_of` 抛异常 ⇒ **照样唤醒**，只是角色降级成 `viewer`。

    这一条钉的是 `awaiter._ctx` 里那个 `try` 的**方向**：角色查不到（用户库抖动 /
    用户被删）时，任务**不能**因此永远醒不过来 —— 那是一条只在日志里留个 warning
    的静默停摆。降权是 fail-closed 的正确方向（剩下几轮里的工具权限变小），
    而"不唤醒"根本不是 fail-closed，是**卡死**。

    变异：把 `_ctx` 里的 `except` 去掉（让异常往外冒）⇒ 这条任务永久停在
    `waiting_event`（per-row 的 try 会吞掉它并继续下一条）⇒ 红。

    ⚠️ **这与「单条坏行不拖累别人」是两件事**，所以分成两条用例：
    这里的异常被 `_ctx` 自己收住了（局部降权），根本没有冒到收敛器那一层。
    """
    st, tid = _waiting_task(ref="42", user="bob")

    def _role_of(_tenant, _username):
        raise RuntimeError("用户库抖动")

    woken = await awaiter.sweep_awaited(
        probe=lambda _t, _r: {"id": "42", "status": "success", "continuous": 0,
                              "next_retry_at": ""},
        role_of=_role_of, lock=_Lock().factory)
    await asyncio.sleep(0)

    assert woken >= 1 and st.get(tid)["status"] == STATUS_RUNNING, (
        "查不到角色就把任务永久挂在等待态 —— 这是**卡死**，不是 fail-closed")
    assert _no_real_execution == [tid]


async def test_a9d_one_bad_row_does_not_stop_the_others(env, _no_real_execution,
                                                        monkeypatch):
    """🔴 单条任务上的异常**只影响那一条**（记 warning 继续下一条）。

    变异：把 `sweep_awaited` 里那个 per-row 的 try 去掉 ⇒ 一条坏行让排在它后面的
    所有等待任务都永远醒不过来 ⇒ 红 —— 而且**不报错**，只留一条 traceback。
    线上形态：某一条行的数据反常（快照被人工删过 / 租户 id 被改成一个畸形串），
    于是从那一条开始，**全平台**排在它后面的等待任务集体停摆。

    ⚠️ 让"坏"发生在 `_job_for` 上是**如实**的：那一层要做的是按 (租户, 用户)
    重建 store 与会话 store，任何一处构造失败都在那里。
    """
    st_ok, tid_ok = _waiting_task(ref="42", user="alice")
    st_bad, tid_bad = _waiting_task(ref="43", user="bob")

    real_job_for = awaiter._job_for

    async def _job_for(row, row_full, role_of):
        if row["username"] == "bob":
            raise RuntimeError("会话 store 构造失败")
        return await real_job_for(row, row_full, role_of)

    monkeypatch.setattr(awaiter, "_job_for", _job_for)

    probe_rows = {"42": {"id": "42", "status": "success", "continuous": 0,
                         "next_retry_at": ""},
                  "43": {"id": "43", "status": "success", "continuous": 0,
                         "next_retry_at": ""}}
    woken = await awaiter.sweep_awaited(probe=lambda _t, ref: probe_rows.get(ref),
                                        role_of=lambda _t, _u: "analyst",
                                        lock=_Lock().factory)
    await asyncio.sleep(0)

    assert st_ok.get(tid_ok)["status"] == STATUS_RUNNING, (
        "好行被坏行拖住了 —— 一条坏数据让后面所有等待任务集体停摆")
    assert st_bad.get(tid_bad)["status"] == STATUS_WAITING_EVENT, (
        "坏行当然醒不了，但**它不该被算成唤醒成功**（那会让日志说谎）")
    assert woken == 1, f"唤醒计数是 {woken} —— 坏行没有被排除在外"


async def test_a10_the_await_branch_writes_waiting_event_not_paused(monkeypatch):
    """🔴 A10：`KIND_AWAIT` 落 `waiting_event`（**不是 `paused`**），且不落轮次行。

    变异：把 `KIND_AWAIT` 那一档并进 `paused`（去掉那个 `elif`）⇒ 状态列变成
    `paused` ⇒ 红。
    这是本设计最不能出错的一处：并进去之后**用户点一次「恢复」就把一条采集
    还没跑完的任务放行了**（`claim_resume` 的谓词是 `status='paused'`），
    模型拿到一个不存在的「采集结果」—— 比现状（诚实的「没等」）更坏，因为那是**编**。

    同时钉：SSE 的终止帧是 `paused` 阶段（载荷里的 `task_status` 说出**真正的**状态），
    且**不写会话轮次行**（同 stage2 §5.5：暂停不落 `agent_turns`）。
    """
    from octoever.agent import runner as R
    from octoever.agent.runner import Job

    st = _store()
    calls: list[str] = []

    async def _fake_run(question, ctx, *, history=None, on_event=None,
                        store=None, task_id="", resume_from=None,
                        await_outcome=None):
        # 🔴 翻信号是「挂起了」的**唯一**判据（`_emit_terminal` 读的是 `signal.hit`）
        control.current().kind = control.KIND_AWAIT
        control.current().hit = True
        return {"answer": "", "agent_trace": [], "tools_available": ["crawl_run"],
                "note": "", "unfinished": "任务正在等待采集完成，采集结束后会自动继续。",
                "iters": 1, "elapsed_ms": 1, "max_iters": 5, "total_timeout_ms": 1,
                "rounds": [], "paused": True, "pause_kind": control.KIND_AWAIT}

    class _Conv:
        def append_turn(self, *a, **kw):
            calls.append("turn")
            return True

    monkeypatch.setattr(R, "run_agent", _fake_run)
    job = Job(store=st, conversation_id="c00000000001", question="问题",
              ctx=_ctx(), conv_store=_Conv())

    events: list[dict] = []
    tid = await R.start_task(job, events.append)
    await asyncio.sleep(0.05)

    row = st.get(tid)
    assert row["status"] == STATUS_WAITING_EVENT, (
        f"挂起落成了 {row['status']!r} —— 若它是 `paused`，用户点一次「恢复」就"
        "把一条采集还没跑完的任务放行了，模型会基于一份不存在的采集结果继续编")
    assert row["unfinished"] == "任务正在等待采集完成，采集结束后会自动继续。", (
        "暂停文案必须与 `runner` / `loop` 两处逐字一致（它们都会出现在界面上）")
    term = [e for e in events if e["stage"] == R.STAGE_PAUSED]
    assert len(term) == 1 and term[0]["task_status"] == STATUS_WAITING_EVENT, (
        "SSE 的终止帧必须只有一条、且载荷里的 task_status 说出**真正的**状态")
    assert calls == [], "挂起那一轮不落 `agent_turns` 行（同 stage2 §5.5）"


# ═══════════════════════════════════════════════════════════
#  5. 端点层
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-agent-await-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _api_user(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("await_user", "Await@12345", TENANT, role="analyst")


def _api(user: str = "await_user", role: str = "analyst"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.main import app

    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(user, TENANT, role)}"})


def _open_the_gate(monkeypatch):
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features",
                        lambda _tid: {"agent": True, "nl2sql": True})


def test_a8_resume_on_a_waiting_task_is_409_in_plain_words(_api_user, monkeypatch,
                                                           _no_real_execution):
    """🔴 A8：`/resume` 在 `waiting_event` 上 ⇒ **409 + 一句人话**。

    放行必须是**做不到的**：采集还没跑完就继续，模型会拿到一个不存在的「采集结果」。
    但光回 409 不够 —— `begin_resume` 的 CAS 谓词写死 `status='paused'`，它本来
    就会 `'conflict'` ⇒ 409，只是 `detail` 会变成「任务当前状态不允许继续
    （可能已经被处理过了）」：一句**没说清是什么事**的话，用户既不知道要等，
    也不知道有「跳过等待，继续」这个出口。

    ## 变异（实测打红）—— ⚠️ 必须是**复合**的，这一点是我实测出来的

    这个分支有**两层**，各管一件事：① `routes_agent.py` 里那个指名道姓的 `if`
    管**文案**；② `begin_resume` 的 CAS 谓词 `status='paused'` 管**安全**。
    所以：

    - 只去掉 ①（`if row.get("status") == STATUS_WAITING_EVENT:` → `if False:`）
      ⇒ 落到 ② 的 `'conflict'` ⇒ **仍是 409**、只有 `detail` 变了 ⇒ **只**打红文案断言；
    - 只把 ② 的 `claim_resume` 换成 `claim_awaited` ⇒ **全绿** —— ① 先把请求拦下了，
      ② 根本没被执行到（我原本以为这一条会红，实测是**空用例**）。
      我也因此给这条任务补了**真快照**：没有快照时 ② 的失败原因会是
      `no_checkpoint`，两件事混在一起就分不清哪一层在拦；
    - **两处同时改**（去掉 ① + 换掉 ②）⇒ 采集合规地没跑完的任务**被放行**、回 **202**
      ⇒ 打红状态码断言。⇒ 这就是驱动器里的 M17（配对变异）。

    ⚠️ 因此只断言 `status_code == 409` 会是**半个空用例**：不带 ① 的变异给不出非 409，
    不带 ② 的变异给不出 202 —— 两条断言（状态码 + 文案）合起来才把两层都钉住。
    """
    _open_the_gate(monkeypatch)
    st = _store("await_user")
    tid = st.create("c00000000001", "问题", owner="ghost")
    st.save_checkpoint(tid, {"ctx": asdict(_ctx())})
    assert st.set_awaited(tid, kind=AWAIT_KIND_CRAWL_RUN, ref="88",
                          deadline=now() + timedelta(seconds=600))
    assert st.finish(tid, status=STATUS_WAITING_EVENT, owner="ghost")

    r = _api().post(f"/api/v1/agent/tasks/{tid}/resume")

    assert r.status_code == 409, (
        f"回的是 {r.status_code} —— 一条采集还没跑完的任务被放行了")
    detail = r.json()["detail"]
    assert "等待采集" in detail, f"409 的文案没说清是什么事：{detail!r}"
    assert "跳过等待，继续" in detail, (
        f"没告诉用户还有「跳过等待，继续」这个出口：{detail!r} —— "
        "不说的话他在等待期只剩「干等」和「杀掉」两个选择")
    assert "可能已经被处理过了" not in detail, (
        "这句是 `_RESUME_DETAIL['conflict']` —— 说明指名道姓那个分支被跳过了")


def test_a8b_pausing_a_waiting_task_is_a_signal_not_a_state_change(_api_user,
                                                                  monkeypatch):
    """⚠️ 等待期的**暂停**与终止不同：它写信号列（`signalled`），不落终态。

    与 A7（终止当场 `failed`）成对读：两条都落在同一个 `request_control` 里，
    但只有终止是**当场生效** —— 因为等待期唯一的执行体在采集那边，
    而"暂停"这件事在等待期**本来就已经成立**了（任务没在跑）。
    写进信号列是为了唤醒之后能在第一个 K 点停下来（`claim_awaited` 会清掉它）。

    变异：把暂停也做成「当场落 `paused`」⇒ 这条与 A7 的判据同时红
    （`waiting_event` 与 `paused` 是两个出口不同的状态，见 §2）。
    """
    _open_the_gate(monkeypatch)
    st = _store("await_user")
    tid = st.create("c00000000001", "问题", owner="ghost")
    assert st.set_awaited(tid, kind=AWAIT_KIND_CRAWL_RUN, ref="88",
                          deadline=now() + timedelta(seconds=600))
    assert st.finish(tid, status=STATUS_WAITING_EVENT, owner="ghost")

    r = _api().post(f"/api/v1/agent/tasks/{tid}/pause")

    assert r.status_code == 202
    assert r.json()["status"] == "signalled"
    assert st.get(tid)["status"] == STATUS_WAITING_EVENT, (
        "等待期点暂停不该改状态（它本来就是停着的）—— 改了就丢掉了「在等哪条采集」")
    assert st.control_of(tid) == "pause", (
        "信号没写进去 ⇒ 唤醒之后它不会在第一个检查点停下来")


# ═══════════════════════════════════════════════════════════
#  6. 🆕 等待期的采集进度（2026-09-28）
# ═══════════════════════════════════════════════════════════
#
# 起因：用户「目前爬虫的进度能同步到调度这边吗？…不要数字，显示百分比是不是更好呢」。
# 分母是引擎**已经在算**的那个（`len(detail_urls)`，同一对数字它本来就打进日志：
# `详情 37/74: <url>`），本次只是把它从日志挪进 `on_progress` 的载荷，再在**读时**
# 附到任务行上（`routes_agent._with_await_progress`）。
#
# 🔴 **本节守的是「三档不同形」**，不是「字段有没有传过去」。三档在界面上的差别很大：
#   · **没有 `await_progress` 键** ⇒ 不定条 +「采集进行中…」；
#   · `{"total": 0, …}`          ⇒ 不定条 +「正在准备抓取…」；
#   · `total > 0`                ⇒ **真百分比**。
# 合并任意两档都不会报错、也不会少个字段 —— 只会让界面**多说一句它不知道的话**
# （最坏的一档：把「本地拿不到实况」渲染成 0%，那是在替一条根本没读到的采集作证）。

@pytest.fixture
def _live_run():
    """往 `crawl.runner._run_state`（**进程内**运行态）塞一条"正在跑"的 run。

    ⚠️ 只清理**本夹具塞进去的**那几个键，⛔ 不 `_run_state.clear()` —— 那是模块级共享
    状态，一把清空会顺手抹掉别的用例（以及别的夹具）正摆着的东西。
    """
    from octoever.crawl.runner import _run_state
    added: list[str] = []

    def _put(run_id: int, **kw):
        key = f"cs_await_{run_id}"
        _run_state[key] = {"run_id": run_id, "running": True, **kw}
        added.append(key)
        return key

    yield _put
    for k in added:
        _run_state.pop(k, None)


def test_a24_the_waiting_card_gets_the_live_detail_percentage(_api_user, monkeypatch,
                                                              _live_run):
    """🔴 A24：等待期的任务卡拿到那条 run 的**实时**分母与已投递数。

    ⚠️ 断言的是**服务端列里的** `await_ref`（= 88）能被解析成 run_id 并查到实况 ——
    这条读面上游还有一层 `_crawl_run_ref`（`loop.py` 记进 `await_ref` 的那个值），
    它的形状由 A1 那一族守着，这里不重复。
    """
    _open_the_gate(monkeypatch)
    _live_run(88, detail_total=74, detail_started=33)
    _, tid = _waiting_task(user="await_user", ref="88")

    row = _api().get(f"/api/v1/agent/tasks/{tid}").json()

    assert row["await_progress"] == {"total": 74, "started": 33}, (
        f"读到的进度是 {row.get('await_progress')!r} —— 界面那条百分比会退回不定条")


def test_a25_without_a_live_run_the_key_is_absent_and_never_zero(_api_user, monkeypatch):
    """🔴 A25：**拿不到实况 ⇒ 没有这个键**，⛔ 不是 `{"total": 0, …}`、更不是 0%。

    两种拿不到的情形**在这条读面上同形**（都不加键）：采集已收尾、以及这条 run 由
    **另一个副本**在跑（`_run_state` 是进程内的）。两种都只是「**本地不知道**」——
    渲染成 0% 会在界面上写出一句「刚开始抓」的假话，而事实是"不知道"。
    """
    _open_the_gate(monkeypatch)
    _, tid = _waiting_task(user="await_user", ref="88")   # 刻意不摆 `_live_run`

    row = _api().get(f"/api/v1/agent/tasks/{tid}").json()

    assert "await_progress" not in row, (
        f"拿不到实况却给了 {row['await_progress']!r} —— 那一档在界面上是**不定条**，"
        "给它一个 0/0 会被读成「还没有进度」，而不是「不知道」")


def test_a26_a_run_still_enumerating_reports_a_zero_denominator(_api_user, monkeypatch,
                                                                _live_run):
    """🔴 A26：run 确实在跑、但**还没进详情阶段** ⇒ `{"total": 0, "started": 0}`。

    这一档与 A25 **必须不同形**：它答得出「平台上确实有一条采集在跑，只是还没有分母」
    （界面照实说「正在准备抓取…」），而 A25 答不出任何事。

    ⚠️ 分母在详情阶段开始时**一次定死**（`engine.py` 里 `_detail_prog["total"] = …`）：
    枚举阶段的分母还在长（列表页翻页 / sitemap / 整站递归），那一刻算出来的百分比
    会**倒退** —— 所以那一档报的是「没有分母」，不是「0%」。
    """
    _open_the_gate(monkeypatch)
    _live_run(88, detail_total=0, detail_started=0)
    _, tid = _waiting_task(user="await_user", ref="88")

    row = _api().get(f"/api/v1/agent/tasks/{tid}").json()

    assert row["await_progress"] == {"total": 0, "started": 0}, (
        f"读到的进度是 {row.get('await_progress')!r} —— 枚举期该说的是「还没有分母」，"
        "⛔ 既不是 0%（进度为零），也不是 100%（0/0）")


def test_a27_a_task_that_is_not_waiting_never_gets_the_key(_api_user, monkeypatch,
                                                           _live_run):
    """🔴 A27：**没在等采集**的任务行一个键都不加（哪怕它的 `await_ref` 里有 run_id）。

    ⚠️ 这一档专门构造得"像"：任务行 `status=running`、`await_ref="88"` 都摆好了，只有
    状态不对。少了状态那道闸，任何一条**有 ref 的**任务行都会挂上进度条 ——「在等采集」
    这个语义就退化成「有个 ref」了（而 ref 在 `set_awaited` 之后、落终态之前一直存在）。
    """
    _open_the_gate(monkeypatch)
    _live_run(88, detail_total=74, detail_started=33)
    st = _store("await_user")
    tid = st.create("c00000000001", "问题", owner="ghost")
    assert st.set_awaited(tid, kind=AWAIT_KIND_CRAWL_RUN, ref="88",
                          deadline=now() + timedelta(seconds=600))

    row = _api().get(f"/api/v1/agent/tasks/{tid}").json()

    assert row["status"] == STATUS_RUNNING      # 前提：这条真的没在等
    assert "await_progress" not in row, (
        f"一条 status={row['status']!r} 的任务拿到了 {row['await_progress']!r} —— "
        "进度条画在了没在等采集的卡上")


def test_a28_the_task_list_carries_the_same_field(_api_user, monkeypatch, _live_run):
    """🔴 A28：`GET /agent/tasks`（**列表**）那一条路径也要带上。

    对话屏「还活着的任务」那一块、以及「任务」屏（`TasksView` 2.5s 轮询）走的是
    列表端点；逐条详情端点只服务于 `waiting_human` 补详情与逐卡轮询。
    **两个端点各写一遍**正是本仓反复吃过的亏（第二次改必然只改一处），故两处都钉。
    """
    _open_the_gate(monkeypatch)
    _live_run(88, detail_total=74, detail_started=33)
    _, tid = _waiting_task(user="await_user", ref="88")

    body = _api().get("/api/v1/agent/tasks").json()
    row = next((t for t in body["tasks"] if t["id"] == tid), None)

    assert row is not None, "列表里找不到这条等待中的任务"
    assert row["await_progress"] == {"total": 74, "started": 33}, (
        f"列表端点漏了这个字段：{row.get('await_progress')!r}")


# ═══════════════════════════════════════════════════════════
#  8. 🆕 「终止采集」—— 停掉这张卡正在等的那条 crawl run（2026-09-28）
# ═══════════════════════════════════════════════════════════
#
# 起因（用户原话）：「目前调度页面，采集任务启动之后，无法实现手动暂停的吗，我看这
# 两个按键应该都不是暂停的意思对吧」—— **对**，那两个键（「跳过等待，继续」/「终止」）只动
# 这条对话。本批让卡片能直接停采集。
#
# 🔴 **本节判据的核心是「谁被改了」**：这个端点**只动采集**，一个字都不改 agent 任务行
#    —— 唤醒是收敛器扫到 `cancelled` 终局之后的事，两条路各走各的（A29 后半段钉它）。
# 🔴 另一条同样重要：**没真发出信号时绝不许回 202**（A32）。回 202 就是替一次
#    **没有发生**的收手作证，而用户会据此以为采停下了。
#
# ⛔ 这里**刻意不测「暂停采集」**：它不存在，也**不应该**存在 —— 采集的 `paused`
#    不是终局（`awaiter._CRAWL_TERMINAL`），点下去对话会干等到超期。

def _local_signal(run_id: int) -> asyncio.Event:
    """在**本进程**给一条 run 摆上收手信号（形状照 `test_crawl_runs.py` 那三条）。"""
    from octoever.crawl import runner
    evt = asyncio.Event()
    runner._cancel_by_run_id[run_id] = evt
    return evt


def _drop_signal(run_id: int) -> None:
    from octoever.crawl import runner
    runner._cancel_by_run_id.pop(run_id, None)


def test_a29_await_stop_hands_the_run_to_the_same_stop_path(_api_user, monkeypatch):
    """🔴 A29：「终止采集」= 采集屏那颗终止按钮的**同一个函数**，且不碰 agent 任务行。

    两半合起来才是这条用例的判据：
      · **采集侧**真的收到收手信号（`_cancel_by_run_id` 那条 event 置位）——
        这就是采集屏终止做的事（`runner.request_signal` 是那两个集合的唯一写者）；
      · **agent 侧一个字没改**：任务行还是 `waiting_event`。唤醒由收敛器在扫到
        `cancelled` 终局时做（`await_outcome` 那套），端点抢着改状态就等于**两条路
        同时写同一行**，而它们必然漂开。
    """
    _open_the_gate(monkeypatch)
    from octoever.crawl.runs_store import start_run
    rid = start_run(TENANT, "cs_await", "源A", "manual")
    evt = _local_signal(rid)
    try:
        st, tid = _waiting_task(user="await_user", ref=str(rid))

        r = _api().post(f"/api/v1/agent/tasks/{tid}/await-stop")

        assert r.status_code == 202, (
            f"回的是 {r.status_code} —— 采集没收到终止请求：{r.text[:160]}")
        assert r.json()["status"] == "stopping", (
            f"回的不是 'stopping'：{r.json()!r} —— 信号已受理但引擎要到下一个页边界"
            "才收手，⛔ 说成 'stopped' 是替一个还没发生的终局作证")
        assert r.json()["run_id"] == rid
        assert evt.is_set(), "收手信号没置位 —— 采集会照跑到底（用户以为停了）"
        assert st.get(tid)["status"] == STATUS_WAITING_EVENT, (
            "端点顺手把任务行改了 —— 唤醒只能由收敛器扫到终局之后做，"
            "这里改就是两条路同时写同一行")
    finally:
        _drop_signal(rid)


def test_a30_another_tenants_run_cannot_be_stopped(_api_user, monkeypatch):
    """🔴 A30：跨空间按 id 终止必须被拒，**且绝不置位对方的信号**。

    `run_id` 全局自增、`_cancel_by_run_id` 是**按 id 建键、不含租户**的进程内字典
    ⇒ 归属只能靠 DB 那一行判。少了这道闸，本空间一个 editor 用一个数字就能停掉
    别人正在跑的采集（`crawl/routes.py::stop_crawl_task` 的 docstring 立的就是这条）。
    """
    _open_the_gate(monkeypatch)
    from octoever.crawl.runs_store import start_run
    rid = start_run("other_space", "cs_x", "源X", "manual")
    evt = _local_signal(rid)
    try:
        _, tid = _waiting_task(user="await_user", ref=str(rid))

        r = _api().post(f"/api/v1/agent/tasks/{tid}/await-stop")

        assert r.status_code == 404, f"越权没被拦住：{r.status_code} {r.text[:120]}"
        assert not evt.is_set(), "越权请求把别人的采集停了"
    finally:
        _drop_signal(rid)


def test_a31_a_task_that_is_not_waiting_cannot_stop_anything(_api_user, monkeypatch):
    """🔴 A31：任务不在 `waiting_event` ⇒ 409，⛔ 不是"照 ref 去停"。

    ⚠️ 构造得"像"：行里 `await_ref` 有值，只是状态不对。少了状态那道闸，任何**有 ref
    残留**的任务行（`set_awaited` 之后到落终态之前它一直在）都能去停一条无关的采集。
    """
    _open_the_gate(monkeypatch)
    from octoever.crawl.runs_store import start_run
    rid = start_run(TENANT, "cs_await", "源A", "manual")
    evt = _local_signal(rid)
    try:
        st = _store("await_user")
        tid = st.create("c00000000001", "问题", owner="ghost")
        assert st.set_awaited(tid, kind=AWAIT_KIND_CRAWL_RUN, ref=str(rid),
                              deadline=now() + timedelta(seconds=600))

        r = _api().post(f"/api/v1/agent/tasks/{tid}/await-stop")

        assert st.get(tid)["status"] == STATUS_RUNNING      # 前提：真的没在等
        assert r.status_code == 409, f"没在等采集却放行了：{r.status_code}"
        assert not evt.is_set(), "不在等待期的任务把采集停了"
    finally:
        _drop_signal(rid)


def test_a32_a_running_row_with_no_local_signal_is_a_409_not_a_promise(
        _api_user, monkeypatch):
    """🔴 A32：行是 `running` 但**本进程没信号** ⇒ 409，⛔ 绝不回 202。

    这一档 = 那条 run 由**另一个实例**在跑（`_cancel_by_run_id` 是进程内的），或是一行
    崩溃残留。回 202 的代价最贵：用户以为采停下了、关掉页面，而它其实在别人那儿照跑
    —— 端点在替一次**没有发生**的收手作证。文案逐字沿用采集侧那句（`其它服务实例`）。
    """
    _open_the_gate(monkeypatch)
    from octoever.crawl.runs_store import start_run
    rid = start_run(TENANT, "cs_await", "源A", "manual")   # 刻意**不**摆 `_local_signal`
    _, tid = _waiting_task(user="await_user", ref=str(rid))

    r = _api().post(f"/api/v1/agent/tasks/{tid}/await-stop")

    assert r.status_code == 409, (
        f"没发出信号却回了 {r.status_code} —— 用户会以为采集停了")
    assert "其它服务实例" in r.json()["detail"], (
        f"409 的文案没指向跨实例：{r.json()['detail']!r}")


def test_a33_stopping_the_crawl_needs_editor(_api_user, monkeypatch):
    """🔴 A33：角色门与**采集屏那颗终止按钮**逐字相同（`editor`）。

    ⚠️ 角色表是 `viewer(20) < editor(40) < analyst(60) < admin(100)` —— 别按"读/写"
    直觉排（`analyst` 比 `editor` **高**）。前端那颗按钮按同一个数字（`level >= 40`）
    决定渲染，两处不同源就会出现「看得见但点下去 403」。
    """
    _open_the_gate(monkeypatch)
    from octoever.crawl.runs_store import start_run
    rid = start_run(TENANT, "cs_await", "源A", "manual")
    evt = _local_signal(rid)
    try:
        _, tid = _waiting_task(user="await_user", ref=str(rid))

        r = _api(role="viewer").post(f"/api/v1/agent/tasks/{tid}/await-stop")

        assert r.status_code == 403, f"viewer 能停采集：{r.status_code}"
        assert not evt.is_set(), "被拒的请求仍然把采集停了"
    finally:
        _drop_signal(rid)


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
# 快照读面那批的 A*（改的是 `agent/loop.py` 的**唤醒正文**）—— 判据在本文件故收在这里。
# 🔴 A1 / A2 / A3 三条**打的是同一行**，语义各不相同（整支删掉 / 去掉 produced 守卫 /
#    elif 改 if 让两支同时命中）⇒ 三条都必须各自留红，⛔ 别因为「锚点一样」就合并成一条：
#    合并之后就只剩一条判据在守三类不同的坏法。
MUTATIONS = [
    # ⚠️ A1/A2/A3 的锚在 2026-09-28（A15 那批）跟着改过一次：那一支的 `state in (...)`
    #    里加了 `"cancelled"`。**锚是逐字校验的** ⇒ 改被判据的源码形状就必须回来改锚，
    #    而「锚找不到」与「没红」在报告上长得一样（本仓记过的坑）。
    ("A1 整支删掉（没落库那支）", "src/octoever/agent/loop.py",
     '    elif state in ("success", "partial", "empty", "cancelled") and ref and d.get("produced"):',
     "    elif False:",
     "tests/test_agent_await_event.py::test_a13_an_unlanded_wake_note_points_at_the_snapshot_tool"),
    ("A2 去掉 produced 守卫", "src/octoever/agent/loop.py",
     '    elif state in ("success", "partial", "empty", "cancelled") and ref and d.get("produced"):',
     '    elif state in ("success", "partial", "empty", "cancelled") and ref:',
     "tests/test_agent_await_event.py::test_a13c_a_zero_produced_wake_note_never_invites_an_empty_snapshot"),
    ("A3 elif 改成 if（两支同时命中）", "src/octoever/agent/loop.py",
     '    elif state in ("success", "partial", "empty", "cancelled") and ref and d.get("produced"):',
     '    if state in ("success", "partial", "empty", "cancelled") and ref and d.get("produced"):',
     "tests/test_agent_await_event.py::test_a13b_a_landed_wake_note_never_says_the_data_was_not_landed"),
    ("A4 不带 run_id（拼不出调用参数）", "src/octoever/agent/loop.py",
     '                     f"它的明细**只能用 `crawl_run_snapshot` 读**（run_id={ref}）。"',
     '                     f"它的明细**只能用 `crawl_run_snapshot` 读**。"',
     "tests/test_agent_await_event.py::test_a13_an_unlanded_wake_note_points_at_the_snapshot_tool"),
    # ── 🆕 2026-10-05：服务端预读 + 「等到了内容却没读出来」（A16~A18）──────────
    # ⚠️ A5/A6 打的是**同一段的两半**，⛔ 别合并成一条：A5 断的是"内容到没到模型手上"，
    #    A6 断的是"措辞有没有跟着内容走" —— 一个坏了是用户拿不到东西，另一个坏了是
    #    模型被叫去读一份**已经摆在眼皮底下**的数据（白烧一次调用 + 注意力被引开）。
    ("A5 预读段不渲染（读到了也不给模型看）", "src/octoever/agent/loop.py",
     '    if _prime.get("ok") and _prime.get("text"):',
     "    if False:",
     "tests/test_agent_await_event.py::test_a16_a_wake_pre_reads_the_snapshot_into_the_prompt"),
    ("A6 措辞不分岔（primed 那一支关掉）", "src/octoever/agent/loop.py",
     "        if primed:",
     "        if False:",
     "tests/test_agent_await_event.py::test_a16_a_wake_pre_reads_the_snapshot_into_the_prompt"),
    ("A7 预读失败不自报（模型不知道服务端试过）", "src/octoever/agent/loop.py",
     '    elif _prime.get("error"):',
     "    elif False:",
     "tests/test_agent_await_event.py::test_a17_a_failed_pre_read_is_reported_and_still_sends_the_model_to_read"),
    # ⚠️ A8/A9 是 **A18 那三个分量里的后两个**（第一个由 A7 顺带钉住：预读炸了 ⇒ 本就
    #    走"没读到"那一支）。⛔ 少任何一条，判据都会滑向「模型有没有调那个工具」那个
    #    错口径 —— 而误报的代价不是难看，是这一轮被 `history()` 踢出上下文。
    ("A8 判据只看模型自己的工具结果（漏掉服务端预读那段）", "src/octoever/agent/loop.py",
     '    if any(tag in str(getattr(m, "content", "") or "") for m in (messages or [])):',
     '    if any(tag in str(getattr(m, "content", "") or "") for m in (messages or [])\n'
     '            if isinstance(m, ToolMessage)):',
     "tests/test_agent_await_event.py::test_a18_a_wake_that_read_nothing_lands_in_unfinished"),
    ("A9 不看上下文里有没有这一轮的明细块", "src/octoever/agent/loop.py",
     '    if any(tag in str(getattr(m, "content", "") or "") for m in (messages or [])):',
     "    if False:",
     "tests/test_agent_await_event.py::test_a18_a_wake_that_read_nothing_lands_in_unfinished"),
    ("A10 只说数据在哪儿、不说下一步要做什么", "src/octoever/agent/loop.py",
     '                     f"⚠️ 你现在手上**还没有这一轮的内容**：**下一步就是把它读出来再回答**；"',
     '                     f"⚠️ 你现在手上**还没有这一轮的内容**；"',
     "tests/test_agent_await_event.py::test_a13_an_unlanded_wake_note_points_at_the_snapshot_tool"),

    # ── 挂起唤醒那批（原 `/tmp/mut_await.py`，21 条）────────────────────────
    # 收编时三处**必须**变，其余一字未改（见 `scripts/mutate.py` 的两条硬约束）：
    #   ① 路径由 `L`/`A`/`R`/`T`/`RT` 这些模块级名字**展平**成裸仓内相对路径
    #      （⛔ 本器按 AST 抠字面量，不 import 判据文件）；
    #   ② red 原先是**截断的前缀**（旧驱动用 `in` 匹配，`test_a1_a_successful_await_tool`
    #      其实全名是 `…_suspends_after_the_call`）⇒ 逐条展开成**完整 node**
    #      （已用 `--collect-only` 核过：19 个前缀各自**唯一**命中一条）；
    #   ③ M17 原是 `(名字, 复合, None, red)`—— 那个 `None` 是旧驱动的 `expect` 占位符，
    #      本器认的是 `(名字, 复合, red)` ⇒ 去掉占位符。
    # 🔴 M16/M17 是**成对的**：只动路由那层「指名道姓的拒绝」到不了放行（CAS 谓词还拦着）
    #    ⇒ M17 必须两处同改，判据也只认 M17。⛔ 别把 M16 删了当成 M17 的重复。
    ('M1 K3′挂起挪到 K1（调用发出前）', 'src/octoever/agent/loop.py', [
        ('                if controllable:\n                    await _suspend_for_await(store, task_id, specs, round_rows)\n            else:\n',
         '            else:\n'),
        # 🆕 P1-3：登记循环与工具执行段**原地抽成** `_register_round_rows` /
        # `_run_round_calls` ⇒ 锚从"登记行 + 调用循环"那一段换成"调用辅助函数之前"。
        # 语义完全不变：仍然是"把 K3′ 的挂起挪到调用**发出前**"。
        ('                steps.extend(round_rows)\n                await _run_round_calls(\n',
         '                steps.extend(round_rows)\n                if controllable:\n                    await _suspend_for_await(store, task_id, specs, round_rows)\n                await _run_round_calls(\n'),
     ], 'tests/test_agent_await_event.py::test_a1_a_successful_await_tool_suspends_after_the_call'),
    ('M2 K3 那一步落成 interrupted（挂起点挪到结果拿到之前）', 'src/octoever/agent/loop.py', [
        # 🆕 P1-3：`row[...] = ...` 那几行搬进了 `_run_round_calls` ⇒ 缩进少 8 格。
        ('        row["state"] = STEP_DONE\n        row["out_final"] = out\n',
         '        row["state"] = STEP_INTERRUPTED\n        row["out_final"] = out\n'),
     ], 'tests/test_agent_await_event.py::test_a1_a_successful_await_tool_suspends_after_the_call'),
    ('M3 快照里不存工具消息（那一步的结果文本丢了）', 'src/octoever/agent/loop.py', [
        ('        "messages": messages_to_dict(messages),',
         '        "messages": messages_to_dict([m for m in messages if m.type != "tool"]),'),
     ], 'tests/test_agent_await_event.py::test_a2_waking_never_replays_the_non_replayable_call'),
    ("M4 next_retry_at 判 is not None（'' 被当成有重试）", 'src/octoever/agent/awaiter.py', [
        ('    if row.get("next_retry_at"):',
         '    if row.get("next_retry_at") is not None:'),
     ], 'tests/test_agent_await_event.py::test_a4b_a_failed_run_with_an_empty_retry_cell_is_terminal'),
    ('M5 去掉 next_retry_at 守卫（error 一律算终局）', 'src/octoever/agent/awaiter.py', [
        ('    if row.get("next_retry_at"):',
         '    if False:'),
     ], 'tests/test_agent_await_event.py::test_a4_a_run_that_will_retry_is_not_a_terminal'),
    ('M6 把 paused 算进采集终局', 'src/octoever/agent/awaiter.py', [
        ('_CRAWL_TERMINAL = frozenset({"success", "partial", "empty", "cancelled"})',
         '_CRAWL_TERMINAL = frozenset({"success", "partial", "empty", "cancelled", "paused"})'),
     ], 'tests/test_agent_await_event.py::test_a5_a_paused_crawl_run_is_not_a_terminal'),
    ('M7 去掉 continuous 守卫', 'src/octoever/agent/awaiter.py', [
        ('    if int(row.get("continuous") or 0):',
         '    if False:'),
     ], 'tests/test_agent_await_event.py::test_a6a_a_continuous_parent_row_never_wakes'),
    ('M8 未知事件种类也当超期唤醒', 'src/octoever/agent/awaiter.py', [
        ('        logger.warning(f"[agent] 未知的等待事件种类 {kind!r}（任务 {row.get(\'id\')}）")',
         '        logger.warning(f"[agent] 未知的等待事件种类 {kind!r}（任务 {row.get(\'id\')}）")\n        return {"kind": kind, "ref": ref, "outcome": "unknown",\n                "reason": "", "detail": {}}'),
     ], 'tests/test_agent_await_event.py::test_a11b_an_unknown_event_kind_never_wakes'),
    ('M9 probe 回 None 当成终局/状态未知', 'src/octoever/agent/awaiter.py', [
        ('    if row is None:\n        return None\n',
         '    if row is None:\n        return {"kind": AWAIT_KIND_CRAWL_RUN, "ref": "", "outcome": "unknown",\n                "reason": "", "detail": {}}\n'),
     ], 'tests/test_agent_await_event.py::test_a11_a_missing_probe_row_is_not_a_terminal'),
    ('M10 超期那一档说成 success', 'src/octoever/agent/awaiter.py', [
        ('        return {"kind": kind, "ref": ref, "outcome": "unknown",\n                "reason": "deadline", "detail": {}}',
         '        return {"kind": kind, "ref": ref, "outcome": "success",\n                "reason": "deadline", "detail": {}}'),
     ], 'tests/test_agent_await_event.py::test_a6b_an_expired_wait_wakes_with_an_explicit_unknown'),
    ('M11 去掉收敛器的 per-row try', 'src/octoever/agent/awaiter.py', [
        ('        except Exception as e:  # noqa: BLE001 —— 见 docstring：只影响这一条\n            logger.warning(f"[agent] 唤醒任务 {task_id} 时出错：{e}")\n',
         '        except RuntimeError:\n            raise\n'),
     ], 'tests/test_agent_await_event.py::test_a9d_one_bad_row_does_not_stop_the_others'),
    ('M12 去掉 _ctx 里查角色失败的那层兜底', 'src/octoever/agent/awaiter.py', [
        ('    try:\n        # ⚠️ **`to_thread` 不是洁癖**：`role_of` 由组装根注入，实现是**同步的库读**\n        # （`auth/user_store.py::UserStore.get`）。直接在协程里调 = 在事件循环上做\n        # 阻塞 I/O，而这条扫描**每条等待中的任务都要查一次**；探测那一路\n        # （`decide_outcome`）已经这么做了，两边保持同一个口径。\n        role = str(await asyncio.to_thread(role_of, tenant_id, username) or "")\n    except Exception as e:  # noqa: BLE001 —— 查不到角色不该让任务永远醒不过来\n        logger.warning(f"[agent] 唤醒时查角色失败（{tenant_id}/{username}）：{e}")\n        role = ""\n',
         '    role = str(await asyncio.to_thread(role_of, tenant_id, username) or "")\n'),
     ], 'tests/test_agent_await_event.py::test_a9c_a_role_lookup_failure_still_wakes_with_the_lowest_privilege'),
    ('M13 收敛器只算 outcome、不真的起执行体', 'src/octoever/agent/awaiter.py', [
        ('            res = await wake_fn(job, task_id, lambda _e: None,\n                                outcome=outcome, lock=lock_fn)\n',
         '            res = "started"\n'),
     ], 'tests/test_agent_await_event.py::test_a9b_the_converger_wakes_through_the_real_entry_point'),
    ('M14 等待期的 stop 不算「当场落终态」那一档', 'src/octoever/agent/task_store.py', [
        ('                    STATUS_PAUSED, STATUS_WAITING_HUMAN, STATUS_WAITING_EVENT):',
         '                    STATUS_PAUSED, STATUS_WAITING_HUMAN):'),
     ], 'tests/test_agent_await_event.py::test_a7_stopping_a_waiting_task_lands_failed_on_the_spot'),
    ('M15 claim_awaited 去掉状态谓词', 'src/octoever/agent/task_store.py', [
        ('                        TaskModel.status == STATUS_WAITING_EVENT)',
         '                        TaskModel.id.isnot(None))'),
     ], 'tests/test_agent_await_event.py::test_a9_only_one_converger_wins_the_wake'),
    ('M16 /resume 在 waiting_event 上不做指名道姓的拒绝（只打红文案）', 'src/octoever/api/routes_agent.py', [
        ('    if row.get("status") == STATUS_WAITING_EVENT:',
         '    if False:'),
     ], 'tests/test_agent_await_event.py::test_a8_resume_on_a_waiting_task_is_409_in_plain_words'),
    ('M17 /resume 在 waiting_event 上**放行**（去掉 ① + 换掉 ②）', [
        ('src/octoever/api/routes_agent.py', [
            ('    if row.get("status") == STATUS_WAITING_EVENT:',
             '    if False:'),
        ]),
        ('src/octoever/agent/runner.py', [
            ('        claim=lambda tid, owner: job.store.claim_resume(tid, owner=owner))',
             '        claim=lambda tid, owner: job.store.claim_awaited(tid, owner=owner))'),
        ]),
     ], 'tests/test_agent_await_event.py::test_a8_resume_on_a_waiting_task_is_409_in_plain_words'),
    ('M18 把 waiting_event 那一档并进 paused', 'src/octoever/agent/runner.py', [
        # 🆕 终止分派表后来收成了 `_TERMINAL_BY_KIND` 字典 ⇒ 锚从元组赋值改成
        # 字典条目。判据不变：这一档落 `paused` 会被本用例抓到。
        ('    control.KIND_AWAIT: (STATUS_WAITING_EVENT,\n'
         '                         "任务正在等待采集完成，采集结束后会自动继续。"),',
         '    control.KIND_AWAIT: (STATUS_PAUSED,\n'
         '                         "任务正在等待采集完成，采集结束后会自动继续。"),'),
     ], 'tests/test_agent_await_event.py::test_a10_the_await_branch_writes_waiting_event_not_paused'),
    ('M19 空 ref 也挂起', 'src/octoever/agent/loop.py', [
        ('    if not ref:\n        return "", ""\n    return spec.awaits_event, ref\n',
         '    return spec.awaits_event, ref\n'),
     ], 'tests/test_agent_await_event.py::test_a1b_a_tool_that_cannot_produce_a_ref_does_not_suspend'),
    ('M20 挂起判据绕过注册表、按正文现猜', 'src/octoever/agent/loop.py', [
        ('    for row in round_rows:\n        kind, ref = _await_ref_of(specs, row)\n        if not kind:\n            continue\n',
         '    for row in round_rows:\n        kind, ref = AWAIT_KIND_CRAWL_RUN, str(row.get("out_final") or "")\n        if not ref:\n            continue\n'),
     ], 'tests/test_agent_await_event.py::test_a1c_an_ordinary_tool_never_suspends'),
    ('M21 超期那一档说成「已完成」注入正文', 'src/octoever/agent/loop.py', [
        ('    if state == "success":',
         '    if state in ("success", "unknown"):'),
     ], 'tests/test_agent_await_event.py::test_a2b_an_expired_wait_says_unknown_and_never_done'),

    # ── 🆕 2026-09-28（用户报障「已完成」那句）：把「等了个没结果」落进 `unfinished` ──
    # ⚠️ M22 替换成 `unfinished = ""` 就是**改动前的原状**（那一行本来不存在），
    #    所以它不是「构造一个坏法」，而是「把这条判据要守的缺陷原样装回去」。
    ('M22 「等了个没结果」不落库（退回原状：完与不完整同形）', 'src/octoever/agent/loop.py', [
        ('    unfinished = _await_unfinished(await_outcome)',
         '    unfinished = ""'),
     ], 'tests/test_agent_await_event.py::test_a14_a_wait_without_a_result_lands_in_unfinished'),
    ('M23 只有 unknown 才算残缺 —— 判反（有结果的反而落残缺）', 'src/octoever/agent/loop.py', [
        ('    if str(await_outcome.get("outcome") or "") != "unknown":\n        return ""\n',
         '    if str(await_outcome.get("outcome") or "") == "unknown":\n        return ""\n'),
     ], 'tests/test_agent_await_event.py::test_a14_a_wait_without_a_result_lands_in_unfinished'),

    # ── 🆕 2026-09-28（等待期的采集进度）：「三档不同形」那三条各守一档 ──
    # 🔴 这四条**都不是**「字段传丢了」那类显然的坏法，而是**把两档并成一档**：
    #    并了不会报错、不会少键，只会让界面多说一句它不知道的话（最难发现的那一类）。
    ('M24 进度不判任务状态（任何有 ref 的行都挂上）', 'src/octoever/api/routes_agent.py', [
        ('    if str(row.get("status") or "") != STATUS_WAITING_EVENT:\n        return row\n',
         '    if False:\n        return row\n'),
     ], 'tests/test_agent_await_event.py::test_a27_a_task_that_is_not_waiting_never_gets_the_key'),
    ('M25 拿不到实况时造一个 0%（把「不知道」并进「还没有分母」）',
     'src/octoever/api/routes_agent.py', [
        ('    if not p:\n        return row\n',
         '    p = p or {"detail_total": 0, "detail_started": 0}\n'),
     ], 'tests/test_agent_await_event.py::test_a25_without_a_live_run_the_key_is_absent_and_never_zero'),
    ('M26 零分母那一档不加键（把它并回「拿不到实况」）', 'src/octoever/api/routes_agent.py', [
        ('    total = int(p.get("detail_total") or 0)\n    row["await_progress"] = {',
         ('    total = int(p.get("detail_total") or 0)\n    if total <= 0:\n        return row\n'
          '    row["await_progress"] = {')),
     ], 'tests/test_agent_await_event.py::test_a26_a_run_still_enumerating_reports_a_zero_denominator'),
    ('M27 列表端点不加这个字段（只改一处写面）', 'src/octoever/api/routes_agent.py', [
        ('    rows = [_with_await_progress(r) for r in _task_store(request).active()]',
         '    rows = _task_store(request).active()'),
     ], 'tests/test_agent_await_event.py::test_a28_the_task_list_carries_the_same_field'),

    # ── 🆕 2026-09-28（「终止采集」）：每一条都对应一次**会真出事**的省略 ────────
    # 🔴 M30 是这一批里最贵的一条：它不改变任何"看得见的"东西 —— 端点照样 202、
    #    页面照样显示「已请求终止」，只有那条 event 没置位（采集照跑到底）。
    #    ⇒ 判据必须落在 **event 本身**，不能落在响应体上（响应体是端点自己写的）。
    ('M28 终止采集不判任务状态（任何有 ref 残留的行都能停别人的采集）',
     'src/octoever/api/routes_agent.py', [
        (('    if (str(row.get("status") or "") != STATUS_WAITING_EVENT\n'
         '            or str(row.get("await_kind") or "") != AWAIT_KIND_CRAWL_RUN):\n'
         '        raise HTTPException(status_code=409, detail="任务当前不在等采集")\n'),
         ''),
     ], 'tests/test_agent_await_event.py::test_a31_a_task_that_is_not_waiting_cannot_stop_anything'),
    # ⚠️ M29 的**第一版是空变异**（实测没红）：我原本把它写成
    #    `_get_crawl_run(get_tenant(request), run_id)` → `_get_crawl_run("default", run_id)`，
    #    看着像"去掉租户"，但这个用例里的租户**本来就是 `default`** ⇒ 两句话查的是同一行、
    #    跨空间那条照样 404 ⇒ 全绿。⇒ 真正的坏法是**取不到也往下走**（不判 `None`）。
    #    这正是 `false-green-test-traps` 那类「变异改到了等价写法」——判据没错，是变异错了。
    ('M29 取不到那条 run 也往下走（跨空间越权终止）',
     'src/octoever/api/routes_agent.py', [
        (('    run = _get_crawl_run(get_tenant(request), run_id)\n'
         '    if run is None:\n'
         '        raise HTTPException(status_code=404, detail="那条采集任务不在本空间或已不存在")\n'),
         '    run = _get_crawl_run(get_tenant(request), run_id) or {"status": "running"}\n'),
     ], 'tests/test_agent_await_event.py::test_a30_another_tenants_run_cannot_be_stopped'),
    ('M30 不判信号有没有真发出去（没发出去也回 202）',
     'src/octoever/api/routes_agent.py', [
        ('    if not await request_signal(run_id, "stop"):',
         '    if False:'),
     ], 'tests/test_agent_await_event.py::test_a32_a_running_row_with_no_local_signal_is_a_409_not_a_promise'),
    ('M31 终止采集不收角色门（viewer 也能停采集）',
     'src/octoever/api/routes_agent.py', [
        (('    _require_role(request, "editor")\n'
         '    row = _require_task(request, task_id)\n'),
         '    row = _require_task(request, task_id)\n'),
     ], 'tests/test_agent_await_event.py::test_a33_stopping_the_crawl_needs_editor'),
    ('M32 顺手把 agent 任务行也落终态（两条路同时写同一行）',
     'src/octoever/api/routes_agent.py', [
        ('    logger.info(f"[agent] 用户终止了任务 {task_id} 正在等的采集 run_id={run_id}")',
         ('    _task_store(request).request_control(task_id, CONTROL_STOP)\n'
         '    logger.info(f"[agent] 用户终止了任务 {task_id} 正在等的采集 run_id={run_id}")')),
     ], 'tests/test_agent_await_event.py::test_a29_await_stop_hands_the_run_to_the_same_stop_path'),
    ('M33 回 "stopped"（替一个还没发生的终局作证）',
     'src/octoever/api/routes_agent.py', [
        ('    return {"status": "stopping", "run_id": run_id, "task_id": task_id}',
         '    return {"status": "stopped", "run_id": run_id, "task_id": task_id}'),
     ], 'tests/test_agent_await_event.py::test_a29_await_stop_hands_the_run_to_the_same_stop_path'),

    # ── 🆕 2026-09-28（用户报障：终止之后模型说「后台执行中」）：终止那一档的正文 ──
    # 🔴 M34 是**把缺陷原样装回去**（那一句本来不存在，cancelled 借的是 error/unknown
    #    那句「不要假定它没有发生」）—— 它不是"构造一个坏法"，而是这条判据的墓碑。
    ('M34 终止那一档退回「不要假定」那句（自相矛盾的老样子）', 'src/octoever/agent/loop.py', [
        # ⚠️ 锚必须**两行一起**：`elif state == "cancelled":` 这个串在本文件里出现两次
        # （头部一档、尾部一档）⇒ 只用一行的话本器会报「原文校验不过」，
        # 而那句报错与「没红」在输出里长得一样（本仓记过的坑）。
        # ⚠️ 括号不是排版：不加的话 ruff 的 ISC004（集合里的隐式拼接）会红。
        (('    elif state == "cancelled":\n'
          '        # 🔴 用户报障要堵的就是最后这半句：**终止之后不会再有后续**。'),
         ('    elif False:\n'
          '        # 🔴 用户报障要堵的就是最后这半句：**终止之后不会再有后续**。')),
     ], 'tests/test_agent_await_event.py::test_a15_a_terminated_wait_says_it_is_over_and_where_the_data_is'),
    # ⚠️ M35/M36 打的是**同一支的两个档位**（未落库 / 已落库）。⛔ 别把任一条当成
    #    另一条的重复：M35 少的是「读不到 run_id ⇒ 工具没法用」，M36 少的是
    #    「已落库的反而被说成没落库」——后者是**假话**，而它只在已落库那一支才现形。
    ('M35 终止的那一轮不说数据在哪儿（没落库那一支）', 'src/octoever/agent/loop.py', [
        ('    elif state in ("success", "partial", "empty", "cancelled") and ref and d.get("produced"):',
         '    elif state in ("success", "partial", "empty") and ref and d.get("produced"):'),
     ], 'tests/test_agent_await_event.py::test_a15_a_terminated_wait_says_it_is_over_and_where_the_data_is'),
    ('M36 终止的那一轮不说数据在哪儿（已落库那一支 ⇒ 落进下一支说假话）',
     'src/octoever/agent/loop.py', [
        ('    if state in ("success", "partial", "empty", "cancelled") and d.get("target_table"):',
         '    if state in ("success", "partial", "empty") and d.get("target_table"):'),
     ], 'tests/test_agent_await_event.py::test_a15_a_terminated_wait_says_it_is_over_and_where_the_data_is'),
    ('M37 终止那一档不报已抓到的条数', 'src/octoever/agent/loop.py', [
        ('        if d.get("fetched") or d.get("produced"):',
         '        if False:'),
     ], 'tests/test_agent_await_event.py::test_a15_a_terminated_wait_says_it_is_over_and_where_the_data_is'),
]

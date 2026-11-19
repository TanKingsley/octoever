"""阶段 2 步骤 4：K0–K3 检查点、K2 竞速、暂停不误伤外部服务。

本文件只测**循环层**的暂停/终止语义。任务行、端点、恢复在别的文件里
（`test_agent_runner.py` / `test_agent_api.py`）。

守的四条契约（每条都有对应变异，见各用例 docstring）：

1. **暂停必须停在正确的位置** —— K1 停在「还没发出去」，K2 停在「发出去了但
   结果未知」，K3 停在「结果已拿到」。三者对**外部世界**的含义完全不同，
   恢复时的处置也完全不同（补「未执行」/ 重放或告知未知 / 直接复用）。
2. 🔴 **`mark_hit` 必须排在 `cancel()` 之前** —— 反了仍然停得住
   （所以「停住了」这个断言**没有判别力**），代价是外部服务被误记一次熔断 +
   一次配额。这是本批最危险的静默副作用。
3. **真取消（`CancelledError`）原样穿透** —— 平台主动中断是普通 `Exception`
   子类，两者混在一起就会互相冒充。
4. **快照存的是「最终字节」** —— 存包裹前的文本、恢复时再包一遍，会让不可信块
   出现两次。

⚠️ **本文件所有用例都必须先 `control.bind(...)`**：循环层**不自己建信号**
（信号必须与 `runner` 手里那个是同一个对象，见 `test_agent_runner.py` 里
那条身份用例），所以「没绑」时 `mark_hit` 是 no-op。`signal` fixture 负责这件事 ——
少了它，`test_k2_marks_the_hit_before_cancelling` 会红在**被测代码之外**。

本仓铁律：**没红的用例是空用例** —— 每条 docstring 里写明变异。
"""

from __future__ import annotations

import asyncio
import json
from unittest import mock

import pytest
from langchain_core.messages import AIMessageChunk, ToolMessage, messages_from_dict

import octoever.agent.loop as L
from octoever.agent import control
from octoever.agent.registry import ToolCtx, ToolSpec
from octoever.config import settings

_CHUNK = 30


# ═══════════════════════════════════════════════════════════
#  脚手架
# ═══════════════════════════════════════════════════════════


def _ctx(**kw) -> ToolCtx:
    return ToolCtx(**{"tenant_id": "t_pause", "username": "alice", **kw})


def _say(text: str) -> list[AIMessageChunk]:
    """一轮「纯文本」的分块流。"""
    return [AIMessageChunk(content=text[i:i + _CHUNK])
            for i in range(0, len(text), _CHUNK)] or [AIMessageChunk(content="")]


def _call(name: str, index: int = 0) -> list[AIMessageChunk]:
    """一次工具调用的分块流（args 分两片，模拟真实流式）。"""
    raw = json.dumps({}, ensure_ascii=False)
    return [
        AIMessageChunk(content="", tool_call_chunks=[
            {"name": name, "args": raw[: len(raw) // 2],
             "id": f"c_{name}_{index}", "index": index}]),
        AIMessageChunk(content="", tool_call_chunks=[
            {"name": None, "args": raw[len(raw) // 2:], "id": None, "index": index}]),
    ]


def _calls(*names: str) -> list[AIMessageChunk]:
    """一轮里**并列**调多个工具。

    ⚠️ `index` 必须互不相同：分片是按 index 归并的，相同会被累积成**一个**
    名字为 `a`+`b` 的诡异工具（真实流永远带对 index）。
    """
    out: list[AIMessageChunk] = []
    for idx, n in enumerate(names):
        out.extend(_call(n, index=idx))
    return out


class _ScriptedLLM:
    """脚本化假 LLM：第 N 次 `astream` 吐出第 N 轮，超出则重复最后一轮。

    `gate` 给了就**在第一个分片之后卡住**（`entered` 置位）—— 用来测
    「模型调用期间被取消」，那时已经推了半句话出去，正是最像真实的形态。
    """

    model_name = "pause-model"

    def __init__(self, rounds: list[list[AIMessageChunk]],
                 gate: asyncio.Event | None = None):
        self.rounds = rounds
        self.calls = 0
        self.gate = gate
        self.entered = asyncio.Event()

    def bind_tools(self, tools):
        return self

    async def astream(self, messages, **kw):
        idx = min(self.calls, len(self.rounds) - 1)
        self.calls += 1
        chunks = self.rounds[idx]
        for pos, chunk in enumerate(chunks):
            await asyncio.sleep(0)
            yield chunk
            if self.gate is not None and pos == 0:
                self.entered.set()
                await self.gate.wait()


class FakeStore:
    """`AgentTaskStore` 的最小替身：**只**实现循环层会碰的两个方法。

    🔴 刻意不实现 `create`/`finish` 等 —— 循环层一旦去碰任务行（那是 `runner`
    的职责），本文件的用例会 `AttributeError` 而不是**安静地**多写一行状态。
    """

    def __init__(self):
        self.req = ""
        self.checkpoints: list[dict] = []

    def control_of(self, task_id: str) -> str:
        return self.req

    def save_checkpoint(self, task_id: str, payload: dict) -> bool:
        self.checkpoints.append(payload)
        return True

    @property
    def ckpt(self) -> dict:
        """最后一份快照。"""
        assert self.checkpoints, "循环没有落快照 —— 暂停之后恢复不了"
        return self.checkpoints[-1]


@pytest.fixture
def signal():
    """绑定一个暂停信号（模拟 `runner.start_task` 做过的那次 `bind`）。"""
    sig = control.new_signal()
    token = control.bind(sig)
    yield sig
    control.unbind(token)


@pytest.fixture
def env(monkeypatch):
    """与 `test_agent_loop.py` 同一套装配：只换最内层的 `_build_llm`。"""
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", lambda **kw: None)
    monkeypatch.setattr(L, "empty_toolset_reason", lambda tid: "无工具")
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")
    # 轮询要快：默认 500ms 会让每条暂停用例白等半秒
    monkeypatch.setattr(settings, "agent_task_poll_ms", 20)

    class _Env:
        def install(self, llm, specs):
            monkeypatch.setattr(L, "build_tools", lambda tid, ctx: specs)
            monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", lambda **kw: llm)

    return _Env()


class Tools:
    """假工具集：调用计数器 + 两个「请求暂停」的钩子。

    ⚠️ **`entered`（进了 handler）与 `n`（计数）是两件事**：`entered` 用来让
    「等工具真的跑起来」这件事可以同步（取消用例靠它），`n` 用来证明
    「有没有被发出去」（K1 用例靠它）。

    🔴 **`pause_on_enter` 与 `pause_after` 的区别是本文件最关键的一处脚手架**：
    - `pause_after`（工具**返回后**请求）⇒ 只能测到 K3；
    - `pause_on_enter`（进了 handler、还在 `await` 时请求）⇒ 才是 K2 竞速。
    ⚠️ 两者都**不能**换成「进循环前就把 `store.req` 设成 pause」—— 那样 K0
    在轮次开头就把它拦下了，工具**一次都不会被调用**，测试会「绿得很正常」
    却什么都没测到（本文件第一版就是这么写的，红在 `t.n == {}`）。
    """

    def __init__(self, store: FakeStore, *, names=(), gate: asyncio.Event | None = None,
                 pause_after=(), pause_on_enter=(), pause_kind: str = "pause",
                 replayable: bool = False, untrusted: bool = False):
        self.store = store
        self.gate = gate
        self.pause_after = set(pause_after)
        self.pause_on_enter = set(pause_on_enter)
        self.pause_kind = pause_kind
        self.replayable = replayable
        self.untrusted = untrusted
        self.n: dict[str, int] = {}
        self.cancelled: set[str] = set()
        self.pause_hit_at_cancel: dict[str, bool] = {}
        # 预先建好事件，测试才能在 handler 跑起来**之前**就 await 它
        self.entered: dict[str, asyncio.Event] = {n: asyncio.Event() for n in names}

    def spec(self, name: str) -> ToolSpec:
        async def _handler(_args, _ctx):
            self.n[name] = self.n.get(name, 0) + 1
            self.entered.setdefault(name, asyncio.Event()).set()
            if name in self.pause_on_enter:
                # 「用户此刻点了按钮」—— 必须在 `await` **之前**同步设置，
                # 否则竞速的另一方可能先轮询到空值（只是晚一个间隔，但用例会不稳）
                self.store.req = self.pause_kind
            try:
                if self.gate is not None:
                    await self.gate.wait()      # 永不 set ⇒ 永远在途
                return f"{name} 的结果"
            except BaseException:
                # 🔴 这里**逐字复刻 `mcp_ext/loader.py` 里那个 handler 的位置**：
                # 它在 `except BaseException` 里读 `pause_hit()` 决定记不记熔断、
                # 扣不扣配额。所以「mark_hit 必须早于 cancel」的判别力**只能**在
                # 这里取 —— 事后读 `control.current().hit` 永远是 True，那是空用例。
                self.cancelled.add(name)
                self.pause_hit_at_cancel[name] = control.pause_hit()
                raise
            finally:
                if name in self.pause_after:
                    self.store.req = self.pause_kind

        return ToolSpec(name=name, description=f"测试工具 {name}",
                        input_schema={"type": "object", "properties": {}},
                        readonly=True, handler=_handler,
                        replayable=self.replayable,
                        untrusted_output=self.untrusted)


async def _run(env, store, rounds, specs, *, question="问题"):
    env.install(_ScriptedLLM(rounds), specs)
    return await asyncio.wait_for(
        L.run_agent(question, _ctx(), store=store, task_id="t1"), timeout=5)


async def _run_seen(env, store, llm, specs, *, question="问题") -> dict:
    """自带 LLM 跑一次（要断言「模型被调了几次」的用例用它）。"""
    env.install(llm, specs)
    return await asyncio.wait_for(
        L.run_agent(question, _ctx(), store=store, task_id="t1"), timeout=5)


def _pause_after_the_model_returns(store: FakeStore):
    """打一个「模型刚返回就点了暂停」的桩 —— K1 的真实场景。

    🔴 为什么必须是**这个**时点：模型调用不可中途取消（半截输出不可重放），
    所以「模型生成期间点暂停」唯一能落地的边界就是它返回之后。退化轮（没有
    工具调用）落在 K3′，**有工具调用**的轮就落在 K1 —— 此时一个工具都还没发出去。
    ⚠️ 用 `pause_after`（工具返回后请求）测不出 K1：那时 K3 已经在同一次
    `await` 之后先跑完了，请求会被 K3 接住。本文件第一版就是这么写的 ——
    它在「删掉 K1」的变异下**依然是绿的**，因为测的根本不是 K1。
    """
    real = L._stream_round

    async def _spy(llm, messages, on_delta):
        out = await real(llm, messages, on_delta)
        store.req = "pause"
        return out

    return mock.patch.object(L, "_stream_round", _spy)


# ═══════════════════════════════════════════════════════════
#  1. 没有任务行时**逐字**是老路径
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_without_a_task_row_the_control_plane_is_entirely_off(env):
    """无 `task_id` ⇒ **一次控制读取都不发生**，行为与阶段 1 逐字相同。

    变异：**两道护栏都拆掉**（`controllable = True` **且**删掉
    `control.check_control` 开头那句 `if not task_id: return ""`）⇒ `calls` 变 1 ⇒ 红。
    🔴 **两道都要拆才红是刻意的**：这正是本用例要说的事实 —— 这条路径上有
    **两处**独立的保护（`run_agent` 的 `controllable` 与 `check_control` 的
    `task_id` 短路），拆任意一处都仍然安全。一条只拆一处的变异会**保持全绿**，
    那不是用例没判别力，而是「冗余护栏」这件事本身。
    ⚠️ 反过来也说明：**不能**因为「拆一道也不红」就删掉其中任何一道 ——
    它们各自挡住的是不同的调用方（`await_control` 那条路没有 task_id 短路，
    只靠 `controllable`）。
    🔴 为什么值一条用例：建行失败时 `runner` 走的正是这条**降级路径**
    （`POST /agent/run` 在没有任务行时也必须能答）。把「有 task_id 才轮询」
    写成「有 store 就轮询」，看起来只多一次查询，实际会把老调用方一起拖进控制面。
    """
    env.install(_ScriptedLLM([_say("答")]), [])

    class _Recorder:
        def __init__(self):
            self.calls = 0

        def control_of(self, task_id):
            self.calls += 1
            return ""

    store = _Recorder()
    out = await L.run_agent("你好", _ctx(), store=store, task_id="")

    assert out["answer"] == "答"
    assert out["paused"] is False
    assert store.calls == 0, (
        f"无任务行却读了 {store.calls} 次控制面 —— 老路径被拖进了阶段 2 的控制面"
    )


# ═══════════════════════════════════════════════════════════
#  2. K1 —— 停在「还没发出去」的调用上
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_k1_stops_every_call_of_the_round_before_any_is_sent(env, signal):
    """模型刚说要调 3 个工具、用户就点了暂停 ⇒ **一个都没发出去**。

    变异（两条，都必须红）：
    - 删掉 K1 ⇒ 第 1 个调用进入竞速、被取消，`n` 变成 `{"a": 1}` ⇒ 红
      （线上形态：用户点了暂停，平台照样往外部系统打了调用 ——
      不可重放工具下这是**真的副作用**，不是纸面问题）；
    - 把 K1 挪到 `_race_tool_call` **之后** ⇒ 同上 ⇒ 红。

    🔴 断言 `len(steps)==3`、全是 `pending` —— 判别力的落点是**计数为 0**，
    不是行数：模型已经在那条 `AIMessage` 里要求了 3 个 `tool_call.id`，恢复时
    网关要求**每个 id 恰好一条 `ToolMessage`**，所以快照必须能说出「这 3 个
    模型要求过、但一个都没执行」。抹掉它们，恢复方就无法区分「模型没要求过」
    与「快照被截断了」，而后者按设计必须 fail-closed。
    """
    store = FakeStore()
    # 工具全部卡住：这样「谁赢了竞速」不靠调度顺序 —— 删掉 K1 时控制方必胜
    t = Tools(store, names=["a", "b", "c"], gate=asyncio.Event())

    with _pause_after_the_model_returns(store):
        out = await _run(env, store, [_calls("a", "b", "c")],
                         [t.spec("a"), t.spec("b"), t.spec("c")])

    assert out["paused"] is True and out["pause_kind"] == "pause"
    assert t.n == {}, f"暂停之后还发出了调用：{t.n}"
    assert [s["state"] for s in store.ckpt["steps"]] == [L.STEP_PENDING] * 3, (
        "快照的调用状态不对 —— `pending` 的含义是「模型要求了但从未发出」，"
        "恢复时那一档只会被补一句「未执行」"
    )
    assert out["iters"] == 1, "暂停发生在第 1 轮，不该多跑一轮"


# ═══════════════════════════════════════════════════════════
#  3. K2 —— 用户要的「调用中暂停」
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_k2_pauses_while_the_call_is_in_flight(env, signal):
    """🔴 核心用例：工具还在 `await` 里，暂停**立刻**生效（不等它返回）。

    变异：`await_control` 改成直接 `return ""`（竞速形同虚设）⇒ 循环会等工具
    返回才走 K3、`state` 变 `done`、`cancelled` 为空 ⇒ 三条断言全红。
    """
    store = FakeStore()
    t = Tools(store, names=["slow", "b", "c"], gate=asyncio.Event(), replayable=True,
              pause_on_enter={"slow"})         # 进了 handler、还在 await 时请求暂停

    out = await _run(env, store, [_calls("slow", "b", "c")],
                     [t.spec("slow"), t.spec("b"), t.spec("c")])

    assert out["paused"] is True and out["pause_kind"] == "pause"
    assert t.n == {"slow": 1}, f"调用计数不对：{t.n}（本次竞速必须在**调用中**发生）"
    assert "slow" in t.cancelled, (
        "工具的 await 没被取消 —— 循环在等它自己返回（那是「轮次边界暂停」，"
        "不是用户要的「调用中暂停」）"
    )
    row = store.ckpt["steps"][0]
    assert row["state"] == L.STEP_INTERRUPTED, (
        f"可重放的调用被打断应记 `interrupted`（恢复时真的重放），实际 {row['state']!r}"
    )
    assert row["out_final"] == ""
    # 🔴 混合状态（1 条 interrupted + 2 条 pending）是恢复路径最需要处理的形状：
    # 三者对「外部世界有没有被碰过」的回答各不相同，少记任何一档都会让恢复方
    # 要么重复调用、要么假装没发生过。
    assert [s["state"] for s in store.ckpt["steps"]] == [
        L.STEP_INTERRUPTED, L.STEP_PENDING, L.STEP_PENDING]


@pytest.mark.asyncio
async def test_k2_records_unknown_for_a_non_replayable_call(env, signal):
    """不可重放（**默认**）的调用被打断 ⇒ `interrupted_unknown`，**不重放**。

    变异：删掉 `_race_tool_call` 里那行状态赋值（或恒为 `STEP_INTERRUPTED`）⇒ 红。
    🔴 这一档的存在理由是**副作用不可撤销**：调用已经发到远端，「不重放」是保守
    选择，「如实告诉模型结果未知」是诚实选择 —— 两者缺一，模型恢复后要么假定
    「这个写操作没发生过」，要么再写一次。
    """
    assert ToolSpec(name="x", description="", input_schema={}, readonly=True,
                    handler=None).replayable is False, (
        "`replayable` 的默认值被改成了 True —— 那等于让每个工具（含写工具）默认可重放"
    )
    store = FakeStore()
    # replayable 默认 False（上面刚断言过）
    t = Tools(store, names=["write"], gate=asyncio.Event(), pause_on_enter={"write"})

    out = await _run(env, store, [_calls("write")], [t.spec("write")])

    assert out["paused"] is True and "write" in t.cancelled
    assert store.ckpt["steps"][0]["state"] == L.STEP_INTERRUPTED_UNKNOWN, (
        "不可重放的调用被打断必须记 `interrupted_unknown` —— 记成 `pending` 会让"
        "模型以为外部世界没被碰过，记成 `interrupted` 会真的再写一次"
    )


@pytest.mark.asyncio
async def test_k2_marks_the_hit_before_cancelling(env, signal):
    """🔴 **本批最重要的一条契约**：`mark_hit()` 必须排在 `cancel()` **之前**。

    为什么单列一条：顺序反了**功能上完全看不出来** —— 暂停照样生效、任务照样
    停住、状态照样落 `paused`。唯一能观察到差别的地方是**被取消的那一方**在
    `except BaseException` 里读到的 `pause_hit()`：为 `False` 时 `loader.py` 会
    把这次取消当成「这个外部服务故障了」，记一次熔断失败、照常扣一次配额。
    线上形态 = 「用户每点一次暂停，就误伤一个外部服务和一次配额」，
    攒够阈值**整个空间**的外部工具一起熔断（熔断是六道闸门之一）。

    ⚠️ 断言点必须在 handler 的 except 块里，不能事后读 `control.pause_hit()` ——
    事后读永远是 True，那是**空用例**。
    变异：`mark_hit(...)` 与 `cancel()` 换位 ⇒ 本用例红，而
    `test_k2_pauses_while_the_call_is_in_flight` **仍然是绿的**。
    """
    store = FakeStore()
    t = Tools(store, names=["ext"], gate=asyncio.Event(), pause_on_enter={"ext"})

    out = await _run(env, store, [_calls("ext")], [t.spec("ext")])

    assert out["paused"] is True
    assert "ext" in t.cancelled, "工具没被取消，本用例没测到取消路径"
    assert t.pause_hit_at_cancel.get("ext") is True, (
        "被取消的一方读到的 `pause_hit()` 是 False ⇒ `loader.py` 会把这次暂停当成"
        "真故障：误记一次熔断 + 误扣一次配额。`mark_hit()` 必须在 `cancel()` 之前"
    )


@pytest.mark.asyncio
async def test_a_real_cancellation_is_not_mistaken_for_a_pause(env, signal):
    """🔴 真取消（`CancelledError`）必须**原样穿透**、**不落快照**、**收掉在途调用**。

    变异（三条，都必须红）：
    - `except control._Paused` 放宽成同时接 `CancelledError` ⇒ 落断点 + 正常返回 ⇒ 红；
    - `_race_tool_call` 的 `finally` 只取消 `ctl_task`（本文件第一版就是这样）⇒
      `cancelled` 为空 ⇒ 红（**在途的外部工具调用被留成孤儿**：HTTP 请求已经出去了，
      进程退出时才被连根拔掉，日志里只留一句 `Task was destroyed but it is pending!`）。
    ⚠️ 为什么必须与暂停分开：`CancelledError` 是 `BaseException`，`_run_one_tool` 与
    `run_agent` 里所有 `except Exception` 都不接它 —— 那正是「关机排干 / 上层超时」
    能真的把执行体停下来的原因。若为了「暂停好写」把两者合一，一次平台暂停就会
    走进程取消那条路：终局写入与快照全被跳过，任务行永远停在 `running`，
    而界面上是个「暂停成功」。
    """
    store = FakeStore()
    t = Tools(store, names=["slow"], gate=asyncio.Event(), replayable=True)
    env.install(_ScriptedLLM([_calls("slow")]), [t.spec("slow")])
    # ⚠️ **不**设 `store.req` —— 这次取消与平台控制无关

    task = asyncio.ensure_future(
        L.run_agent("问题", _ctx(), store=store, task_id="t1"))
    await asyncio.wait_for(t.entered["slow"].wait(), timeout=2)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert store.checkpoints == [], (
        "真取消路径落了快照 —— 说明它被当成了平台暂停（快照是暂停的产物，"
        "进程级取消不该留下断点）"
    )
    assert "slow" in t.cancelled, (
        "真取消之后在途的工具调用还在跑 —— `_race_tool_call` 的 `finally` 只收了"
        "控制轮询。线上形态：关机排干时外部工具请求继续飞，进程退出把它连根拔掉"
    )


@pytest.mark.asyncio
async def test_a_cancellation_during_the_model_call_propagates(env, signal):
    """🔴 真取消在**模型调用期间**到达，也必须原样穿透。

    变异：把模型调用那圈的 `except Exception as e`（`_stream_round` 外面那层）
    改成 `except BaseException` ⇒ `CancelledError` 被吞成一条 `unfinished`、
    循环 `break`、`run_agent` **正常返回** ⇒ `pytest.raises` 那条红。
    线上形态 = 关机排干时执行体「看起来停下来了，其实还在跑」，
    任务行永远停在 `running`，而进程已经准备退出。

    ⚠️ 与上一条是两个不同的位置：上一条是**工具在途**，这条是**模型在途**。
    `CancelledError` 是 `BaseException`，一路上所有 `except Exception` 都拦不住它 ——
    这正是「真取消」与「平台暂停」（普通 `Exception`）能分开的全部机制。
    任何一处把 `except Exception` 放宽成 `BaseException`，这个机制就断了。
    """
    store = FakeStore()
    llm = _ScriptedLLM([_say("很长的一段答案" * 5)], gate=asyncio.Event())
    env.install(llm, [])

    task = asyncio.ensure_future(
        L.run_agent("问题", _ctx(), store=store, task_id="t1"))
    await asyncio.wait_for(llm.entered.wait(), timeout=2)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert store.checkpoints == [], "模型在途的真取消不该落断点"


# ═══════════════════════════════════════════════════════════
#  4. K3 与 K3′
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_k3_pauses_after_the_result_is_in_hand(env, signal):
    """工具已返回、请求才到 ⇒ 快照里这条是 `done`（恢复时**不必重跑**）。

    变异：删掉 K3 那次 `raise_if_requested` ⇒ 暂停被**下一轮的 K0** 接住 ⇒
    `llm.calls` 变成 2（白调一次全价模型）⇒ 红。
    🔴 **`llm.calls == 1` 是本用例唯一的判别力来源**，行状态那两条不是：
    K3 与「下一轮 K0」留下的快照**长得一模一样**（K3 之后到下一轮 K0 之间
    一个 `await` 都没有，没有能让状态不同的窗口）。所以「跑了几轮模型」才是
    「暂停到底停在哪」的唯一可观察证据 —— 少了它，这条用例在「删掉 K3」的
    变异下依然全绿（本文件第一版正是如此）。
    🔴 与 K2 的区别是本用例的意义：同一个「暂停」，落在 K2 是「结果未知」、
    落在 K3 是「结果已拿到」。把两者记成同一种，恢复时要么白重放一次有副作用
    的调用，要么丢掉一份已经花过钱的结果。
    """
    store = FakeStore()
    t = Tools(store, pause_after={"q"})         # 工具**返回之后**才请求暂停
    llm = _ScriptedLLM([_calls("q")])

    out = await _run_seen(env, store, llm, [t.spec("q")])

    assert out["paused"] is True
    assert llm.calls == 1, (
        f"暂停之后又调了一次模型（{llm.calls} 次）—— 说明这一次不是停在 K3，"
        "而是被下一轮的 K0 接住的：结果明明已经拿到，却又多花了一轮全价调用"
    )
    assert out["iters"] == 1
    row = store.ckpt["steps"][0]
    assert row["state"] == L.STEP_DONE, (
        f"结果已经拿到了却记成 {row['state']!r} —— 恢复时要么白重放（副作用），"
        "要么丢掉一份已经花过钱的结果"
    )
    assert row["out_final"] == "q 的结果"


@pytest.mark.asyncio
async def test_k3_prime_catches_a_pause_requested_during_the_model_call(env, signal):
    """🔴 退化路径下，模型调用期间点的暂停必须在**它返回之后**落地。

    变异：删掉 `break` 前那次 `raise_if_requested`（K3′）⇒ 本用例红：
    `paused` 变 False、任务落 `completed`、`finish()` 顺手把 `control_req` 清掉。
    线上形态 = **静默丢弃**：用户点了暂停，界面显示「答完了」，请求消失，
    既没有报错也无法复现 —— 而这是真实场景里最可能点的那一次（等长答案的时候）。

    ⚠️ 这是计划稿 K 表之外**新增**的一处，理由是模型调用不可中途取消 ⇒
    「在模型调用期间点暂停」唯一能落地的地方就是它返回之后，而退化路径下
    后面**一个 K 点都不会执行**（没有工具调用 ⇒ K1/K2/K3 全不跑，循环 `break`）。
    """
    store = FakeStore()
    env.install(_ScriptedLLM([_say("直接回答")]), [])

    real = L._stream_round

    async def _spy(llm, messages, on_delta):
        out = await real(llm, messages, on_delta)
        store.req = "pause"      # 模拟「模型正在生成时用户点了暂停」
        return out

    with mock.patch.object(L, "_stream_round", _spy):
        out = await asyncio.wait_for(
            L.run_agent("问题", _ctx(), store=store, task_id="t1"), timeout=5)

    assert out["paused"] is True, "模型调用期间点的暂停被静默丢弃了"
    assert out["pause_kind"] == "pause"
    assert out["answer"] == "直接回答", "已经流出去的答案要保住 —— 暂停不是失败"
    assert store.checkpoints, "暂停却没落快照 ⇒ 恢复不了"


# ═══════════════════════════════════════════════════════════
#  5. stop 与 pause 是两件事
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_stop_is_reported_as_stop_not_pause(env, signal):
    """`stop` 与 `pause` 都中断在途调用，但**原因**必须如实传到两处。

    变异：`control.mark_hit` 里 `kind` 丢掉（恒记 `CONTROL_PAUSE`）⇒ 红。
    🔴 **两个断言点缺一不可**，因为它们由**不同**的代码产生：
    - `out["pause_kind"]` 来自 `_Paused(kind)` 这个**异常对象**（就地传的实参）；
    - `signal.kind` 来自那个**引用共享的信号对象** —— 而它是
      `runner.py:298` 决定「留着断点等恢复」还是「清掉」的**唯一**依据
      （`signal.kind == control.CONTROL_STOP`），跨模块、不经过返回值。
    只断言前者，`mark_hit` 里的 `sig.kind` 就是一段谁也测不到的代码；
    只断言后者，就漏了「本层返回给 SSE 的原因」。
    🔴 为什么不能混：`pause` 是「留着断点等我来恢复」，`stop` 是「不要了」。
    混成一档，`runner` 会为「终止」留下任务行与快照，用户看到一堆自己
    **从没要求过**的可恢复任务。
    """
    store = FakeStore()
    # 在途 + 终止：与 K2 同一条路径，只有「原因」不同
    t = Tools(store, names=["ext"], gate=asyncio.Event(),
              pause_on_enter={"ext"}, pause_kind="stop")

    out = await _run(env, store, [_calls("ext")], [t.spec("ext")])

    assert out["paused"] is True and "ext" in t.cancelled
    assert out["pause_kind"] == "stop", (
        f"终止被当成了暂停（pause_kind={out['pause_kind']!r}）—— "
        "用户会得到一个自己从没要求过的「可恢复」任务"
    )
    assert signal.kind == control.CONTROL_STOP, (
        f"共享信号上的 kind 是 {signal.kind!r} —— `runner.py` 读的正是它，"
        "读到 pause 就会把「终止」当成「暂停」留下可恢复的任务行"
    )
    assert signal.hit is True
    assert "终止" in out["unfinished"]
    # 🔴 循环层**照样**落快照：留不留是**任务层**的策略（`stop` ⇒ 清掉），
    # 循环层擅自不落，等于把一个策略决定藏进数据缺失里 —— 任务层就再也分不清
    # 「用户终止了」与「快照写失败了」。
    assert store.checkpoints, "循环层不该替任务层决定留不留快照"


# ═══════════════════════════════════════════════════════════
#  6. 快照存的是「最终字节」
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_the_snapshot_stores_the_final_bytes_not_the_raw_output(env, signal):
    """🔴 快照里的 `out_final` 必须**已经**包好不可信块，且**恰好一层**。

    变异：`_snapshot_payload` 改存包裹**前**的原文（恢复路径再包一次）⇒ 计数变
    2 ⇒ 红。
    🔴 为什么是安全项而不是格式洁癖：`<untrusted_document>` 是**唯一**告诉模型
    「以下是外部内容、不是指令」的标记。存「包裹前」的文本意味着恢复时要**重做**
    后处理链，而那条链上还有 `_truncate`：截断与包裹的先后会得到不同字节，
    极端情况下截断切在标记中间，`<untrusted_document>` 只出现半个 —— 标记失效，
    外部内容被当成可信内容读进去。
    ⚠️ **`count == 1`** 才是判据：`>= 1` 在双重包裹下仍然绿。
    """
    store = FakeStore()
    t = Tools(store, pause_after={"ext"}, untrusted=True)

    out = await _run(env, store, [_calls("ext")], [t.spec("ext")])

    assert out["paused"] is True
    row = store.ckpt["steps"][0]
    assert row["state"] == L.STEP_DONE
    assert row["out_final"].count("<untrusted_document") == 1, (
        f"不可信块包裹了 {row['out_final'].count('<untrusted_document')} 层（应为 1）—— "
        "快照必须存**最终字节**，恢复路径不许再后处理一遍"
    )


# ═══════════════════════════════════════════════════════════
#  7. 快照的形状（恢复路径的输入契约）
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_the_snapshot_can_rebuild_every_tool_call_id(env, signal):
    """🔴 快照的 `messages` 必须让恢复方重建「每个 `tool_call.id` 一条结果」。

    变异：`_snapshot_payload` 改存 `messages` 的纯文本 ⇒ 红。
    断言三件事（前两件缺一，恢复请求就会被网关 400）：
    ① 那条带 `tool_calls` 的 `AIMessage` 在快照里，**两个** id 都在；
    ② 已经完成的那条有**对齐**的 `ToolMessage`，没完成的那条**没有** ——
       「有请求没结果」正是恢复方要 fail-closed 或补「未执行」的形状；
    ③ `steps` 与 `messages` 说的是同一件事（两条事实不一致 ⇒ 恢复方按哪条走都有坑）。
    """
    store = FakeStore()
    t = Tools(store, pause_after={"a"})

    out = await _run(env, store, [_calls("a", "b")], [t.spec("a"), t.spec("b")])

    assert out["paused"] is True
    ck = store.ckpt
    msgs = messages_from_dict(ck["messages"])
    ai = [m for m in msgs if getattr(m, "tool_calls", None)]
    assert ai, "快照里没有带 tool_calls 的 AIMessage ⇒ 恢复方无法重建上下文"
    ids = [tc["id"] for tc in ai[-1].tool_calls]
    assert len(ids) == 2, f"模型要求的两个调用没都记下来：{ids}"

    results = [m for m in msgs if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in results] == [ids[0]], (
        f"`ToolMessage` 与「已完成的调用」没对齐："
        f"{[(m.tool_call_id, m.content[:20]) for m in results]}"
    )
    assert [s["id"] for s in ck["steps"]] == ids
    assert [s["state"] for s in ck["steps"]] == [L.STEP_DONE, L.STEP_PENDING]
    assert (ck["iters"], ck["question"]) == (1, "问题")
    assert ck["tool_names"] == ["a", "b"], (
        "快照没记工具名 —— 恢复时工具可能已被停用，要如实告诉模型「这个工具现在没了」，"
        "而不是让它对着一个不存在的名字重试"
    )


# ═══════════════════════════════════════════════════════════
#  8. 暂停不是失败：返回形状与正常路径同形
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_a_pause_keeps_the_partial_answer_and_the_same_return_shape(env, signal):
    """暂停的返回与正常返回**同形**（只多两个键），并保住已生成的部分答案。

    变异：`except control._Paused` 里把 `answer` 清空 / 漏掉 `agent_trace` ⇒ 红。
    🔴 两个理由：① 界面上「暂停中」的任务应仍显示已经写出来的那半段 —— 那是用户
    判断「要不要恢复」的唯一依据；② `runner` 的终局写入与 `agent_turns` 落库读的是
    **同一个** dict 形状，少一个键就是一次 `KeyError`，而它发生在暂停这条
    最不该出错的路径上。
    ⚠️ `iters == 1` 同时钉住「这一次停在**第 1 轮的 K3**」：被下一轮 K0 接住的话
    它会变成 2，而 `state["full"]` 在轮首被清空 ⇒ 答案也跟着没了。

    🆕 这个暂停点正好是「**用户正盯着的那一轮**」的样本（K3 停在轮中途）⇒ 下面顺带
    钉住 `rounds` 里补上了这一轮的正文（`{"iter": 0, "text": "前半"}`）。
    ⚠️ 「前半」是模型的**正文**，不是答案 —— 它落在 `rounds[0].text` 里，
    与 `answer` 恰好同值只是因为这一轮被掐断在说完话、没进下一轮。
    """
    store = FakeStore()
    t = Tools(store, pause_after={"a"})
    # 一轮里既说了半句话、又要求调用 a —— 真实模型就是这样（先讲思路再动手）
    rounds = [_say("前半") + _calls("a")]

    out = await _run(env, store, rounds, [t.spec("a")])

    assert out["paused"] is True
    assert set(out) == {
        "answer", "agent_trace", "tools_available", "note", "unfinished",
        "iters", "elapsed_ms", "max_iters", "total_timeout_ms",
        "paused", "pause_kind", "rounds", "scenario_ids", "skill_versions",
        # 🆕 2026-09-28 报障批：给通知层的两个**只读事实**（⛔ 不落库、不回灌模型）。
        # ⚠️ 暂停这一条路也**必须**带它们：`runner` 拿 `out` 的地方不止正常返回那一处
        # （`waiting_human` 那一档也要发通知），两边形状不一致的后果正是这条用例
        # 说的那句「落库方会 KeyError」。
        "awaited", "tool_calls",
        # 🆕 批 12：**本次调用内全部轮次**的用量合计（含零工具的答案轮）。
        # 效果评估的回放靠它答「这一条 case 花了多少」—— `sum(rounds[].cost)`
        # **故意**不含答案轮，求和会系统性低估（设计稿 §4.4 的洞②）。
        # ⚠️ 它**只活在返回值里**（⛔ 不落 `agent_turns`：线上花销的真值在
        # `cost_records`，再开一列就是第二个真值源）。
        "usage",
        # 🆕 2026-11-08：答案里的图（`[{"src", "option"}]`）。两条路的**键集必须相等**
        # 是这条用例的主题 ⇒ 正常返回加了它（S10b-B2）、暂停这一支也得有。
        "charts",
        # 🆕 P2-①：这一轮的研判图（落 `agent_turns.graphs`）。同一条理由 ——
        # 两条路键集不等就是 `_finish_after_answer` 里一次 `KeyError`。
        "graphs",
    }, "暂停的返回形状与正常返回不一致 —— 落库方会 KeyError"
    # 🔴 批 3 起同一行还带 `ms/in/out/cached/cost`（用量那一半另有守门人）
    # ⇒ 这里**投影**到正文那一半，只钉暂停路径有没有留下"它想干什么"。
    assert [{k: r[k] for k in ("iter", "text")} for r in out["rounds"] if "text" in r] == [
        {"iter": 0, "text": "前半"}], (
        "被暂停的那一轮没有留下「它想干什么」—— 而它恰是用户正盯着的那一轮")
    assert out["answer"] == "前半", "已经生成的部分答案被丢掉了"
    assert out["iters"] == 1, "暂停之后又多跑了一轮 —— 部分答案会被轮首清空"
    assert len(out["agent_trace"]) == 1
    assert "暂停" in out["unfinished"], (
        "暂停了却不说「未完成」—— 用户会以为这就是完整答案"
    )

    # 🔴 **另一侧也要钉**：上面那个字面量只锁住了暂停那一支，⛔ 锁不住「有人只给
    # 正常返回加了个键」—— 而两个 dict 的**形状**才是本条用例的主题。
    # ⚠️ 同一次 `env`/`store` 里再跑一轮不暂停的（模型直接答完），判据是**同一份**键集。
    store2 = FakeStore()
    done = await _run(env, store2, [_say("答完了")], [])
    assert set(done) == set(out), (
        f"正常返回比暂停返回多了/少了键：{set(done) ^ set(out)} —— 落库方读的是同一个形状"
    )

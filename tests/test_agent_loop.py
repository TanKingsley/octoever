"""阶段 3：无头循环 —— 退化路径 / 迭代上限 / 三层超时 / 成本记账。

本文件守的是**行为契约**，不是「跑得通」：
· 🔴 退化路径（不用工具）必须**恰好 1 次 LLM 调用**且**边生成边推流**；
· 迭代上限必须真的有界（越界 = 成本 DoS）；
· 整体超时**不抛 500**、单工具超时**不致命**；
· 每一轮（含最终流式答案轮）都要记账，且 `tenant_id` 是**请求租户**而非 default。

每条用例的变异说明写在 docstring 里 —— 本仓铁律：**没红的用例是空用例**。
"""

from __future__ import annotations

import asyncio
import json
import time

import pytest
from langchain_core.messages import AIMessageChunk

import octoever.agent.loop as L
from octoever.agent.registry import ToolCtx, ToolSpec
from octoever.config import settings
from octoever.cost.store import CostTrackingLLM

# ═══════════════════════════════════════════════════════════
#  脚手架
# ═══════════════════════════════════════════════════════════


def _ctx(**kw) -> ToolCtx:
    return ToolCtx(**{"tenant_id": "t_agent", "username": "alice", **kw})


#: 假流式的分片大小。取 30（而不是 40 的倍数、也不是整除）是**刻意的**：
#: 攒批阈值是 40，30 字符一片会让「轮末剩下的尾巴」既可能不足 40、又无法被整除，
#: 从而逼出「尾巴丢了」这个真实缺陷（`_flush_delta` 就是为它写的）。
_CHUNK = 30


def _say(text: str, usage: dict | None = None) -> list[AIMessageChunk]:
    """一轮「纯文本回答」（分块流式，模拟真实 delta）。

    `usage` 只挂在**末块**上 —— 真实流就是这样（`stream_options.include_usage`），
    而 `CostTrackingLLM.astream` 正是取末块的 `usage_metadata`。
    """
    chunks = [AIMessageChunk(content=text[i:i + _CHUNK])
              for i in range(0, len(text), _CHUNK)] or [AIMessageChunk(content="")]
    if usage:
        last = chunks[-1]
        chunks[-1] = AIMessageChunk(content=last.content, usage_metadata=usage)
    return chunks


def _call(name: str, args: dict, index: int = 0,
          usage: dict | None = None) -> list[AIMessageChunk]:
    """一轮「工具调用」——拆成两块，模拟真实流式的 name/args 分片。

    ⚠️ 一轮里调多个工具时**必须给不同的 `index`**：分片是靠 index 归并的，
    index 相同会被累积成**一个**名字为 `a` + `b` 的诡异工具（真实流永远带对 index）。
    """
    raw = json.dumps(args, ensure_ascii=False)
    chunks = [
        AIMessageChunk(content="", tool_call_chunks=[
            {"name": name, "args": raw[: len(raw) // 2], "id": f"c_{name}", "index": index}]),
        AIMessageChunk(content="", tool_call_chunks=[
            {"name": None, "args": raw[len(raw) // 2:], "id": None, "index": index}]),
    ]
    if usage:
        last = chunks[-1]
        chunks[-1] = AIMessageChunk(content=last.content, usage_metadata=usage,
                                    tool_call_chunks=last.tool_call_chunks)
    return chunks


class _ScriptedLLM:
    """脚本化假 LLM：第 N 次 `astream` 吐出第 N 轮脚本，超出则**重复最后一轮**。

    重复最后一轮是刻意的 —— 它让「永远返回 tool_calls」变成一个可终止的假模型，
    迭代上限那条用例才有判别力。
    """

    model_name = "agent-model"   # 记账靠它筛出「是哪个模型花的钱」（见 _Recordable）

    def __init__(self, rounds: list[list[AIMessageChunk]]):
        self.rounds = rounds
        self.calls = 0
        self.seen: list[list] = []
        self.bound: list = []

    def bind_tools(self, tools):
        """真实装配是 `raw.bind_tools(...)`（见 `_build_agent_llm`）—— 返回自己即可。"""
        self.bound = tools
        return self

    async def astream(self, messages, **kw):
        self.seen.append(list(messages))
        idx = min(self.calls, len(self.rounds) - 1)
        self.calls += 1
        for chunk in self.rounds[idx]:
            # 真实流是一段段到达的；这里也让出一次事件循环，超时用例才有意义
            await asyncio.sleep(0)
            yield chunk


def _spec(name: str, handler) -> ToolSpec:
    return ToolSpec(name=name, description=f"测试工具 {name}",
                    input_schema={"type": "object", "properties": {}},
                    readonly=True, handler=handler)


@pytest.fixture
def env(monkeypatch):
    """把 `run_agent` 的外部依赖收口到可替换处，默认装配一个空工具集。

    🔴 **只把最内层的 `_build_llm` 换成脚本 LLM**，`_build_agent_llm` 本体照常跑
    （`raw.bind_tools(...)` → `wrap_llm(...)` → `set_context(...)`）。
    以前这里直接替换 `_build_agent_llm` 的返回值、再 spy `record_llm_usage` ——
    那让「装配顺序」「账归谁」两条契约在**所有**用例里都被绕过，测试与真实装配脱节。
    """
    events: list[dict] = []

    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", lambda **kw: None)
    monkeypatch.setattr(L, "build_tools", lambda tid, ctx: [])
    monkeypatch.setattr(L, "empty_toolset_reason", lambda tid: "当前空间没有可用的工具。")
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")

    class _Env:
        def install(self, llm, specs=None):
            if specs is not None:
                monkeypatch.setattr(L, "build_tools", lambda tid, ctx: specs)
            monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", lambda **kw: llm)

    return _Env(), events


# ═══════════════════════════════════════════════════════════
#  1. 退化路径（用例 #13 / #14）
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_degenerate_path_streams_directly(env, monkeypatch):
    """🔴 不用工具时：**无任何 `tool_call` 事件**，答案经 `llm_delta` **边生成边**流出。

    变异：`_stream_round` 里不再喂 `on_delta`（改成先 `ainvoke` 再回填）⇒ 变红。
    「先跑规划轮再决定要不要用工具」会让一次「你好」变成 2 次调用、慢一倍；
    这条与下一条一起把退化路径的**成本与 UX**两个面钉死。
    """
    e, events = env
    text = "你好，我是智能调度。" * 7
    # 🔴 自检：这个长度必须真的在轮末**留下尾巴**，否则本用例对 `_flush_delta`
    # 完全没有判别力（它只是在复述攒批逻辑，而不是在验证它）。
    _buf = ""
    for _i in range(0, len(text), _CHUNK):
        _buf += text[_i:_i + _CHUNK]
        if len(_buf) >= 40:
            _buf = ""
    assert _buf, "文本长度没留下尾巴，本用例对 _flush_delta 退化成空用例"
    e.install(_ScriptedLLM([_say(text)]))

    out = await L.run_agent("你好", _ctx(), on_event=events.append)

    assert out["answer"] == text
    assert out["agent_trace"] == []
    assert out["unfinished"] == ""
    assert not [x for x in events if x["stage"] in ("tool_call", "tool_result")], (
        "退化路径不该有任何工具事件"
    )
    deltas = "".join(x["text"] for x in events if x["stage"] == "llm_delta")
    assert deltas, "答案没有经 llm_delta 流出 —— 用户要等全文生成完才见字"
    # 🔴 恒等式：流式拼起来 == 最终答案。少了尾巴 = 前端看到的话**被截短**，
    # 而 `done` 载荷又是完整的 ⇒ 前后对不上，用户会以为丢字了。
    # 变异：去掉轮末的 `_flush_delta` ⇒ 变红。
    assert deltas == text, f"流式内容与最终答案不一致：{len(deltas)} vs {len(text)} 字符"


@pytest.mark.asyncio
async def test_the_return_carries_the_total_budget_in_milliseconds(env, monkeypatch):
    """🔴 返回体里的 `total_timeout_ms` = 本轮实际预算，且**单位是毫秒**。

    为什么值得单写一条：单位错（秒当毫秒写）**没有任何红灯** ——
    落库、读库、比大小全都"能跑"，只在很久以后表现为
    「超时判定几乎从不成立」（`elapsed_ms` 是个几万的数，与 `240` 比永远更大？
    不，是**永远更小** ⇒ `timeout` 恒 0，一次超时都统计不出来）。
    这类错**不会**被集成用例逮到：`test_agent_runner` 那条用的是假 `_out()`。

    变异：`int(total_timeout * 1000)` 写成 `int(total_timeout)` ⇒ 变红。
    ⚠️ 2026-10-02 起 `total_timeout` 由 `_effective_budget` 给（空间配置优先 → 回落
    `settings`）；本用例的空间没配过 ⇒ 拿到的仍是 `settings` 那个 123.0。
    """
    e, _ = env
    # ⚠️ 取一个**与默认 240 不同**的值，并自检变体生效（否则 mutation 未生效 = 空用例）
    monkeypatch.setattr(settings, "agent_total_timeout", 123.0)
    assert float(settings.agent_total_timeout) == 123.0

    e.install(_ScriptedLLM([_say("答")]))
    out = await L.run_agent("你好", _ctx())

    assert out["total_timeout_ms"] == 123_000, (
        f"预算不是 123 秒的毫秒数（拿到 {out.get('total_timeout_ms')!r}）—— "
        "要么单位写成了秒，要么没随返回体带出来")


@pytest.mark.asyncio
async def test_degenerate_path_is_one_llm_call(env):
    """🔴 退化路径**恰好 1 次** LLM 调用。

    变异：在循环前加一个「规划轮」⇒ `calls == 2` ⇒ 变红。
    """
    e, _ = env
    llm = _ScriptedLLM([_say("好的")])
    e.install(llm)

    await L.run_agent("你好", _ctx())

    assert llm.calls == 1, f"退化路径调了 {llm.calls} 次 LLM（应恰好 1 次）"


@pytest.mark.asyncio
async def test_llm_delta_shape_matches_pipeline(env):
    """`llm_delta` 的字段形状必须与 `api/pipeline.py` **逐字一致**，前端才复用得上。

    变异：去掉 `phase` / 把 `step` 改成 int ⇒ 变红（前端按 `phase|step|cand` 聚合卡片）。
    """
    e, events = env
    e.install(_ScriptedLLM([_say("x" * 100)]))

    await L.run_agent("你好", _ctx(), on_event=events.append)

    d = next(x for x in events if x["stage"] == "llm_delta")
    assert set(d) == {"stage", "phase", "step", "cand", "reasoning", "text"}, set(d)
    assert d["phase"] == "agent" and d["step"] == "0" and d["cand"] == 0


# ═══════════════════════════════════════════════════════════
#  1c. 轮级事件与计时（阶段 2 批 2，2026-10-02）
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_轮级起止事件_成对且收在工具之前(env):
    """🔴 每一轮模型调用发一对 `round_start` / `round_end`，**计时只包模型调用**。

    三条判据各对应一种真实错法：
      · **顺序**：`round_end` 必须在**同一轮的 `tool_call` 之前**。把它挪到工具循环
        之后（"这一轮全干完再收尾"那种直觉写法）会当场改变事件序列 —— 而计时一旦
        横跨工具执行，「第 3 轮：**模型** 12s」就变成「模型+工具 12s」，批次 3 的
        完成判据问的正是那句话。⚠️ 这条**不能**只靠 `elapsed_ms` 断言：耗时是墙钟量、
        会飘，而顺序是确定的。
      · **成对**：起止的 `iter` 一一对上 —— 少发收尾，前端那一轮永远停在「进行中」。
      · **`iter` 是 0 基**：与落库的 `row["iter"]` 是同一个数（批 3 靠它 join trace）；
        `iters` 是给人看的 1 基，两个都给是有意的。

    变异：删掉 `_emit_round_start(emit, i, iters)` 那次调用 ⇒ 逐字序列那条变红。
    """
    e, events = env

    async def _noop(_a, _c):
        return "结果"

    e.install(_ScriptedLLM([_call("t1", {}), _say("答")]), specs=[_spec("t1", _noop)])

    await L.run_agent("先查再答", _ctx(), on_event=events.append)

    assert [x["stage"] for x in events] == [
        "round_start", "round_end",                   # 第 0 轮：只要工具，无正文
        "tool_call", "tool_result",
        "round_start", "llm_delta", "round_end",      # 第 1 轮：正文落在起止**之间**
    ], [x["stage"] for x in events]

    starts = [x for x in events if x["stage"] == "round_start"]
    ends = [x for x in events if x["stage"] == "round_end"]
    assert [x["iter"] for x in starts] == [0, 1]
    assert [x["iter"] for x in ends] == [0, 1], "有轮次没收尾（起止对不上）"
    assert [x["iters"] for x in starts] == [1, 2], "`iters` 应当是 1 基的人话编号"
    for x in ends:
        assert x["ok"] is True
        assert isinstance(x["elapsed_ms"], int) and x["elapsed_ms"] >= 0, x


# ═══════════════════════════════════════════════════════════
#  1c. 每轮用量落库（批 3）—— `rounds` 行的另一半
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_每轮用量落库_与正文合并不互相抹掉(env, agent_cost_env):
    """🔴 同一个 `iter` 上，**正文与用量必须在同一行里共存**。

    两条写路各写一次：用量在**模型一返回**时写、正文在本轮**工具全部跑完**之后写。
    用整行替换（`rounds[:] = [...]; append(...)`）的形态是「谁后写谁把对方抹掉」——
    用户看到「有正文没耗时」或「有耗时没正文」，**两条都是正常路径，不会报错**。

    `_ScriptedLLM.model_name` 与 `agent_cost_env` 里那个模型的 `identifier` 必须一致
    （`price_of_call` 靠它挑出唯一一条；不一致 ⇒ 一条都算不出 ⇒ `cost` 键消失）。

    变异：`_note_round` 改回整行替换 ⇒ `ms`/`cost` 被抹掉 ⇒ 红。
    """
    e, _ = env

    async def _noop(_a, _c):
        return "结果"

    e.install(_ScriptedLLM([_say("先说一句再动手。") + _call("t1", {}, usage=_USAGE),
                            _say("答", usage=_USAGE)]),
              specs=[_spec("t1", _noop)])

    out = await L.run_agent("先查再答", _ctx())

    assert [r["iter"] for r in out["rounds"]] == [0], (
        "只该有「要了工具的轮」那一条 —— 零工具的最终答案轮在 `trace` 里没有行，"
        f"记了就是一行为并不进任何分组的孤儿：{out['rounds']}")
    row = out["rounds"][0]
    assert row["text"] == "先说一句再动手。", "正文那一半被用量那次写入抹掉了"
    assert row["ms"] == 0 or isinstance(row["ms"], int), row
    assert row["in"] == 1000 and row["out"] == 100, row
    assert row["cost"] == pytest.approx(0.0011), "金额没算出来（或单价口径变了）"
    assert row["cur"] == "CNY"
    assert set(row) == {"iter", "text", "ms", "in", "out", "cost", "cur"}, (
        f"`rounds` 行的键集合变了 —— 前端按它渲染，改形状要同改 restore() 与 done 两处：{row}")


@pytest.mark.asyncio
async def test_算不出金额时不给cost键(env):
    """🔴 **算不出钱 ⇒ 不给 `cost` 键**，⛔ 不是 `cost: 0`。

    未启用成本模型 / 包月计价 / 匹配不到唯一模型 —— 这些都是「不知道」。
    渲染成「¥0.00」会把复盘时的第一个问题（"是免费还是压根没记账？"）堵死，
    与 TracePanel「未知 ≠ 零」（`total_elapsed_ms <= 0`）是同一条口径。

    变异：`if priced is not None:` 改成「`None` 就兜成 `(0.0, "")`」⇒ 本用例变红。
    """
    e, _ = env

    async def _noop(_a, _c):
        return "结果"

    # ⚠️ 刻意**不**装 `agent_cost_env` —— 本租户一个启用的成本模型都没有。
    e.install(_ScriptedLLM([_call("t1", {}, usage=_USAGE), _say("答")]),
              specs=[_spec("t1", _noop)])

    out = await L.run_agent("先查再答", _ctx())

    row = out["rounds"][0]
    assert "cost" not in row and "cur" not in row, (
        f"算不出金额却给了键 —— 「不知道」被画成了「免费」：{row}")
    assert row["in"] == 1000 and row["out"] == 100, "token 与金额是两件事，金额算不出不该连 token 一起丢"


@pytest.mark.asyncio
async def test_计价抛异常不拖垮这一轮(env, monkeypatch):
    """🔴 `_round_usage` **绝不抛** —— 它跑在 `_stream_round` 那个 `try` 里。

    抛出去的后果不是"少一个数"：那个 `except Exception` 会把它当成
    **「模型调用失败」**（`unfinished` 被改写成失败文案），而模型**已经成功返回、
    答案也已经推给用户了**。⇒ 一条关于成功调用的谎报，且这一轮的正文会被判成
    `unfinished`。计价是旁路，旁路的故障不许改写主路的事实。

    变异：`except Exception` 收窄成 `except ZeroDivisionError` ⇒ 本用例变红
    （RuntimeError 冒到外面，`unfinished` 变成「模型调用失败：boom」）。
    """
    e, _ = env

    async def _noop(_a, _c):
        return "结果"

    def _boom(*_a, **_kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(L, "price_of_call", _boom)
    e.install(_ScriptedLLM([_call("t1", {}, usage=_USAGE), _say("答")]),
              specs=[_spec("t1", _noop)])

    out = await L.run_agent("先查再答", _ctx())

    assert out["answer"] == "答", f"计价异常把这一轮的答案改写了：{out['answer']!r}"
    assert out["unfinished"] == "", f"成功的调用被报成了失败：{out['unfinished']!r}"
    assert out["rounds"][0]["ms"] >= 0, "计时是主路数据，不该被计价异常一起丢掉"


# ═══════════════════════════════════════════════════════════
#  1b. 思考（reasoning_content）—— 2026-09-24 新增
# ═══════════════════════════════════════════════════════════

def _think(text: str) -> list[AIMessageChunk]:
    """思考分片：**只带 `additional_kwargs`、`content` 为空**。

    🔴 刻意**不**把思考与正文塞进同一块。真实的 deepseek 流就是分开的
    （先连续若干 reasoning 块、再连续若干 content 块），而"思考混进答案"
    这个缺陷只有在两者分开时才暴露 —— 同块的话它会被 `text` 一路掩盖过去。
    """
    return [AIMessageChunk(content="",
                           additional_kwargs={"reasoning_content": text[i:i + _CHUNK]})
            for i in range(0, len(text), _CHUNK)]


def _say_with_reasoning(reasoning: str, text: str) -> list[AIMessageChunk]:
    """一轮「先想后答」：思考在前、正文在后，两段各自分片。"""
    return _think(reasoning) + _say(text)


@pytest.mark.asyncio
async def test_reasoning_streams_on_its_own_channel(env):
    """🔴 模型的思考必须走 `reasoning` 那条通道，**一个字都不许混进答案**。

    变异（两条都会红）：
    · `loop.py::_reasoning_of` 改成 `return ""`（= 退回"agent 拿不到思考"的旧状）
      ⇒ 事件里 `reasoning` 恒空，第一条断言红；
    · `_stream_round` 里把 `on_delta(reasoning, content)` 写成 `(content, reasoning)`
      ⇒ 两个都是 str、**不报错**，只是思考进了答案、答案进了思考通道 ⇒ 三条全红。
    第二条正是这个改动最危险的失败模式：用户看到的答案里混着模型的草稿，
    界面不报任何错。
    """
    e, events = env
    reasoning = "先看用户问的是哪个空间……再决定要不要调工具。" * 3
    text = "你好，我是智能调度。" * 5
    e.install(_ScriptedLLM([_say_with_reasoning(reasoning, text)]))

    out = await L.run_agent("你好", _ctx(), on_event=events.append)

    got = "".join(x["reasoning"] for x in events if x["stage"] == "llm_delta")
    assert got == reasoning, f"思考没有完整流出：{len(got)} vs {len(reasoning)} 字符"
    deltas = "".join(x["text"] for x in events if x["stage"] == "llm_delta")
    assert deltas == text, f"正文流里混进了思考（或丢了尾巴）：{len(deltas)} vs {len(text)}"
    assert out["answer"] == text, "最终答案里混进了思考"


@pytest.mark.asyncio
async def test_reasoning_does_not_break_tool_calls(env):
    """🔴 思考与 `tool_calls` 可以出现在**同一轮**：注入 `additional_kwargs` 不能碰坏它。

    `_ReasoningPreservingChatOpenAI` 往 `additional_kwargs` 里加键，而
    `langchain_openai.chat_models.base::_convert_message_to_dict` 读的
    **正是这个键里的 `tool_calls`** —— 两者共存是这条改动的隐含前提。

    变异：把思考写进 `content`（而不是 `additional_kwargs`）⇒ 这一轮的
    `content` 变成思考文本，工具的调用判据被打乱 ⇒ 变红。
    """
    e, events = env
    seen: list[dict] = []

    async def _probe(a, _c):
        seen.append(a)
        return "结果"

    rounds = [_think("我要先探一下。") + _call("probe", {"x": 1}), _say("好了。")]
    e.install(_ScriptedLLM(rounds), specs=[_spec("probe", _probe)])

    out = await L.run_agent("干活", _ctx(), on_event=events.append)

    assert seen == [{"x": 1}], "思考块把工具调用带坏了（工具没被调用或入参不对）"
    assert out["answer"] == "好了。"
    assert [t["tool"] for t in out["agent_trace"]] == ["probe"]
    got = "".join(x["reasoning"] for x in events if x["stage"] == "llm_delta")
    assert "我要先探一下。" in got, "带工具调用那一轮的思考没有流出"


@pytest.mark.asyncio
async def test_reasoning_survives_the_real_llm_stack(monkeypatch):
    """🔴 全链路（**不替换 `_build_llm`**）：真实的 `ChatOpenAI` 子类 + 只在 HTTP 层打桩。

    上面两条喂的是**已经装好 `additional_kwargs`** 的脚本块 ⇒ 它们验证的是
    「loop 认这个键」，**不验证这个键真的会出现**。这一条补上缺的那半：
    真实 `_build_llm` → `_ReasoningPreservingChatOpenAI` → `_astream`
    （`langchain_openai/chat_models/base.py:1326`，其 `async for` 里逐个调
    `_convert_chunk_to_generation_chunk`）→ `additional_kwargs` → `_reasoning_of` → SSE。

    变异：`_build_llm` 退回裸 `ChatOpenAI` ⇒ 思考恒空 ⇒ 变红。
    ⚠️ 它还是**唯一**挡得住「langchain 换了内部调用点」的用例：
    `_astream` 一旦不再经过 `_convert_chunk_to_generation_chunk`，
    覆写会**静默失效** —— 不报错、没日志，只是思考又不见了，而其余用例全绿。

    ⚠️ 本用例**自己**patch 掉三处会连库的依赖（`build_tools` / `empty_toolset_reason`
    / `_agent_sys_prompt`，理由同 `env` fixture）—— ⛔ 别再让它去读真实模板存储：
    `_agent_sys_prompt` 会**惰性种子化**，而那是**写库**。
    """
    import openai.resources.chat.completions as _completions

    # 只为过构造期校验，不打任何真实请求（`monkeypatch` 会在用例结束后还原）
    monkeypatch.setattr(settings, "openai_api_key", "t")
    monkeypatch.setattr(settings, "openai_base_url", "http://localhost:1")
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "agent_model", "fake-model")
    monkeypatch.setattr(L, "build_tools", lambda tid, ctx: [])
    monkeypatch.setattr(L, "empty_toolset_reason", lambda tid: "")
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")

    # 假流：形状与真实 deepseek 分片一致（思考块不带 content、正文块不带 reasoning）
    chunks = [
        {"choices": [{"index": 0, "delta": {"role": "assistant", "content": "",
                                           "reasoning_content": "先判断这是闲聊"}}]},
        {"choices": [{"index": 0, "delta": {"content": "你好，我是智能调度。"}}]},
    ]

    class _Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def __aiter__(self):
            async def _gen():
                for c in chunks:
                    yield c
            return _gen()

    async def _fake_create(_self, **_kw):
        return _Stream()

    monkeypatch.setattr(_completions.AsyncCompletions, "create", _fake_create)

    events: list[dict] = []
    out = await L.run_agent("你好", _ctx(), on_event=events.append)

    got = "".join(x["reasoning"] for x in events if x["stage"] == "llm_delta")
    assert got == "先判断这是闲聊", (
        f"真实装配下思考没有流出来（{got!r}）—— 覆写层或异步路径断了"
    )
    assert out["answer"] == "你好，我是智能调度。"
    assert "先判断这是闲聊" not in out["answer"]


# ═══════════════════════════════════════════════════════════
#  2. 迭代上限（用例 #15）
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_iteration_cap_bounds_a_tool_looping_model(env, monkeypatch):
    """🔴 模型**永远**返回 tool_calls ⇒ 恰好 `agent_max_iters` 次后停下并明说「未完成」。

    变异：把 `_effective_budget` 的回落支路 `max(1, int(settings.agent_max_iters))`
    改成 `10` ⇒ 变红。
    没有上限就是**成本 DoS**：一次提问可以无限轮全价调用。

    ⚠️ 2026-10-02（路线图批 1）：那个字面量**从消费点搬进了 `_effective_budget`**
    —— 现在读的是「**空间配置优先 → 回落 settings**」。本用例的空间**没有**配过预算
    ⇒ 走回落支路，结果与搬之前逐字相同（这正是它今天仍然绿的理由，⛔ 不是巧合）。
    """
    e, _ = env
    monkeypatch.setattr(settings, "agent_max_iters", 4)

    async def _noop(_a, _c):
        return "结果"

    llm = _ScriptedLLM([_call("t1", {})])
    e.install(llm, specs=[_spec("t1", _noop)])

    out = await L.run_agent("一直调工具", _ctx())

    assert llm.calls == 4, f"迭代上限没生效，调了 {llm.calls} 次"
    assert len(out["agent_trace"]) == 4
    assert out["unfinished"], "触顶了却不说「未完成」—— 用户会以为这就是完整答案"
    assert "最大工具调用轮次" in out["unfinished"]
    # 🔴 `iter` = **0 基轮次号**（`for i in range(max_iters)` 的那个 `i`）。
    # 没有它，一条 trace 就只是扁平时序：看不出"失败之后下一轮换了什么招"。
    assert [t["iter"] for t in out["agent_trace"]] == [0, 1, 2, 3], (
        "轮次号不对 —— 跨轮因果（第 N 轮调了什么）全靠它，"
        "`agent/stats.py` 的失败后换招统计也靠它"
    )


# ═══════════════════════════════════════════════════════════
#  3. 三层超时（用例 #16 / #17）
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_total_timeout_degrades_instead_of_hanging(env, monkeypatch):
    """🔴 总超时：**界内**返回降级结果 + `done`，不是 500、不是挂起。

    变异：去掉 `async with asyncio.timeout(...)` ⇒ 「超时」文案不再出现 ⇒ 变红
    （且耗时会从 ~0.3s 涨到十几秒）。
    """
    e, _ = env
    monkeypatch.setattr(settings, "agent_total_timeout", 0.3)

    async def _slow(_a, _c):
        await asyncio.sleep(3)
        return "慢结果"

    llm = _ScriptedLLM([_call("t1", {})])
    e.install(llm, specs=[_spec("t1", _slow)])

    t0 = time.perf_counter()
    out = await L.run_agent("慢工具", _ctx())
    elapsed = time.perf_counter() - t0

    assert elapsed < 2.0, f"没有在总超时内返回，耗时 {elapsed:.1f}s"
    assert "超时" in out["unfinished"], f"没说明是超时：{out['unfinished']!r}"
    assert "answer" in out and "agent_trace" in out


@pytest.mark.asyncio
async def test_single_tool_timeout_is_not_fatal(env, monkeypatch):
    """🔴 单工具超时**不致命**：另一个工具成功 ⇒ 仍然给出答案。

    变异：`_run_one_tool` 里把 `except TimeoutError` 改成向上抛 ⇒ 变红
    （trace 变空、答案变空）。工具超时 = 整轮 agent 失败是**过度反应**：
    「这个工具没查成」是个正常结果，错误该回喂给模型让它换个问法。
    """
    e, _ = env
    monkeypatch.setattr(settings, "agent_tool_kb_timeout", 0.2)

    async def _slow(_a, _c):
        await asyncio.sleep(3)
        return "慢结果"

    async def _fast(_a, _c):
        return "快结果"

    llm = _ScriptedLLM([
        _call("slow_tool", {}, index=0) + _call("fast_tool", {}, index=1),  # 一轮里同时调两个
        _say("综合两个工具的结果，答案是……"),
    ])
    e.install(llm, specs=[_spec("slow_tool", _slow), _spec("fast_tool", _fast)])

    out = await L.run_agent("两个工具", _ctx())

    assert [t["tool"] for t in out["agent_trace"]] == ["slow_tool", "fast_tool"]
    assert out["agent_trace"][0]["ok"] is False, "超时的工具被当成了成功"
    assert out["agent_trace"][1]["ok"] is True, "成功的工具被超时拖累了"
    # 同一轮内的两个调用 `iter` **相同** —— 这正是它和 `tool`/`idx` 的区别：
    # 「同一轮并行/连续调了两个」与「跨两轮各调一个」在扁平时序上长得一模一样。
    assert [t["iter"] for t in out["agent_trace"]] == [0, 0]
    assert out["answer"], "一个工具超时就把整轮答案丢了"
    assert llm.calls == 2, "该继续跑第二轮合成答案"


@pytest.mark.asyncio
async def test_unknown_tool_name_is_told_not_executed(env):
    """模型编了一个不存在的工具名 ⇒ 如实告知可用工具，**没有任何执行路径**。

    变异：`_run_one_tool` 里去掉 `spec is None` 分支（改用 `specs[0]`）⇒ 变红。
    这是白名单的一道侧门：注册表里没有的名字，模型喊了也不该有东西被执行。
    """
    e, _ = env

    async def _noop(_a, _c):
        return "不该被执行"

    llm = _ScriptedLLM([_call("crawl_run", {"x": 1}), _say("好的")])
    e.install(llm, specs=[_spec("sql_query", _noop)])

    out = await L.run_agent("q", _ctx())

    assert out["agent_trace"][0]["tool"] == "crawl_run"
    assert out["agent_trace"][0]["ok"] is False
    # 回喂给模型的那条消息里必须列出真实可用的工具
    tool_msgs = [m for m in llm.seen[1] if getattr(m, "type", "") == "tool"]
    assert tool_msgs and "sql_query" in tool_msgs[0].content
    assert "不该被执行" not in tool_msgs[0].content


@pytest.mark.asyncio
async def test_tool_output_is_truncated(env, monkeypatch):
    """工具输出必须截断 —— 它是**进后续轮上下文**的，不是给人看的表格。

    变异：`_truncate` 直接 `return text` ⇒ 变红。
    """
    e, _ = env
    monkeypatch.setattr(settings, "agent_tool_output_max", 1000)

    async def _huge(_a, _c):
        return "x" * 50000

    llm = _ScriptedLLM([_call("t1", {}), _say("答")])
    e.install(llm, specs=[_spec("t1", _huge)])

    await L.run_agent("q", _ctx())

    tool_msgs = [m for m in llm.seen[1] if getattr(m, "type", "") == "tool"]
    assert len(tool_msgs[0].content) < 2000, "工具输出没截断，会撑爆后续轮上下文"


# ═══════════════════════════════════════════════════════════
#  4. 成本记账（用例 #18 / #19 / #20）
# ═══════════════════════════════════════════════════════════
#
# 🔴 这几条**断言真库里的成本记录**，不再 spy `record_llm_usage`。
# 理由：本批把记账从「调用方手工记」改成了「代理自己记」，spy 那个被删掉的函数
# 只会测出一个已不存在的实现细节；而 spy 还让「装配顺序」「归属」集体失效。
# 记账是 fire-and-forget（`ensure_future`）⇒ 断言前必须让事件循环跑一轮。

_USAGE = {"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100}


@pytest.fixture
def agent_cost_env():
    """给 agent 记账用例准备一个成本模型（单价 1 元/百万 token）。

    模型 `identifier` 必须与 `_ScriptedLLM.model_name` 一致 —— `_do_record` 靠它
    筛出「到底是哪个模型花的钱」，不一致就一条都不记（而且不报错）。
    """
    from octoever.cost.store import CostModel, get_cost_store, invalidate_models_cache

    get_cost_store("t_agent").create_model(CostModel(
        identifier="agent-model", name="Agent", provider="internal",
        pricing_mode="token", input_price=1.0, output_price=1.0))
    invalidate_models_cache()
    yield
    invalidate_models_cache()


def _agent_rows(tenant_id: str = "t_agent"):
    from octoever.cost.store import _get_record_store
    return _get_record_store("agent", tenant_id).get_records(days=365)


async def _drain() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_every_round_is_cost_recorded(env, agent_cost_env, monkeypatch):
    """🔴 **每一轮**都记账，含**最终流式答案轮**；且每轮**恰好一笔**。

    变异①：只让 `ainvoke` 记账、不给 `astream` 出口 ⇒ 0 笔 ⇒ 变红
    （`run_agent` 每轮都走 `llm.astream`）。
    变异②：把 `record_llm_usage` 的调用也留在循环里（v0.114 之前的手工记账）
    ⇒ 工具轮被记两次 ⇒ `len(rows) == 3` ⇒ 变红。
    🔴 ①与②必须同时被这条挡住：改前是「漏」，改后是「重」，而**重记比漏记更难发现**
    （账面偏高 ⇒ 预算提前告警 ⇒ 用户以为花超了）。
    """
    e, _ = env
    monkeypatch.setattr(settings, "agent_max_iters", 4)

    async def _h(_a, _c):
        return "r"

    llm = _ScriptedLLM([_call("t1", {}, usage=_USAGE), _say("最终答案", usage=_USAGE)])
    e.install(llm, specs=[_spec("t1", _h)])

    out = await L.run_agent("q", _ctx())
    await _drain()

    assert out["answer"] == "最终答案"
    rows = _agent_rows()
    assert len(rows) == 2, f"记了 {len(rows)} 笔，应为 2 笔（工具轮 + 答案轮）"
    assert all(r.task_id == "agent" for r in rows), "label 不是 agent，排障时对不上"
    assert all(r.input_tokens == 1000 for r in rows)


@pytest.mark.asyncio
async def test_cost_carries_request_tenant_not_default(env, agent_cost_env):
    """🔴 成本记录的**空间与用户**来自请求，不是构造期的 `"default"` / 空串。

    变异：`_build_agent_llm` 里 `wrap_llm(...)` 与下面那句 `set_context(...)`
    **两处**的 `username=` / `tenant_id=` 一起去掉 ⇒ 账落 default 空间且无归属
    （而 default 空间没这个模型 ⇒ **0 笔**）⇒ 变红。
    后果：金额对、归属错 —— **比丢账更难查**（看板一切正常，只是钱记在别人的空间）。
    ⚠️ 只去掉其中一处**不会红**：那两处是刻意的双保险（`wrap_llm` 的入参 +
    `set_context` 兜底）。想让本用例有判别力，两处必须同去。

    ⚠️ 模型只能播在 `t_agent`（`cost_models.identifier` **全局** unique，两个租户
    不能有同名模型），所以「落错空间」的判据是「`t_agent` 里没有」。
    """
    e, _ = env
    e.install(_ScriptedLLM([_say("好", usage=_USAGE)]))

    await L.run_agent("q", _ctx(tenant_id="t_agent", username="bob"))
    await _drain()

    rows = _agent_rows("t_agent")
    assert len(rows) == 1, "账没落到请求租户"
    assert rows[0].username == "bob"
    assert _agent_rows("default") == []


# ═══════════════════════════════════════════════════════════
#  5. 装配顺序：**先绑再包**（用例 #18 的核心红线）
# ═══════════════════════════════════════════════════════════

class _BoundFake:
    def __init__(self, tools):
        self.tools = tools

    async def astream(self, messages, **kw):
        yield AIMessageChunk(content="ok")

    async def ainvoke(self, *a, **kw):
        raise AssertionError("本用例不该走到 ainvoke")


class _RawFake:
    def __init__(self):
        self.bound = None
        self.bind_calls = 0

    def bind_tools(self, tools):
        self.bind_calls += 1
        self.bound = _BoundFake(tools)
        return self.bound

    async def astream(self, messages, **kw):
        raise AssertionError("裸 llm 不该被直接 astream —— 工具没绑上")


def test_llm_is_bound_before_wrapped(monkeypatch):
    """🔴 `wrap_llm(raw.bind_tools(tools), ...)` —— **先绑再包**，顺序不能反。

    变异：写成 `wrap_llm(raw, ...).bind_tools(tools)` ⇒ 代理的 `__getattr__` 把
    `bind_tools` 转发给**内层裸 llm**，返回的是 `_BoundFake`；此时 `llm._llm` 是
    `_RawFake` 而不是 `_BoundFake` ⇒ 变红。

    为什么这条重要：`bind_tools` 不在 `CostTrackingLLM` 的显式出口里
    （`ainvoke` / `astream` / `async_client` 三个，见该类 docstring），
    所以 `wrap_llm(raw, ...).bind_tools(tools)` 拿到的是**裸 llm 绑出来的对象**，
    后面那次 `astream` 完全绕开代理 ⇒ 这一轮**全程不记账**（金额静默少一大截）。
    """
    raw = _RawFake()
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", lambda **kw: raw)

    spec = _spec("sql_query", lambda a, c: None)
    llm = L._build_agent_llm(_ctx(), [spec])

    assert isinstance(llm, CostTrackingLLM), "没包成本代理"
    assert llm._llm is raw.bound, "顺序反了：包在绑之前，记账点被 bind_tools 绕过"
    assert raw.bound.tools == [spec.to_llm_tool()], "绑给模型的不是 ToolSpec 的 schema"


def test_stream_usage_is_requested(monkeypatch):
    """🔴 必须显式要 `stream_usage=True`。

    变异：`_build_agent_llm` 里去掉它 ⇒ 变红。
    本仓一律配自定义 `base_url`（deepseek）⇒ langchain-openai **不会**自动打开
    `stream_options.include_usage` ⇒ 流式响应里根本没有 usage ⇒ 每轮记的都是 0 token。
    """
    seen: dict = {}
    raw = _RawFake()

    def _fake_build(**kw):
        seen.update(kw)
        return raw

    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", _fake_build)
    L._build_agent_llm(_ctx(), [])

    assert seen.get("stream_usage") is True, seen
    assert seen.get("model"), "没指定模型"


def test_no_tools_means_no_bind(monkeypatch):
    """工具集为空时**不绑工具**（也不该崩）。

    变异：无条件 `raw.bind_tools([])` ⇒ 变红。
    给模型绑一个空工具数组，某些 OpenAI 兼容网关会直接 400。
    """
    raw = _RawFake()
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", lambda **kw: raw)

    llm = L._build_agent_llm(_ctx(), [])

    assert raw.bind_calls == 0
    assert isinstance(llm, CostTrackingLLM)


# ═══════════════════════════════════════════════════════════
#  6. 工具集为空：不静默退化（用例 #6 的循环侧）
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_empty_toolset_still_answers_and_says_why(env):
    """🔴 工具集为空 ⇒ 退化成普通对话，但**明确说出原因**。

    变异：去掉 `if note: emit(...)` ⇒ 变红。
    「没开通模块」和「模型没选工具」的排障路径完全不同；
    不说的话用户只看到 agent「答非所问」。
    """
    e, events = env
    e.install(_ScriptedLLM([_say("我只能凭已有知识回答。")]))

    out = await L.run_agent("q", _ctx(), on_event=events.append)

    assert out["answer"], "工具集为空不该让 agent 完全不能说话"
    assert out["tools_available"] == []
    assert out["note"], "工具集为空却没给出原因"
    assert any(x["stage"] == "think" and out["note"] in x.get("text", "")
               for x in events), "原因没有推给前端"


@pytest.mark.asyncio
async def test_model_failure_degrades_not_raises(env):
    """模型调用直接抛 ⇒ 返回降级结果，不把异常抛给调用方（否则整请求 500）。

    变异：去掉 `except Exception` ⇒ 变红。
    """
    e, events = env

    class _Boom:
        calls = 0

        async def astream(self, messages, **kw):
            raise RuntimeError("网关 502")
            yield  # pragma: no cover

    e.install(_Boom())
    out = await L.run_agent("q", _ctx(), on_event=events.append)

    assert "失败" in out["unfinished"]
    assert out["answer"] == "" or out["unfinished"]
    # 🆕 阶段 2 批 2：**失败的那一轮也要收尾**（`ok: False`）。少了它，前端那一轮
    # 永远停在「进行中」，而这一轮的终局其实已经发出去了。
    # 变异：删掉 `except` 支路里那次 `_emit_round_end(...)` ⇒ 本条变红。
    # ⚠️ 只挑 `round_*`：`env` 默认装的是**空工具集**，所以序列头上还有一条 `think`
    #（工具集为空的原因），它不是本轮要守的东西。
    rounds = [x for x in events if x["stage"].startswith("round_")]
    assert [x["stage"] for x in rounds] == ["round_start", "round_end"], rounds
    assert rounds[-1]["ok"] is False


@pytest.mark.asyncio
async def test_tool_message_ids_are_backfilled(env):
    """🔴 回喂给模型的 `ToolMessage` 必须带 `tool_call_id`。

    变异：`tool_call_id=""` 写死 ⇒ 变红。
    OpenAI 兼容接口对「助手消息里的 tool_call 没有对应 tool 消息」直接 **400**，
    而那个 400 发生在**第三轮**——前两轮全跑完了，表现为「莫名其妙中断」。
    """
    e, _ = env

    async def _h(_a, _c):
        return "r"

    llm = _ScriptedLLM([_call("t1", {}), _say("答")])
    e.install(llm, specs=[_spec("t1", _h)])

    await L.run_agent("q", _ctx())

    tool_msgs = [m for m in llm.seen[1] if getattr(m, "type", "") == "tool"]
    assert tool_msgs, "第二轮没带上工具结果"
    assert tool_msgs[0].tool_call_id == "c_t1", tool_msgs[0].tool_call_id
    # 助手消息本身也要带上（否则模型看不到自己调过什么）
    ai_msgs = [m for m in llm.seen[1] if getattr(m, "type", "") == "ai"]
    assert ai_msgs and ai_msgs[0].tool_calls[0]["name"] == "t1"


# ═══════════════════════════════════════════════════════════
#  多轮上下文：历史怎么拼进 messages
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_history_is_framed_and_alternates(env):
    """🔴 有历史时的消息序：`System(系统词) → System(历史说明) → Human/AI… → Human(本轮)`。

    ⚠️ 那个 `_HISTORY_FRAME` **不是装饰**（见其定义处的长注释）：`_AGENT_SYS` 的安全约束
    只管「工具返回的内容」，而历史里的助手回答**没有那层保护** —— 系统提示词要求模型
    摘抄文档原文，一段恶意文档经「模型摘抄 → 落库 → 下一轮回灌」就从 `ToolMessage`
    （不可信）变成了 `AIMessage`（脱掉包裹且信任层级更高）。这条说明是当前架构下
    唯一能做的降级。

    变异：`if history:` 那段去掉 `messages.append(SystemMessage(content=_HISTORY_FRAME))` ⇒ 变红。
    """
    e, _ = env
    llm = _ScriptedLLM([_say("答")])
    e.install(llm)

    await L.run_agent("那按这个口径再算一次", _ctx(),
                      history=[("上次问的", "上次答的"), ("再上次问的", "再上次答的")])

    msgs = llm.seen[0]
    types = [getattr(m, "type", "?") for m in msgs]
    assert types == ["system", "system", "human", "ai", "human", "ai", "human"], types
    assert msgs[1].content == L._HISTORY_FRAME, "历史之前没有那条固定说明"

    # 交替与顺序：问句在前、答案是模型的上一轮输出
    assert [msgs[2].content, msgs[3].content] == ["上次问的", "上次答的"]
    assert [msgs[4].content, msgs[5].content] == ["再上次问的", "再上次答的"]
    # 本轮问句在最后
    assert msgs[6].content == "那按这个口径再算一次"


@pytest.mark.asyncio
async def test_no_history_frame_when_there_is_no_history(env):
    """🔴 没有历史时**不插**那条说明 —— 首轮提问不该为它付 token。

    变异：把 `if history:` 去掉、无条件 append ⇒ 变红。
    """
    e, _ = env
    llm = _ScriptedLLM([_say("答")])
    e.install(llm)

    await L.run_agent("你好", _ctx(), history=[])

    msgs = llm.seen[0]
    assert [getattr(m, "type", "?") for m in msgs] == ["system", "human"]
    assert all(m.content != L._HISTORY_FRAME for m in msgs)


@pytest.mark.asyncio
async def test_history_never_injects_tool_messages(env):
    """🔴 历史里**绝不能**出现 `ToolMessage` 或带 `tool_calls` 的 `AIMessage`。

    变异：把工具轮次也回灌 ⇒ 变红。
    历史里若出现**没有对应请求的工具结果**，模型会把它当成事实；
    而且这是模型可间接影响的内容（同 `_HISTORY_FRAME` 那条注释的威胁模型）。

    ⚠️ 这条**不能只靠假 LLM 收到的 messages 来测** —— 假 LLM 收到的是 `run_agent`
    拼好的东西，若实现把工具轮也拼进去，这里就能看见。
    """
    e, _ = env

    async def _h(_a, _c):
        return "工具结果"

    # 第一轮调工具、第二轮出答案 —— 制造出真实的工具轮次
    llm = _ScriptedLLM([_call("t1", {}), _say("答")])
    e.install(llm, specs=[_spec("t1", _h)])
    await L.run_agent("首轮", _ctx())
    assert [m for m in llm.seen[1] if getattr(m, "type", "") == "tool"], "前置条件：首轮确实调了工具"

    # 第二轮带历史（历史按契约只有问答对）
    llm2 = _ScriptedLLM([_say("答2")])
    e.install(llm2)
    await L.run_agent("追问", _ctx(), history=[("首轮", "答")])

    hist_msgs = llm2.seen[0][1:]  # 跳过系统词
    assert not [m for m in hist_msgs if getattr(m, "type", "") == "tool"], "历史里混进了 ToolMessage"
    assert not [m for m in hist_msgs if getattr(m, "tool_calls", None)], "历史里混进了带 tool_calls 的 AIMessage"


@pytest.mark.asyncio
async def test_historical_question_is_not_wrapped_as_untrusted(env):
    """🔴 历史里的用户问句是**合法指令**，不能包成不可信内容。

    变异：给历史 Human 消息套上 `<untrusted_document>`（照搬工具结果的待遇）⇒ 变红。

    ⚠️ 三层信任必须分开：工具输出 = 不可信 / 历史助手回答 = 历史（降权）/
    用户问句 = **指令**。包错层级会让模型不敢执行用户的追问，语义也是错的。
    """
    e, _ = env
    llm = _ScriptedLLM([_say("答")])
    e.install(llm)

    await L.run_agent("追问", _ctx(), history=[("把华东区换成华南区", "好的")])

    q = llm.seen[0][2]
    assert q.content == "把华东区换成华南区", f"历史问句被改写了：{q.content!r}"
    assert "untrusted" not in q.content.lower()


# ═══════════════════════════════════════════════════════════
#  变异清单（本文件此前**没有** MUTATIONS —— docstring 里的「变异：」那批
#  从来没被机器执行过，见 `false-green-test-traps`。这里先收本批新增的两条；
#  把历史那批补进来是**另一件事**，⛔ 别顺手做。）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    # 🔴 起点事件不再发：逐字序列那条当场变红（同时也会打红模型失败那条 ——
    #    它的 `rounds` 只挑 `round_*`，少一条起点就对不上）。
    ('R1 轮级起点事件不再发（`round_start` 消失）',
     'src/octoever/agent/loop.py',
     '                _emit_round_start(emit, i, iters)\n',
     '                pass\n',
     'tests/test_agent_loop.py::test_轮级起止事件_成对且收在工具之前'),
    # 🔴 失败那一轮不再收尾：只有**模型抛异常**这条支路能打到它 ⇒ 单独一条。
    #    ⛔ 别把它并进 R1 —— 两条支路各自要一条变异（`false-green-test-traps` 的
    #    「一个方法里两处分支各要一条」那条）。
    ('R2 模型失败那一轮不再收尾（`round_end` 少发）',
     'src/octoever/agent/loop.py',
     '                    _emit_round_end(emit, i, iters, t_round, ok=False)\n',
     '                    pass\n',
     'tests/test_agent_loop.py::test_model_failure_degrades_not_raises'),
    # ── 批 3（每轮用量落库）────────────────────────────────────
    # 🔴 三条各打**一条独立支路**：不记 / 记了被抹 / 记录把主路带崩。
    #    ⛔ 别合成一条 ——「少一个数」「数被抹掉」「成功的调用被报成失败」
    #    是三种不同的故障，最后一种最贵（用户看到的是一条假失败）。
    ('U1 用量不再落库（`_note_round_usage` 那次调用消失）',
     'src/octoever/agent/loop.py',
     '                    if getattr(acc, "tool_calls", None):\n'
     '                        _note_round_usage(rounds, i, _round_usage(\n'
     '                            acc, ctx.tenant_id, int((time.perf_counter() - t_round) * 1000)))\n',
     '                    pass\n',
     'tests/test_agent_loop.py::test_每轮用量落库_与正文合并不互相抹掉'),
    ('U2 正文写回整行替换（把同一行的用量抹掉）',
     'src/octoever/agent/loop.py',
     '    row = next((r for r in rounds if r.get("iter") == iter_no), None)\n'
     '    if row is None:\n'
     '        rounds.append({"iter": iter_no, "text": text})\n'
     '    else:\n'
     '        row["text"] = text\n',
     '    rounds[:] = [r for r in rounds if r.get("iter") != iter_no]\n'
     '    rounds.append({"iter": iter_no, "text": text})\n',
     'tests/test_agent_loop.py::test_每轮用量落库_与正文合并不互相抹掉'),
    ('U3 算不出金额时兜成 `0.0`（把「不知道」画成「免费」）',
     'src/octoever/agent/loop.py',
     '        if priced is not None:\n'
     '            entry["cost"], entry["cur"] = round(priced[0], 6), priced[1]\n',
     '        if priced is None:\n'
     '            priced = (0.0, "")\n'
     '        entry["cost"], entry["cur"] = round(priced[0], 6), priced[1]\n',
     'tests/test_agent_loop.py::test_算不出金额时不给cost键'),
    ('U4 计价异常不再被兜住（成功的轮被报成「模型调用失败」）',
     'src/octoever/agent/loop.py',
     '    except Exception as e:  # noqa: BLE001\n'
     '        logger.warning(f"[agent] 本轮用量/计价采集失败（不影响本轮）: {e}")\n',
     '    except ZeroDivisionError as e:  # noqa: BLE001\n'
     '        logger.warning(f"[agent] 本轮用量/计价采集失败（不影响本轮）: {e}")\n',
     'tests/test_agent_loop.py::test_计价抛异常不拖垮这一轮'),
]

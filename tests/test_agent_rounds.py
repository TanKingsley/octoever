"""`rounds` —— 每个「要了工具的轮」里**模型自己说的话**（Trace 面板按轮显示「想干什么」）。

Trace 面板早就按轮分组了（「第 N 轮 · M 次调用 · 成功/失败」），但那只说得清这一轮
**干了什么**（`trace` 每行是工具 + `summary` = **工具输出**的摘要）。「**为什么又开一轮**」
只有模型那一轮的正文能回答，而它在 2026-09-26 之前**不落库**。

本文件只测**循环层**的采集：写在哪几轮、截断、空正文、三个补记点（正常 / 超时 / 暂停）、
快照接力、恢复。落库与透传在 `test_agent_conversation_store.py` /
`test_agent_runner.py`；列与迁移在 `test_alembic_agent_turn_rounds_migration.py`。

四条口径（每条都有变异，见各用例 docstring）：

1. **只收「要了工具的轮」** —— 最后那个退化轮（没要工具）的正文**就是答案本身**，
   没有轮分组可挂（它不是"又开了一轮"的原因，它就是终点）。
2. 🔴 **落的是正文（`content`），不是思考（`reasoning_content`）** —— 用户拍的口径。
   思考照旧不落库、照旧不做视图。
3. 🔴 **超时/暂停那一轮也要有**（两个 `except` 里的补记）：那正是**用户正盯着的那一轮**，
   少了它，面板上唯一没有解释的轮次恰好是最该有解释的那一轮。
4. 🔴 **绝不回灌给模型**：`rounds` 是展示数据，`history()` 只读 `question`/`answer`
   —— 把它当 assistant 消息喂回去，等于给 `_HISTORY_FRAME` 堵掉的注入口子洗白。

本仓铁律：**没红的用例是空用例** —— 每条 docstring 里写明变异。
"""

from __future__ import annotations

import asyncio

import pytest
from langchain_core.messages import AIMessageChunk

import octoever.agent.loop as L
from octoever.config import settings
from tests.test_agent_pause import (
    FakeStore,
    Tools,
    _calls,
    _ctx,
    _run,
    _say,
    _ScriptedLLM,
)
from tests.test_agent_pause import env as _env_fixture
from tests.test_agent_pause import signal as _signal_fixture

# 🔴 复制这两个 fixture 的**对象**而不是 import 它们原名（下面两行是本文件的写法，
# 不是笔误）：本文件的用例把 `env` / `signal` 写成**形参**，而 `from … import env`
# 会让 ruff 的 F811 把"形参遮蔽同名 import"判成重定义 —— 本文件是新文件（基线错误数
# 是 0）⇒ `scripts/lint-diff.sh` 的增量闸会直接红。别名 import + 模块级别名赋值
# 拿到的是**同一个 fixture 对象**，pytest 照 `env` / `signal` 这两个属性名收集，
# 行为与直接 import 完全一致（`test_agent_pause.py` 里那两个 fixture 才是定义处）。
# 来源：`from tests.test_agent_pause import env as _env_fixture` /
# `… import signal as _signal_fixture`（K 点要真的生效，信号必须先 bind）。
env = _env_fixture
signal = _signal_fixture

_CHUNK = 30


def _texts(rounds: list[dict]) -> list[dict]:
    """把 `rounds` 投影成**正文那一半** `[{iter, text}]`。

    🔴 批 3 起同一行还带 `ms/in/out/cached/cost`（那是 `test_agent_round_usage.py`
    的事，两半各有各的守门人）。这里用**投影**而不是逐条补键：本文件钉的是正文口径
    （哪几轮记、截断、空正文、三个补记点），⛔ 别让用量那一半改形状时本文件跟着红
    —— 那种红会诱使人顺手改断言，而改的其实是**另一件事**的守门人。

    ⚠️ 只挑带 `text` 的行：**没有正文的用量行**（这一轮只要了工具、一句话没说）
    不属于本文件的口径，在这里被有意滤掉。
    """
    return [{"iter": r["iter"], "text": r["text"]} for r in rounds if "text" in r]


class _ResumeStore(FakeStore):
    """恢复路径要读人工决定（`decision_statuses`）—— 循环层只碰这一个方法。

    ⚠️ 不实现它就 `AttributeError`，而且**只在恢复用例里**炸：那会让人误以为
    「恢复路径有问题」，实际是脚手架少了一个方法。
    """

    def decision_statuses(self, task_id: str) -> dict:
        return {}


def _think(text: str) -> list[AIMessageChunk]:
    """思考增量（deepseek 的 `reasoning_content`），与 `test_agent_loop.py` 同一形状。"""
    return [AIMessageChunk(content="",
                           additional_kwargs={"reasoning_content": text[i:i + _CHUNK]})
            for i in range(0, len(text), _CHUNK)]


# ═══════════════════════════════════════════════════════════
# 1. 写在哪几轮
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_each_tool_round_contributes_exactly_one_note(env):
    """每个要了工具的轮各一条，`iter` 就是循环那个 `i`（0 基），**末轮不在内**。

    两轮工具 + 一轮退化答案 ⇒ `rounds` 恰好两条（`iter` 0 / 1），且最后那条
    `text` **不等于**答案 —— 末轮的正文是答案本身，不是"为什么又开一轮"。

    变异：把 append 挪到内层 `for slot` 里 ⇒ 同一轮记 N 次（`len(rounds) == 3`）；
    挪到轮首清除缓冲区之前 ⇒ 记成**上一轮**（`text` 与 `iter` 错位）；
    挪到 `else`（触顶）里 ⇒ 只有触顶才有，本用例两条都没有 ⇒ 红。
    """
    store = FakeStore()
    t = Tools(store, names=("a", "b"))
    rounds = [
        _say("知识库里没有，我改查业务库。") + _calls("a"),
        _say("业务库只回了条数，我再拉一次明细。") + _calls("b"),
        _say("答案是 42。"),
    ]

    out = await _run(env, store, rounds, [t.spec("a"), t.spec("b")])

    assert _texts(out["rounds"]) == [
        {"iter": 0, "text": "知识库里没有，我改查业务库。"},
        {"iter": 1, "text": "业务库只回了条数，我再拉一次明细。"},
    ], "有工具轮没留下说明，或者末轮（正文即答案）被当成了「为什么又一轮」"
    assert out["answer"] == "答案是 42。"
    assert _texts(out["rounds"])[-1]["text"] != out["answer"], (
        "末轮的正文进了 `rounds` —— 它是答案，不是「为什么又开了一轮」的理由")


@pytest.mark.asyncio
async def test_a_round_that_says_nothing_leaves_no_note(env):
    """空正文的轮**不记**（而 `iter` 仍然是它自己的号，不是数组下标）。

    一轮只要了工具、一句话没说，是很常见的形状（模型直接动手）。存一条 `""`
    只会让 JSON 变大并在面板里渲染一个空 div。

    变异：去掉 `if not text: return` ⇒ `rounds` 多一条空 text ⇒ 红；
    把 `iter` 写成 `len(rounds)`（数组下标）⇒ 第二条的 `iter` 变成 0 而不是 1
    （面板会把它并进第 1 轮的分组，而它属于第 2 轮）⇒ 红。
    """
    store = FakeStore()
    t = Tools(store, names=("a", "b"))
    rounds = [
        _calls("a"),                                  # 这一轮只说了一个工具名，没说话
        _say("还是没查到，换一个库。") + _calls("b"),
        _say("答案是 42。"),
    ]

    out = await _run(env, store, rounds, [t.spec("a"), t.spec("b")])

    assert _texts(out["rounds"]) == [{"iter": 1, "text": "还是没查到，换一个库。"}], (
        "空正文被记了、或者轮次号被按数组下标编了（面板会归错组）")


@pytest.mark.asyncio
async def test_the_note_is_truncated_to_the_limit(env):
    """超长正文按 `_ROUND_TEXT_MAX` 截断并加 `…`。

    ⚠️ 截断是**必须**的：这一列每次落库都要过 `turns()` 的全列查询，
    一轮 4000 字、最多 5 轮就是一行的 20KB —— 而它只是给人看的一句话。

    变异：去掉 `_brief_text(..., _ROUND_TEXT_MAX)`（直接存原文）⇒ 长度断言 ⇒ 红；
    把上限改成 `summary` 的 120 ⇒ `len(...) != _ROUND_TEXT_MAX + 1` ⇒ 红
    （这个数字是"能容下一两句话"的取舍，不是随手写的）。
    """
    store = FakeStore()
    t = Tools(store, names=("a",))
    long_text = "字" * 500
    rounds = [_say(long_text) + _calls("a"), _say("答案。")]

    out = await _run(env, store, rounds, [t.spec("a")])

    got = out["rounds"][0]["text"]
    assert len(got) == L._ROUND_TEXT_MAX + 1, f"截断长度不是 {L._ROUND_TEXT_MAX}：{len(got)}"
    assert got.endswith("…"), "截断了却没标出来 —— 读的人会以为模型的话就到这儿"
    assert got[:10] == "字" * 10


# ═══════════════════════════════════════════════════════════
# 2. 落的是正文，不是思考
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_the_note_is_the_content_never_the_reasoning(env):
    """🔴 **用户拍的口径**：落正文（`content`），思考（`reasoning_content`）不落库。

    思考里往往有模型的自我怀疑、试错、以及从上下文里抄来的原始数据；
    把它落成"这一轮想干什么"是**另一种东西**（面板的边界行里也是这么说的）。

    变异：append 处改成读 `state["full"]` 之外的 `state["rbuf"]` /
    `_reasoning_of(acc)` ⇒ 文本里出现"思考"二字 ⇒ 红。
    ⚠️ 这条用例必须**同时**给思考与正文：只给思考的话，正文为空 ⇒ 整条不记
    ⇒ 断言会以"没有这一条"的方式红，那样测的就不是"混没混"了。
    """
    store = FakeStore()
    t = Tools(store, names=("a",))
    rounds = [
        _think("我先想想用户问的是哪个空间……") + _say("查一下知识库。") + _calls("a"),
        _say("答案。"),
    ]

    out = await _run(env, store, rounds, [t.spec("a")])

    assert _texts(out["rounds"]) == [{"iter": 0, "text": "查一下知识库。"}], (
        "这一轮的说明里混进了思考（`reasoning_content`）")


# ═══════════════════════════════════════════════════════════
# 3. 三个补记点：正经路径 / 超时 / 暂停
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_a_pause_mid_round_still_gets_its_note(env, signal):
    """🔴 暂停那一轮**必须**有说明 —— 它是**用户正盯着的那一轮**。

    这条走 K2（`pause_on_enter`：工具已进 handler、还在 `await` 时点了暂停），
    所以正常那个 append 点**根本没走到**（它在工具全部跑完之后）。少了
    `except control._Paused` 里那次补记，面板上唯一没有解释的轮次恰好是最该有的。

    变异：删掉 `except control._Paused` 里的 `_note_round` ⇒ `rounds == []` ⇒ 红；
    改成读 `content`（loop 层的局部变量）⇒ 第一次迭代里它还没绑定 ⇒ UnboundLocalError ⇒ 红。
    """
    store = FakeStore()
    t = Tools(store, pause_on_enter={"a"}, names=("a",))
    rounds = [_say("前半句解释") + _calls("a")]

    out = await _run(env, store, rounds, [t.spec("a")])

    assert out["paused"] is True
    assert _texts(out["rounds"]) == [{"iter": 0, "text": "前半句解释"}], (
        "被暂停的那一轮没有留下说明 —— 而它正是用户点下按钮时看着的那一轮")
    # 🆕 同一份也要在**快照**里：暂停不写 `agent_turns` 行，暂停前那几轮的说明
    # 只有快照这一条路能带到恢复之后。
    assert _texts(store.ckpt["rounds"]) == [{"iter": 0, "text": "前半句解释"}], (
        "快照里没有带 `rounds` —— 恢复后前几轮的说明会永久缺失")


@pytest.mark.asyncio
async def test_a_timeout_notes_the_round_it_cut_off(env, monkeypatch):
    """🔴 整体超时那一轮也要有说明（同暂停：超时永远发生在**轮中途**）。

    变异：删掉 `except TimeoutError` 里的 `_note_round` ⇒ `rounds == []` ⇒ 红。
    """
    monkeypatch.setattr(settings, "agent_total_timeout", 0.3)
    store = FakeStore()
    t = Tools(store, gate=asyncio.Event(), names=("a",))     # 永不 set ⇒ 工具永远在途
    rounds = [_say("先查一下明细") + _calls("a")]

    out = await _run(env, store, rounds, [t.spec("a")])

    assert "超时" in out["unfinished"]
    assert _texts(out["rounds"]) == [{"iter": 0, "text": "先查一下明细"}], (
        "被超时掐断的那一轮没有留下说明")


@pytest.mark.asyncio
async def test_a_pause_before_the_first_round_leaves_no_note(env, signal):
    """🔴 K0（轮次边界）就暂停 ⇒ **一条都不记**（那时还没有"这一轮"的正文）。

    这是守卫 `state.get("cur") == iters - 1` 唯一的**可达**假分支：请求在
    `run_agent` 之前就已挂着（真实场景 = 用户在建任务的同时点了暂停），K0 当场
    抛 `_Paused`，而 `state["cur"]` **还没被赋过值**。
    ⚠️ 今天那一段（上一轮的收尾 → 下一轮的 K0）**全是同步代码、没有 await**
    ⇒ 「拿上一轮的正文记到这一轮头上」这条路径**当前不可达**。守卫不是为今天的
    某个 bug 写的，而是把"它恰好不可达"从一个**意外**变成一条**规则**
    （谁在那两行之间加一个 `await`，裸记就会错轮）。

    变异：去掉那个 `if`（直接 `_note_round(rounds, state["cur"], ...)`）⇒
    `state["cur"]` 从未设过 ⇒ **KeyError** ⇒ 红。
    """
    store = FakeStore()
    store.req = "pause"                     # 循环还没开始，请求已经挂着
    t = Tools(store, names=("a",))

    out = await _run(env, store, [_say("不该跑到这里") + _calls("a")], [t.spec("a")])

    assert out["paused"] is True
    assert out["rounds"] == [], "第 0 轮之前就暂停了，却记了一条说明"


# ═══════════════════════════════════════════════════════════
# 4. 快照接力 + 恢复
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_a_resumed_run_keeps_the_earlier_notes_and_continues_the_iter(env, signal):
    """恢复后**暂停前那几轮的说明还在**，新轮次的 `iter` 接着往下走。

    🔴 为什么这条必须有：暂停**不写** `agent_turns` 行（`runner.py` 的
    `if not signal.hit`）⇒ 暂停前那几轮的说明**只在快照里**。不接力的话，
    「恢复过的任务」与「没暂停过的任务」在面板上长得不一样 —— 而复盘时
    没人知道该怀疑哪一边。

    变异：恢复分支不读快照里的 `rounds`（保持空列表起手）⇒ 断言里只剩 `iter: 1`
    那一条 ⇒ 红；写成 `rounds.append(快照里的条目)` 之外的错法（例如把
    `start_iter` 也一起重置）会被下面 `iter` 的连号断言抓住。
    """
    store = _ResumeStore()
    t = Tools(store, pause_after={"a"}, names=("a", "b"))
    out1 = await _run(env, store, [_say("先看知识库") + _calls("a")], [t.spec("a")])
    assert out1["paused"] is True

    # 🔴 恢复前**必须先清掉控制面**：真实路径里那是 `runner.begin_resume` 干的
    # （`store.req` 是跨进程控制信道，暂停时被置位、恢复时由发起方重置）。
    # 不清的话恢复会在**第 0 轮的 K0** 立刻又暂停一次 —— 用例红在一个与被测
    # 行为无关的原因上，而且看起来像"恢复没生效"。
    store.req = ""
    # 恢复：新的一轮（i=1）说了话、要了 b，再退化给出答案
    t2 = Tools(store, names=("a", "b"))
    env.install(_ScriptedLLM([_say("知识库没有，改查业务库。") + _calls("b"),
                                _say("答案是 7。")]),
                [t2.spec("a"), t2.spec("b")])
    out2 = await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=store, task_id="t1",
                    resume_from=store.ckpt),
        timeout=5)

    assert out2["paused"] is False
    assert out2["answer"] == "答案是 7。"
    assert _texts(out2["rounds"]) == [
        {"iter": 0, "text": "先看知识库"},
        {"iter": 1, "text": "知识库没有，改查业务库。"},
    ], "恢复后暂停前那几轮的说明丢了（或者新轮次的轮次号接错了）"


@pytest.mark.asyncio
async def test_an_old_snapshot_without_rounds_still_resumes(env, signal):
    """**加这一列之前落的快照没有 `rounds` 键** ⇒ 照常恢复（那是正常情况，不是损坏）。

    变异：恢复分支写成 `rounds = resume_from["rounds"]`（直取）⇒ KeyError ⇒ 红；
    或写成 `SnapshotCorrupt`（fail-closed）⇒ 用户**丢掉**一次本来能恢复的暂停
    —— 代价与收益完全不成比例（这一列只影响面板的一行说明）。
    """
    store = _ResumeStore()
    t = Tools(store, pause_after={"a"}, names=("a",))
    await _run(env, store, [_say("先看知识库") + _calls("a")], [t.spec("a")])

    payload = dict(store.ckpt)
    payload.pop("rounds")                     # 模拟加这一列之前落的快照
    store.req = ""                            # 见上一条用例：恢复前清控制面
    t2 = Tools(store, names=("a",))
    env.install(_ScriptedLLM([_say("换个库再查。"), ]), [t2.spec("a")])
    out = await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=store, task_id="t1", resume_from=payload),
        timeout=5)

    assert out["paused"] is False
    assert out["answer"] == "换个库再查。"


@pytest.mark.asyncio
async def test_a_malformed_rounds_in_the_snapshot_does_not_fail_the_resume(env, signal):
    """🔴 快照里的 `rounds` **形状不对**（比如被人手改成 dict）⇒ 记 warning + 当空，
    **不抛 `SnapshotCorrupt`**。

    与 `messages`/`steps` 的 fail-closed 是**两条不同的尺子**，分界线是
    「错了会不会编造事实/破坏上下文」：会 ⇒ fail-closed（宁可失败也别编），
    这一列错了最坏只是面板少一行说明 ⇒ 当空。⛔ 别为了"整齐"把它也收紧成
    `SnapshotCorrupt` —— 那会让一个**本来能恢复**的任务 `failed`，用户丢掉
    暂停下来的那次工作。

    变异：恢复分支改成 `rounds = list(resume_from.get("rounds") or [])` ⇒
    `dict` 真值但不是 list ⇒ `list({"a": 1}) == ["a"]` ⇒ 后面 `_note_round`
    里 `r.get` 对 str 报 `AttributeError` ⇒ 任务失败 ⇒ 红
    （⚠️ 这也是**为什么**要判型而不是图省事用 `or []`）。
    """
    store = _ResumeStore()
    t = Tools(store, pause_after={"a"}, names=("a",))
    await _run(env, store, [_say("先看知识库") + _calls("a")], [t.spec("a")])

    payload = dict(store.ckpt)
    payload["rounds"] = {"iter": 0, "text": "手改坏了的形状"}
    store.req = ""                            # 见上：恢复前清控制面
    t2 = Tools(store, names=("a",))
    env.install(_ScriptedLLM([_say("换个库再查。")]), [t2.spec("a")])

    out = await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=store, task_id="t1", resume_from=payload),
        timeout=5)

    assert out["paused"] is False
    assert out["answer"] == "换个库再查。", "形状不对的 `rounds` 把整次恢复带崩了"


# ═══════════════════════════════════════════════════════════
# 5. 采集函数本身：去重与空正文
# ═══════════════════════════════════════════════════════════

def test_note_round_is_upsert_and_skips_empty_text():
    """`_note_round`：空正文不记；同一轮**只留一条**（后写的覆盖先写的）。

    为什么这一条要直接测函数：三个调用点里有两个是按「缓冲区属于哪一轮」**推断**
    出来的，推断可能对同一轮触发两次；同一轮出现两条互相矛盾的说明比少一条更坏
    （读的人会以为模型中途改口了）。这条行为在集成用例里**构造不出**（守卫已经
    把那条路堵了），所以只能在这里钉 —— 否则它就是一段没有用例的代码。

    变异：去掉 `if not text: return` ⇒ 红；
    去掉 upsert（只 append）⇒ 同一 iter 两条 ⇒ 红。
    """
    rounds: list[dict] = []
    L._note_round(rounds, 0, "第一句")
    L._note_round(rounds, 1, "   ")              # 只有空白 ⇒ 不记
    L._note_round(rounds, 0, "改口了")
    L._note_round(rounds, 2, "第三轮")

    assert rounds == [{"iter": 0, "text": "改口了"},
                      {"iter": 2, "text": "第三轮"}]

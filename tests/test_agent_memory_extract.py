"""长期记忆**抽取**（批 2）—— `agent/memory_extract.py` + `runner` 那条挂钩。

分四组：

1. `parse_memories` —— **纯函数**，把模型回复变成条目列表（含 §6.3 的硬顶）；
2. `extract_memories` —— 拿真 `AgentMemoryStore` 走一遍（**开真 sqlite meta 库**，
   见 `conftest` 的会话级 `_meta_db_session`）；
3. `_build_extraction_llm` —— 把两条**决定成本与安全**的接线钉死：`record_type`
   独立取值、以及**不绑工具**；
4. `runner._schedule_memory_extraction` —— 挂钩本身（含"强引用"那条静默失效）。

🔴 为什么第 3 组要用 monkeypatch 把 `wrap_llm` / `_build_llm` 都换掉：这两条都是
**看返回值看不出来**的接线错误（记到 `nl2sql` 名下、或顺手 `bind_tools`），
而它们各自的失败形态都是**静默**的（成本记错账 / 模型跑去查资料）。
只有断言"调用时传了什么"才拦得住。
"""

from __future__ import annotations

import ast
import asyncio
import types
from pathlib import Path

import pytest

from octoever.agent import memory_extract as mx
from octoever.agent.memory_extract import (
    MAX_MEMORIES_PER_TURN,
    extract_memories,
    parse_memories,
)

_REPO = Path(__file__).resolve().parent.parent
_RUNNER_SRC = _REPO / "src" / "octoever" / "agent" / "runner.py"


def _resp(text):
    """假的模型回复：只要能被 `mx._text_of` 读出文本即可。"""
    return types.SimpleNamespace(content=text)


def _async_result(value):
    async def _call(*_a, **_kw):
        return value
    return _call


def _fake_llm(response=None, raises=None):
    """假的 LLM 包装器：**只实现 `ainvoke`**，同步 `invoke` 一调就炸。

    🔴 这个"一调就炸"是刻意的 —— 它就是 `test_ask_model_uses_async_exit` 的判据：
    `CostTrackingLLM` 只拦 `ainvoke`/`astream`，同步 `invoke` 经 `__getattr__`
    裸奔（**静默不记账**），所以抽取一旦写成 `invoke` 就必须在这里当场变红。
    """
    class _Fake:
        async def ainvoke(self, *_a, **_kw):
            if raises is not None:
                raise raises
            return response

        def invoke(self, *_a, **_kw):
            raise AssertionError(
                "抽取走了同步 invoke —— CostTrackingLLM 不拦它 ⇒ 这笔钱静默不记账")

    return _Fake()


# ═══════════════════════════════════════════════════════════
#  1. parse_memories（纯函数）
# ═══════════════════════════════════════════════════════════

def test_parse_plain_array():
    assert parse_memories('["用户在法院工作", "用户偏好中文"]') == [
        "用户在法院工作", "用户偏好中文"]


def test_parse_strips_markdown_fence():
    assert parse_memories('```json\n["一条"]\n```') == ["一条"]


def test_parse_finds_array_inside_prose():
    """模型常在数组前后带一句人话。⚠️ 取**第一个 `[`** 到**最后一个 `]`** ——
    若改成 `find("[")`+`find("]")`，含嵌套/多个数组时会截在半路。"""
    assert parse_memories('以下是抽取结果：\n["A", "B"]\n以上。') == ["A", "B"]


def test_parse_keeps_inner_brackets():
    """条目正文里带方括号时不许被截断（`rfind` 而不是 `find` 的判据）。"""
    assert parse_memories('["案由是[非法集资]类"]') == ["案由是[非法集资]类"]


def test_parse_caps_at_limit():
    """🔴 §6.3 的硬顶在这里落 —— **⛔ 不信模型**（提示词写 3 条只是请求，不是保证）。"""
    raw = '["a", "b", "c", "d", "e"]'
    assert parse_memories(raw) == ["a", "b", "c"]
    assert parse_memories(raw, limit=1) == ["a"]


def test_parse_filters_non_string_and_blank():
    """🔴 判据是"**认得的形状**收、认不得的丢"，⛔ 不是"非字符串一律丢"。

    🆕 v2 起 `{"content": ...}` 是**正式契约**（不再是"形状不符"）⇒ 它必须被收下；
    而 `{"text": ...}` / `{"内容": ...}` 那种仍然是破契约，照样丢。
    ⚠️ 这两个方向**必须同时钉**：只钉一半的话，"把 `_one_decision` 写成只认 str"
    或"写成对任何 dict 都取第一个值"都能混过去。
    """
    raw = ('["ok", 42, null, "  ", {"content": "no"}, {"text": "丢"}, '
           '{"content": "也收"}, "也ok"]')
    # ⚠️ `limit=10` 是必须的：默认上限是 3，那样这条会**因为截断**少一条，
    # 而断言失败的信息看起来像"过滤规则错了" —— 判据就指错了地方。
    assert parse_memories(raw, limit=10) == ["ok", "no", "也收", "也ok"]


def test_parse_empty_array_is_legal_and_silent(caplog):
    """`[]` 是**合法答案**（"这一轮没什么可记的"）⇒ 不许记 warning。
    ⚠️ 它与"解析失败"在返回值上同形（都是空列表），分辨率**只在日志上** ——
    所以这一条与下面那条必须成对，否则 warning 要么淹掉真异常、要么根本不存在。"""
    with caplog.at_level("WARNING"):
        assert parse_memories("[]") == []
    assert [r for r in caplog.records if "记忆抽取" in r.getMessage()] == []


@pytest.mark.parametrize("raw", ["", "   ", None, 123])
def test_parse_blank_or_nonstring_is_silent(raw, caplog):
    with caplog.at_level("WARNING"):
        assert parse_memories(raw) == []


@pytest.mark.parametrize("raw", [
    # ① 连方括号都没有
    "模型今天不想输出 JSON",
    # ② 有括号但没闭合（end < start）
    '["没闭合的数组"',
    # ③🔴 括号配对、**json.loads 才会炸**（尾逗号）—— 这一例是唯一走到"解析失败"
    #    那条 warning 的。⚠️ 没有它，那条警告分支**一行都没被跑过**，而用例看着
    #    仍然"覆盖了坏形状"（变异实测：把那条 warning 换成 `pass`，其余四例**全绿**）。
    '["a",]',
    # ④🔴 同上，另一种语法错（未加引号的裸词）
    "[非法集资类]",
    # ⑤ 合法 JSON 但不是数组 —— ⚠️ 它**走不到**"解析结果不是数组"那条警告（字符串里
    #    根本没有 `[`，在"找不到数组"那一步就返回了）。留着是当**负例**：
    #    它证明"不是数组"的输入不会漏过前两道闸门。
    '{"content": "这不是数组"}',
    # ⑥ 合法数组、元素全是**认不得的**字典 ⇒ 走"数组里没有可用的条目"那条。
    #    ⚠️ v2 起 `{"content": ...}` 是正式契约、**不再是坏形状**（见
    #    `test_parse_filters_non_string_and_blank`）⇒ 这一例必须换成一个真认不得的键。
    '[{"text": "形状不符的条目"}]',
])
def test_parse_bad_shapes_warn_and_return_empty(raw, caplog):
    """🔴 形状不符 ⇒ 空列表 + **一条 warning**。

    ⚠️ 这六例的返回值全都是 `[]` —— 正是 §6.1 那条「空与空同形」：
    没有 warning，「模型没按格式回」在库里和"这一轮没什么可记的"
    **完全一样**，谁都不会发现。⇒ 判据是**日志**，不是返回值。

    🔴 而且**三条不同成因的 warning 要各自有例子**（找不到数组 ①② / JSON 解析
    失败 ③④ / 数组里没有可用条目 ⑥）：它们写在三个不同的分支里，只覆盖其中之一
    的话，另外两条的变异**判不出来**（本用例的头两版就栽在这里 —— ③④ 是后补的，
    补之前那条"解析失败"的 warning 一行都没被跑过，而用例看着是绿的）。

    ℹ️ `memory_extract.py` 里还有**第四条** warning（"解析结果不是数组"），
    那一条**按构造不可达**、用例测不到，理由写在那个分支的注释里。
    """
    with caplog.at_level("WARNING"):
        assert parse_memories(raw) == []
    assert any("记忆抽取" in r.getMessage() for r in caplog.records), \
        f"形状不符却没留下任何 warning：{raw!r}"


# ═══════════════════════════════════════════════════════════
#  2. extract_memories（真 store）
# ═══════════════════════════════════════════════════════════

def _extract(items, *, q="问题", a="答案", tenant="t1", user="u1", conv="c1", **kw):
    """把 `_ask_model` 换成一个直接返回 `items` 的假货，其余全走真代码。

    🆕 v2：`_ask_model` 的**契约**是决策对象（`parse_decisions` 的产物）⇒ 这里把
    传进来的字符串统一包成 `{"content": …, "replaces": None}`（调用点照旧写字符串，
    短）。⚠️ 传 dict 时原样透传 —— 替换决策的用例要能直接给 `replaces`。
    🔴 这个包装**只在装置里**：⛔ 别把它搬进 `extract_memories` 当容错，
    那等于把 `_ask_model` 的返回形状重新变成"两种都行"。
    """
    items = [i if isinstance(i, dict) else {"content": i, "replaces": None} for i in items]

    async def _fake(_q, _a, **_kw):
        return items
    mx._ask_model, old = _fake, mx._ask_model
    try:
        return asyncio.run(extract_memories(
            q, a, tenant_id=tenant, username=user, conversation_id=conv, **kw))
    finally:
        mx._ask_model = old


def test_extract_writes_and_is_readable_back():
    from octoever.agent.memory_store import AgentMemoryStore

    assert _extract(["用户负责的案件类型是非法集资类"]) == 1
    rows = AgentMemoryStore("t1", "u1").list_for_user()
    assert [r["content"] for r in rows] == ["用户负责的案件类型是非法集资类"]
    assert rows[0]["source_conversation_ids"] == ["c1"]


def test_extract_enforces_cap_end_to_end():
    """从"模型给了 5 条"到"库里只有 3 条"整条链 —— 上限**不止在 parse 里**。"""
    from octoever.agent.memory_store import AgentMemoryStore

    assert _extract(["a", "b", "c", "d", "e"]) == MAX_MEMORIES_PER_TURN
    assert AgentMemoryStore("t1", "u1").count() == MAX_MEMORIES_PER_TURN


def test_extract_dedupes_against_existing_rows():
    """跨轮重复抽取：第二条同一句话**不算写进去**（返回 1 而不是 2）。"""
    from octoever.agent.memory_store import AgentMemoryStore

    assert _extract(["同一句话"]) == 1
    assert _extract(["同一句话", "另一句话"]) == 1
    assert AgentMemoryStore("t1", "u1").count() == 2


def test_extract_is_fail_quiet_when_model_raises(caplog):
    """§6.1：抽取失败**不冒泡**、不影响调用方，只留一条 warning。"""
    async def _boom(*_a, **_kw):
        raise RuntimeError("模型超时")
    mx._ask_model, old = _boom, mx._ask_model
    try:
        with caplog.at_level("WARNING"):
            assert asyncio.run(extract_memories(
                "q", "a", tenant_id="t1", username="u1", conversation_id="c1")) == 0
    finally:
        mx._ask_model = old
    assert any("记忆抽取失败" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("q,a", [("", "答案"), ("问题", ""), ("   ", "  ")])
def test_extract_skips_without_spending_tokens(q, a, monkeypatch):
    """空问或空答 ⇒ **连模型都不叫**（省一次 token，而不是"叫了再丢掉"）。"""
    called = []

    async def _spy(*_a, **_kw):
        called.append(1)
        return []
    monkeypatch.setattr(mx, "_ask_model", _spy)
    assert asyncio.run(extract_memories(
        q, a, tenant_id="t1", username="u1", conversation_id="c1")) == 0
    assert called == []


def test_extract_without_source_writes_nothing():
    """`conversation_id=""` ⇒ store 拒收（没有来源的记忆删不掉）⇒ 返回 0，
    **且不抛** —— 这是 §8 的隐私承诺在抽取路径上的表现。"""
    assert _extract(["一条"], conv="") == 0


def test_extract_turn_seq_defaults_to_unknown_zero():
    from octoever.agent.memory_store import AgentMemoryStore

    _extract(["一条"])
    assert AgentMemoryStore("t1", "u1").list_for_user()[0]["source_turn_seq"] == 0


# ═══════════════════════════════════════════════════════════
#  3. _build_extraction_llm（record_type / 不绑工具）
# ═══════════════════════════════════════════════════════════

def test_extraction_llm_uses_its_own_record_type(monkeypatch):
    """🔴 独立 `record_type` 是用户 2026-10-05 拍的板（§6.2）——
    记成 `agent` 的话，「智能调度花了多少」里就混进一块用户看不见的开销，
    而**事后无法从明细里分开**（只有 task_id/label，没有语义）。"""
    import octoever.cost.store as cs
    import octoever.llm.langchain_agent as la

    seen = {}

    def _fake_wrap(llm, **kw):
        seen.update(kw)
        return llm
    monkeypatch.setattr(la, "_build_llm", lambda **_kw: object())
    monkeypatch.setattr(cs, "wrap_llm", _fake_wrap)

    mx._build_extraction_llm("t1", "u1")

    assert seen.get("record_type") == cs.RECORD_TYPE_AGENT_MEMORY
    assert seen.get("record_type") != cs.RECORD_TYPE_AGENT
    assert seen.get("username") == "u1" and seen.get("tenant_id") == "t1"


def test_extraction_llm_registers_on_cost_page():
    """独立取值要**真的出现在成本页**（`RECORD_TYPES` 与中文名都得上）。"""
    import octoever.cost.store as cs

    assert cs.RECORD_TYPE_AGENT_MEMORY in cs.RECORD_TYPES
    assert cs.RECORD_TYPE_LABELS[cs.RECORD_TYPE_AGENT_MEMORY]


def test_extraction_llm_is_not_tool_bound(monkeypatch):
    """🔴 **不绑工具**：抽取是单发问答。给它工具 = 让它去查资料，
    而 §5.2 要防的恰恰是"记忆里混进不是用户说的东西"。"""
    import octoever.cost.store as cs
    import octoever.llm.langchain_agent as la

    class _Raw:
        def bind_tools(self, *_a, **_kw):
            raise AssertionError("抽取给模型绑了工具 —— 见 memory_extract 的红线")
    monkeypatch.setattr(la, "_build_llm", lambda **_kw: _Raw())
    monkeypatch.setattr(cs, "wrap_llm", lambda llm, **_kw: llm)

    mx._build_extraction_llm("t1", "u1")  # 不炸即通过


def test_ask_model_uses_async_exit(monkeypatch):
    """🔴 走 `ainvoke`。假货的同步 `invoke` 一调就炸 ⇒ 这条用例是它的唯一守卫。"""
    monkeypatch.setattr(mx, "_build_extraction_llm",
                        lambda _t, _u: _fake_llm(_resp('["一条"]')))
    got = asyncio.run(mx._ask_model("q", "a", tenant_id="t", username="u",
                                    candidates=[]))
    # 🆕 v2：返回值是**决策对象**（纯字符串是 v1 形状 ⇒ replaces 恒 None）
    assert got == [{"content": "一条", "replaces": None}]


def test_ask_model_reads_content_block_list(monkeypatch):
    """anthropic 系的 `content` 是**内容块列表** —— `_text_of` 不处理就是静默 0 条。"""
    monkeypatch.setattr(mx, "_build_extraction_llm", lambda _t, _u: _fake_llm(
        types.SimpleNamespace(content=[{"type": "text", "text": '["一条"]'}])))
    got = asyncio.run(mx._ask_model("q", "a", tenant_id="t", username="u",
                                    candidates=[]))
    assert got == [{"content": "一条", "replaces": None}]


# ═══════════════════════════════════════════════════════════
#  4. runner 的挂钩
# ═══════════════════════════════════════════════════════════

def _job(**over):
    """最小的鸭子 Job —— `_schedule_memory_extraction` 只碰这四个属性。"""
    base = dict(conv_store=object(), conversation_id="c1", question="q",
                request_id="r1", ctx=types.SimpleNamespace(tenant_id="t1", username="u1"))
    base.update(over)
    return types.SimpleNamespace(**base)


def _run_schedule(monkeypatch, job, out=None):
    """跑一次挂钩，返回"排出去的那个协程有没有被真的执行"。

    ⚠️ 把 `extract_memories` 换成**记账用的假协程**：这样用例既验了"排了"，
    也验了"排出去的**是抽取**、且参数接对了"，而完全不联网。
    """
    from octoever.agent import runner

    seen = {}

    async def _fake(question, answer, **kw):
        seen["args"] = (question, answer)
        seen.update(kw)
        return 0
    monkeypatch.setattr(mx, "extract_memories", _fake)
    # 挂钩内部是 `from .memory_extract import extract_memories` ⇒ 每次调用现取，
    # 所以替换模块属性就够（⛔ 不用去改 runner 的全局）。
    async def _drive():
        runner._schedule_memory_extraction(job, out if out is not None else {"answer": "A"})
        for _ in range(5):
            await asyncio.sleep(0)
    asyncio.run(_drive())
    return seen


def test_schedule_passes_question_answer_and_scope(monkeypatch):
    seen = _run_schedule(monkeypatch, _job())
    assert seen["args"] == ("q", "A")
    assert seen["tenant_id"] == "t1" and seen["username"] == "u1"
    assert seen["conversation_id"] == "c1"


@pytest.mark.parametrize("over", [
    {"conv_store": None},          # 没有会话 store（阶段 1 的降级路径）
    {"conversation_id": ""},       # 没有会话 id
])
def test_schedule_is_noop_without_a_target(monkeypatch, over):
    assert _run_schedule(monkeypatch, _job(**over)) == {}


def test_schedule_keeps_a_strong_reference():
    """🔴 **强引用**：`create_task` 的返回值不留引用会被 CPython 回收，
    而表现是**静默的** —— 抽取不发生、成本不记、界面全绿。
    ⚠️ 这一条只能是**结构判据**（GC 是概率性的，写成行为用例就是假绿）：
    判 `_schedule_memory_extraction` 的函数体里确实 `.add(task)` 了。"""
    tree = ast.parse(_RUNNER_SRC.read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "_schedule_memory_extraction")
    src = ast.unparse(fn)
    assert "_EXTRACTIONS.add(task)" in src, f"没有留强引用：\n{src}"
    assert "_EXTRACTIONS.discard" in src, "没有在完成时摘掉引用（会缓慢泄漏）"


def test_finish_after_answer_schedules_only_on_success():
    """🔴 挂钩必须在 `append_turn` **成功**那一支上（`else` 分支）。

    三种错法要分别判：漏挂钩、挂到函数第一行、挂到 `if not ok:` 的**真**分支。
    前两种的成因是"顺手写上面了"，第三种是"判反了"—— 而它们全都**静默**：
    轮次没落库也照抽，界面上没有任何异样。

    ⚠️ 判据是 **AST 结构**，⛔ 不是"函数体里出现过这个名字"—— 后者对
    「挪到第一行」这种错法**照样是绿的**（假绿陷阱第 25 条：断言匹配到了
    "同切片的邻居"而不是目标本身）。
    """
    tree = ast.parse(_RUNNER_SRC.read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "_finish_after_answer")
    calls = [n for n in ast.walk(fn)
             if isinstance(n, ast.Call)
             and getattr(n.func, "id", "") == "_schedule_memory_extraction"]
    assert len(calls) == 1, f"挂钩应当恰好出现一次，实际 {len(calls)} 次"

    # 唯一那个包住挂钩、且把它放在 **orelse**（else 分支）里的 If
    holder = next((n for n in ast.walk(fn) if isinstance(n, ast.If)
                   and any(calls[0] in list(ast.walk(s)) for s in n.orelse)), None)
    assert holder is not None, \
        "`_schedule_memory_extraction` 不在任何 `else` 分支里 —— 轮次没落库也会抽"
    assert isinstance(holder.test, ast.UnaryOp) and isinstance(holder.test.op, ast.Not), \
        f"包住挂钩的判据不是 `if not ok:`：{ast.unparse(holder.test)}"

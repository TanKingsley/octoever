"""批 9 · 上下文预算闸门 —— 用例与**每条判据配的红色变异**。

权威设计稿 `docs/archive/agent-context-budget-design.md`（§9 是装置表 V1~V10）。
跑变异：`python scripts/mutate.py tests/test_agent_context_budget.py`
（清单在**本文件末尾**的 `MUTATIONS` —— 数据挨着判据，不会漂）。

## 为什么本文件几乎全是**纯函数**用例

闸门的形状是"给一份 messages、还一份 messages"。做成端到端（起 app、跑 SSE）
只会让「到底剪了哪一条」淹没在一堆帧里，而本批要钉的恰恰是**剪了哪一条、结构有没有变**。
⚠️ 三处例外，都不是纯函数，各自在 docstring 里写了为什么：
`V4`（读源码 AST）、`V7`（守**既有**守卫）、`V8`（正则真值表 + AST）。

## 🔴 落地时核出的两处稿子订正（别照原稿读本文件）

1. **V6 与 §11 R1 原来互相矛盾**：§4.3 写「usage 拿不到 ⇒ 不裁」，
   而 R1 写「第一轮没有实测基准 ⇒ 用 1 字符 ≈ 1 token 的上界」。
   ⇒ 本文件按 **R1** 实现与判据：估算**永远可用**（字符 × 上界），
   usage 只提升精度。V6 钉的是「缺 usage ⇒ **不许把估算当成 0**」（那才是静默关闸）。
2. **V2 的状态里显式写了一个"上一轮实测"**：不这么写，它就会顺带依赖
   `_TPC_FALLBACK`，于是 V6 那条"当成 0"的变异会**同时**打红 V2 ——
   两条判据会绑在一起，谁也说不清是哪条在守。⇒ 给 V2 一个 `base_in`，
   让它的估算**只**走实测那一支。
"""

from __future__ import annotations

import ast
import pathlib

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from octoever.agent import loop
from octoever.utils import error_i18n

REPO = pathlib.Path(__file__).resolve().parents[1]
LOOP_PY = REPO / "src" / "octoever" / "agent" / "loop.py"


def _convo(*tool_payloads: str) -> list:
    """一问 + N 组**已配对好**的「模型要工具 → 工具返回」。

    结构刻意与真实上下文同形（`AIMessage.tool_calls` 与 `ToolMessage.tool_call_id`
    成对），否则 V2 那条结构判据就只是在测一个玩具列表。
    """
    out: list = [SystemMessage(content="S"), HumanMessage(content="问")]
    for i, payload in enumerate(tool_payloads):
        out.append(AIMessage(content=f"要第 {i} 个",
                             tool_calls=[{"id": f"c{i}", "name": f"t{i}", "args": {}}]))
        out.append(ToolMessage(content=payload, tool_call_id=f"c{i}", name=f"t{i}"))
    return out


def _calibrated_state(msgs: list, *, in_tokens: int) -> dict:
    """造一个「上一轮已经实测过」的状态（`chars` = 此刻的字符数 ↔ `in_tokens`）。"""
    st: dict = {"chars": 0, "omitted": 0}
    st["chars"] = loop._messages_chars(msgs)
    loop._calibrate_context(st, {"in": in_tokens})
    return st


# ── V1：没超 ⇒ 逐字节等价（默认态）────────────────────────────────────────


def test_V1_没超上限时逐字节等价():
    """没超 ⇒ **一次都不裁剪、一个字节都不动**（返回的还是同一个对象）。

    ⚠️ 这条是"逐字节等价"那类断言 ⇒ 它红了**未必**是本批的错：
    先看是不是别处改了 messages 的构造（设计稿 §9 那条纪律）。
    """
    msgs = _convo("甲" * 300, "乙" * 200)
    before = [m.content for m in msgs]
    st: dict = {"chars": 0, "omitted": 0}

    out = loop._apply_context_budget(msgs, st, limit=10 ** 9)

    assert out is msgs, "没超上限却重建了列表 —— 那会让下游拿到一份陌生的 messages"
    assert [m.content for m in out] == before
    assert st["omitted"] == 0


# ── V2：超了 ⇒ 只改最老那条 `ToolMessage` 的正文，条数不变 ────────────────────


def test_V2_超上限只改写最老那条且条数不变():
    """🔴 守的是设计稿 §1.2 那条结构约束：**只能改写，不能删**。

    `tool_call_id` / `name` 原样保留 ⇒ 每个 `tool_call.id` 仍**恰好**一条 `ToolMessage`。
    删一条的话 OpenAI 兼容接口直接 400；恢复路径也会对不上。
    """
    msgs = _convo("甲" * 300, "乙" * 200)
    # 🔴 显式给一个实测基准（理由见文件头订正 2）：这里的"超"必须**只**来自实测那一支。
    st = _calibrated_state(msgs, in_tokens=10 ** 6)

    out = loop._apply_context_budget(msgs, st, limit=10)

    assert len(out) == len(msgs) == 6, "裁剪动了条数 —— 结构约束当场破"
    assert [type(m) for m in out] == [type(m) for m in msgs]
    # 只有最老的那条（idx 3）被换掉，别的字节不变
    assert out[3].content == loop._OMIT_NOTE
    for idx, (a, b) in enumerate(zip(out, msgs)):
        if idx != 3:
            assert a.content == b.content, f"第 {idx} 条被顺手改了"
    # 配对仍然成立
    call_ids = [tc["id"] for m in out if isinstance(m, AIMessage)
                for tc in (m.tool_calls or [])]
    assert call_ids == ["c0", "c1"]
    for tid in call_ids:
        assert sum(1 for m in out
                   if isinstance(m, ToolMessage) and m.tool_call_id == tid) == 1
    assert out[3].tool_call_id == "c0" and out[3].name == "t0"
    assert st["omitted"] == 1


def test_V2b_第二次省略会推进到下一条():
    """🔴 跳过**已经是说明**的那条。

    不跳的话每一轮都会"省略"同一条，指针永远不往前走 ——
    **看着在裁剪，实际一条新的都没省**（这种"在做事但什么都没改变"的形状最难被发现）。
    """
    msgs = _convo("甲" * 300, "乙" * 200)

    once, ok1 = loop._omit_oldest_tool_result(msgs)
    twice, ok2 = loop._omit_oldest_tool_result(once)

    assert (ok1, ok2) == (True, True)
    assert once[3].content == loop._OMIT_NOTE
    assert twice[5].content == loop._OMIT_NOTE, "第二条**没**被省略 —— 指针卡住了"
    assert twice[3].content == loop._OMIT_NOTE


# ── V3：省略是**一句说明**，不是无声消失 ─────────────────────────────────


def test_V3_省略是一句能看见的说明():
    """🔴 设计稿 §5.2 红线 1：静默省略会让模型**以为**自己看过那段。

    ⚠️ 这条故意只判"那句话本身存在且不是空白"。它不去复述那句话的**文字** ——
    文案一改，断言就该跟着改吗？不：**这里守的是"有没有话"，不是"话怎么说"**
    （措辞归 §5.2，改措辞不该让任何判据变红）。
    """
    assert loop._OMIT_NOTE.strip(), "省略说明是空的 —— 那就等于无声删除"
    assert loop._OMIT_NOTE == loop._OMIT_NOTE.strip(), "说明带着首尾空白会被渲染得怪"


# ── V4：闸门在**唯一的**模型调用点之前（结构判据）──────────────────────────


def test_V4_闸门在唯一的模型调用点之前():
    """恢复路径与全新 run 走的是**同一个 `for` 循环** ⇒ 闸门天然被覆盖（设计稿 §6）。

    🔴 所以本条的判据是**结构**的，而不是跑一次恢复（那要造一份完整快照，
    代价全花在别的东西上，而真正要守的只有"有没有第二条路绕过去"）：
    ① `_stream_round` 全仓只有一个调用点；② `_apply_context_budget` 也只有一个；
    ③ 闸门那一句**排在线性顺序的前面**、且两者落在**同一个 `for` 节点**的跨度内。
    """
    tree = ast.parse(LOOP_PY.read_text(encoding="utf-8"))
    calls: dict[str, list[int]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            calls.setdefault(node.func.id, []).append(node.lineno)

    assert len(calls.get("_stream_round", [])) == 1, "模型调用点不止一个 —— 闸门会漏"
    assert len(calls.get("_apply_context_budget", [])) == 1, "闸门调用点不止一个"
    gate = calls["_apply_context_budget"][0]
    call = calls["_stream_round"][0]
    assert gate < call, "闸门排在模型调用**之后** —— 这一轮用的还是旧上下文"

    fors = [n for n in ast.walk(tree) if isinstance(n, ast.For)]
    holders = [f for f in fors
               if f.lineno <= gate and (f.end_lineno or 0) >= call]
    assert holders, "闸门与模型调用不在同一个 for 循环体里 —— 恢复路径会绕过去"
    inner = min(holders, key=lambda f: (f.end_lineno or 0) - f.lineno)
    assert inner.lineno <= gate, "闸门不在循环体内"


# ── V5：口径 = 上一轮实测 `in` + 增量，⛔ 不是纯字符 ──────────────────────


def test_V5_口径是上一轮实测加增量而不是纯字符():
    """🔴 样本是**构造出来的**（设计稿 §9 那条纪律）：真实数据里"字符少 token 多"不常见
    ⇒ ⛔ 别指望"真跑一次"覆盖它，也别把它删成一条"看起来冗余"的用例。

    ⚠️ **样本必须让"上一轮"与"这一轮"的字符数不同**，否则两条口径会算出同一个数：
    比值是 `in ÷ 字符`，那么"字符 × 比值"在有基准的那一轮恰好等于 `in`
    （这是它看着像对、实际只是巧合的地方）。⇒ 这里让上一轮**大得多**（10×），
    于是两条口径分道扬镳：

    | 口径 | 算式 | 结果 |
    |---|---|---|
    | 本口径（实测 + 增量，裁剪后钳在"上次 in"） | `1000 + max(0, chars − 10×chars) × 比值` | **1000** |
    | 纯字符（`chars × 比值`） | `chars × 比值` | **≈100** |

    上限取 500 ⇒ 本口径**必须裁**，纯字符口径一条都不裁 ⇒ 本条红。
    ⚠️ 钳在"上次 in"上（偏高）是**有意的**，方向安全：宁可多省略一条，不可漏省略。
    """
    msgs = _convo("甲" * 990)
    chars = loop._messages_chars(msgs)
    st: dict = {"chars": 0, "omitted": 0}
    # 上一轮：10×chars 个字符 ↔ provider 说 1000 token
    st["base_in"] = 1000
    st["base_chars"] = chars * 10
    st["tpc"] = 1000 / (chars * 10)

    loop._apply_context_budget(msgs, st, limit=500)

    # ⚠️ 这里**只**断言"裁了"，⛔ 不断言返回的是一个新对象 ——
    # 那是 V9 的判据。两条都断言身份的话，K10（就地改）会同时打红两条，
    # 而"哪条守什么"就没有答案了（实测过：V5 曾经因为这个而红在 K10 上）。
    assert st["omitted"] == 1, "按纯字符估的 ⇒ 漏裁（口径退化成猜）"


def test_V5b_第一轮没有实测基准时用保守上界():
    """设计稿 §11 R1：第一次调用没有基准 ⇒ `字符 × 1.0`（**上界**）。

    ⛔ 别为"更准"去猜一个 0.7 之类的系数：那会让第一轮**少估**，
    而少估的方向是"该裁没裁" —— 与"默默关掉闸门"同形。
    """
    msgs = _convo("甲" * 990)
    chars = loop._messages_chars(msgs)

    assert loop._estimate_input_tokens(msgs, {"chars": 0, "omitted": 0}) == chars


# ── V6：usage 缺失 ⇒ **不静默关闸**，也不谎报裁过 ─────────────────────────


def test_V6_usage_缺失时不静默关闸也不谎报裁过():
    """`stream_usage` 失效 / provider 不发 usage ⇒ `in` **永远**拿不到。

    两条都要成立：
    ① `_calibrate_context` 是**纯 no-op**（沿用上一轮的比值与基准，⛔ 别清空、别塞 0）；
    ② 估算**照常发生** —— ⛔ **不许**因为缺 usage 就把估算当成 0。
       "当成 0"的后果是闸门**永远不触发**，而它与"有人把它关掉了"在行为上完全一样。
    """
    msgs = _convo("甲" * 300)
    st: dict = {"chars": 0, "omitted": 0}

    loop._calibrate_context(st, {})          # usage 缺失
    assert "base_in" not in st and st.get("tpc") is None, "缺 usage 却写了基准"

    assert loop._estimate_input_tokens(msgs, st) > 0, "估算被当成了 0 ⇒ 闸门静默关闭"

    # 没超 ⇒ 没裁 ⇒ **也没记成裁过**
    out = loop._apply_context_budget(msgs, st, limit=10 ** 9)
    assert out is msgs and st["omitted"] == 0


def test_V6b_没有可省略的时候如实说没裁():
    """一份**只有工具结果之外的东西**的上下文：超了也没得省。

    那是 L3 / L4 的地界（本批不做，设计稿 §12 岔路口 ③）——
    🔴 本档唯一要守的是**如实**：没裁就是没裁，⛔ 别把"想裁但没得裁"算进 `omitted`
    （那会让 `omitted > 0` 这句"这次是在被裁剪过的上下文上答的"变成假话）。
    """
    msgs = [SystemMessage(content="S" * 500), HumanMessage(content="问" * 500)]
    st = _calibrated_state(msgs, in_tokens=10 ** 6)

    out = loop._apply_context_budget(msgs, st, limit=10)

    assert out is msgs and st["omitted"] == 0


# ── V7：**既有**守卫的回归护栏（L2 落地时核出"无事可做"）─────────────────


def test_V7_熔断名单只念没念过的那一遍():
    """🔴 本批**一行代码都没改**这条 —— 落地时核出稿子 §2.5 的前提是错的
    （设计稿 §5.3 的订正）：`_note_disabled_tools` **早就有** `bstate.noted` 这道闸。

    ⇒ 它从"钉一个新实现"变成"**钉住这条既有守卫**"：⛔ 防止以后有人把它拆掉
    而无人察觉。不重复追加的理由是硬的 —— `_Paused` 恢复会把同一轮**重放一遍**，
    每念一次 `messages[0]` 就长一截，而 system 里出现两份"这个工具已停用"
    只会让模型更卖力地去绕开它。
    ⚠️ **流程那一半**（`_drive_flow` 不重复注入上一步）**不在这里**：
    它已由 `tests/test_agent_flows.py` 的"驱动点可重入"那条守着 —— ⛔ 别在两处各写一份
    （两份判据的措辞会漂，而漂了之后哪一份是权威就没有答案了）。
    """
    msgs: list = [SystemMessage(content="S"), HumanMessage(content="问")]
    bs = loop._ToolBreaker()
    bs.disabled.append("sql_query")

    loop._note_disabled_tools(msgs, bs)
    once = msgs[0].content
    assert "sql_query" in once

    loop._note_disabled_tools(msgs, bs)          # 同一份状态再念一遍（= 恢复重放）
    assert msgs[0].content == once, "同一批停用被念了第二遍 —— messages[0] 白长一截"
    assert len(msgs) == 2, "往 messages 里插了消息 —— 结构约束当场破"


# ── V8：超限 400 ⇒ **降级**，而不是退回 `break` ───────────────────────────


def test_V8_超限报错的判据与降级分支():
    """🔴 它是**兜底**不是主路径：事前估算（`_apply_context_budget`）漏了才轮到它。

    ① **判据只有一条**：`utils/error_i18n.py::CONTEXT_LENGTH_PATTERN` ——
       它**同时**是文案规则（`ERROR_PATTERNS` 里那一条）。⛔ 别在 agent 这条链上
       再抄一份正则：两份一定会漂，而漂的形态是"翻译说是超限、分支却按通用失败处理"，
       两边都不报错，只有人对着界面看才露馅。
    ② **那一支是降级**（写出已生成的部分 + 一句人话），不是退回原来的
       `unfinished = f"模型调用失败：<一串英文>"` + 空答案。判据用 AST：
       那个 `if` 的分支体里必须有 `break` **和**对 `unfinished`/`answer` 的赋值。
    """
    # ① 判据本身
    assert error_i18n.is_context_length_error(
        "Error code: 400 - This model's maximum context length is 65536 tokens")
    assert error_i18n.is_context_length_error("Token limit exceeded")   # 大小写不敏感
    assert not error_i18n.is_context_length_error("Connection error")
    assert not error_i18n.is_context_length_error(None)
    assert any(p == error_i18n.CONTEXT_LENGTH_PATTERN
               for p, _msg in error_i18n.ERROR_PATTERNS), \
        "文案规则与分支判据不是同一条 —— 一份会漂"

    # ② 那一支的形状
    tree = ast.parse(LOOP_PY.read_text(encoding="utf-8"))
    branch = None
    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        if any(isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
               and c.func.id == "is_context_length_error"
               for c in ast.walk(node.test)):
            branch = node
            break
    assert branch is not None, "循环里找不到「认超限」的那个分支"

    names = {n.id for n in ast.walk(branch) if isinstance(n, ast.Name)}
    assert "unfinished" in names, "降级分支没说清发生了什么（用户会看到一串英文）"
    assert "answer" in names, "降级分支丢掉了已生成的部分"
    assert any(isinstance(n, ast.Break) for n in ast.walk(branch)), \
        "降级分支没有退出循环"


# ── V9：省略返回**新列表**（否则快照会留下模型没看过的东西）───────────────


def test_V9_省略返回新列表而不是改副本():
    """🔴 `messages` 就是"模型看到的那份"，而**快照存的是它**（设计稿 §6）。

    只给 `llm` 传一份改过的副本、`messages` 原样不动 ⇒ 快照里留着模型
    **从没看到过**的内容。复盘时两边对不上，而表现形式是"同一个问题两次回答不一样"
    —— 复盘者会去怀疑技能与模型，真凶却是这里。
    """
    msgs = _convo("甲" * 300)
    original = msgs[3].content

    out, ok = loop._omit_oldest_tool_result(msgs)

    assert ok is True
    assert out is not msgs, "改的是副本 —— 快照会留下模型没看过的那一份"
    assert msgs[3].content == original, "原列表被就地改了（应该换一份新的）"
    assert out[3].content == loop._OMIT_NOTE
    assert out[3].tool_call_id == msgs[3].tool_call_id


# ═══════════════════════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_agent_context_budget.py`）
#  🔴 每条判据配**自己**的那一条：判据红了才算这条变异有效。
#  ⚠️ `mutate.py` 机械要求 `count(旧串) == 1` —— 所以下面的串都带足了上下文。
# ═══════════════════════════════════════════════════════════════════════════

MUTATION_TARGET = "src/octoever/agent/loop.py"

MUTATIONS = [
    # V1：把"没超就原样返回"拆掉（无条件走处置）⇒ 没超也会被裁。
    ("K1 没超也裁（默认态不再是逐字节等价）",
     '    if est <= limit:\n        return messages\n',
     '    if est <= limit and False:\n        return messages\n'),

    # V2：删掉那条最老的 `ToolMessage` 而不是改写它 ⇒ 条数与配对同时破。
    ("K2 把「改写」改成「删除」（打穿 tool_call/ToolMessage 配对）",
     '            out = list(messages)\n'
     '            out[idx] = ToolMessage(content=_OMIT_NOTE,\n'
     '                                   tool_call_id=m.tool_call_id,\n'
     '                                   name=getattr(m, "name", "") or "")\n'
     '            return out, True\n',
     '            out = [x for j, x in enumerate(messages) if j != idx]\n'
     '            return out, True\n'),

    # V2b：去掉"跳过已经是说明的那条" ⇒ 指针卡住，每轮都省同一条。
    ("K3 不跳过已省略的那条（指针永远不往前走）",
     '        if isinstance(m, ToolMessage) and _text_of(m) != _OMIT_NOTE:\n',
     '        if isinstance(m, ToolMessage):\n'),

    # V3：省略说明变成空串 ⇒ 无声删除。
    ('K4 省略说明改成空串（无声消失）',
     '_OMIT_NOTE = "（更早的工具结果已因上下文预算省略）"',
     '_OMIT_NOTE = ""'),

    # V4：闸门挪到模型调用**之后**（⚠️ 插入点必须仍在 `try:` 体**内部**：
    # 退到 16 空格会插在 `try` 与它的 `except` 中间 ⇒ SyntaxError ⇒
    # 装置会因为"文件都读不了"而报红，那是**另一种**假绿）。
    # ⚠️ 这里**不能**写 `MUTATION_TARGET`：`mutate.py` 用 `ast.literal_eval` 读这份清单，
    # 而它认不出"引用另一个模块级名字"——报错长这样 `malformed node ... <ast.Name object>`。
    ("K5 闸门挪到模型调用之后（这一轮没被覆盖）", "src/octoever/agent/loop.py", [
        ('                messages = _apply_context_budget(messages, cx_budget,\n'
         '                                                 limit=context_input_max)\n',
         ''),
        ('                    acc = await _stream_round(llm, messages, '
         '_mk_delta_cb(i, emit, state))\n',
         '                    acc = await _stream_round(llm, messages, '
         '_mk_delta_cb(i, emit, state))\n'
         '                    messages = _apply_context_budget(messages, cx_budget, '
         'limit=context_input_max)\n'),
    ]),

    # V5：丢掉"上一轮实测的基准"那一支 ⇒ 退化成 `字符 × 比值`（就是猜）。
    # ⚠️ 曾经的写法是改 `tpc = ... or _TPC_FALLBACK`，它**打不红** ——
    # 有实测的那一轮 `state["tpc"]` 本来就是真值，`or` 右边根本轮不到（实测出来的）。
    ("K6 估算不再用上一轮实测的基准（退化成纯字符）",
     '    if isinstance(base_in, int) and base_in > 0:\n',
     '    if False:\n'),

    # V6：缺 usage 时把估算当成 0 ⇒ 闸门**静默关闭**。
    # ⚠️ 它**同时**打红 V5b（两条判据都建立在"估算不许为 0"上）—— 这是实话，不是缺陷；
    # V5b 自己那条独立变异是 K11。
    ("K7 缺 usage 时把估算当成 0（闸门静默关闭）",
     '    tpc = float(state.get("tpc") or _TPC_FALLBACK)\n',
     '    tpc = float(state.get("tpc") or 0.0)\n'),

    # V5b：保守上界不再保守（第一轮少估 ⇒ 该裁没裁）。
    ("K11 第一轮的保守上界被调小（第一轮少估）",
     '_TPC_FALLBACK = 1.0',
     '_TPC_FALLBACK = 0.5'),

    # V6b：没得省也算成"省过" ⇒ `omitted > 0` 那句复盘结论变成假话。
    ("K12 没得省也记成省过（复盘结论变假）",
     '    if not omitted:\n'
     '        # 没有可省略的了 —— 那是 L3 / L4 的地界（本批不做，设计稿 §12 岔路口 ③）。\n'
     '        # ⚠️ **如实**：没裁就是没裁，⛔ 别把一次"想裁但没得裁"算进 `omitted`。\n'
     '        logger.warning(f"[agent] 上下文估算 {est} > 上限 {limit}，但没有可省略的工具结果")\n'
     '        return messages\n',
     '    if not omitted:\n'
     '        logger.warning(f"[agent] 上下文估算 {est} > 上限 {limit}，但没有可省略的工具结果")\n'
     '        state["omitted"] = int(state.get("omitted") or 0) + 1\n'
     '        return messages\n'),

    # V7：拆掉那道**既有**守卫（`bstate.noted`）。
    ("K8 熔断名单每轮重念一遍（拆掉既有守卫）",
     '    if bstate.noted >= len(bstate.disabled):\n        return\n',
     ''),

    # V8：判据恒假 ⇒ 退回"模型调用失败"那条通用失败。
    ("K9 不再识别上下文超限（退回通用失败）",
     '                    if is_context_length_error(e):\n',
     '                    if False:\n'),

    # V9：改副本而不是返回新列表 ⇒ 快照留下模型没看过的那一份。
    ("K10 省略改成就地改（快照与模型看到的不一致）",
     '            out = list(messages)\n'
     '            out[idx] = ToolMessage(content=_OMIT_NOTE,\n'
     '                                   tool_call_id=m.tool_call_id,\n'
     '                                   name=getattr(m, "name", "") or "")\n'
     '            return out, True\n',
     '            messages[idx] = ToolMessage(content=_OMIT_NOTE,\n'
     '                                        tool_call_id=m.tool_call_id,\n'
     '                                        name=getattr(m, "name", "") or "")\n'
     '            return messages, True\n'),
]

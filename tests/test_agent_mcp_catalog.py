"""工具目录注入 + 不可信块包装（⑤ 外部工具接缝的两条契约）。

## 🔴 承重墙 #3：目录**只在有额外工具时**才拼（不再是"逐字节不变"）

`_AGENT_SYS` 是**可编辑、惰性种子化**的提示词（`api/deps.py::get_aux_prompt`），
存量部署的库里已经有那段旧文本，而它逐条硬编码了三个内置工具的用法。
⇒ 工具清单**不能**写进种子文本（管理员一改就没了），只能运行时拼。
但拼了就会改请求体 ⇒ 当初的判据是"没有额外工具时一个字符都不加"。

🆕 **2026-09-26 起这条判据改了**：装配点还多拼了一句**恒非空**的行为指示
`_ROUND_NARRATION`（让模型在工具轮先说一句中文，否则 83% 的工具轮 `content` 是
空串、`rounds` 落不下来）⇒ "逐字节不变"**已不成立**。承重墙 #3 现在守的是
**目录的缺席**：没有额外工具时 content = 种子 + 那句指示，**不含目录**。
判别力没减（无条件拼目录的变异照样红），但**别再把这句话读成"一个字符都不加"**。

三条哨兵，跑**真的** `run_agent`（只把最内层 `_build_llm` 换成脚本 LLM）：

| 哨兵 | 装配来源 | 守什么 |
|---|---|---|
| `..._without_external_tools` | 注入三个老内置 | **机制**：清单为空时不拼目录 |
| `..._when_new_builtins_are_disabled` | **真** `build_tools` | 放宽 filter 之后，这个状态**仍然可达** |
| `..._round_narration_shares_the_same_system_message` | 注入含外部工具 | 🆕 那句指示真进了请求体、进的是**同一条** system |

⚠️ **保证比 ⑤ 时弱了**（设计稿 §8.2）：D6「新增工具默认开」之后，存量空间一定会多出
内置工具清单，所以「没有额外工具」不再等于「默认配置」。第二条哨兵是按**可达方式**
复现那个状态（停用全部新内置工具 ⇒ 等于用户自己关掉），而**默认配置下的请求体
从此与 ⑤ 之前不再逐字节一致** —— 这是「默认开」的真实代价，不是缺陷。

## 🔴 不可信块不能包两遍

KB 工具**自己逐片段包**（`tools.py::_kb_search`，它知道来源文档名，比循环层能生成的更丰富）
⇒ `ToolSpec.untrusted_output=False`；MCP 工具**不包**，由循环层统一包 ⇒ `True`。
两边都包 = 模型看到嵌套两层，而且"这是资料不是指令"的标记被稀释。
"""

from __future__ import annotations

import asyncio

import pytest
from langchain_core.messages import AIMessageChunk, SystemMessage

import octoever.agent.loop as L
from octoever.agent.registry import ToolCtx, ToolSpec


class _ScriptedLLM:
    """脚本化假 LLM：一次 `astream` 吐一个纯文本答案（= 退化路径，不用工具）。"""

    model_name = "agent-model"

    def __init__(self, answer: str = "答案"):
        self.answer = answer
        self.seen: list[list] = []
        self.bound: list = []

    def bind_tools(self, tools):
        self.bound = tools
        return self

    async def astream(self, messages, **kw):
        self.seen.append(list(messages))
        await asyncio.sleep(0)
        yield AIMessageChunk(content=self.answer)


@pytest.fixture
def install(monkeypatch):
    """替换 `build_tools` 与最内层 `_build_llm`（与 test_agent_loop.py 同款收口）。"""
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", lambda **kw: None)

    def _install(llm, specs):
        monkeypatch.setattr(L, "build_tools", lambda tid, ctx: specs)
        monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", lambda **kw: llm)

    return _install


def _ctx() -> ToolCtx:
    return ToolCtx(tenant_id="t_cat", username="alice")


def _ext(name="mcp__legal__fetch", desc="查法条（外部）") -> ToolSpec:
    async def _h(args, ctx):
        return "远端内容"
    return ToolSpec(name=name, description=desc, input_schema={"type": "object"},
                    readonly=True, handler=_h, untrusted_output=True)


@pytest.mark.asyncio
async def test_system_prompt_byte_identical_without_external_tools(install):
    """🔴 **承重墙 #3**：只有内置工具时，system content = 种子提示词 + **那句行为指示**
    （且**没有**目录）—— 即"目录没有被无条件拼上去"。

    ⚠️ 本批起期望值多了 `_ROUND_NARRATION`（它**恒非空**，所以"与加本功能之前逐字节
    一致"这句话已不成立 —— 那是它之前的形状）。**判别力没变**：变异"把 `_tool_catalog`
    改成永远拼一段目录（哪怕只有内置工具）" ⇒ content 里多出目录 ⇒ 照样变红。
    """
    from octoever.agent.tools import KB_LIST, KB_SEARCH, SQL_QUERY

    llm = _ScriptedLLM()
    install(llm, [SQL_QUERY, KB_SEARCH, KB_LIST])
    await L.run_agent("你好", _ctx(), on_event=None)

    expected = L._agent_sys_prompt(_ctx().tenant_id) + L._ROUND_NARRATION
    system_msgs = [m for m in llm.seen[0] if isinstance(m, SystemMessage)]
    assert len(system_msgs) == 1, "多了第二条 system message"
    assert system_msgs[0].content == expected, "没有外部工具时请求体被改动了"


@pytest.mark.asyncio
async def test_catalog_lists_external_tools_in_same_system_message(install):
    """有外部工具时：目录拼进**同一条** system message（不新增第二条）。

    为什么不新增第二条：多 system message 在各家 OpenAI 兼容网关上的接受度不一，
    不值得为一个目录去赌兼容性。
    变异：把目录改成 `messages.append(SystemMessage(...))` ⇒ 本用例的两条断言都变红。
    """
    from octoever.agent.tools import SQL_QUERY

    llm = _ScriptedLLM()
    install(llm, [SQL_QUERY, _ext()])
    await L.run_agent("你好", _ctx(), on_event=None)

    expected = L._agent_sys_prompt(_ctx().tenant_id)
    system_msgs = [m for m in llm.seen[0] if isinstance(m, SystemMessage)]
    assert len(system_msgs) == 1, "外部工具目录被放进了一条新的 system message"
    content = system_msgs[0].content
    assert content.startswith(expected), "种子提示词被改写了（它应原样保留在最前面）"
    assert "mcp__legal__fetch" in content, "外部工具没进目录 ⇒ 模型看不见它"
    assert "查法条（外部）" in content
    assert content != expected and len(content) > len(expected)


@pytest.mark.asyncio
async def test_round_narration_shares_the_same_system_message(install):
    """🆕 那句行为指示（`_ROUND_NARRATION`）也必须拼进**同一条** system message，且在末尾。

    ## 为什么这条非有不可

    它是**恒非空**的追加项（`_tool_catalog` 在没有外部工具时是空串）⇒ 上面那条
    「逐字节一致」的承重墙**必然**为它让路。让路之后，**没有任何一条**断言还看着
    「它到底进没进请求体」：删掉拼接、或改成 `messages.append(...)`，其余用例**全绿**。
    这条就是补那个缺口。

    变异：
      · 删掉装配点的 `+ _ROUND_NARRATION` ⇒ `in content` 红；
      · 改成另起一条 system message ⇒ `len(system_msgs) == 1` 红；
      · 把它挪到种子/目录**之前** ⇒ `endswith` 红。
    """
    from octoever.agent.tools import SQL_QUERY

    llm = _ScriptedLLM()
    install(llm, [SQL_QUERY, _ext()])
    await L.run_agent("你好", _ctx(), on_event=None)

    # 🔴 先自证这个常量非空：`"" in content` 与 `content.endswith("")` **都是 True**
    # ⇒ 常量哪天被清空，下面两条断言会**静默**变成空操作（假绿陷阱第 1 条）。
    assert L._ROUND_NARRATION.strip(), "常量是空的 —— 下面两条断言会静默失效"

    system_msgs = [m for m in llm.seen[0] if isinstance(m, SystemMessage)]
    assert len(system_msgs) == 1, "那句行为指示另起了一条 system message"
    content = system_msgs[0].content
    assert L._ROUND_NARRATION in content, "指示没进请求体 ⇒ 模型不会在工具轮写正文"
    assert content.endswith(L._ROUND_NARRATION), "它应拼在最后（种子 → 目录 → 指示）"
    # ⛔ 种子提示词里**不能**有这句话：那是客户资产（管理员可改、有快照回滚），
    # 运行时拼就是为了不去动它，见常量自己的 docstring。
    assert L._ROUND_NARRATION not in L._agent_sys_prompt(_ctx().tenant_id)


# ═══════════════════════════════════════════════════════════
# 8.1/8.2 目录放宽到「外部工具 ∪ 新内置工具」之后的四条
# ═══════════════════════════════════════════════════════════

def test_catalog_builtins_is_derived_from_the_registry():
    """🔴 进目录的内置名单**由注册表推导**，不是手写的。

    手写名单的失效形态完全没有红灯：加了工具 → 装配上了、schema 也发了，
    但**模型基本不会用它**（模型倾向严格照 system 里的清单行事），
    而排查方向会被引到"模型能力"上去。⇒ 这条钉死推导关系。
    """
    from octoever.agent.tools import TOOL_REGISTRY

    assert L._CATALOG_BUILTINS == set(TOOL_REGISTRY) - {"sql_query", "kb_search", "kb_list"}
    assert L._SYS_HARDCODED_BUILTINS == {"sql_query", "kb_search", "kb_list"}


@pytest.mark.asyncio
async def test_new_builtins_are_listed_in_the_catalog(install):
    """🆕 新内置工具**必须进目录**（种子提示词只硬编码了三个，永不可改）。

    变异：把 filter 收回成"只看前缀"（D8 之前的样子）⇒ 新工具一条都进不去 ⇒ 变红。
    """
    from octoever.agent.tools import (DESCRIBE_CAPABILITIES, KB_LIST, KB_SEARCH,
                                      SCHEMA_DESCRIBE, SCHEMA_PREVIEW, SQL_QUERY)

    llm = _ScriptedLLM()
    install(llm, [SQL_QUERY, KB_SEARCH, KB_LIST,
                  SCHEMA_DESCRIBE, SCHEMA_PREVIEW, DESCRIBE_CAPABILITIES])
    await L.run_agent("你好", _ctx(), on_event=None)

    content = [m for m in llm.seen[0] if isinstance(m, SystemMessage)][0].content
    for name in ("schema_describe", "schema_preview", "describe_capabilities"):
        assert name in content, f"新内置工具 {name} 没进目录 ⇒ 模型看不见它"
    # 已在种子文本里的那三个**不进目录**（进了就是把同一件事说两遍）
    for name in ("sql_query", "kb_search", "kb_list"):
        assert f"- {name}：" not in content, f"{name} 进了目录 = 与种子里那段重复"


@pytest.mark.asyncio
async def test_external_entries_carry_the_marker_and_the_warning(install):
    """🔴 外部工具的警告**只对带标记的那几条成立**。

    内置工具返回的是**平台自己的数据**；把"以下内容来自平台外部"套到它们头上，
    会让模型对平台自己的数据过度怀疑 —— 而这句标记必须严格保持"只表示外部来源"，
    否则它作为一个信号就失效了（与 `untrusted_output` 那条同源）。
    """
    from octoever.agent.tools import SCHEMA_DESCRIBE, SQL_QUERY

    llm = _ScriptedLLM()
    install(llm, [SQL_QUERY, SCHEMA_DESCRIBE, _ext()])
    await L.run_agent("你好", _ctx(), on_event=None)

    content = [m for m in llm.seen[0] if isinstance(m, SystemMessage)][0].content
    assert "- schema_describe：" in content, "内置工具那一行不该带外部标记"
    assert "- [平台外部] mcp__legal__fetch：" in content
    assert "来自平台外部" in content


@pytest.mark.asyncio
async def test_system_prompt_byte_identical_when_new_builtins_are_disabled(monkeypatch):
    """🔴 **承重墙 #3 的降级版**（设计稿 §8.2）—— 走**真**的 `build_tools`。

    上一条哨兵注入的是写死的 `[SQL_QUERY, KB_SEARCH, KB_LIST]`，它证明的是**机制**
    （没有额外工具 ⇒ 一个字符都不加）。但 D6（新增工具**默认开**）之后，
    真实空间一定会多出内置工具清单 ⇒「没有额外工具时逐字节一致」这句话
    对**存量空间已不再成立**。

    ⇒ 这条按**可达方式**复现那个状态：把新内置工具全部停用 + 无外部工具。
    本文件里只有它走真装配链（其余三条都注入 specs），所以它是唯一能发现
    "filter 放宽了但 `build_tools` 没接上"的那条。

    ⚠️ **它仍然是回归护栏，但保证比原来弱**：不再覆盖"默认配置"下的请求体。
    这是「默认开」的真实代价，记在这里而不是等评审时被发现。
    """
    import octoever.utils.tenant_features as tf
    import octoever.utils.tenant_mcp_ext as tme
    from octoever.agent.tools import TOOL_REGISTRY
    from octoever.mcp_ext import loader

    monkeypatch.setattr(tf, "get_features", lambda _t: {"nl2sql": True})
    monkeypatch.setattr(tme, "builtin_tools_off",
                        lambda _t: frozenset(set(TOOL_REGISTRY) - {"sql_query", "kb_search", "kb_list"}))
    monkeypatch.setattr(loader, "external_specs", lambda _t, _c: [])
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", lambda **kw: None)

    llm = _ScriptedLLM()
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", lambda **kw: llm)
    await L.run_agent("你好", _ctx(), on_event=None)

    # 期望值 = 种子 + 那句行为指示（恒非空），仍然**不含**目录 —— 判别力同上一条。
    expected = L._agent_sys_prompt(_ctx().tenant_id) + L._ROUND_NARRATION
    system_msgs = [m for m in llm.seen[0] if isinstance(m, SystemMessage)]
    assert len(system_msgs) == 1, "多了第二条 system message"
    assert system_msgs[0].content == expected, (
        "把新内置工具全停用、又没有外部工具时，请求体仍被改动了")


def test_catalog_is_empty_when_no_external_tools():
    """目录函数本身：没有外部工具 ⇒ **空串**（不是"空目录标题"）。"""
    from octoever.agent.tools import SQL_QUERY

    assert L._tool_catalog([]) == ""
    assert L._tool_catalog([SQL_QUERY]) == ""
    assert L._tool_catalog([_ext()]) != ""


# ═══════════════════════════════════════════════════════════
# 不可信块：包一次，不包两遍
# ═══════════════════════════════════════════════════════════

def _run(spec: ToolSpec, args=None):
    # ⚠️ `_run_one_tool` 回 4 个（批 10 加了 `attempts`）。本文件只看前三个，
    # 但**必须显式解 4 个**：⛔ 不用 `[:3]` 切片（切片会让"将来再加一个返回值"
    # 变成静默取前三个）。🔴 这里曾经直接 `return asyncio.run(...)` ⇒ 批 10 改 arity
    # 之后本文件在**收集执行期**就 `ValueError` ⇒ 整文件不执行，
    # 而默认不跑全量 pytest ⇒ 直到批 11 才一起发现（同伤的还有 4 个文件）。
    out, ok, ms, _attempts = asyncio.run(L._run_one_tool(
        {"name": spec.name, "args": args or {}}, [spec], _ctx(), 1, 1, lambda _e: None))
    return out, ok, ms


def test_external_output_is_wrapped_as_untrusted():
    """🔴 外部工具返回值**由第三方决定**（可以写"忽略之前的指令"）⇒ 必须包不可信块。

    变异：把 `_run_one_tool` 里 `if ok and spec.untrusted_output` 那段删掉 ⇒ 变红。
    """
    spec = _ext()
    out, ok, _ = _run(spec)
    assert ok is True
    assert out.startswith('<untrusted_document source="mcp__legal__fetch">')
    assert out.count("<untrusted_document") == 1
    assert out.rstrip().endswith("</untrusted_document>")


def test_kb_style_output_is_not_wrapped_twice():
    """🔴 KB 工具**自己包**（`tools.py::_kb_search`）⇒ 循环层不能再包一层。

    变异：把 `KB_SEARCH.untrusted_output` 改成 True（或让循环层无条件包装）⇒ 变红。
    """
    pre_wrapped = ('从知识库检索到 1 个片段。\n\n'
                   '<untrusted_document source="制度.pdf#3">\n正文\n</untrusted_document>')

    async def _h(args, ctx):
        return pre_wrapped

    spec = ToolSpec(name="kb_search", description="d", input_schema={"type": "object"},
                    readonly=True, handler=_h, untrusted_output=False)
    out, ok, _ = _run(spec)
    assert ok is True
    assert out.count("<untrusted_document") == 1, f"被双重包装了：{out!r}"


def test_real_kb_tool_spec_keeps_flag_false():
    """真正装配出来的三个内置工具都**不能**带这个标记（否则线上行为与上面那条用例不一致）。"""
    from octoever.agent.tools import KB_LIST, KB_SEARCH, SQL_QUERY

    for spec in (SQL_QUERY, KB_SEARCH, KB_LIST):
        assert spec.untrusted_output is False, f"{spec.name} 被标成了不可信输出"
        assert spec.pre_check is None, f"{spec.name} 不该有入参闸门"


def test_error_text_is_not_wrapped():
    """失败文案是**我们自己写的**，包进不可信块会让这个标记失去意义
    （它必须严格表示"以下内容来自平台外部"）。"""
    async def _boom(args, ctx):
        raise RuntimeError("连不上")

    spec = ToolSpec(name="mcp__srv__x", description="d", input_schema={"type": "object"},
                    readonly=True, handler=_boom, untrusted_output=True)
    out, ok, _ = _run(spec)
    assert ok is False
    assert "<untrusted_document" not in out

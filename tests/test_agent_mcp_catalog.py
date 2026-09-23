"""工具目录注入 + 不可信块包装（⑤ 外部工具接缝的两条契约）。

## 🔴 承重墙 #3：没有外部工具时，请求体**逐字节不变**

`_AGENT_SYS` 是**可编辑、惰性种子化**的提示词（`api/deps.py::get_aux_prompt`），
存量部署的库里已经有那段旧文本，而它逐条硬编码了三个内置工具的用法。
⇒ 外部工具的清单**不能**写进种子文本（管理员一改就没了），只能运行时拼。
但拼了就会改请求体 ⇒ 必须做到"没有外部工具时一个字符都不加"。

`test_system_prompt_byte_identical_without_external_tools` 是这条的哨兵：
它跑**真的** `run_agent`（只把最内层 `_build_llm` 换成脚本 LLM），
断言模型收到的 system content 与 `_agent_sys_prompt()` 的返回值**完全相等**。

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
    """🔴 **承重墙 #3**：只有内置工具时，system content 与加本功能之前**逐字节一致**。

    变异：把 `_tool_catalog` 改成"永远拼一段目录"（哪怕只有内置工具）⇒ 变红。
    """
    from octoever.agent.tools import KB_LIST, KB_SEARCH, SQL_QUERY

    llm = _ScriptedLLM()
    install(llm, [SQL_QUERY, KB_SEARCH, KB_LIST])
    await L.run_agent("你好", _ctx(), on_event=None)

    expected = L._agent_sys_prompt(_ctx().tenant_id)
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
    return asyncio.run(L._run_one_tool(
        {"name": spec.name, "args": args or {}}, [spec], _ctx(), 1, 1, lambda _e: None))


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

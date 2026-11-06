"""叙述阶段的**有界**知识库检索（第一档）：白名单 / 有界 / 失败软 / 开关缺键=关。

设计：`src/octoever/report/enrich.py` 模块 docstring。

判据：
1. 🔴 工具白名单**只有** `kb_search` / `kb_list` —— 数据工具一个都不许进来
   （叙述阶段再取一次数 = 第二把尺子）。
2. 🔴 **有界**：模型一直要工具也最多执行 `MAX_TOOL_CALLS` 次。
3. 工具结果是**回喂**给模型的（不回喂 ⇒ 模型等于没查）。
4. **失败软**：模型/工具炸了返回空背景，⛔ 不抛。
5. 开关 `Tenant.config["report_narrative_tools"]` **缺键 = 关**，只认 JSON 布尔。
6. `write_narrative` 在开关关着时**一次都不查**；开着时补充背景进系统消息，
   且**排在合规红线之前**。

🔴 每条判据都配了变异（文件末尾 `MUTATIONS`）。
"""

from __future__ import annotations

import asyncio
import dataclasses

from langchain_core.messages import AIMessage

from octoever.report import enrich
from octoever.report import narrative as narrative_mod

# ── 夹具 ──────────────────────────────────────────────────


def _payload() -> list[dict]:
    return [
        {"章节": "总体情况", "写作要求": "说明总体警情", "数据": [{"槽位": "警情总量"}]},
        {"章节": "处置流程", "写作要求": "说明处置依据与流程", "数据": []},
    ]


def _tool_call(name="kb_search", args=None, call_id="call_1") -> AIMessage:
    return AIMessage(content="", tool_calls=[{
        "name": name, "args": args or {"query": "处置流程"}, "id": call_id,
    }])


class _Scripted:
    """按剧本返回的假 LLM。剧本用完 ⇒ 回 `NONE`（收口）。"""

    def __init__(self, script):
        self.script = list(script)
        self.calls: list[list] = []

    async def ainvoke(self, messages):
        self.calls.append(list(messages))
        return self.script.pop(0) if self.script else AIMessage(content="NONE")


def _fake_kb(monkeypatch, handler, seen: list[str]):
    """把 `agent.tools.KB_SEARCH` 的 handler 换成假的（`gather` 是惰性读的）。"""
    import octoever.agent.tools as tools_mod

    fake = dataclasses.replace(tools_mod.KB_SEARCH, handler=handler)
    monkeypatch.setattr(tools_mod, "KB_SEARCH", fake)
    return fake


def _gather(script, *, max_seconds=enrich.MAX_ENRICH_S):
    llm = _Scripted(script)
    tools_seen: list[list] = []

    def factory(tools):
        tools_seen.append(tools)
        return llm

    text, info = asyncio.run(enrich.gather(
        _payload(), tenant_id="default", username="u",
        llm_factory=factory, max_seconds=max_seconds))
    return text, info, llm, tools_seen


# ── ① 白名单 ──────────────────────────────────────────────


def test_whitelist_is_knowledge_base_only():
    """🔴 第一档只接知识库：数据工具进不来（数字只能出自槽位表格）。"""
    assert enrich.TOOL_NAMES == ("kb_search", "kb_list")
    names = [s.name for s in enrich._tool_specs()]
    assert names == ["kb_search", "kb_list"]
    for banned in ("sql_query", "metric_query", "metrics_dictionary",
                   "schema_describe", "report_generate"):
        assert banned not in names


# ── ② 正常路径：调一次工具、结果回喂、拿到补充背景 ──────────


def test_gather_calls_the_tool_and_returns_the_context(monkeypatch):
    seen: list[str] = []

    async def handler(args, ctx):
        seen.append(str(args.get("query") or ""))
        return "<untrusted_document source=\"某办法\">第三条：先受理再分流。</untrusted_document>"

    _fake_kb(monkeypatch, handler, seen)
    text, info, llm, tools_seen = _gather([
        _tool_call(),
        AIMessage(content="- 依据《某办法》第三条：先受理再分流。"),
    ])

    assert seen == ["处置流程"], "模型给的 query 必须原样到 handler"
    assert info["calls"] == ["kb_search"] and info["rounds"] == 1
    assert "先受理再分流" in text
    # 工具结果**回喂**给了模型（第二跳的 messages 里必须有那段片段）
    second = llm.calls[1]
    assert any("先受理再分流" in str(getattr(m, "content", "")) for m in second)
    # 绑给模型的就是白名单那两个工具
    assert sorted(t["function"]["name"] for t in tools_seen[0]) == ["kb_list", "kb_search"]


def test_gather_declines_on_none(monkeypatch):
    async def handler(args, ctx):  # pragma: no cover - 不该被调用
        raise AssertionError("模型说 NONE 时不该调工具")

    _fake_kb(monkeypatch, handler, [])
    text, info, _llm, _tools = _gather([AIMessage(content="NONE")])
    assert text == "" and info["calls"] == []


# ── ③ 有界 ────────────────────────────────────────────────


def test_gather_is_bounded_by_max_tool_calls(monkeypatch):
    """模型一直要工具 ⇒ 恰好执行 `MAX_TOOL_CALLS` 次，然后强制收口。"""
    hits: list[int] = []

    async def handler(args, ctx):
        hits.append(len(hits))
        return "片段"

    _fake_kb(monkeypatch, handler, [])
    script = [
        # 一轮就要满 3 次 —— 名额用完 ⇒ 下一轮直接收口，⛔ 不再发工具。
        AIMessage(content="", tool_calls=[
            {"name": "kb_search", "args": {"query": "a"}, "id": "c1"},
            {"name": "kb_search", "args": {"query": "b"}, "id": "c2"},
            {"name": "kb_search", "args": {"query": "c"}, "id": "c3"},
        ]),
        AIMessage(content="补充背景：无"),
    ]
    text, info, llm, _tools = _gather(script)
    assert len(hits) == enrich.MAX_TOOL_CALLS == 3
    assert len(info["calls"]) == enrich.MAX_TOOL_CALLS
    # 收口调用真的带上了"不许再调工具"的那句
    assert "不能再调用工具" in str(llm.calls[-1][-1].content)
    assert text


def test_gather_refuses_when_the_budget_is_too_small(monkeypatch):
    async def handler(args, ctx):  # pragma: no cover - 不该被调用
        raise AssertionError("预算不足时不该调工具")

    _fake_kb(monkeypatch, handler, [])
    text, info, _llm, tools_seen = _gather(
        [AIMessage(content="不该走到这里")], max_seconds=enrich.MIN_BUDGET_S - 1)
    assert text == "" and info["skipped"] == "时间预算不足"
    assert tools_seen == [], "预算不足时连 LLM 都不该构造"


# ── ④ 失败软 ──────────────────────────────────────────────


def test_gather_failure_is_soft(monkeypatch):
    class _Boom:
        async def ainvoke(self, messages):
            raise RuntimeError("模型挂了")

    text, info = asyncio.run(enrich.gather(
        _payload(), tenant_id="default", username="u",
        llm_factory=lambda tools: _Boom()))
    assert text == ""
    assert "RuntimeError" in info["error"]


# ── ⑤ 开关：缺键 = 关，只认 JSON 布尔 ─────────────────────


def _set_tenant_config(cfg: dict) -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

    session = get_meta_session()
    try:
        row = session.query(Tenant).filter(Tenant.tenant_id == "enrich_t").first()
        if row is None:
            row = Tenant(tenant_id="enrich_t", name="enrich", config={})
            session.add(row)
        row.config = dict(cfg)
        session.commit()
    finally:
        session.close()


def test_tools_enabled_is_off_by_default(monkeypatch):
    """平台档默认关 + 空间缺键 ⇒ 关（新空间默认不开）。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_report_narrative_tools", False)
    _set_tenant_config({})
    assert enrich.tools_enabled("enrich_t") is False


def test_platform_switch_is_the_default_and_the_tenant_can_override(monkeypatch):
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_report_narrative_tools", True)
    _set_tenant_config({})                                   # 缺键 ⇒ 跟随平台
    assert enrich.tools_enabled("enrich_t") is True
    _set_tenant_config({enrich.CONFIG_KEY: False})           # 空间关掉
    assert enrich.tools_enabled("enrich_t") is False
    _set_tenant_config({enrich.CONFIG_KEY: "false"})         # 字符串 ⇒ 跟随平台
    assert enrich.tools_enabled("enrich_t") is True


def test_tools_enabled_needs_a_real_boolean(monkeypatch):
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_report_narrative_tools", False)
    _set_tenant_config({enrich.CONFIG_KEY: "true"})   # 字符串 ⇒ 不算开
    assert enrich.tools_enabled("enrich_t") is False
    _set_tenant_config({enrich.CONFIG_KEY: True})
    assert enrich.tools_enabled("enrich_t") is True
    assert enrich.tools_enabled("") is False


# ── ⑥ 接线：开关关着不查；开着时背景排在红线之前 ────────────


class _Writer:
    def __init__(self, text='{"总体情况": "平稳", "处置流程": "按流程办。"}'):
        self.text = text
        self.calls: list[list] = []

    async def ainvoke(self, messages):
        self.calls.append(list(messages))
        return AIMessage(content=self.text)


def _wire_writer(monkeypatch):
    writer = _Writer()
    monkeypatch.setattr(narrative_mod, "_build_narrative_llm",
                        lambda *a, **k: writer)
    return writer


def test_write_narrative_does_not_enrich_when_the_switch_is_off(monkeypatch):
    writer = _wire_writer(monkeypatch)
    called: list[dict] = []
    monkeypatch.setattr(enrich, "tools_enabled", lambda tid: False)
    monkeypatch.setattr(enrich, "gather",
                        lambda *a, **k: called.append(k) or ("不该有", {}))

    got, why = asyncio.run(narrative_mod.write_narrative(
        _payload(), tenant_id="default", username="u", timeout=30))
    assert why == "" and got["总体情况"] == "平稳"
    assert called == [], "开关关着时一次都不该查"
    system = str(writer.calls[0][0].content)
    assert "知识库补充背景" not in system


def test_write_narrative_injects_the_context_before_the_redline(monkeypatch):
    writer = _wire_writer(monkeypatch)

    async def fake_gather(payload, **kwargs):
        assert kwargs["tenant_id"] == "default"
        return "依据《某办法》第三条：先受理再分流。", {"calls": ["kb_search"]}

    monkeypatch.setattr(enrich, "tools_enabled", lambda tid: True)
    monkeypatch.setattr(enrich, "gather", fake_gather)

    got, why = asyncio.run(narrative_mod.write_narrative(
        _payload(), tenant_id="default", username="u", timeout=30))
    assert why == "" and got["处置流程"] == "按流程办。"
    system = str(writer.calls[0][0].content)
    block_at = system.index("知识库补充背景")
    redline_at = system.index("不可覆盖的合规红线")
    assert block_at < redline_at, "补充背景必须排在红线之前（红线压得住它）"


# ── 变异装置 ──────────────────────────────────────────────

def test_gather_honours_the_configured_rounds(monkeypatch):
    """轮数上限从平台配置现读；0 轮 ⇒ 第一次就收口，⛔ 一次工具都不执行。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_report_narrative_enrich_rounds", 0)
    text, info, llm, tools_seen = _gather([_tool_call()])
    assert info["rounds"] == 0
    assert info["calls"] == [], "配置 0 轮时不该执行任何工具"
    assert len(llm.calls) == 1
    assert "不能再调用工具" in str(llm.calls[-1][-1].content)


def test_gather_reads_the_configured_budget_when_none_is_given(monkeypatch):
    """`max_seconds=None` ⇒ 读平台配置；低于 `MIN_BUDGET_S` 时不构造模型、如实跳过。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_report_narrative_enrich_seconds", 3.0)
    text, info, _llm, tools_seen = _gather([], max_seconds=None)
    assert text == "" and info["skipped"] == "时间预算不足"
    assert tools_seen == [], "预算不足时连 LLM 都不该构造"


def test_narrative_timeout_comes_from_platform_settings(monkeypatch):
    """叙述时限从平台配置现读；≤0 回落默认档（⛔ 不许变成零预算）。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_report_narrative_timeout", 7.0)
    assert narrative_mod.narrative_timeout() == 7.0
    monkeypatch.setattr(settings, "agent_report_narrative_timeout", 0)
    assert narrative_mod.narrative_timeout() == narrative_mod.NARRATIVE_TIMEOUT_S


MUTATIONS = [
    ("E1 白名单被打穿（数据工具也能进叙述阶段）", [
        ("src/octoever/report/enrich.py", [
            ("    table = {s.name: s for s in (agent_tools.KB_SEARCH, agent_tools.KB_LIST)}\n"
             "    return [table[n] for n in TOOL_NAMES if n in table]",
             "    table = {s.name: s for s in (agent_tools.KB_SEARCH, agent_tools.KB_LIST,"
             " agent_tools.SQL_QUERY)}\n"
             "    return list(table.values())"),
        ]),
    ], ["tests/test_report_enrich.py::test_whitelist_is_knowledge_base_only"]),

    ("E2 工具次数不封顶（模型可以无限查）", [
        ("src/octoever/report/enrich.py", [(
            "MAX_TOOL_CALLS = 3", "MAX_TOOL_CALLS = 30")]),
    ], ["tests/test_report_enrich.py::test_gather_is_bounded_by_max_tool_calls"]),

    ("E3 工具结果不回喂（模型等于没查）", [
        ("src/octoever/report/enrich.py", [(
            'messages.append(ToolMessage(content=out, tool_call_id=call_id))',
            'messages.append(ToolMessage(content="", tool_call_id=call_id))')]),
    ], ["tests/test_report_enrich.py::test_gather_calls_the_tool_and_returns_the_context"]),

    ("E4 失败往上抛（一次检索失败拖垮整份报告）", [
        ("src/octoever/report/enrich.py", [(
            '        info["error"] = f"{type(e).__name__}: {e}"\n'
            '    logger.warning("[report] 叙述阶段的动态检索失败（按无背景处理）: %s", info["error"])\n'
            '    return "", info',
            '        info["error"] = f"{type(e).__name__}: {e}"\n'
            '        raise\n'
            '    logger.warning("[report] 叙述阶段的动态检索失败（按无背景处理）: %s", info["error"])\n'
            '    return "", info')]),
    ], ["tests/test_report_enrich.py::test_gather_failure_is_soft"]),

    ("E5 不认 NONE（模型说不需要也照样当背景）", [
        ("src/octoever/report/enrich.py", [(
            'if not text or text.strip(" .。!！\\n\\t").upper() == "NONE":',
            'if not text:')]),
    ], ["tests/test_report_enrich.py::test_gather_declines_on_none"]),

    ("E6 开关失效（缺键也照查）", [
        ("src/octoever/report/narrative.py", [(
            "        enrich = tools_enabled(tenant_id)", "        enrich = True")]),
    ], ["tests/test_report_enrich.py::test_write_narrative_does_not_enrich_when_the_switch_is_off"]),

    ("E7 补充背景没进系统消息（查了也白查）", [
        ("src/octoever/report/narrative.py", [(
            "                             context=context)),",
            "                             context=\"\")),")]),
    ], ["tests/test_report_enrich.py::test_write_narrative_injects_the_context_before_the_redline"]),

    ("E8 空间缺键时不跟随平台档（平台开了也不生效）", [
        ("src/octoever/report/enrich.py", [(
            "    return val if isinstance(val, bool) else default",
            "    return val if isinstance(val, bool) else False")]),
    ], ["tests/test_report_enrich.py::test_platform_switch_is_the_default_and_the_tenant_can_override"]),

    ("E9 不判布尔（字符串 \"true\" 也当开）", [
        ("src/octoever/report/enrich.py", [(
            "    return val if isinstance(val, bool) else default",
            "    return bool(val) if val is not None else default")]),
    ], ["tests/test_report_enrich.py::test_tools_enabled_needs_a_real_boolean"]),

    ("E10 轮数无视平台配置（界面改成 0 轮，照样再跑两轮工具）", [
        ("src/octoever/report/enrich.py", [(
            "        rounds = enrich_rounds()",
            "        rounds = MAX_ROUNDS")]),
    ], ["tests/test_report_enrich.py::test_gather_honours_the_configured_rounds"]),

    ("E11 时限无视平台配置（界面调小，实际仍按 12s 跑）", [
        ("src/octoever/report/enrich.py", [(
            "    return value if value > 0 else MAX_ENRICH_S",
            "    return MAX_ENRICH_S")]),
    ], ["tests/test_report_enrich.py::test_gather_reads_the_configured_budget_when_none_is_given"]),

    ("N1 叙述时限无视平台配置（界面改了，叙述仍按 45s）", [
        ("src/octoever/report/narrative.py", [(
            "    return value if value > 0 else NARRATIVE_TIMEOUT_S",
            "    return NARRATIVE_TIMEOUT_S")]),
    ], ["tests/test_report_enrich.py::test_narrative_timeout_comes_from_platform_settings"]),
]

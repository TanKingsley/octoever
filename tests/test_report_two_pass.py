"""S3：两遍式叙述 + 叙述数值核对 + 叙述 LLM 不绑工具 + 出厂 hint 模式中立。

设计：`docs/report-pipeline-design.md` §3 G1/G2 / §5 S3。

四条要钉住的事：

1. **开关打开**：数据章**逐章一次**（payload 互相看不见）+ 综合章**一次**（只看定稿正文）。
2. **开关关着**：调用次数、payload 形状、报告正文**全部**回到旧行为（存量模板默认关）。
3. **数值核对只告警**：不相干的数字进报告末尾的提示块，⛔ 不删段、不改 `status`。
4. **叙述 LLM 不许绑工具** —— 结构性判据（AST），不是"跑一遍看它有没有调工具"。

🔴 每条判据都配了变异（文件末尾 `MUTATIONS`）。
"""

from __future__ import annotations

import ast
import asyncio
import inspect

import pytest

from octoever.report import narrative as narrative_mod
from octoever.report.builder import build_report
from octoever.report.narrative_check import allowed_values, suspicious_numbers
from octoever.report.spec import REPORTS, MetricSlot, ReportSpec, SectionSpec

# ── 夹具 ──────────────────────────────────────────────────


def _spec(two_pass: bool, *, with_gap: bool = False) -> ReportSpec:
    return ReportSpec(
        id="t_two_pass", name="两遍式测试", description="",
        sections=(
            SectionSpec(heading="总览", metrics=(MetricSlot(label="总量", metric="立案数"),),
                        narrative=True, narrative_hint="说明总体情况"),
            SectionSpec(heading="明细", metrics=(MetricSlot(label="分项", metric="分项数"),),
                        narrative=True, narrative_hint="说明分项差异"),
            # 综合章：零数据槽位（出厂模板的「结论」章就是这个形状）
            SectionSpec(heading="结论", metrics=(), narrative=True,
                        narrative_hint="综合前两章写两三句结论"),
        ),
        format="docx", title_template="两遍式（{period}）", version="1.0.0",
        requires_modules=(), periodic_default="", layout="plain",
        enable_two_pass_narrative=two_pass,
    )


async def _fetch(metric, slot):
    return {"ok": True, "sql": f"select {metric}", "columns": ["n"],
            "rows": [[123000 if metric == "立案数" else 42]], "row_count": 1}


def _run(spec, texts, *, gap_metric="", **kw):
    """跑一次 `build_report`，返回 `(built, 每次调用的 payload 列表)`。"""
    calls: list[list[dict]] = []

    async def _narrative(payload):
        calls.append(payload)
        return ({h: texts[h] for h in [p["章节"] for p in payload] if h in texts}, "")

    async def _fetch2(metric, slot):
        if metric == gap_metric:
            return {"ok": False, "reason": "该指标未配置默认表"}
        return await _fetch(metric, slot)

    built = asyncio.run(build_report(spec, fetch_metric=_fetch2,
                                     narrative=_narrative, period="第43周", **kw))
    return built, calls


_TEXTS = {"总览": "总体平稳。", "明细": "分项差异明显。", "结论": "下周关注重点单位。"}


# ── ① 开关打开：N + 1 次，数据章互相隔离 ───────────────────


def test_two_pass_calls_once_per_data_chapter_plus_combined():
    built, calls = _run(_spec(True), _TEXTS)
    assert len(calls) == 3                       # 两个数据章 + 一个综合章
    assert [p[0]["章节"] for p in calls[:2]] == ["总览", "明细"]
    assert calls[2][0]["章节"] == "结论"
    assert built.narrative_sections == ("总览", "明细", "结论")


def test_first_pass_payloads_are_isolated():
    """🔴 每个数据章的 payload 里**只有它自己** —— 这是数值核对能成立的前提。"""
    _, calls = _run(_spec(True), _TEXTS)
    for payload, heading in zip(calls[:2], ["总览", "明细"]):
        assert len(payload) == 1
        assert payload[0]["章节"] == heading
        assert {s["槽位"] for s in payload[0]["数据"]} == (
            {"总量"} if heading == "总览" else {"分项"})


def test_combined_pass_sees_finalized_text_not_tables():
    _, calls = _run(_spec(True), _TEXTS)
    combined = calls[2][0]
    assert combined["数据"] == []                       # ⛔ 不再喂原始表
    assert [c["章节"] for c in combined["已完成章节"]] == ["总览", "明细"]
    assert combined["已完成章节"][0]["正文"] == "总体平稳。"


def test_combined_pass_carries_the_gap_list():
    """🔴 第二遍没有表 ⇒ 缺口清单是「如实指出缺口」的唯一来源。"""
    _, calls = _run(_spec(True, with_gap=True), _TEXTS, gap_metric="分项数")
    gaps = calls[2][0]["缺口"]
    assert len(gaps) == 1
    assert "明细.分项" in gaps[0] and "该指标未配置默认表" in gaps[0]


def test_combined_pass_skipped_when_nothing_was_written():
    spec = _spec(True)
    built, calls = _run(spec, {})                       # 模型什么都没写
    assert len(calls) == 2                              # 只跑了两个数据章
    assert "无从下笔" in built.narrative_error


# ── ② 开关关着：旧行为逐字节不变 ───────────────────────────


def test_switch_off_keeps_one_call_with_all_chapters():
    built, calls = _run(_spec(False), _TEXTS)
    assert len(calls) == 1
    assert [p["章节"] for p in calls[0]] == ["总览", "明细", "结论"]
    assert built.narrative_sections == ("总览", "明细", "结论")


def test_switch_off_runs_no_numeric_check():
    """旧行为：单遍式即使叙述里有编造的数字，也⛔ 不加提示块。"""
    spec = _spec(False)
    built, _calls = _run(spec, {"总览": "本周立案 9999 起。", "明细": "。", "结论": "。"})
    assert built.narrative_warnings == ()
    assert "叙述核对" not in built.markdown


# ── ③ 数值核对：只告警，不阻断 ─────────────────────────────


def test_numeric_check_appends_warning_but_keeps_the_report():
    spec = _spec(True)
    texts = {"总览": "本周立案 9999 起。", "明细": "分项 42 起。", "结论": "关注重点。"}
    built, _calls = _run(spec, texts)

    assert built.narrative_warnings == ("总览：9999",)
    assert "叙述核对" in built.markdown
    assert "9999" in built.markdown
    # 🔴 段落还在（⛔ 不删段）、状态不受影响（缺口才算 partial/failed）。
    assert "本周立案 9999 起。" in built.markdown
    assert built.status == "ok"


def test_warnings_can_stay_out_of_the_document_but_are_still_reported():
    """🆕 批 5：导出配置的告警策略「仅页面」。

    🔴 两条一起判：文档里那块**没了**，而结果里的告警**还在**（页面/审计详情要靠它）。
    只判前者 ⇒ 把核对功能一起关掉也绿；只判后者 ⇒ 文档照样写着也没人发现。
    """
    spec = _spec(True)
    texts = {"总览": "本周立案 9999 起。", "明细": "分项 42 起。", "结论": "关注重点。"}
    built, _calls = _run(spec, texts, warnings_in_doc=False)

    assert built.narrative_warnings == ("总览：9999",)
    assert "叙述核对" not in built.markdown
    # 叙述段落照旧在（仅页面 ≠ 删段）
    assert "本周立案 9999 起。" in built.markdown


def test_numeric_check_allows_units_percent_and_small_counts():
    spec = _spec(True)
    texts = {"总览": "立案 12.3 万起，覆盖 3 个辖区。", "明细": "分项 42 起。", "结论": "。"}
    built, _calls = _run(spec, texts)
    assert built.narrative_warnings == ()

    # 比率写成百分数也合法：数据 0.35 ⇒ 叙述「35%」。
    values = allowed_values([_FakeRes([[0.35]])])
    assert suspicious_numbers("占 35%", values) == []


class _FakeRes:
    ok = True
    parts = ()

    def __init__(self, rows):
        self.rows = rows


def test_numeric_check_ignores_period_numbers():
    """复述报告期是对的 —— 期次里的数字不该被当成编造。"""
    spec = _spec(True)
    built, _calls = _run(spec, {"总览": "第43周总体平稳。", "明细": "。", "结论": "。"})
    assert built.narrative_warnings == ()


# ── ④ 写正文那一次调用不绑工具（结构性判据）───────────────


def test_narrative_writing_call_is_never_bound_to_tools():
    """🔴 **写正文**那一次调用只写文字。绑了数据工具 ⇒ 模型可能自己再取一次数、
    再算一次，而那条路径**不经过**报告链路的口径与脱敏闸门。

    🆕 2026-11-05 订正：绑工具的**唯一**合法位置是 `_build_narrative_llm` 的
    `tools=` 形参，且只有 `report/enrich.py` 会传它（第一档只传知识库两个工具，
    由 `tests/test_report_enrich.py` 钉）。本用例守的是**下面这两条**：

    1. `narrative.py` 里 `bind_tools` 只出现**一次**（在 `_build_narrative_llm` 内），
       ⛔ 不许在别处另绑一次 —— 写正文那一次的 llm 就是从那里来的。
    2. 写正文那一次调用**逐字**是 `_build_narrative_llm(tenant_id, username)`，
       ⛔ 不带 `tools=`。少一个人不小心把工厂那道口子接到写正文的路径上。
    """
    tree = ast.parse(inspect.getsource(narrative_mod))
    banned = {"bind_tools", "bind", "with_structured_output"}
    hits = [n.func.attr for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr in banned]
    assert hits == ["bind_tools"], (
        f"叙述模块只许有一处 bind_tools（在 _build_narrative_llm 内），实际 {hits}")

    build_llm_calls = [n for n in ast.walk(tree)
                       if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                       and n.func.id == "_build_llm"]
    assert build_llm_calls, "没找到 _build_llm 调用 —— 装置本身失效了"
    for call in build_llm_calls:
        kwargs = {k.arg for k in call.keywords if k.arg}
        assert not (kwargs & {"tools", "tool_choice", "functions"})

    src = inspect.getsource(narrative_mod)
    assert "        llm = _build_narrative_llm(tenant_id, username)\n" in src, (
        "写正文那一次必须是不带 tools 的 _build_narrative_llm 调用")
    # ⛔ 工具名单只住在 enrich.py（它那边有专门的白名单用例），不在本文件再判一次。


# ── ⑤ 出厂模板的 hint 必须**模式中立** ─────────────────────


@pytest.mark.parametrize("spec", list(REPORTS.values()), ids=list(REPORTS))
def test_factory_hints_are_mode_neutral(spec):
    """两遍式下综合章**没有表**。

    ⇒ 综合章的 hint ⛔ 不能要求"复述表里的数"（那在两遍式里做不到），
    而数据章的 hint 必须存在（不然模型不知道该写什么）。
    """
    has_slots = {s.heading for s in spec.sections if s.metrics or s.results}
    for sec in spec.sections:
        if not sec.narrative:
            continue
        assert sec.narrative_hint.strip(), f"{spec.id} / {sec.heading} 没有叙述要求"
        if sec.heading in has_slots:
            continue
        assert "表里" not in sec.narrative_hint, (
            f"{spec.id} / {sec.heading} 是综合章，两遍式下拿不到表：{sec.narrative_hint}")


MUTATIONS = [
    ("W1 仅页面不生效（告警照旧写进文档）", [
        ("src/octoever/report/builder.py", [(
            "    if narrative_warnings and warnings_in_doc:",
            "    if narrative_warnings:")]),
    ], ["tests/test_report_two_pass.py::test_warnings_can_stay_out_of_the_document_but_are_still_reported"]),

    # ⚠️ 这条红的是**旧**判据（整块删掉 ⇒ 默认路径的文档里也没了）。
    # 声明成新用例会是"红了，但红的不是这条" —— 变异装置没有说谎的余地。
    ("W2 把告警块整个删掉（默认路径也不写进文档）", [
        ("src/octoever/report/builder.py", [(
            "    if narrative_warnings and warnings_in_doc:",
            "    if False:")]),
    ], ["tests/test_report_two_pass.py::test_numeric_check_appends_warning_but_keeps_the_report"]),

    ("T1 两遍式退回单遍（数据章不再隔离）", [
        ("src/octoever/report/builder.py", [(
            "            if two_pass:", "            if False:")]),
    ], ["tests/test_report_two_pass.py::test_two_pass_calls_once_per_data_chapter_plus_combined"]),

    ("T2 第一遍把全部章节的数据一起喂（隔离失效）", [
        ("src/octoever/report/builder.py", [(
            "await _one([build_section_payload(spec, si, res_by_sec[si], period)], sec.heading)",
            "await _one([build_section_payload(spec, si, [it for s2 in res_by_sec for it in s2], period)], sec.heading)")]),
    ], ["tests/test_report_two_pass.py::test_first_pass_payloads_are_isolated"]),

    ("T3 综合章照样拿到原始表（G1 的原始形状）", [
        ("src/octoever/report/narrative.py", [(
            '        "数据": [],\n        # 键名是**形状契约**',
            '        "数据": [{"x": 1}],\n        # 键名是**形状契约**')]),
    ], ["tests/test_report_two_pass.py::test_combined_pass_sees_finalized_text_not_tables"]),

    ("T4 综合章收不到缺口清单（如实指出缺口变成猜）", [
        ("src/octoever/report/narrative.py", [(
            '        "缺口": list(gaps or []),', '        "缺口": [],')]),
    ], ["tests/test_report_two_pass.py::test_combined_pass_carries_the_gap_list"]),

    ("T5 数值核对不再追加告警（G2 回到「只有提示词」）", [
        ("src/octoever/report/builder.py", [(
            "    if two_pass and narratives:", "    if False and narratives:")]),
    ], ["tests/test_report_two_pass.py::test_numeric_check_appends_warning_but_keeps_the_report"]),

    ("T6 数字不做单位换算（12.3 万被当成编造）", [
        ("src/octoever/report/narrative_check.py", [(
            "    if unit in _UNITS:\n        out.add(_round(num * _UNITS[unit]))",
            "    if False:\n        out.add(_round(num * _UNITS[unit]))")]),
    ], ["tests/test_report_two_pass.py::test_numeric_check_allows_units_percent_and_small_counts"]),

    ("T7 单遍式也开始核对（存量模板输出被改）", [
        ("src/octoever/report/builder.py", [(
            "    if two_pass and narratives:", "    if narratives:")]),
    ], ["tests/test_report_two_pass.py::test_switch_off_runs_no_numeric_check"]),

    ("T8 写正文那一次绑上工具（绕过报告链路的口径闸门）", [
        ("src/octoever/report/narrative.py", [(
            "        resp = await asyncio.wait_for(",
            "        llm = llm.bind_tools([])\n        resp = await asyncio.wait_for(")]),
    ], ["tests/test_report_two_pass.py::test_narrative_writing_call_is_never_bound_to_tools"]),
]

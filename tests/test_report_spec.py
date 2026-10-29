"""报告定义（B1a）：声明期自检 / 骨架组装 / 缺口 / 证据链 / 装配闸门。

设计稿 `docs/report-definition-design.md` §7.1：本文件钉 **J1 / J2 / J3 / J4 / J5 / J6 / J7**。
B1c 钉**图表 + 叙述合并**（定期执行 B1d 在 `test_report_schedule.py` / `test_reports_api.py`）。

⚠️ 所有取数都是**注入**的（`build_report(..., fetch_metric=...)`）——
这套判据不起服务、不查库、不调模型，构造输入即可。
"""

from __future__ import annotations

import asyncio

import pytest

from octoever.agent.registry import ToolCtx
from octoever.report.builder import GAP_PREFIX, build_report
from octoever.report.spec import (
    MetricSlot,
    ReportSpec,
    ResultSlot,
    SectionSpec,
    auto_bind_by_label,
    validate_registry,
)

# ── 夹具模板：两章，第二章的槽位是**可选**的（缺数据整块略过）──


def _spec() -> ReportSpec:
    return ReportSpec(
        id="fixture",
        name="夹具报告",
        description="",
        sections=(
            SectionSpec(heading="总览", metrics=(MetricSlot(label="起数"),)),
            SectionSpec(heading="分项",
                        metrics=(MetricSlot(label="可选", required=False),)),
        ),
        title_template="夹具报告（{period}）",
        requires_modules=(),
    )


def _ok(metric, slot):
    async def _f():
        return {"ok": True, "sql": f"SELECT {metric}", "columns": ["辖区", "起数"],
                "rows": [["A区", 3], ["B区", 5]], "row_count": 2}
    return _f()


def _missing(reason):
    async def _f(metric, slot):
        return {"ok": False, "reason": f"{reason}（{metric}）"}
    return _f


def _run(spec, fetch, bindings=None):
    return asyncio.run(build_report(spec, bindings=bindings or {}, fetch_metric=fetch,
                                    title_vars={"period": "2026 年 10 月"}))


def _headings(md: str) -> list[str]:
    return [ln[3:].strip() for ln in md.splitlines() if ln.startswith("## ")]


# ═══════════════════════════════════════════════════════════
#  J1 · 章节标题序列逐字一致（模板说了算，⛔ 不是数据说了算）
# ═══════════════════════════════════════════════════════════

def test_j1_heading_sequence_is_the_templates_and_is_stable():
    """同模板跑两遍 ⇒ 标题序列逐字一致，且**等于模板**。

    变异：标题被动态内容改写（例如拼上槽位个数）⇒ 红。
    🔴 这条判据的意义：报告的"形状"是平台承诺，⛔ 不是模型/数据的副产品。
    """
    spec = _spec()
    both = {"总览.起数": "a", "分项.可选": "b"}
    a = _run(spec, _ok, bindings=both)
    b = _run(spec, _ok, bindings=both)
    assert _headings(a.markdown) == _headings(b.markdown) == ["总览", "分项"]
    assert a.status == "ok" and a.gap_count == 0


def test_title_placeholder_is_replaced_and_missing_ones_are_kept_verbatim():
    spec = _spec()
    res = _run(spec, _ok)
    assert res.title == "夹具报告（2026 年 10 月）"
    assert res.markdown.splitlines()[0] == "# 夹具报告（2026 年 10 月）"

    weird = ReportSpec(id="w", name="W", description="", sections=_spec().sections,
                       title_template="周报（{period}）{unknown}")
    res2 = _run(weird, _ok)
    assert res2.title == "周报（2026 年 10 月）{unknown}", "缺的占位符必须原样保留"


# ═══════════════════════════════════════════════════════════
#  J2 · 取不到 ⇒ 「⚠️ 缺数据：<原因>」，⛔ 不写 0、⛔ 不省略章节
# ═══════════════════════════════════════════════════════════

def test_j2_missing_metric_is_a_gap_not_a_zero():
    """指标不可见 / 不存在 ⇒ 缺口。🔴 写 0 是**谎报**：0 是一个真实的数。

    变异：把缺口行改成 `- **起数**：0` ⇒ 红。
    """
    spec = _spec()
    res = _run(spec, _missing("指标不可用"), bindings={"总览.起数": "accident_count"})

    assert _headings(res.markdown) == ["总览", "分项"], "缺口⛔ 不许省略章节"
    assert f"{GAP_PREFIX}指标不可用（accident_count）" in res.markdown
    assert "：0" not in res.markdown, "缺口被写成了数字"
    assert res.status == "failed" and res.gap_count == 2
    # 可选槽位（未绑定）**不在正文里标红**，但仍在证据链里如实记一笔
    assert res.sections[1]["slots"][0]["reason"] == "未绑定指标"
    body = res.markdown.split("## 分项", 1)[1].split("---", 1)[0]
    assert GAP_PREFIX not in body, "可选槽位缺数据⛔ 不该在正文标红"


# ═══════════════════════════════════════════════════════════
#  B1i · 一个槽位并列多个指标（「指标一览」）
# ═══════════════════════════════════════════════════════════

def _per_metric(values):
    """按指标名返回不同结果的取数口（形状由每条用例自己给）。"""
    def _f(metric, slot):
        async def _go():
            got = values.get(metric)
            if got is None:
                return {"ok": True, "sql": f"SELECT {metric}", "columns": ["值"],
                        "rows": [[0]], "row_count": 1}
            return got
        return _go()
    return _f


def _scalar(value):
    return {"ok": True, "sql": "SELECT x", "columns": ["值"], "rows": [[value]],
            "row_count": 1}


def _one_slot_spec(chart: dict | None = None) -> ReportSpec:
    """只有一个必需槽位的模板 —— 多指标用例的计数断言不该被别的槽位搅乱。"""
    return ReportSpec(
        id="fixture", name="夹具报告", description="",
        sections=(SectionSpec(heading="总览", metrics=(
            MetricSlot(label="起数", chart=chart or {}),)),),
        title_template="夹具报告（{period}）", requires_modules=())


def test_multi_metric_slot_collapses_into_one_table():
    """单值指标并列 ⇒ **一张**「指标 | 值」表。"""
    res = _run(_one_slot_spec(), _per_metric({"a": _scalar(11), "b": _scalar(22)}),
               bindings={"总览.起数": "a，b"})
    body = res.markdown.split("## 总览", 1)[1]

    # 🔴 计数按**指标**算：两个指标都取到 = ok 2，⛔ 不是"1 个槽位成功"。
    assert res.status == "ok" and res.ok_count == 2 and res.gap_count == 0
    assert body.count("| 指标 |") == 1, "两个指标被摆成了两段表"
    assert "| a | 11 |" in body and "| b | 22 |" in body


def test_multi_metric_slot_partial_failure_keeps_the_rows_and_names_the_missing():
    """4 个里挂 1 个 ⇒ 好的照出、坏的当场点名，整份是 `partial`。"""
    res = _run(_one_slot_spec(), _per_metric({
        "a": _scalar(11),
        "bad": {"ok": False, "reason": "该指标未配置默认表（default_table）"},
    }), bindings={"总览.起数": "a,bad"})
    body = res.markdown.split("## 总览", 1)[1]

    assert res.status == "partial" and res.ok_count == 1 and res.gap_count == 1
    assert "| a | 11 |" in body
    assert "其中未取到数：bad" in body, "缺的那一个必须当场点名"
    assert "总览.起数（指标：bad） — 该指标未配置默认表（default_table）" in res.gaps


def test_multi_metric_slot_never_joins_results_with_different_shapes():
    """形状不同 ⇒ 一人一块。⛔ 硬拼出来的表看着整齐、每行都可能配错数。"""
    res = _run(_one_slot_spec(), _per_metric({
        "a": {"ok": True, "columns": ["辖区", "起数"],
              "rows": [["A区", 3], ["B区", 5]], "row_count": 2},
        "b": _scalar(7),
    }), bindings={"总览.起数": "a,b"})
    body = res.markdown.split("## 总览", 1)[1]

    assert "| 指标 |" not in body, "形状不同的结果被拼成了一张表"
    assert "**a**" in body and "**b**" in body
    assert "| 辖区 | 起数 |" in body and "| A区 | 3 |" in body


def test_multi_metric_slot_does_not_draw_a_chart():
    """多指标槽位不画图 —— 一张图只能画一个结果集；⛔ 也不许静默跳过。"""
    drawn: list = []

    def _chart(chart, dataset):
        async def _go():
            drawn.append(dataset)
            return b"png", ""
        return _go()

    res = asyncio.run(build_report(
        _one_slot_spec({"type": "bar", "auto": True}),
        bindings={"总览.起数": "a,b"},
        fetch_metric=_per_metric({"a": _scalar(1), "b": _scalar(2)}),
        render_chart=_chart))

    assert drawn == [], "多指标槽位画了图"
    assert res.images == {}
    assert any("多指标槽位不出图" in f for f in res.chart_failures), res.chart_failures


def test_multi_metric_separators_accept_fullwidth_and_dedupes():
    """全角逗号/分号都认，重复的指标只取一次（⛔ 别把同一个数算两遍）。"""
    res = _run(_one_slot_spec(), _per_metric({"a": _scalar(1), "b": _scalar(2)}),
               bindings={"总览.起数": "a；b，a"})

    assert res.ok_count == 2 and res.gap_count == 0


def test_multi_metric_slot_cap_is_visible_not_silent():
    """超过单槽位上限的指标**记成缺口**，⛔ 不许静默丢掉。"""
    names = [f"m{i}" for i in range(10)]
    res = _run(_one_slot_spec(),
               _per_metric({n: _scalar(i) for i, n in enumerate(names)}),
               bindings={"总览.起数": ",".join(names)})

    assert res.ok_count == 8 and res.gap_count == 2
    assert "超过单槽位指标上限" in "；".join(res.gaps)


def test_j2_gap_line_names_the_metric_not_just_the_slot():
    """缺口行必须说**是哪个指标**没取到数，⛔ 不能只给槽位 label。

    🔴 2026-10-28 实况：屏上是「分项.分项指标 — 调用失败：…该指标未配置默认表」，
    而「分项指标」是出厂模板里的**占位名**（`spec.py::REPORTS`），
    用户照着这行去语义库里根本不知道查哪个指标。
    变异：缺口行去掉 `（指标：…）` ⇒ 红。
    """
    res = _run(_spec(), _missing("取数失败"),
               bindings={"总览.起数": "accident_count"})

    assert "总览.起数（指标：accident_count） — " in res.gaps[0], res.gaps[0]
    # 未绑定的槽位没有指标名 ⇒ 不许写成空的 `（）`
    assert res.gaps[1].startswith("分项.可选 — "), res.gaps[1]
    assert "（）" not in "；".join(res.gaps)


def test_j2_all_slots_failed_marks_the_run_failed_but_keeps_the_skeleton():
    res = _run(_spec(), _missing("取数超时"))
    assert res.status == "failed" and res.ok_count == 0
    assert _headings(res.markdown) == ["总览", "分项"]


def test_empty_result_is_not_zero():
    """空结果 ≠ 0：正文写「该口径下没有数据」，⛔ 不写数字。"""
    async def _empty(metric, slot):
        return {"ok": True, "sql": "SELECT 1 WHERE 0", "columns": ["起数"],
                "rows": [], "row_count": 0}
    res = _run(_spec(), _empty, bindings={"总览.起数": "x"})
    assert "该口径下没有数据" in res.markdown
    assert "：0" not in res.markdown


# ═══════════════════════════════════════════════════════════
#  J3 · 每个 ok 槽位都能回指来源
# ═══════════════════════════════════════════════════════════

def test_j3_every_ok_slot_carries_metric_and_sql():
    """变异：证据里把 `sql` 抹掉 ⇒ 红（数字就追溯不回来了）。"""
    res = _run(_spec(), _ok, bindings={"总览.起数": "accident_count"})
    ok_slots = [s for sec in res.sections for s in sec["slots"] if s["ok"]]
    assert ok_slots, "夹具没造出任何成功槽位 ⇒ 这条判据在测空气"
    for s in ok_slots:
        assert s["metric"], "ok 槽位没有 metric"
        assert s["sql"], "ok 槽位没有口径 SQL ⇒ 数字无法回溯"
        assert s["kind"] == "metric"
    # evidence 的形状要与落库形状一致（§5.1）
    ev = res.evidence(report_id="fixture", version="1.0.0", trigger="chat")
    assert ev["report_id"] == "fixture" and ev["trigger"] == "chat"
    assert [sec["heading"] for sec in ev["sections"]] == ["总览", "分项"]


# ═══════════════════════════════════════════════════════════
#  槽位绑定（§3.1）
# ═══════════════════════════════════════════════════════════

def test_binding_decides_which_metric_is_fetched_and_unbound_is_a_gap():
    """变异：忽略 `bindings`、只读 `slot.metric` ⇒ 红（槽位永远取不到数）。"""
    seen: list[str] = []

    async def _rec(metric, slot):
        seen.append(metric)
        return {"ok": True, "sql": f"SELECT {metric}", "columns": ["v"],
                "rows": [[1]], "row_count": 1}

    res = _run(_spec(), _rec, bindings={"总览.起数": "accident_count"})
    assert seen == ["accident_count"]
    assert res.sections[0]["slots"][0]["metric"] == "accident_count"
    assert res.sections[1]["slots"][0]["reason"] == "未绑定指标"


def test_auto_bind_only_matches_exact_names():
    """🔴 只认精确同名：模糊/包含匹配会挑一个"差不多"的指标，而报告上看不出来。"""
    spec = ReportSpec(id="t", name="T", description="", sections=(
        SectionSpec(heading="总览", metrics=(
            MetricSlot(label="事故起数"), MetricSlot(label="死亡人数"))),))
    got = auto_bind_by_label(spec, ["事故起数", "死亡人数合计", " 死亡人数 "])
    assert got == {"总览.事故起数": "事故起数", "总览.死亡人数": "死亡人数"}


# ═══════════════════════════════════════════════════════════
#  J6 · 声明期自检（导入即抛）
# ═══════════════════════════════════════════════════════════

def _bad(**kw) -> dict:
    base = dict(id="bb", name="B", description="", version="1.0.0",
                sections=(SectionSpec(heading="总览", metrics=(MetricSlot(label="x"),)),))
    base.update(kw)
    return {"bb": ReportSpec(**base)}


@pytest.mark.parametrize("registry,needle", [
    # 重复章节标题 ⇒ 证据链按章对不上
    (_bad(sections=(SectionSpec(heading="总览", metrics=(MetricSlot(label="a"),)),
                    SectionSpec(heading="总览", metrics=(MetricSlot(label="b"),)))),
     "重复章节标题"),
    # 空 label ⇒ 空 metric 的槽位无法被绑定
    (_bad(sections=(SectionSpec(heading="总览", metrics=(MetricSlot(label="  "),)),)),
     "label 为空"),
    # 同章 label 重复 ⇒ 绑定键撞车，后一个静默顶掉前一个
    (_bad(sections=(SectionSpec(heading="总览", metrics=(MetricSlot(label="a"),
                                                          MetricSlot(label="a"))),)),
     "label 重复"),
    # 一个槽位都没有 ⇒ 那是文章不是报告
    (_bad(sections=(SectionSpec(heading="总览"),)), "一个数据槽位都没有"),
    # 模块名打错 ⇒ 这道门永远不生效
    (_bad(requires_modules=("nl2sq",)), "未知模块"),
    (_bad(version="1.0"), "version 不合形状"),
    (_bad(format="csv"), "不支持"),
])
def test_j6_declaration_self_check_raises(registry, needle):
    with pytest.raises(ValueError) as ei:
        validate_registry(registry)
    assert needle in str(ei.value)


def test_j6_slot_count_is_capped():
    many = tuple(MetricSlot(label=f"s{i}") for i in range(13))
    with pytest.raises(ValueError) as ei:
        validate_registry(_bad(sections=(SectionSpec(heading="总览", metrics=many),)))
    assert "超过上限" in str(ei.value)


def test_shipped_registry_passes_its_own_check():
    """出厂模板必须自洽 —— 否则**整个 app 起不来**（自检在 import 时跑）。"""
    from octoever.report.spec import REPORTS
    validate_registry(REPORTS)
    assert REPORTS, "出厂模板不能为空：空表 ⇒ report_generate 永远不装配（J5）"


# ═══════════════════════════════════════════════════════════
#  J5 · 模板表为空 ⇒ 工具不装配
# ═══════════════════════════════════════════════════════════

def _wire_build(monkeypatch, features):
    from octoever.agent.tools import build_tools
    from octoever.utils import tenant_features as tf
    from octoever.utils import tenant_mcp_ext as tme

    monkeypatch.setattr(tf, "get_features", lambda _tid: features)
    monkeypatch.setattr(tme, "builtin_tools_off", lambda _tid: frozenset())
    return build_tools


def test_j5_empty_registry_hides_report_tool(monkeypatch):
    """变异：去掉 `if _report_templates_available()` 这层 ⇒ 红。

    🔴 装一个"任何 report_id 都报不存在"的工具 = 给模型一个**调不动的名字**；
    它会撞一轮再回来，而且它并不知道自己少的是模板还是一整条能力。
    """
    from octoever.report import spec as report_spec

    build_tools = _wire_build(monkeypatch, {"nl2sql": True, "agent": True})
    ctx = ToolCtx(tenant_id="t_report")

    names = [s.name for s in build_tools("t_report", ctx)]
    assert "report_generate" in names, "出厂有模板 ⇒ 应当装配（否则本用例测的是空气）"

    monkeypatch.setattr(report_spec, "REPORTS", {})
    names = [s.name for s in build_tools("t_report", ctx)]
    assert "report_generate" not in names
    # 同一桶的邻居不受影响（闸门只管这一个工具）
    assert "file_export" in names and "notifications_list" in names


# ═══════════════════════════════════════════════════════════
#  工具接线（未知模板 / 参数形状 / 证据链落位）
# ═══════════════════════════════════════════════════════════

def _wire_tool(monkeypatch, *, with_store: bool = False):
    from octoever.utils import tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: {"nl2sql": True, "agent": True})
    if with_store:
        from octoever.semantic import store as sem_store

        class _S:
            metrics: list = []

            def ensure_loaded(self):
                pass

        monkeypatch.setattr(sem_store, "get_semantic_store", lambda _tid: _S())
    return ToolCtx(tenant_id="t_report", username="alice", conversation_id="c1")


def test_tool_lists_available_templates_for_unknown_id(monkeypatch):
    from octoever.agent.tools import _report_generate

    out = asyncio.run(_report_generate({"report_id": "nope"}, _wire_tool(monkeypatch)))
    assert "没有 id 为「nope」" in out and "data_overview" in out


def test_tool_rejects_non_object_bindings(monkeypatch):
    from octoever.agent.tools import _report_generate

    out = asyncio.run(_report_generate(
        {"report_id": "data_overview", "bindings": ["总览.核心指标"]}, _wire_tool(monkeypatch)))
    assert "必须是对象" in out


def test_tool_records_evidence_before_writing_the_file(monkeypatch):
    """🔴 证据链**先落**再写文件：正文脚注里的 `report_runs#id` 只能是真 id。

    变异：`record_run` 的 `trigger` 写死成 `"schedule"` ⇒ 红（定期与即时分不开）。
    """
    import octoever.agent.tools as T
    import octoever.report.builder as B
    import octoever.report.store as S

    recorded: dict = {}

    async def _fake_build(spec, *, bindings, fetch_metric, title_vars=None,
                          period=None,
                          results=None, sources=None, render_chart=None,
                          narrative=None):
        return B.BuildResult(markdown="# 报告\n\n## 总览\n", title="报告标题",
                             status="ok", ok_count=1, gap_count=0,
                             sections=({"heading": "总览", "slots": [{"ok": True}]},))

    def _fake_record(**kw):
        recorded.update(kw)
        return "run123"

    exported: dict = {}

    async def _fake_export(args, ctx, **kw):
        exported.update(args)
        exported.update(kw)
        return "FILEOK"

    monkeypatch.setattr(B, "build_report", _fake_build)
    monkeypatch.setattr(S, "record_run", _fake_record)
    monkeypatch.setattr(T, "_file_export", _fake_export)
    ctx = _wire_tool(monkeypatch, with_store=True)

    out = asyncio.run(T._report_generate({"report_id": "data_overview", "period": "本周"}, ctx))

    assert recorded["trigger"] == "chat"
    assert recorded["report_id"] == "data_overview"
    assert recorded["sections"] == [{"heading": "总览", "slots": [{"ok": True}]}]
    assert "report_runs#run123" in exported["content"], "正文脚注必须带真运行 id"
    assert exported["extra_images"] == {}, "🆕 B1c：报告画好的图必须原样交给导出"
    assert "FILEOK" in out and "report_runs#run123" in out


def test_tool_never_claims_a_run_id_when_recording_failed(monkeypatch):
    """证据链写不进去 ⇒ ⛔ 不许说「运行记录 #…」（模型会把它当真引用给用户）。"""
    import octoever.agent.tools as T
    import octoever.report.builder as B
    import octoever.report.store as S

    async def _fake_build(spec, *, bindings, fetch_metric, title_vars=None,
                          period=None,
                          results=None, sources=None, render_chart=None,
                          narrative=None):
        return B.BuildResult(markdown="# x\n", title="t", status="ok", ok_count=1,
                             gap_count=0, sections=())

    async def _fake_export(args, ctx, **kw):
        return "FILEOK"

    monkeypatch.setattr(B, "build_report", _fake_build)
    monkeypatch.setattr(S, "record_run", lambda **kw: None)
    monkeypatch.setattr(T, "_file_export", _fake_export)

    out = asyncio.run(T._report_generate({"report_id": "data_overview"},
                                         _wire_tool(monkeypatch, with_store=True)))
    assert "report_runs#" not in out
    assert "没有留下运行记录" in out


# ═══════════════════════════════════════════════════════════
#  B1b · 结果槽位：组合本次会话里已经查过的结果（判据 J7）
# ═══════════════════════════════════════════════════════════

def _combo_spec() -> ReportSpec:
    return ReportSpec(
        id="combo", name="组合报告", description="",
        sections=(SectionSpec(heading="汇总", results=(
            ResultSlot(label="各区事故"), ResultSlot(label="嫌疑人分布"))),),
        title_template="组合报告",
    )


def _entry(qid="q1", sql="SELECT 1", rows=(("A区", 3),)):
    return {"qid": qid, "source": "sql", "question": "…", "metric": "",
            "columns": ["辖区", "起数"], "rows": [list(r) for r in rows],
            "sql": sql, "row_count": len(rows),
            "rls_applied": False, "masked_columns": []}


def _run_combo(spec, results, sources, called=None):
    async def _f(metric, slot):
        if called is not None:
            called.append(metric)
        return {"ok": False, "reason": "不该被调用"}
    return asyncio.run(build_report(spec, fetch_metric=_f,
                                    results=results, sources=sources))


def test_j7_missing_qid_is_a_gap_and_never_borrows_another_result():
    """🔴 登记簿里只有 q1，模板要两条：第二条必须**标缺**，⛔ 不许拿 q1 顶上。

    这是 J7 的核心：顶替出来的报告每一行都是别的查询的数，而文档上完全看不出来。
    """
    called: list = []
    built = _run_combo(_combo_spec(), [_entry("q1")],
                       {"各区事故": "q1", "嫌疑人分布": "q9"}, called)

    slots = built.sections[0]["slots"]
    assert slots[0]["ok"] is True and slots[0]["qid"] == "q1"
    assert slots[0]["kind"] == "result" and slots[0]["sql"] == "SELECT 1"
    assert slots[1]["ok"] is False and slots[1]["qid"] == "q9"
    assert "q9" in slots[1]["reason"]
    # ⛔ 没有借用：缺口槽位的 sql / 行数为空，正文里也没有 q1 的数据行
    assert slots[1]["sql"] == "" and slots[1]["row_count"] == 0
    assert GAP_PREFIX in built.markdown
    assert "嫌疑人分布" in built.markdown and "B区" not in built.markdown
    assert built.status == "partial"
    # 结果槽位**不取数** —— 一次执行器调用都不该发生
    assert called == []


def test_result_slot_without_a_source_is_a_gap():
    built = _run_combo(_combo_spec(), [_entry("q1")], {})
    slots = built.sections[0]["slots"]
    assert [s["ok"] for s in slots] == [False, False]
    assert all("未指定来源" in s["reason"] for s in slots)


def test_result_slot_accepts_the_heading_dot_label_key():
    """`sources` 两种键都收：裸 label（设计稿写法）与「章节.槽位」（与 bindings 同形）。"""
    built = _run_combo(_combo_spec(), [_entry("q1")],
                       {"汇总.各区事故": "q1", "汇总.嫌疑人分布": "q1"})
    assert [s["ok"] for s in built.sections[0]["slots"]] == [True, True]


def test_registry_caps_entries_and_never_reuses_a_qid():
    """登记簿最多 10 条；🔴 丢了最老的之后，新编号**绝不能**复用旧编号。"""
    import octoever.agent.tools as T

    ctx = ToolCtx(tenant_id="t")
    # 12 次 > 容量 10 ⇒ 至少发生过两次淘汰。🔴 少登记一次就测不出"复用编号"那种写法：
    # `len()+1` 在第 11 次恰好等于 11 而**侥幸**正确，第 12 次才撞车。
    for i in range(12):
        T._register_result(ctx, source="sql", question=f"第{i}问",
                           data={"executed": True, "columns": ["n"], "rows": [[i]],
                                 "sql": f"SELECT {i}"})
    assert len(ctx.query_results) == T.MAX_REGISTERED_RESULTS == 10
    qids = [e["qid"] for e in ctx.query_results]
    assert len(set(qids)) == 10
    assert qids[-1] == "q12"          # 编号单调，不从 q1 重来
    assert ctx.query_results[0]["rows"] == [[2]]   # 丢的是最老的 q1、q2


def test_failed_query_is_not_registered():
    import octoever.agent.tools as T

    ctx = ToolCtx(tenant_id="t")
    assert T._register_result(ctx, source="sql", data={"executed": False}) is None
    assert T._register_result(ctx, source="sql",
                              data={"executed": True, "is_dml": True}) is None
    assert ctx.query_results == []


def test_metric_query_registers_and_hands_the_model_a_qid(monkeypatch):
    """🔴 `metric_query` 以前连 `last_query` 都不写 ⇒ 指标结果在登记簿里会整批缺席。"""
    import octoever.agent.loopback as loopback
    import octoever.agent.tools as T

    async def _fake(ctx, method, path, **kw):
        return True, {"executed": True, "metric": "事故起数", "sql": "SELECT 1",
                      "columns": ["n"], "rows": [[7]], "row_count": 1}

    monkeypatch.setattr(loopback, "fetch_json", _fake)
    ctx = ToolCtx(tenant_id="t")
    out = asyncio.run(T._metric_query({"metric": "事故起数"}, ctx))

    assert ctx.query_results[0]["qid"] == "q1"
    assert ctx.query_results[0]["source"] == "metric"
    assert "结果编号" in out and "q1" in out


def test_snapshot_never_carries_the_result_registry():
    """🔴 登记簿不进恢复快照（10 条 × 200 行会把快照撑大）；恢复后结果槽位如实标缺。"""
    from octoever.agent.loop import _snapshot_payload

    ctx = ToolCtx(tenant_id="t")
    ctx.query_results.append(_entry("q1"))
    ctx.last_query.update({"rows": [["y"]]})
    snap = _snapshot_payload([], [], [], 1, "q", ctx)
    assert "query_results" not in snap["ctx"]
    assert "last_query" not in snap["ctx"]


@pytest.mark.parametrize("registry, needle", [
    # 结果槽位 label 为空 ⇒ 模型没法填 sources
    ({"rr": ReportSpec(id="rr", name="n", description="", sections=(
        SectionSpec(heading="章", results=(ResultSlot(label="  "),)),))},
     "结果槽位 label 为空"),
    # 结果槽位 label **模板内**重复（跨章节也算）⇒ 两章静默拿同一份数据
    ({"rr": ReportSpec(id="rr", name="n", description="", sections=(
        SectionSpec(heading="一", results=(ResultSlot(label="同名"),)),
        SectionSpec(heading="二", results=(ResultSlot(label="同名"),)),))},
     "结果槽位 label 重复"),
])
def test_b1b_declaration_self_check_raises(registry, needle):
    with pytest.raises(ValueError) as e:
        validate_registry(registry)
    assert needle in str(e.value)


# ═══════════════════════════════════════════════════════════
#  B1c · 图表：每个槽位用**自己的**结果集画（判据 J4）
# ═══════════════════════════════════════════════════════════


def _chart_spec() -> ReportSpec:
    return ReportSpec(
        id="charty", name="带图报告", description="",
        sections=(SectionSpec(heading="分项", metrics=(
            MetricSlot(metric="起数", label="起数",
                       chart={"type": "bar", "x": "辖区", "series": ["起数"]}),
            MetricSlot(metric="破案", label="破案",
                       chart={"type": "bar", "x": "辖区", "series": ["破案"]}),
        )),),
        title_template="带图报告",
    )


async def _fetch_by_metric(metric, slot):
    # 🔴 每个指标给**不同的列**：拿别槽位的结果顶，列名就对不上。
    return {"ok": True, "sql": f"SELECT {metric}", "columns": ["辖区", metric],
            "rows": [["A区", 3], ["B区", 5]], "row_count": 2}


def _run_charts(spec, render, fetch=_fetch_by_metric, **kw):
    return asyncio.run(build_report(spec, fetch_metric=fetch, render_chart=render, **kw))


def test_j4_each_slot_charts_its_own_result_set():
    """🔴 图的数据只来自**该槽位**的结果 —— ⛔ 不是 `last_query`、⛔ 不是第一个槽位。"""
    calls: list = []

    async def _render(chart, dataset):
        calls.append((dict(chart), dataset))
        return b"PNG%d" % len(calls), ""

    built = _run_charts(_chart_spec(), _render)

    assert [c[1]["columns"] for c in calls] == [["辖区", "起数"], ["辖区", "破案"]]
    assert [c[0]["series"] for c in calls] == [["起数"], ["破案"]]
    assert "![起数](chart:report:0.m0)" in built.markdown
    assert "![破案](chart:report:0.m1)" in built.markdown
    # 图片键**逐字**等于正文里的地址（`doc_export.image_bytes` 按地址原样查）
    assert set(built.images) == {"chart:report:0.m0", "chart:report:0.m1"}
    assert built.chart_failures == ()


def test_chart_failure_is_one_line_and_never_a_source_fence():
    """画不出来 ⇒ 正文留**一行说明**，⛔ 不留 ` ```chart ` 围栏。

    围栏的数据来自 `ctx.last_query`（一次 run 只有一份）—— 留在报告里就是把
    别的查询的数当成这张图。
    """

    async def _boom(chart, dataset):
        return None, "图形渲染后端不可用"

    built = _run_charts(_chart_spec(), _boom)

    assert built.images == {}
    assert built.markdown.count("（图表未能生成：图形渲染后端不可用）") == 2
    assert "```" not in built.markdown
    assert len(built.chart_failures) == 2
    assert built.chart_failures[0].startswith("起数 — ")


def test_chart_is_skipped_for_a_gap_slot_and_a_raising_renderer_degrades():
    """缺口槽位根本不画；渲染器抛异常也只降级成一行说明（⛔ 不拖垮整份报告）。"""
    calls: list = []

    async def _boom(chart, dataset):
        calls.append(1)
        raise RuntimeError("boom")

    gap = _run_charts(_chart_spec(), _boom, fetch=_missing("指标不存在"))
    assert calls == [], "缺口槽位不该去画图"
    assert gap.images == {} and gap.chart_failures == ()

    built = _run_charts(_chart_spec(), _boom)
    assert len(calls) == 2 and built.images == {}
    assert "图表渲染出错（RuntimeError）" in built.markdown
    assert "## 分项" in built.markdown, "一张图炸了⛔ 不能把正文一起炸掉"


def test_result_slot_charts_its_own_registered_rows():
    """结果槽位的图也用自己的那份（登记簿里的行），键是 `chart:report:<章>.r<序>`。"""
    calls: list = []

    async def _render(chart, dataset):
        calls.append(dataset)
        return b"PNG", ""

    spec = ReportSpec(
        id="combochart", name="组合图", description="",
        sections=(SectionSpec(heading="汇总", results=(
            ResultSlot(label="各区事故",
                       chart={"type": "bar", "x": "辖区", "series": ["起数"]}),)),),
        title_template="组合图",
    )
    built = asyncio.run(build_report(
        spec, fetch_metric=_missing("不该被调用"),
        results=[_entry("q1", rows=(("A区", 9),))],
        sources={"各区事故": "q1"}, render_chart=_render))

    assert calls[0]["rows"] == [["A区", 9]]
    assert "![各区事故](chart:report:0.r0)" in built.markdown
    assert set(built.images) == {"chart:report:0.r0"}


def test_report_passes_rendered_images_to_the_exporter(monkeypatch):
    """🔴 画好的图必须**原样**交给 `_file_export`，否则文档里只剩一个坏链接。"""
    import octoever.agent.tools as T
    import octoever.report.builder as B
    import octoever.report.store as S

    seen: dict = {}

    async def _fake_build(spec, *, bindings, fetch_metric, title_vars=None,
                          period=None,
                          results=None, sources=None, render_chart=None,
                          narrative=None):
        # 报告走的是 docx ⇒ 调用方必须传了画图口
        assert render_chart is not None, "docx 报告必须能插图"
        return B.BuildResult(markdown="# x\n", title="t", status="ok", ok_count=1,
                             images={"chart:report:0.m0": b"PNG"},
                             chart_failures=("起数 — 渲染超时",))

    async def _fake_export(args, ctx, **kw):
        seen.update(kw)
        return "FILEOK"

    monkeypatch.setattr(B, "build_report", _fake_build)
    monkeypatch.setattr(S, "record_run", lambda **kw: None)
    monkeypatch.setattr(T, "_file_export", _fake_export)

    out = asyncio.run(T._report_generate({"report_id": "data_overview"},
                                         _wire_tool(monkeypatch, with_store=True)))
    assert seen["extra_images"] == {"chart:report:0.m0": b"PNG"}
    assert "没有画出来" in out and "起数 — 渲染超时" in out


# ═══════════════════════════════════════════════════════════
#  B1c · 叙述合并（一次调用 / 标题是平台的 / 失败不拖垮报告）
# ═══════════════════════════════════════════════════════════

def _narr_spec() -> ReportSpec:
    """三章：有数据的叙述章 / 不要叙述的章 / 零槽位的纯叙述章（结论）。"""
    return ReportSpec(
        id="narr", name="叙述夹具", description="",
        sections=(
            SectionSpec(heading="总览", metrics=(MetricSlot(label="起数"),),
                        narrative=True, narrative_hint="一句话说明总体情况"),
            SectionSpec(heading="附注", narrative=False),
            SectionSpec(heading="结论", narrative=True),
        ),
        title_template="叙述夹具",
    )


def test_narrative_is_one_call_covering_only_narrative_sections():
    """🔴 整份报告**只调一次**模型，且请求里⛔ 没有 `narrative=False` 的章。

    每章一次 = 成本按章线性涨，且章与章互相看不见（`结论` 要引用前两章的数）。
    变异：把 `if not sec.narrative: continue` 去掉 ⇒ 「附注」进了请求 ⇒ 红。
    """
    calls: list = []

    async def _narr(payload):
        calls.append(payload)
        # 模型"顺手"给非叙述章也写了一段 —— 它压根没在请求里看到那一章。
        return {"总览": "总体平稳。", "结论": "重点关注 A 区。", "附注": "不该出现"}, ""

    built = asyncio.run(build_report(_narr_spec(), bindings={"总览.起数": "a"},
                                     fetch_metric=_ok, narrative=_narr))

    assert len(calls) == 1, "叙述整份只调一次"
    assert [p["章节"] for p in calls[0]] == ["总览", "结论"], "narrative=False 的章⛔ 不进请求"
    assert built.narrative_error == ""
    assert set(built.narrative_sections) == {"总览", "结论"}
    assert "总体平稳。" in built.markdown
    assert built.markdown.index("重点关注 A 区。") > built.markdown.index("| 辖区 |"), \
        "叙述必须排在**本章数据之后**（人才能拿表格核对它说的话）"
    assert "不该出现" not in built.markdown, "模型给非叙述章写的字必须被丢弃"


def test_narrative_cannot_add_headings_and_long_text_is_capped():
    """章节标题是**平台的**：模型正文里以 `#` 开头的行一律丢掉，只认清单里的标题。

    变异：去掉 `sanitize_paragraph` 里那道 `#` 过滤 ⇒ 伪造章节留下来 ⇒ 红。
    否则"同一模板两遍标题序列逐字一致"（J1）在**读者眼里**就破了，
    而 `ReportSpec` 那边完全看不出来。
    """
    from octoever.report.narrative import (
        MAX_PARAGRAPH_CHARS,
        parse_narrative,
        sanitize_paragraph,
    )

    assert sanitize_paragraph("正文\n## 伪造章节\n更多") == "正文\n更多"
    assert sanitize_paragraph("```\n代码\n```\n正文") == "正文"

    texts, why = parse_narrative('{"总览": "好", "乱写的章": "x"}', ["总览"])
    assert texts == {"总览": "好"} and why == "", "清单外的标题一律丢弃（⛔ 归一、⛔ 挂到别的章）"
    assert parse_narrative("不是 JSON", ["总览"]) == ({}, "模型返回的不是 JSON 对象")
    assert sanitize_paragraph("长" * (MAX_PARAGRAPH_CHARS + 50)).endswith("…")


def test_narrative_failure_keeps_the_report_and_says_so():
    """叙述失败 ⇒ 报告照出（章节/表格全在），**原因如实写**，⛔ 不静默。

    变异：`narrative_error` 写死空串 / 去掉零槽位章那句提示 ⇒ 红。
    🔴 "报告出了但没有叙述"与"模型没理我们"是两件事，用户该分得清。
    """
    async def _bad(payload):
        return {}, "叙述生成超时（超过 45 秒）"

    built = asyncio.run(build_report(_narr_spec(), bindings={"总览.起数": "a"},
                                     fetch_metric=_ok, narrative=_bad))

    assert built.status == "ok", "叙述是可选面，⛔ 不改变报告本身的成败"
    assert built.narrative_error == "叙述生成超时（超过 45 秒）"
    assert _headings(built.markdown) == ["总览", "附注", "结论"], "失败⛔ 不许吃掉章节"
    assert "（叙述未能生成：叙述生成超时（超过 45 秒））" in built.markdown
    assert built.markdown.count("叙述未能生成") == 1, \
        "只有**零槽位**的章才补这句话（有数据的章已经能自证）"


def test_no_narrative_when_the_caller_opted_out():
    """`narrative=None`（判据/纯原文场景）⇒ 既不说话也不调模型。"""
    built = _run(_narr_spec(), _ok, bindings={"总览.起数": "a"})
    assert built.narrative_error == "" and built.narrative_sections == ()
    assert "叙述未能生成" not in built.markdown


def test_narrative_payload_truncates_rows_and_states_the_total():
    """提示词里每槽位只给前 N 行，并把**真实总行数**一起给 —— 否则它会写"全部辖区"。"""
    from octoever.report.narrative import PROMPT_MAX_ROWS

    rows = [[f"区{i}", i] for i in range(PROMPT_MAX_ROWS + 5)]
    seen: dict = {}

    async def _fetch(metric, slot):
        return {"ok": True, "sql": "SELECT 1", "columns": ["辖区", "起数"],
                "rows": rows, "row_count": len(rows)}

    async def _narr(payload):
        seen["p"] = payload
        return {}, ""

    asyncio.run(build_report(_spec(), bindings={"总览.起数": "a"},
                             fetch_metric=_fetch, narrative=_narr))
    slot = seen["p"][0]["数据"][0]
    assert len(slot["行"]) == PROMPT_MAX_ROWS
    assert slot["总行数"] == len(rows), "截断的同时必须给出真实总行数"


def test_shipped_template_has_the_narrative_conclusion_chapter():
    """出厂模板 = 三章（结论是纯叙述章）+ 版本 1.1.0 + 分项槽位由结果集推导轴。

    变异：`version` 写回 1.0.0 ⇒ 红。🔴 版本进证据链（§7 R4）：改了模板形状不抬版本，
    历史 run 与今天的模板就分不开了。
    """
    from octoever.report.spec import REPORTS

    spec = REPORTS["data_overview"]
    assert [s.heading for s in spec.sections] == ["总览", "分项", "结论"]
    assert spec.version == "1.1.0"
    conclusion = spec.sections[-1]
    assert not conclusion.metrics and not conclusion.results, "结论章是纯叙述章（零槽位）"
    assert conclusion.narrative is True
    assert spec.sections[1].metrics[0].chart.get("auto") is True, \
        "分项槽位声明期不知道列名 ⇒ 只能由结果集推导轴（见 spec 模块头末段）"


# ═══════════════════════════════════════════════════════════
#  B2：计划级自定义结构（`apply_override` / `resolve_spec`）
# ═══════════════════════════════════════════════════════════

def test_override_inherits_slot_semantics_by_exact_label():
    """🔴 槽位口径按 **label 逐字** 从基础模板继承；改标题⛔ 不许改掉口径。

    否则「分项指标」那张自动推导轴的图、它的 `required=False`，都会在某次改标题后
    悄悄变回默认（干净槽位 = 无图、必需）—— 界面上完全看不出来。
    """
    from octoever.report.spec import REPORTS, apply_override

    base = REPORTS["data_overview"]
    out = apply_override(base, {
        "title_template": "自定义（{period}）",
        "sections": [
            {"heading": "新的第一章", "slots": ["核心指标"]},
            {"heading": "新的第二章", "slots": ["分项指标"]},
        ],
    })
    assert [s.heading for s in out.sections] == ["新的第一章", "新的第二章"]
    assert out.title_template == "自定义（{period}）"
    assert out.sections[1].metrics[0].chart == {"type": "bar", "auto": True}, \
        "同名槽位的图表声明必须继承"
    assert out.sections[1].metrics[0].required is False
    # 基础模板里没有的 label ⇒ 干净槽位（无图、必需），⛔ 不拿相近的顶替
    loose = apply_override(base, {"sections": [{"heading": "x", "slots": ["没见过的"]}]})
    assert loose.sections[0].metrics[0].label == "没见过的"
    assert not loose.sections[0].metrics[0].chart

    # 同名章节的「要不要模型写一段」与它的写作要求同样继承：
    # 只发 `{"heading": "结论"}` 时 ⛔ 不许把叙述静默关掉（那会剩一个空标题）。
    # ⚠️ 必须带至少一个数据槽位：`validate_registry` 的「只有叙述 = 不是报告」那条
    # 对覆盖结构同样生效（apply_override 复用它，⛔ 不另写一套）。写这一句是
    # **修正测试自己的疏漏**，不是放宽判据。
    keep = apply_override(base, {"sections": [{"heading": "结论", "slots": ["核心指标"]}]})
    assert keep.sections[0].narrative is True
    assert keep.sections[0].narrative_hint
    # 显式给了就听显式的（`false` 是用户真的不要这段）
    off = apply_override(base, {"sections": [
        {"heading": "结论", "slots": ["核心指标"], "narrative": False}]})
    assert off.sections[0].narrative is False


@pytest.mark.parametrize("override,needle", [
    ({"sections": [{"heading": "A", "slots": ["x", "x"]}]}, "重复"),
    ({"sections": [{"heading": "A"}, {"heading": "A"}]}, "重复"),
    ({"sections": []}, "至少要有一章"),
    ({"sections": [{"heading": "A"}], "sectons": []}, "sectons"),
    ({"sections": [{"heading": "  "}]}, "不能为空"),
    ({"sections": [{"heading": "A"}], "format": "xlsx"}, "导出格式"),
])
def test_override_rejects_broken_structures(override, needle):
    """结构坏了必须**报出来**，⛔ 不静默忽略（用户以为改生效了是最难自查的一类）。"""
    from octoever.report.spec import REPORTS, SpecOverrideError, apply_override

    with pytest.raises(SpecOverrideError) as ei:
        apply_override(REPORTS["data_overview"], override)
    assert needle in str(ei.value)


def test_resolve_spec_never_falls_back_when_the_override_is_broken():
    """🔴 判不出来就是 `(None, 原因)` —— 调用方必须当真。

    回落到出厂结构的话，收件人会收到一份"章节不对、又没人告诉他"的报告，
    而且下一期照样这样跑。少发一期是可解释的，发错一期是误导。
    """
    from octoever.report.spec import resolve_spec

    spec, err = resolve_spec("data_overview", None)
    assert spec is not None and err == ""

    spec, err = resolve_spec("data_overview", {"sections": [{"heading": "A", "slots": ["x", "x"]}]})
    assert spec is None and "自定义结构不合法" in err

    spec, err = resolve_spec("nope", None)
    assert spec is None and "模板不存在" in err


def test_derive_spec_only_guesses_when_the_shape_is_unambiguous():
    """推导轴**只认无歧义的形状**：一列分类 + 数值列。判不出来就报原因，⛔ 不猜。

    变异：`if len(text_cols) > 1:` 改成 `if False:` ⇒ 两个分类列时挑第一个 ⇒ 红。
    猜错的图"看着挺对"，可横轴是另一列 —— 比没有图更误导人。
    """
    from octoever.utils.chart_spec import derive_spec

    spec, why = derive_spec(["辖区", "起数"], [["A", 3], ["B", 5]])
    assert (spec["x"], spec["series"], why) == ("辖区", ["起数"], "")

    two_text, why2 = derive_spec(["辖区", "类型", "起数"], [["A", "x", 3]])
    assert two_text is None and "多个分类列" in why2

    one_text, why3 = derive_spec(["辖区"], [["A"]])
    assert one_text is None and "没有数值列" in why3

    all_text, why4 = derive_spec(["辖区", "类型"], [["A", "x"]])
    assert all_text is None and "多个分类列" in why4


# ═══════════════════════════════════════════════════════════
#  变异装置（`python scripts/mutate.py tests/test_report_spec.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("B1a-1 缺口写成 0", "src/octoever/report/builder.py",
     '        return [] if not slot.required else [f"{GAP_PREFIX}{res.reason}", ""]\n',
     '        return [] if not slot.required else [f"- **{res.label}**：0", ""]\n',
     "tests/test_report_spec.py::test_j2_missing_metric_is_a_gap_not_a_zero"),

    ("B1a-2 章节标题被动态改写", "src/octoever/report/builder.py",
     '        lines.append(f"## {sec.heading}")\n',
     '        lines.append(f"## {sec.heading}（{len(sec.metrics)} 项）")\n',
     "tests/test_report_spec.py::test_j1_heading_sequence_is_the_templates_and_is_stable"),

    ("B1a-3 证据里丢掉口径 SQL", "src/octoever/report/builder.py",
     '            "sql": self.sql,\n',
     '            "sql": "",\n',
     "tests/test_report_spec.py::test_j3_every_ok_slot_carries_metric_and_sql"),

    ("B1a-4 空模板表也装配", "src/octoever/agent/tools.py",
     "        if _report_templates_available():\n"
     "            specs += [REPORT_GENERATE]\n",
     "        specs += [REPORT_GENERATE]\n",
     "tests/test_report_spec.py::test_j5_empty_registry_hides_report_tool"),

    ("B1a-5 忽略显式绑定", "src/octoever/report/builder.py",
     '            metric = bind.get(key, "").strip() or slot.metric.strip()\n',
     '            metric = slot.metric.strip()\n',
     "tests/test_report_spec.py::test_binding_decides_which_metric_is_fetched_and_unbound_is_a_gap"),

    ("B1a-6 运行记录来源写死 schedule", "src/octoever/agent/tools.py",
     '        trigger="chat", status=built.status, title=built.title,\n',
     '        trigger="schedule", status=built.status, title=built.title,\n',
     "tests/test_report_spec.py::test_tool_records_evidence_before_writing_the_file"),

    # ── B1b ──
    ("B1b-1 qid 缺失时拿别的结果顶", "src/octoever/report/builder.py",
     "    entry = by_qid.get(qid)\n    if entry is None:\n",
     "    entry = by_qid.get(qid)\n"
     "    if entry is None and by_qid:\n"
     "        entry = next(iter(by_qid.values()))\n"
     "    if entry is None:\n",
     "tests/test_report_spec.py::test_j7_missing_qid_is_a_gap_and_never_borrows_another_result"),

    ("B1b-2 编号用 len()+1 ⇒ 淘汰后复用", "src/octoever/agent/tools.py",
     '    qid = f"q{max(used) + 1 if used else 1}"\n',
     '    qid = f"q{len(reg) + 1}"\n',
     "tests/test_report_spec.py::test_registry_caps_entries_and_never_reuses_a_qid"),

    ("B1b-3 指标结果不登记", "src/octoever/agent/tools.py",
     '    qid = _register_result(ctx, source="metric", data=data, question=metric,\n'
     '                           metric=str(data.get("metric") or metric))\n',
     '    qid = ""\n',
     "tests/test_report_spec.py::test_metric_query_registers_and_hands_the_model_a_qid"),

    ("B1b-4 登记簿跟着快照走", "src/octoever/agent/loop.py",
     '        "ctx": {k: v for k, v in asdict(ctx).items()\n'
     '                if k not in ("last_query", "query_results")},\n',
     '        "ctx": {k: v for k, v in asdict(ctx).items() if k != "last_query"},\n',
     "tests/test_report_spec.py::test_snapshot_never_carries_the_result_registry"),

    # ── B1c ──
    ("B1c-1 图表拿第一个槽位的数据顶", "src/octoever/report/builder.py",
     '            lines.extend(await _chart_lines(slot, res, f"chart:report:{si}.{kind}{idx}"))\n',
     '            lines.extend(await _chart_lines(slot, by_key[(si, 0)], f"chart:report:{si}.{kind}{idx}"))\n',
     "tests/test_report_spec.py::test_j4_each_slot_charts_its_own_result_set"),

    ("B1c-2 画不出来就静默丢掉", "src/octoever/report/builder.py",
     '            return [f"（图表未能生成：{why or \'原因未知\'}）", ""]\n',
     '            return []\n',
     "tests/test_report_spec.py::test_chart_failure_is_one_line_and_never_a_source_fence"),

    ("B1c-3 缺口槽位也画图", "src/octoever/report/builder.py",
     "        if render_chart is None or not slot.chart or not res.ok:\n",
     "        if render_chart is None or not slot.chart:\n",
     "tests/test_report_spec.py::test_chart_is_skipped_for_a_gap_slot_and_a_raising_renderer_degrades"),

    ("B1c-4 画好的图不交给导出", "src/octoever/agent/tools.py",
     '        {"content": content, "format": spec.format, "title": built.title}, ctx,\n'
     '        extra_images=built.images)\n',
     '        {"content": content, "format": spec.format, "title": built.title}, ctx)\n',
     "tests/test_report_spec.py::test_report_passes_rendered_images_to_the_exporter"),

    # ── B1c 叙述合并 ──
    ("B1c-5 叙述里允许模型造标题", "src/octoever/report/narrative.py",
     '        if line.strip().startswith("#"):\n            continue\n',
     '        if False:\n            continue\n',
     "tests/test_report_spec.py::test_narrative_cannot_add_headings_and_long_text_is_capped"),

    ("B1c-6 叙述失败仍当没事", "src/octoever/report/builder.py",
     "        narrative_error=narrative_error,\n",
     '        narrative_error="",\n',
     "tests/test_report_spec.py::test_narrative_failure_keeps_the_report_and_says_so"),

    ("B1c-7 空章叙述没写成留空标题", "src/octoever/report/builder.py",
     "        elif sec.narrative and narrative is not None and not slot_dicts:\n",
     "        elif False and not slot_dicts:\n",
     "tests/test_report_spec.py::test_narrative_failure_keeps_the_report_and_says_so"),

    ("B1c-8 非叙述章也进请求", "src/octoever/report/narrative.py",
     "        if not sec.narrative:\n            continue\n",
     "        if False:\n            continue\n",
     "tests/test_report_spec.py::test_narrative_is_one_call_covering_only_narrative_sections"),

    ("B1c-9 图表轴在多分类列时猜第一个", "src/octoever/utils/chart_spec.py",
     "    if len(text_cols) > 1:\n", "    if False:\n",
     "tests/test_report_spec.py::test_derive_spec_only_guesses_when_the_shape_is_unambiguous"),

    ("B1c-10 模板改了形状却没抬版本", "src/octoever/report/spec.py",
     '        version="1.1.0",\n', '        version="1.0.0",\n',
     "tests/test_report_spec.py::test_shipped_template_has_the_narrative_conclusion_chapter"),

    # ── B1i 一个槽位并列多个指标 ──
    ("B1i-1 形状不同的结果硬拼成一张表", "src/octoever/report/builder.py",
     "    if all(len(p.columns) == 1 and len(p.rows) == 1 for p in ok):\n",
     "    if True:\n",
     "tests/test_report_spec.py::test_multi_metric_slot_never_joins_results_with_different_shapes"),

    ("B1i-2 挂掉的那个指标静默消失", "src/octoever/report/builder.py",
     "    if bad:\n",
     "    if False:\n",
     "tests/test_report_spec.py::test_multi_metric_slot_partial_failure_keeps_the_rows_and_names_the_missing"),

    ("B1i-3 多指标按槽位计数（挂 3 个也显示全成功）", "src/octoever/report/builder.py",
     "            for part in (res.parts or (res,)):\n",
     "            for part in (res,):\n",
     "tests/test_report_spec.py::test_multi_metric_slot_collapses_into_one_table"),

    ("B1i-4 超上限的指标静默丢掉", "src/octoever/report/builder.py",
     "        dropped = metrics[MAX_METRICS_PER_SLOT:]\n",
     "        dropped = []\n",
     "tests/test_report_spec.py::test_multi_metric_slot_cap_is_visible_not_silent"),

    # ── B2 计划级自定义结构 ──
    ("B2-9 槽位口径不按 label 继承（改标题就换口径）", "src/octoever/report/spec.py",
     "            metrics=tuple(base_metrics.get(label) or MetricSlot(label=label)",
     "            metrics=tuple(MetricSlot(label=label)",
     "tests/test_report_spec.py::test_override_inherits_slot_semantics_by_exact_label"),

    ("B2-10 不认识的键静默忽略", "src/octoever/report/spec.py",
     "    if unknown:\n"
     "        raise SpecOverrideError(f\"不认识的字段：{'、'.join(sorted(unknown))}\")\n",
     "    if False:\n"
     "        raise SpecOverrideError(f\"不认识的字段：{'、'.join(sorted(unknown))}\")\n",
     "tests/test_report_spec.py::test_override_rejects_broken_structures"),

    ("B2-11 结构坏了回落到出厂结构", "src/octoever/report/spec.py",
     '    except SpecOverrideError as e:\n'
     '        return None, f"自定义结构不合法：{e}"',
     "    except SpecOverrideError as e:\n        return base, \"\"",
     "tests/test_report_spec.py::test_resolve_spec_never_falls_back_when_the_override_is_broken"),

    # ── B1h 缺口行带指标名 ──
    ("B1h-1 缺口行只给占位槽位名", "src/octoever/report/builder.py",
     "                if res.metric:\n"
     '                    gap_at += f"（指标：{res.metric}）"\n',
     "                if False:\n"
     '                    gap_at += f"（指标：{res.metric}）"\n',
     "tests/test_report_spec.py::test_j2_gap_line_names_the_metric_not_just_the_slot"),
]

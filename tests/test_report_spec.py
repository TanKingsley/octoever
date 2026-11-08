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


def _one_slot_spec(chart: dict | None = None, output: str = "") -> ReportSpec:
    """只有一个必需槽位的模板 —— 多指标用例的计数断言不该被别的槽位搅乱。"""
    return ReportSpec(
        id="fixture", name="夹具报告", description="",
        sections=(SectionSpec(heading="总览", metrics=(
            MetricSlot(label="起数", chart=chart or {}, output=output),)),),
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


def test_multi_metric_slot_draws_a_comparison_by_metric_name():
    """🆕 批 3b：单值指标并列 ⇒ 画**指标对比图**（⛔ 不是拼表，也⛔ 不是不画）。

    多行/多列的结果仍不画（见 `test_multi_metric_slot_refuses_to_combine_multi_row_results`）。
    """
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

    assert drawn == [{"columns": ["指标", "值"], "rows": [["a", 1], ["b", 2]]}]
    assert res.images == {"chart:report:0.m0": b"png"}
    assert res.chart_failures == ()
    assert "![起数](chart:report:0.m0)" in res.markdown


def test_multi_metric_slot_needs_no_declared_chart_to_draw_the_comparison():
    """🆕 2026-11-04：绑多个指标 ⇒ **不声明图型也能画对比图**（屏上承诺过）。

    用户实测：槽位设了「只出图」+ 绑了两个指标 ⇒ 屏上得到
    「图表未能生成：槽位没有声明图型或分组维度，已改用表格」。根因是
    `if not slot.chart` 那句挡在 parts 分支**之前** ⇒ 多指标对比图这条路
    **一次也没兑现过**。这里钉住：`chart={}` + `output="chart"` 仍出图。
    """
    drawn: list = []

    def _chart(chart, dataset):
        async def _go():
            drawn.append((chart, dataset))
            return b"png", ""
        return _go()

    res = asyncio.run(build_report(
        _one_slot_spec(output="chart"),
        bindings={"总览.起数": "a,b"},
        fetch_metric=_per_metric({"a": _scalar(1), "b": _scalar(2)}),
        render_chart=_chart))

    assert len(drawn) == 1, "多指标槽位没去画图（又回落成表格了）"
    chart, dataset = drawn[0]
    assert chart == {"auto": True}, "没声明的图型必须走 auto 推导"
    assert dataset == {"columns": ["指标", "值"], "rows": [["a", 1], ["b", 2]]}
    assert res.images == {"chart:report:0.m0": b"png"}
    assert res.chart_failures == ()
    assert "图表未能生成" not in res.markdown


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


def _output_spec(output: str) -> ReportSpec:
    return ReportSpec(
        id="out", name="输出形式", description="",
        sections=(SectionSpec(heading="总览", metrics=(
            MetricSlot(metric="起数", label="起数", dimensions=("辖区",),
                       chart={"type": "bar", "x": "辖区", "series": ["起数"]},
                       output=output),)),),
        requires_modules=())


def test_output_chart_only_drops_the_table_and_falls_back_when_the_chart_fails():
    """🆕 批 3：只出图 ⇒ 不出表；**画不出来时回落表格**并写明原因（⛔ 空章）。"""
    async def _ok(chart, dataset):
        return b"png", ""

    async def _bad(chart, dataset):
        return None, "轴推导失败"

    drawn = _run_charts(_output_spec("chart"), _ok)
    assert "![起数](chart:report:0.m0)" in drawn.markdown
    assert "| 辖区 | 起数 |" not in drawn.markdown

    fell_back = _run_charts(_output_spec("chart"), _bad)
    assert "（图表未能生成：轴推导失败，已改用表格）" in fell_back.markdown
    assert "| 辖区 | 起数 |" in fell_back.markdown
    assert any("轴推导失败" in f for f in fell_back.chart_failures)


def test_output_table_only_never_calls_the_renderer():
    calls = []

    async def _render(chart, dataset):
        calls.append(dict(chart))
        return b"png", ""

    built = _run_charts(_output_spec("table"), _render)
    assert calls == []
    assert "chart:report" not in built.markdown
    assert "| 辖区 | 起数 |" in built.markdown


def test_slot_chart_kind_is_a_closed_set_at_save_time():
    """🔴 图型写错一个字母：以前保存成功、周日出报告时才发现「图没画出来」。
    现在结构/计划保存就 400（模板与计划共用 `_slot_extra`）。"""
    from octoever.report.spec import REPORTS, SpecOverrideError, apply_override

    base = REPORTS["data_overview"]
    bad = {"sections": [{"heading": "总览", "slots": [
        {"label": "核心指标", "chart": {"type": "radar", "auto": True}}]}]}
    with pytest.raises(SpecOverrideError):
        apply_override(base, bad)

    ok = {"sections": [{"heading": "总览", "slots": [
        {"label": "核心指标", "chart": {"type": "Pie", "auto": True}}]}]}
    spec = apply_override(base, ok)
    assert spec.sections[0].metrics[0].chart["type"] == "Pie"

    # "auto" / 不给 type 都是合法值（按数据形状挑），⛔ 别把它们也拦掉。
    auto = {"sections": [{"heading": "总览", "slots": [
        {"label": "核心指标", "chart": {"type": "auto", "auto": True}}]}]}
    assert apply_override(base, auto).sections[0].metrics[0].chart["type"] == "auto"


def test_slot_output_is_a_closed_set_at_save_time():
    """🆕 批 3：输出形式写错一个词 = 整份报告少一张图或多一张表 ⇒ 保存即拦。"""
    from octoever.report.spec import REPORTS, SpecOverrideError, apply_override

    base = REPORTS["data_overview"]
    bad = {"sections": [{"heading": "总览", "slots": [
        {"label": "核心指标", "output": "picture"}]}]}
    with pytest.raises(SpecOverrideError):
        apply_override(base, bad)

    ok = {"sections": [{"heading": "总览", "slots": [
        {"label": "核心指标", "output": "chart"}]}]}
    assert apply_override(base, ok).sections[0].metrics[0].output == "chart"


def test_plan_slot_outputs_only_override_keeps_following_the_template():
    """🆕 批 3b：只配输出 ⇒ **不带 `sections`**，结构仍跟随模板（⛔ 不固化）。"""
    from octoever.report.spec import REPORTS, apply_override

    base = REPORTS["data_overview"]
    out = apply_override(base, {"slot_outputs": {"总览.核心指标": "chart"}})
    assert [(s.heading, tuple(m.label for m in s.metrics)) for s in out.sections] == [
        (s.heading, tuple(m.label for m in s.metrics)) for s in base.sections]
    assert out.sections[0].metrics[0].output == "chart"
    # 没点名的槽位一个字节都不变。
    assert out.sections[1].metrics[0].output == base.sections[1].metrics[0].output


def test_plan_slot_outputs_wins_over_the_slot_object():
    from octoever.report.spec import REPORTS, apply_override

    out = apply_override(REPORTS["data_overview"], {
        "sections": [{"heading": "总览", "slots": [
            {"label": "核心指标", "output": "table"}]}],
        "slot_outputs": {"总览.核心指标": "chart"},
    })
    assert out.sections[0].metrics[0].output == "chart"


@pytest.mark.parametrize("bad", [
    {"slot_outputs": {"总览.没有这个槽位": "chart"}},
    {"slot_outputs": {"总览.核心指标": "picture"}},
    {"slot_outputs": []},
])
def test_plan_slot_outputs_rejects_unknown_slots_and_values(bad):
    from octoever.report.spec import REPORTS, SpecOverrideError, apply_override

    with pytest.raises(SpecOverrideError):
        apply_override(REPORTS["data_overview"], bad)


def test_plan_slot_charts_only_override_keeps_following_the_template():
    """🆕 2026-11-04：只配图型 ⇒ **不带 `sections`**，结构仍跟随模板（⛔ 不固化）。"""
    from octoever.report.spec import REPORTS, apply_override

    base = REPORTS["data_overview"]
    out = apply_override(base, {"slot_charts": {"总览.核心指标": "pie"}})
    assert [(s.heading, tuple(m.label for m in s.metrics)) for s in out.sections] == [
        (s.heading, tuple(m.label for m in s.metrics)) for s in base.sections]
    chart = out.sections[0].metrics[0].chart
    assert chart.get("type") == "pie" and chart.get("auto") is True
    # 没点名的槽位一个字节都不变。
    assert out.sections[1].metrics[0].chart == base.sections[1].metrics[0].chart


def test_plan_slot_charts_wins_over_the_slot_object_and_auto_clears_the_type():
    from octoever.report.spec import REPORTS, apply_override

    fixed = apply_override(REPORTS["data_overview"], {
        "sections": [{"heading": "总览", "slots": [
            {"label": "核心指标", "chart": {"type": "bar"}}]}],
        "slot_charts": {"总览.核心指标": "line"},
    })
    assert fixed.sections[0].metrics[0].chart.get("type") == "line"

    # 「自动」是**删掉** type（由数据形状定），⛔ 不是写一个 `type="auto"`。
    auto = apply_override(REPORTS["data_overview"], {
        "sections": [{"heading": "总览", "slots": [
            {"label": "核心指标", "chart": {"type": "bar"}}]}],
        "slot_charts": {"总览.核心指标": "auto"},
    })
    chart = auto.sections[0].metrics[0].chart
    assert "type" not in chart and chart.get("auto") is True


@pytest.mark.parametrize("bad", [
    {"slot_charts": {"总览.没有这个槽位": "pie"}},
    {"slot_charts": {"总览.核心指标": "picture"}},
    {"slot_charts": {"总览.核心指标": ""}},
    {"slot_charts": []},
])
def test_plan_slot_charts_rejects_unknown_slots_and_values(bad):
    from octoever.report.spec import REPORTS, SpecOverrideError, apply_override

    with pytest.raises(SpecOverrideError):
        apply_override(REPORTS["data_overview"], bad)


def test_plan_slot_charts_accepts_map_with_a_pack_and_rejects_a_bare_map():
    """🆕 2026-11-05：地图的包键只能放在**对象**里（字符串放不下）。

    🔴 没有包键**保存时就 400**：运行期画一张空地图看起来像"这些区域没数据"，
    而事实是"边界包没装/没选" —— 两种都不能静默混过去。
    """
    from octoever.report.spec import REPORTS, SpecOverrideError, apply_override

    out = apply_override(REPORTS["data_overview"], {
        "slot_charts": {"总览.核心指标": {"type": "map", "map": "3301"}}})
    chart = out.sections[0].metrics[0].chart
    assert chart["type"] == "map" and chart["map"] == "3301"
    assert chart["auto"] is True

    for bad in ({"type": "map"}, {"type": "map", "map": ""},
                {"type": "map", "map": "../demo"},
                {"type": "map", "map": "3301", "oops": 1}):
        with pytest.raises(SpecOverrideError):
            apply_override(REPORTS["data_overview"],
                           {"slot_charts": {"总览.核心指标": bad}})


def test_plan_slot_dims_only_override_keeps_following_the_template():
    """🆕 2026-11-05（用户：「这个 sql 没有选择着色的列…前端是不是应该让其选择好呢」）：

    只配分组维度 ⇒ **不带 `sections`**，结构仍跟随模板（⛔ 不固化）。
    没有这条路，想加一列分组只能「改成自定义结构」，计划从此不再跟出厂模板。
    """
    from octoever.report.spec import REPORTS, apply_override

    base = REPORTS["data_overview"]
    out = apply_override(base, {"slot_dims": {"总览.核心指标": ["区域"]}})
    assert [(s.heading, tuple(m.label for m in s.metrics)) for s in out.sections] == [
        (s.heading, tuple(m.label for m in s.metrics)) for s in base.sections]
    assert out.sections[0].metrics[0].dimensions == ("区域",)
    # 没点名的槽位一个字节都不变。
    assert out.sections[1].metrics[0].dimensions == base.sections[1].metrics[0].dimensions


def test_plan_slot_dims_wins_over_the_slot_object_and_keeps_granularity():
    """计划级维度盖过结构里的槽位对象（与后端施加顺序一致），且 `列@粒度` 原样保留。"""
    from octoever.report.spec import REPORTS, apply_override

    out = apply_override(REPORTS["data_overview"], {
        "sections": [{"heading": "总览", "slots": [
            {"label": "核心指标", "dimensions": ["旧列"]}]}],
        "slot_dims": {"总览.核心指标": ["happen_time@month"]},
    })
    assert out.sections[0].metrics[0].dimensions == ("happen_time@month",)


@pytest.mark.parametrize("bad", [
    {"slot_dims": {"总览.没有这个槽位": ["区域"]}},
    {"slot_dims": {"总览.核心指标": []}},
    {"slot_dims": {"总览.核心指标": ["区域@半月"]}},
    {"slot_dims": {"总览.核心指标": [""]}},
    {"slot_dims": {"总览.核心指标": ["a", "b", "c", "d", "e"]}},
    {"slot_dims": []},
])
def test_plan_slot_dims_rejects_unknown_slots_and_bad_values(bad):
    """写错槽位名 / 粒度 / 形状 ⇒ **保存即 400**。

    🔴 静默忽略最坏：用户以为"加了分组"，报告跑出来还是只有一个数（图照旧画不出来），
    而屏上、日志里都不报错。
    """
    from octoever.report.spec import REPORTS, SpecOverrideError, apply_override

    with pytest.raises(SpecOverrideError):
        apply_override(REPORTS["data_overview"], bad)


def test_switching_away_from_map_drops_the_stale_pack_key():
    """🔴 从地图换成柱状必须**丢掉** `map`：留着它，下次切回地图会静默复活上一座城市。"""
    from octoever.report.spec import REPORTS, apply_override

    out = apply_override(REPORTS["data_overview"], {
        "sections": [{"heading": "总览", "slots": [
            {"label": "核心指标", "chart": {"type": "map", "map": "3301"}}]}],
        "slot_charts": {"总览.核心指标": "bar"},
    })
    chart = out.sections[0].metrics[0].chart
    assert chart.get("type") == "bar" and "map" not in chart


def test_plan_slot_charts_accepts_explicit_columns_and_disables_auto():
    """🆕 2026-11-05：用户在预览里看过真实结果集后**指定**画图用哪几列。

    🔴 有显式列 ⇒ `auto` 必须变 `False`：运行到的 `render_chart_png` 只在
    `auto` 为真时才调 `derive_spec` —— 还留着 True 就是把用户选的列**静默丢掉**、
    按形状另猜一套，而保存与出件都不报错。
    """
    from octoever.report.spec import REPORTS, apply_override

    out = apply_override(REPORTS["data_overview"], {
        "slot_charts": {"总览.核心指标": {
            "type": "bar", "x": "地区", "series": ["金额", "数量"]}}})
    chart = out.sections[0].metrics[0].chart
    assert chart["type"] == "bar"
    assert chart["x"] == "地区" and chart["series"] == ["金额", "数量"]
    assert chart["auto"] is False


def test_plan_slot_charts_rejects_impossible_column_mappings_at_save_time():
    """🔴 列映射在**保存时**校验（用户原话：「不能说是生成报告之后再去暴露问题」）。

    这些形状以前一路存进去、直到出报告才变成一句「图表未能生成」。
    """
    from octoever.report.spec import REPORTS, SpecOverrideError, apply_override

    bad_charts = [
        # 地图只能有 1 根数值列 —— 正是用户这次撞上的那条报错。
        {"type": "map", "map": "3301", "x": "区县", "series": ["a", "b"]},
        {"type": "pie", "x": "地区", "series": ["a", "b"]},
        {"type": "scatter", "x": "地区", "series": ["a"]},
        {"type": "heatmap", "x": "地区", "series": ["a"]},       # 缺 group
        # 列映射必须成对：只给 x / 只给 series 都不成立。
        {"type": "bar", "x": "地区"},
        {"type": "bar", "series": ["金额"]},
        # 指定了列却没指定具体图型 ⇒ 运行时无法定轴向。
        {"type": "auto", "x": "地区", "series": ["金额"]},
        # 关掉自动选轴又不给列 ⇒ `build_option` 运行期会直接抛。
        {"type": "bar", "auto": False},
        # 不认识的键 ⛔ 静默丢弃（丢掉的多半是用户以为生效的那一项）。
        {"type": "bar", "x": "地区", "series": ["金额"], "oops": 1},
    ]
    for bad in bad_charts:
        with pytest.raises(SpecOverrideError):
            apply_override(REPORTS["data_overview"],
                           {"slot_charts": {"总览.核心指标": bad}})


def test_explicit_columns_bypass_auto_derivation(monkeypatch):
    """🔴 显式列映射 ⇒ 运行时**绝不**再推导轴（`auto:false` 这一档的意义）。"""
    from octoever.report import runner
    from octoever.utils import chart_render, chart_spec

    def _boom(*a, **k):
        raise AssertionError("给了显式列映射，就不该再调 derive_spec 猜轴")

    monkeypatch.setattr(chart_spec, "derive_spec", _boom)
    captured = {}

    def _build(spec, dataset, **kw):
        captured["spec"] = spec
        return {"xAxis": {}, "series": []}, ""

    monkeypatch.setattr(chart_spec, "build_option", _build)

    async def _render(option):
        return b"png", ""

    monkeypatch.setattr(chart_render, "render_option", _render)

    png, why = asyncio.run(runner.render_chart_png(
        {"type": "bar", "x": "地区", "series": ["金额"], "auto": False},
        {"columns": ["地区", "金额", "数量"], "rows": [["A", 1, 2]]}))
    assert png == b"png" and why == ""
    assert captured["spec"]["x"] == "地区"
    assert captured["spec"]["series"] == ["金额"]


def test_switching_the_kind_drops_the_explicit_columns():
    """🔴 换图型必须丢掉显式列映射：柱状图的「地区 / 金额」拿去画地图必错。"""
    from octoever.report.spec import REPORTS, apply_override

    out = apply_override(REPORTS["data_overview"], {
        "sections": [{"heading": "总览", "slots": [
            {"label": "核心指标", "chart": {
                "type": "bar", "x": "地区", "series": ["金额"], "auto": False}}]}],
        "slot_charts": {"总览.核心指标": "line"},
    })
    chart = out.sections[0].metrics[0].chart
    assert chart["type"] == "line"
    assert "x" not in chart and "series" not in chart
    assert chart["auto"] is True


# ── 🆕 2026-11-04：章节级示意图（Mermaid），计划级覆盖不固化结构 ──

def test_plan_diagram_sections_only_override_keeps_following_the_template():
    """只勾示意图 ⇒ **不带 `sections`**，结构仍跟随模板（⛔ 不固化）。"""
    from octoever.report.spec import REPORTS, apply_override

    base = REPORTS["data_overview"]
    h0, h1 = base.sections[0].heading, base.sections[1].heading
    assert not any(s.diagram for s in base.sections), "出厂模板默认不开示意图"
    out = apply_override(base, {"diagram_sections": [h1]})
    assert [(s.heading, tuple(m.label for m in s.metrics)) for s in out.sections] == [
        (s.heading, tuple(m.label for m in s.metrics)) for s in base.sections]
    assert out.sections[0].diagram is False
    assert out.sections[1].diagram is True


def test_plan_diagram_sections_is_the_complete_set_and_can_turn_one_off():
    """🔴 给了就是完整集合：模板声明开的章，没列出来也必须关。"""
    from dataclasses import replace

    from octoever.report.spec import REPORTS, apply_override

    base = REPORTS["data_overview"]
    with_diagram = replace(base, sections=(
        replace(base.sections[0], diagram=True), *base.sections[1:]))
    out = apply_override(with_diagram, {"diagram_sections": []})
    assert all(s.diagram is False for s in out.sections)


def test_section_diagram_inherits_by_heading_and_rejects_non_booleans():
    """结构里的 `diagram` 与 `narrative` 同一条继承纪律；只认真布尔。"""
    from octoever.report.spec import REPORTS, SpecOverrideError, apply_override

    base = REPORTS["data_overview"]
    h0 = base.sections[0].heading
    lb = base.sections[0].metrics[0].label
    out = apply_override(base, {"sections": [
        {"heading": h0, "narrative": True, "diagram": True, "slots": [lb]},
    ]})
    assert out.sections[0].diagram is True

    # 没给 ⇒ 按同名章继承（基础模板是 False）。
    inherited = apply_override(base, {"sections": [
        {"heading": h0, "narrative": True, "slots": [lb]},
    ]})
    assert inherited.sections[0].diagram is False

    with pytest.raises(SpecOverrideError):
        apply_override(base, {"sections": [
            {"heading": h0, "narrative": True, "diagram": "false", "slots": [lb]},
        ]})


@pytest.mark.parametrize("bad", [
    {"diagram_sections": {"总览": True}},
    {"diagram_sections": ["没有这一章"]},
    {"diagram_sections": [1]},
])
def test_plan_diagram_sections_rejects_bad_shapes_and_unknown_headings(bad):
    from octoever.report.spec import REPORTS, SpecOverrideError, apply_override

    with pytest.raises(SpecOverrideError):
        apply_override(REPORTS["data_overview"], bad)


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


def test_tool_derives_the_period_from_the_template_schedule(monkeypatch):
    """没传 `period` ⇒ 按模板 `periodic_default` 推**上一完整周期**（`source="plan"`）。

    🔴 不推的话，每一份没写期次的报告都写「未识别时间区间」—— 模板明明排了周报，
    读者却不知道这是哪一周。🔴 反过来，模型**给了**期次就必须逐字用它的（⛔ 覆盖掉）。
    变异：去掉 `if not period:` 那支 ⇒ 红。
    """
    import octoever.agent.tools as T
    import octoever.report.builder as B
    import octoever.report.store as S
    from octoever.report.period import Period

    seen: list = []

    async def _fake_build(spec, *, bindings, fetch_metric, title_vars=None,
                          period=None, results=None, sources=None,
                          render_chart=None, narrative=None):
        seen.append(period)
        return B.BuildResult(markdown="# x\n", title="t", status="ok", ok_count=1,
                             gap_count=0, sections=())

    async def _fake_export(args, ctx, **kw):
        return "FILEOK"

    monkeypatch.setattr(B, "build_report", _fake_build)
    monkeypatch.setattr(S, "record_run", lambda **kw: "run1")
    monkeypatch.setattr(T, "_file_export", _fake_export)
    ctx = _wire_tool(monkeypatch, with_store=True)

    asyncio.run(T._report_generate({"report_id": "case_trend"}, ctx))
    asyncio.run(T._report_generate(
        {"report_id": "case_trend", "period": "2026年第43周"}, ctx))

    derived = seen[0]
    assert isinstance(derived, Period), "模板排期推出来的必须是期次对象（带来源与起止）"
    assert derived.source == "plan"
    assert derived.start and derived.end and derived.label
    assert seen[1] == "2026年第43周", "模型明确给了期次时⛔ 不许被模板排期覆盖"


def test_a_stored_range_becomes_each_metrics_own_time_window():
    """计划上的统计区间 ⇒ 按**每个指标自己的** `time_column` 下发 `time_range`。

    🔴 三件事一起钉：
    ① 声明了时间列的指标拿到 `{field: 它自己的列, start, end}`；
    ② **没声明**的指标保持 `"default"`（⛔ 拿别的列套上去 = 改口径，报告上看不出来）；
    ③ 槽位**自己**声明过时间口径的一律不动（模板/覆写比计划更具体）。
    变异：`build_report` 里丢掉 `range_window` 那支 ⇒ ① 红。
    """
    from octoever.report.period import Period

    seen: dict = {}

    def _fetch(metric, slot):
        async def _f():
            seen[metric] = slot.time_range
            return {"ok": True, "sql": "", "columns": ["c"], "rows": [[1]],
                    "row_count": 1}
        return _f()

    spec = ReportSpec(
        id="fixture", name="夹具", description="",
        sections=(
            SectionSpec(heading="总览", metrics=(
                MetricSlot(label="对比"),                 # 一个槽位并列两个指标
                MetricSlot(label="自定", metric="m3",
                           time_range={"field": "self_col", "start": "2026-01-01",
                                       "end": "2026-01-31"}),
            )),
        ),
        title_template="夹具（{period}）", requires_modules=(),
    )
    built = asyncio.run(build_report(
        spec, bindings={"总览.对比": "m1,m2"},
        fetch_metric=_fetch,
        period=Period(start="2026-10-01", end="2026-10-31", source="manual"),
        range_window=("2026-10-01", "2026-10-31"),
        metric_time_cols={"m1": "stat_date", "m2": "", "m3": "stat_date"},
    ))
    assert built.status == "ok"
    want = {"field": "stat_date", "start": "2026-10-01", "end": "2026-10-31"}
    assert seen["m1"] == want, "声明了时间列的指标必须按它自己的列收窄"
    assert seen["m2"] == "default", "没声明时间列 ⇒ 保持默认口径（⛔ 套别的列）"
    assert seen["m3"] == {"field": "self_col", "start": "2026-01-01",
                          "end": "2026-01-31"}, "槽位自声明的口径比计划更具体，⛔ 覆盖它"
    # ④ 🆕 2026-11-04：正文那一行必须点名**没吃到区间**的指标 ——
    #    标题写着这一段、数却是全量，不说明就是用排版说谎。
    assert "未按该区间取数" in built.markdown
    assert "（m2）" in built.markdown, "点名的必须是没声明时间列的那个（⛔ 把 m1/m3 也算进去）"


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


def test_snapshot_carries_last_query_and_the_result_registry():
    """快照必须带**最近查询**与**结果登记簿** —— 两者都是审批恢复后立刻要用的数据。

    🔴 `last_query`：`file_export` 要审批 ⇒ 每次导出都先暂停再恢复，ctx 由快照重建。
    剔掉它 ⇒ 导出侧永远拿到空 dict ⇒ 图表一张也画不出来（2026-11-05 用户实测）。
    🆕 `query_results`（设计稿 R1 方案 A，2026-11-08）：`report_generate` 的 `sources`
    与 `run_python` 的 `/work/data/<qid>.csv` 都靠它；剔掉它 ⇒ 报告槽位全部"缺数据"、
    沙箱读到 0 行还**正常退出**（最贵的一种静默）。两条失效都**没有任何红灯**，
    所以这里逐字钉住：⛔ 别再以"体积翻倍"为由把登记簿剔出去。
    """
    from octoever.agent.loop import _snapshot_payload

    ctx = ToolCtx(tenant_id="t")
    ctx.query_results.append(_entry("q1"))
    ctx.last_query.update({"rows": [["y"]]})
    snap = _snapshot_payload([], [], [], 1, "q", ctx)
    assert snap["ctx"]["last_query"]["rows"] == [["y"]], (
        "恢复出来的 ctx 必须带着最近一次查询的结果 —— 否则审批过的导出永远画不出图")
    assert [e["qid"] for e in snap["ctx"]["query_results"]] == ["q1"], (
        "恢复出来的 ctx 必须带着结果登记簿 —— 否则报告槽位与沙箱数据全空")


def test_resume_ctx_restores_the_registry_and_still_takes_auth_from_the_request():
    """JSON 往返之后登记簿仍在；**认证事实**仍取本次请求（⛔ 不从快照读）。"""
    import json

    from octoever.agent.loop import _snapshot_payload, ctx_from_snapshot

    ctx = ToolCtx(tenant_id="t", username="alice")
    ctx.query_results.append(_entry("q1"))
    payload = json.loads(json.dumps(_snapshot_payload([], [], [], 1, "q", ctx)))
    back = ctx_from_snapshot(payload, ToolCtx(tenant_id="t2", username="bob", role="admin"))

    assert [e["qid"] for e in back.query_results] == ["q1"]
    assert back.query_results[0]["rows"] == ctx.query_results[0]["rows"]
    assert (back.tenant_id, back.username, back.role) == ("t2", "bob", "admin")


def test_old_snapshot_without_the_registry_still_resumes():
    """老快照（没有 `query_results` 键）⇒ 空登记簿，⛔ 不是 `SnapshotCorrupt`。

    恢复的可用性优先：那种任务的结果槽位会按缺数据标缺（如实未知），
    但任务本身必须能继续跑完。
    """
    from octoever.agent.loop import _snapshot_payload, ctx_from_snapshot

    ctx = ToolCtx(tenant_id="t")
    payload = _snapshot_payload([], [], [], 1, "q", ctx)
    payload["ctx"].pop("query_results")
    back = ctx_from_snapshot(payload, ToolCtx(tenant_id="t"))
    assert back.query_results == []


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


def test_multi_metric_slot_charts_a_comparison_by_metric_name():
    """🆕 批 3b：一个槽位绑多个指标 ⇒ 按指标名画对比图（一个指标一根柱）。"""
    spec = ReportSpec(
        id="multi", name="多指标", description="",
        sections=(SectionSpec(heading="分项", metrics=(
            MetricSlot(label="指标", metrics=("起数", "破案"),
                       chart={"type": "bar", "auto": True}),)),),
        title_template="多指标",
    )
    calls: list = []

    async def _render(chart, dataset):
        calls.append(dataset)
        return b"PNG", ""

    async def _scalar(metric, slot):
        value = 3 if metric == "起数" else 5
        return {"ok": True, "sql": f"SELECT {metric}", "columns": [metric],
                "rows": [[value]], "row_count": 1}

    built = _run_charts(spec, _render, fetch=_scalar)

    assert calls == [{"columns": ["指标", "值"],
                      "rows": [["起数", 3], ["破案", 5]]}]
    assert "![指标](chart:report:0.m0)" in built.markdown
    assert built.chart_failures == ()


def test_multi_metric_slot_refuses_to_combine_multi_row_results():
    spec = ReportSpec(
        id="multi2", name="多指标", description="",
        sections=(SectionSpec(heading="分项", metrics=(
            MetricSlot(label="指标", metrics=("起数", "破案"),
                       chart={"type": "bar", "auto": True}),)),),
        title_template="多指标2",
    )

    async def _render(chart, dataset):          # pragma: no cover —— 不该被调用
        raise AssertionError("多行结果不该画成对比图")

    async def _multirow(metric, slot):
        return {"ok": True, "sql": "", "columns": [metric],
                "rows": [[1], [2]], "row_count": 2}

    built = _run_charts(spec, _render, fetch=_multirow)
    assert built.images == {}
    assert any("多行或多列" in f for f in built.chart_failures)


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


# ── 🆕 2026-11-04：示意图（Mermaid）只进「开了这个开关」的章 ──

def test_diagram_is_kept_only_for_sections_that_allow_it():
    """🔴 没开开关的章即使模型写了围栏也**整段丢掉**（⛔ 只靠提示词）。"""
    import json

    from octoever.report.narrative import parse_narrative, sanitize_paragraph

    fence = "```mermaid\nflowchart TD\n  A --> B\n```"
    assert "```mermaid" in sanitize_paragraph("正文\n" + fence, diagram=True)
    assert "mermaid" not in sanitize_paragraph("正文\n" + fence)
    assert sanitize_paragraph("正文\n" + fence) == "正文"

    allowed, why = parse_narrative(json.dumps({"总览": "正文\n" + fence}), ["总览"],
                                  diagram_headings=["总览"])
    assert why == "" and "```mermaid" in allowed["总览"]
    denied, _ = parse_narrative(json.dumps({"总览": "正文\n" + fence}), ["总览"])
    assert "```" not in denied["总览"]


def test_diagram_source_gate_drops_bad_kinds_and_oversize_but_keeps_the_prose():
    import json

    from octoever.report.narrative import (
        MAX_DIAGRAM_LINES, parse_narrative, sanitize_paragraph, split_diagram,
    )

    # 时序图这类会把"时间/数字"画进去 ⇒ 整张丢，正文保留。
    seq = "正文\n```mermaid\nsequenceDiagram\n  A->>B: 12 起\n```"
    prose, src = split_diagram(seq)
    assert prose.strip() == "正文" and src == ""
    assert sanitize_paragraph(seq, diagram=True) == "正文"

    # 行数超限 ⇒ 整张丢（⛔ 不截断源码）。
    big = "flowchart TD\n" + "\n".join(f"  A{i} --> B{i}"
                                        for i in range(MAX_DIAGRAM_LINES + 5))
    out = sanitize_paragraph("正文\n```mermaid\n" + big + "\n```", diagram=True)
    assert out == "正文"

    # 全局上限：超出的图丢掉、**正文照留**。
    texts, _ = parse_narrative(json.dumps({
        "一": "甲\n```mermaid\nflowchart TD\n A-->B\n```",
        "二": "乙\n```mermaid\nflowchart TD\n C-->D\n```",
        "三": "丙\n```mermaid\nflowchart TD\n E-->F\n```",
        "四": "丁\n```mermaid\nflowchart TD\n G-->H\n```",
    }), ["一", "二", "三", "四"], diagram_headings=["一", "二", "三", "四"])
    assert list(texts) == ["一", "二", "三", "四"]
    assert texts["四"] == "丁", "第 4 张图超出整份上限，正文必须留着"
    assert "```mermaid" in texts["三"]


def test_diagram_does_not_eat_the_paragraph_budget_or_change_default_prompts():
    """图不算字数；且没开示意图时，红线与 payload 的形状**逐字节不变**。"""
    from dataclasses import replace

    from octoever.report.narrative import (
        DIAGRAM_RULE, MAX_PARAGRAPH_CHARS, REDLINE, build_section_payload,
        compose_system, render_prompt, sanitize_paragraph,
    )
    from octoever.report.spec import REPORTS

    para = sanitize_paragraph(
        "长" * (MAX_PARAGRAPH_CHARS + 40)
        + "\n```mermaid\nflowchart TD\n A-->B\n```", diagram=True)
    assert para.endswith("```") and "…" in para
    assert "```mermaid" in para

    base = REPORTS["data_overview"]
    plain = build_section_payload(base, 0, [])
    assert "示意图" not in plain
    assert "mermaid" not in render_prompt([plain])
    assert compose_system() == REDLINE
    assert DIAGRAM_RULE.strip() not in compose_system()

    allowed_spec = replace(base, sections=(
        replace(base.sections[0], diagram=True), *base.sections[1:]))
    allowed = build_section_payload(allowed_spec, 0, [])
    assert allowed.get("示意图") is True
    assert "mermaid" in render_prompt([allowed])
    assert DIAGRAM_RULE.strip() in compose_system(diagram=True)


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


def test_factory_template_copy_carries_no_screen_markers():
    """出厂模板里**会画到屏上**的两类文字，不许带标记。

    - `⛔`：它是本仓注释里的记号，可一旦写进 `description` / `narrative_hint`
      就变成屏幕上的一枚 emoji（用户原话：「还是有icon啊」）；
    - `**`：Markdown 加粗符，插值会原样画出来（`descText` 只做兜底，源头该干净）。

    ⚠️ 只判**用户看得见的两处**：docstring / 注释里照旧保留 `⛔`（那是本仓的纪律记号，
    判进去会让"注释怎么写"也变成判据）。
    """
    from octoever.report.spec import REPORTS

    for rid, spec in REPORTS.items():
        pairs = [("description", spec.description)]
        pairs += [(f"{s.heading}.narrative_hint", s.narrative_hint) for s in spec.sections]
        for where, text in pairs:
            assert "⛔" not in text, f"{rid}.{where} 会显示在屏上，不许带 ⛔"
            assert "**" not in text, f"{rid}.{where} 会显示在屏上，不许带 Markdown 星号"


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

    ("B1b-4 恢复后导出拿不到最近查询（图表永远画不出）", "src/octoever/agent/loop.py",
     '        "ctx": asdict(ctx),\n',
     '        "ctx": {k: v for k, v in asdict(ctx).items() if k != "last_query"},\n',
     "tests/test_report_spec.py::test_snapshot_carries_last_query_and_the_result_registry"),

    ("B1b-5 恢复后登记簿为空（报告槽位全缺、沙箱读 0 行）", "src/octoever/agent/loop.py",
     '        "ctx": asdict(ctx),\n',
     '        "ctx": {k: v for k, v in asdict(ctx).items() if k != "query_results"},\n',
     "tests/test_report_spec.py::test_snapshot_carries_last_query_and_the_result_registry"),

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

    # ── 屏上文案不带标记（2026-10-31 用户：「还是有icon啊」）──
    ("C1-1 写作要求又带上 ⛔（屏上多出一枚 emoji）", "src/octoever/report/spec.py",
     'narrative_hint="先一句话说清本期总体情况（升、降或持平），再引 2 到 3 个关键数支撑；不解释原因，不推算趋势。",',
     'narrative_hint="先一句话说清本期总体情况（升、降或持平），再引 2 到 3 个关键数支撑；⛔ 不解释原因，不推算趋势。",',
     "tests/test_report_spec.py::test_factory_template_copy_carries_no_screen_markers"),

    # ── 批 3b：计划级「只出图 / 只出表」+ 多指标对比图 ──
    ("B3b-1 只改输出也要带章节（出厂模板上根本存不进去）", "src/octoever/report/spec.py",
     '    if raw_sections is None and ("slot_outputs" in override or "slot_charts" in override\n',
     '    if raw_sections is None and (False and "slot_outputs" in override or "slot_charts" in override\n',
     "tests/test_report_spec.py::test_plan_slot_outputs_only_override_keeps_following_the_template"),

    ("B3b-2 槽位输出覆盖被静默丢弃（配置存下去了，报告照旧出表）", "src/octoever/report/spec.py",
     '            replace(m, output=wanted[slot_key(sec.heading, m.label)])\n'
     '            if slot_key(sec.heading, m.label) in wanted else m\n',
     '            replace(m, output=wanted[slot_key(sec.heading, m.label)])\n'
     '            if False else m\n',
     "tests/test_report_spec.py::test_plan_slot_outputs_wins_over_the_slot_object"),

    ("B3b-3 `slot_outputs` 里的未知槽位/非法值静默忽略", "src/octoever/report/spec.py",
     '    if unknown:\n'
     '        raise SpecOverrideError(\n'
     '            "slot_outputs 里的槽位不存在：" + "、".join(unknown[:5]))\n',
     '    if False:\n'
     '        raise SpecOverrideError(\n'
     '            "slot_outputs 里的槽位不存在：" + "、".join(unknown[:5]))\n',
     "tests/test_report_spec.py::test_plan_slot_outputs_rejects_unknown_slots_and_values"),

    # ── 2026-11-05：计划级分组维度（用户：「这个 sql 没有选择着色的列…）──
    ("SD1 只配分组维度的计划存不进去（恒等结构那一支不认 `slot_dims`）",
     "src/octoever/report/spec.py",
     '                                 or "diagram_sections" in override\n'
     '                                 or "slot_dims" in override):\n',
     '                                 or "diagram_sections" in override):\n',
     "tests/test_report_spec.py::test_plan_slot_dims_only_override_keeps_following_the_template"),

    ("SD2 分组维度被静默丢弃（选好的列存下去了，取数照旧只出一个总数）",
     "src/octoever/report/spec.py",
     '            replace(m, dimensions=wanted[slot_key(sec.heading, m.label)])\n'
     '            if slot_key(sec.heading, m.label) in wanted else m\n',
     '            replace(m, dimensions=wanted[slot_key(sec.heading, m.label)])\n'
     '            if False else m\n',
     "tests/test_report_spec.py::test_plan_slot_dims_wins_over_the_slot_object_and_keeps_granularity"),

    ("SD3 `slot_dims` 里的未知槽位静默忽略（槽位改名后存回去 400 变成不报错）",
     "src/octoever/report/spec.py",
     '    unknown = sorted(set(wanted) - known)\n'
     '    if unknown:\n'
     '        raise SpecOverrideError(\n'
     '            "slot_dims 里的槽位不存在：" + "、".join(unknown[:5]))\n',
     '    unknown = sorted(set(wanted) - known)\n'
     '    if False:\n'
     '        raise SpecOverrideError(\n'
     '            "slot_dims 里的槽位不存在：" + "、".join(unknown[:5]))\n',
     "tests/test_report_spec.py::test_plan_slot_dims_rejects_unknown_slots_and_bad_values"),

    ("B3b-4 多指标也硬拼一张对比图（多行口径叠轴）", "src/octoever/report/builder.py",
     '        if len(p.columns) != 1 or len(p.rows) != 1:\n',
     '        if False:\n',
     "tests/test_report_spec.py::test_multi_metric_slot_refuses_to_combine_multi_row_results"),

    # ── 2026-11-04：多指标槽位不声明图型也要画（屏上承诺过「会按指标名做对比图」）──
    ("B3b-5 没声明图型就把多指标对比图挡在门外（只出图 ⇒ 回落表格）",
     "src/octoever/report/builder.py",
     '        if not res.ok:\n            return [], False, "该槽位没有取到数据"\n        if res.parts:\n',
     '        if not slot.chart:\n            return [], False, "槽位没有声明图型或分组维度"\n'
     '        if not res.ok:\n            return [], False, "该槽位没有取到数据"\n        if res.parts:\n',
     "tests/test_report_spec.py::test_multi_metric_slot_needs_no_declared_chart_to_draw_the_comparison"),

    # ── 2026-11-04：计划级图型覆盖（`slot_charts`，不固化结构）──
    ("CH1 只改图型的计划被要求先固化结构（出厂模板上永远配不了）",
     "src/octoever/report/spec.py",
     '    if raw_sections is None and ("slot_outputs" in override or "slot_charts" in override):\n',
     '    if raw_sections is None and "slot_outputs" in override:\n',
     "tests/test_report_spec.py::test_plan_slot_charts_only_override_keeps_following_the_template"),

    ("CH2 计划级图型覆盖被静默丢弃（配了饼图，报告照旧画柱状）",
     "src/octoever/report/spec.py",
     '    if "slot_charts" in override:\n        sections = _apply_slot_charts(sections, override["slot_charts"])\n',
     '    if False:\n        sections = _apply_slot_charts(sections, override["slot_charts"])\n',
     "tests/test_report_spec.py::test_plan_slot_charts_wins_over_the_slot_object_and_auto_clears_the_type"),

    ("CH3 `slot_charts` 里的未知槽位/非法值静默忽略",
     "src/octoever/report/spec.py",
     '    if unknown:\n'
     '        raise SpecOverrideError(\n'
     '            "slot_charts 里的槽位不存在：" + "、".join(unknown[:5]))\n',
     '    if False:\n'
     '        raise SpecOverrideError(\n'
     '            "slot_charts 里的槽位不存在：" + "、".join(unknown[:5]))\n',
     "tests/test_report_spec.py::test_plan_slot_charts_rejects_unknown_slots_and_values"),

    ("CH4 选「自动」时不清掉模板写死的 type（用户以为在按数据形状）",
     "src/octoever/report/spec.py",
     '    if kind == "auto":\n        out.pop("type", None)\n',
     '    if False:\n        out.pop("type", None)\n',
     "tests/test_report_spec.py::test_plan_slot_charts_wins_over_the_slot_object_and_auto_clears_the_type"),

    # ── 2026-11-04：章节级示意图（Mermaid）──
    ("DG1 示意图覆盖里写错的章节名静默忽略（用户以为开了，导出件里一张没有）",
     "src/octoever/report/spec.py",
     '    unknown = sorted(wanted - known)\n'
     '    if unknown:\n'
     '        raise SpecOverrideError(\n'
     '            "diagram_sections 里的章节不存在：" + "、".join(unknown[:5]))\n',
     '    unknown = sorted(wanted - known)\n'
     '    if False:\n'
     '        raise SpecOverrideError(\n'
     '            "diagram_sections 里的章节不存在：" + "、".join(unknown[:5]))\n',
     "tests/test_report_spec.py::test_plan_diagram_sections_rejects_bad_shapes_and_unknown_headings"),

    ("DG2 计划级示意图覆盖被静默丢弃（勾了也不画）",
     "src/octoever/report/spec.py",
     '    if "diagram_sections" in override:\n'
     '        sections = _apply_diagram_sections(sections, override["diagram_sections"])\n',
     '    if False:\n'
     '        sections = _apply_diagram_sections(sections, override["diagram_sections"])\n',
     "tests/test_report_spec.py::test_plan_diagram_sections_only_override_keeps_following_the_template"),

    ("DG3 只勾示意图的计划被要求先固化结构（出厂模板上永远开不了）",
     "src/octoever/report/spec.py",
     '    if raw_sections is None and ("slot_outputs" in override or "slot_charts" in override\n'
     '                                 or "diagram_sections" in override):\n',
     '    if raw_sections is None and ("slot_outputs" in override or "slot_charts" in override):\n',
     "tests/test_report_spec.py::test_plan_diagram_sections_only_override_keeps_following_the_template"),

    ("DG4 `diagram` 用 bool() 判（`\"false\"` 变成开，且不报错）",
     "src/octoever/report/spec.py",
     '        if not isinstance(diagram, bool):\n'
     '            raise SpecOverrideError(f"第 {i} 章的「允许画示意图」必须是布尔值")\n',
     '        diagram = bool(diagram)\n',
     "tests/test_report_spec.py::test_section_diagram_inherits_by_heading_and_rejects_non_booleans"),

    ("DG5 叙述清洗永远丢掉 mermaid 围栏（开了示意图也画不出来）",
     "src/octoever/report/narrative.py",
     '    if diagram:\n        body, src = _split_diagram(text)\n',
     '    if False:\n        body, src = _split_diagram(text)\n',
     "tests/test_report_spec.py::test_diagram_is_kept_only_for_sections_that_allow_it"),

    ("DG6 没开示意图的报告也带着「可以画图」的红线例外（提示词不再逐字节不变）",
     "src/octoever/report/narrative.py",
     '    redline = REDLINE + ("\\n" + DIAGRAM_RULE if diagram else "")\n',
     '    redline = REDLINE + "\\n" + DIAGRAM_RULE\n',
     "tests/test_report_spec.py::test_diagram_does_not_eat_the_paragraph_budget_or_change_default_prompts"),

    # ── 批 6：没传期次时按模板排期推（Agent 工具那条路）──
    ("B3c-1 模型没给期次就不按模板排期推（每份都写「未识别时间区间」）",
     "src/octoever/agent/tools.py",
     '    if not period:\n',
     '    if False:\n',
     "tests/test_report_spec.py::test_tool_derives_the_period_from_the_template_schedule"),

    # ── 批 3d：计划存死的统计区间必须**真的**收到取数上 ──
    ("B3d-1 计划里的统计区间不落到取数（标题写一段、数取另一段）",
     "src/octoever/report/builder.py",
     '        if range_window and _own in ("", "default"):\n',
     '        if False and _own in ("", "default"):\n',
     "tests/test_report_spec.py::test_a_stored_range_becomes_each_metrics_own_time_window"),

    ("B3d-6 正文不点名「区间对这几个指标不生效」（读者以为数落在那一段里）",
     "src/octoever/report/builder.py",
     '            _miss = _range_ignored.get(si) or []\n            if _miss:\n',
     '            _miss = _range_ignored.get(si) or []\n            if False:\n',
     "tests/test_report_spec.py::test_a_stored_range_becomes_each_metrics_own_time_window"),
]

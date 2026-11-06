"""自由生成（`report/free_plan.py`）的判据 —— 只管**不依赖服务与模型**的那几段。

设计稿：`docs/report-free-generation-design.md`。这里钉四件事：

1. **时间范围**：三个药丸取的都是**上一个完整周期**；`custom` 只认 ISO 且起 ≤ 止。
2. **清单不下发执行细节**：`expr` / `sql_text` / `default_filter` 一个都不许进提示词。
3. **模型编的口径不猜不顶替**：命中不了的 id 进 `unresolved` 如实回报（界面要念）。
4. **时间范围只加在声明了 `time_column` 的指标上** —— 没声明的套一个范围等于**改口径**，
   而报告上看不出来（`report/period.py` 模块头那段讲的就是这件事）。
5. **分组维度只认指标自己那一份白名单**（2026-11-02）：写错/编造的 `group_by` 丢维度、
   留槽位（缺图 ≠ 缺数），原因进 `notes`；SQL 型指标一律不给维度。

⛔ 这里不打桩语义库、⛔ 不碰模型：`visible_metrics` / `plan_report` 要真服务，归端到端那批。
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from octoever.report.free_plan import (
    FREE_MAX_SECTIONS,
    FREE_MAX_SLOTS,
    FreePlanError,
    build_plan,
    build_spec,
    extract_outline,
    parse_plan,
    period_of,
    render_catalog,
    render_prompt,
)


def _metric(mid: str, *, name: str = "", category: str = "", time_column: str = "",
            **extra):
    """够 `render_catalog` / `build_spec` 用的最小指标对象。"""
    return SimpleNamespace(id=mid, name=name or mid, category=category,
                           definition=extra.pop("definition", ""),
                           time_column=time_column, **extra)


# ═══════════════════════════════════════════════════════════
#  1. 时间范围
# ═══════════════════════════════════════════════════════════

def test_week_is_the_previous_full_week():
    """「本周」= 截至**昨天**的 7 天。⛔ 覆盖到今天：今天只有半天，环比会假跌。"""
    p = period_of("week", today=date(2026, 10, 31))
    assert (p.start, p.end) == ("2026-10-24", "2026-10-30")
    assert p.known and p.label.endswith("周")


def test_month_is_the_previous_full_month():
    p = period_of("month", today=date(2026, 10, 31))
    assert (p.start, p.end) == ("2026-09-01", "2026-09-30")
    # 🔴 月初第一天要退到**上个月**，⛔ 变成"本月 1 号到 0 号"这种空区间。
    p2 = period_of("month", today=date(2026, 1, 1))
    assert (p2.start, p2.end) == ("2025-12-01", "2025-12-31")


def test_last_quarter_is_the_previous_calendar_quarter():
    p = period_of("last_quarter", today=date(2026, 10, 31))
    assert (p.start, p.end) == ("2026-07-01", "2026-09-30")
    # 一季度要跨年退到上一年 Q4。
    p2 = period_of("last_quarter", today=date(2026, 2, 15))
    assert (p2.start, p2.end) == ("2025-10-01", "2025-12-31")


def test_custom_requires_iso_and_ordered_dates():
    p = period_of("custom", from_="2026-10-01", to="2026-10-15")
    assert (p.start, p.end, p.source) == ("2026-10-01", "2026-10-15", "manual")
    with pytest.raises(FreePlanError):
        period_of("custom", from_="2026/10/01", to="2026-10-15")
    with pytest.raises(FreePlanError):
        period_of("custom", from_="2026-10-16", to="2026-10-15")
    with pytest.raises(FreePlanError):
        period_of("custom", from_="", to="2026-10-15")


def test_unknown_range_is_an_error_not_a_silent_default():
    """🔴 空串 / 拼错的键必须炸：静默回落到"本周"会出一份**用户没要的时段**的报告。"""
    with pytest.raises(FreePlanError):
        period_of("")
    with pytest.raises(FreePlanError):
        period_of("last-week")


# ═══════════════════════════════════════════════════════════
#  2. 清单不下发执行细节
# ═══════════════════════════════════════════════════════════

def test_catalog_never_leaks_execution_details():
    """`expr` / `sql_text` / `default_filter` 进了提示词，模型就会照着写"看起来对"的表达式。"""
    m = _metric("m1", name="案件总量", category="案件", definition="本期立案数",
                expr="count(*)", sql_text="SELECT 1", default_filter={"a": 1})
    text, picked, note = render_catalog([m])
    assert picked == [m] and note == ""
    assert "`m1`" in text and "案件总量" in text and "本期立案数" in text
    for leaked in ("count(*)", "SELECT 1", "default_filter"):
        assert leaked not in text


def test_catalog_truncation_is_announced():
    """截断必须写进 `notes`：⛔ 静默截断会让模型觉得"就这些"，于是漏掉本该用的口径。"""
    metrics = [_metric(f"m{i}", name=f"指标{i}") for i in range(5)]
    _, picked, note = render_catalog(metrics)
    assert len(picked) == 5 and note == ""

    # 造到超过上限：只验证"截了就一定说"，具体条数由常量决定，用例不复制那个数字。
    from octoever.report import free_plan as fp
    many = [_metric(f"x{i}") for i in range(fp.FREE_MAX_METRICS + 3)]
    _, picked2, note2 = render_catalog(many)
    assert len(picked2) == fp.FREE_MAX_METRICS
    assert note2 and "规划可能漏掉" in note2


# ═══════════════════════════════════════════════════════════
#  3. 解析 + 校验
# ═══════════════════════════════════════════════════════════

def test_parse_plan_tolerates_prose_and_fences():
    raw = '好的：\n```json\n{"title":"周报","sections":[{"heading":"总体"}]}\n```\n以上。'
    data = parse_plan(raw)
    assert data["title"] == "周报" and data["sections"][0]["heading"] == "总体"
    for bad in ("", "没有 JSON", "{不是合法 json}", '{"title": "x"}'):
        with pytest.raises(FreePlanError):
            parse_plan(bad)


def test_unknown_metric_is_reported_not_guessed():
    """🔴 模型编的口径**不猜、不顶替**：进 `unresolved`，且带着章节名（界面要念出来）。"""
    plan = build_plan(
        {"title": "周报", "sections": [
            {"heading": "总体", "slots": [
                {"label": "案件总量", "metric": "m1"},
                {"label": "编的", "metric": "made-up"},
            ]},
        ]},
        allowed_ids={"m1"}, names={"m1": "案件总量"}, period=None)
    assert [s["metric"] for s in plan["sections"][0]["slots"]] == ["m1"]
    assert plan["unresolved"] == [{"heading": "总体", "metric": "made-up", "label": "编的"}]


def test_chapter_without_slots_is_legal():
    """槽位空是**合法结果**（文字章）—— ⛔ 因为没指标就把这一章删掉。"""
    plan = build_plan({"sections": [{"heading": "背景", "intent": "交代口径", "slots": []}]},
                      allowed_ids=set(), names={}, period=None)
    assert plan["sections"] == [{"heading": "背景", "intent": "交代口径", "slots": []}]


def test_duplicate_slot_is_skipped_and_six_chapter_cap_is_announced():
    sections = [{"heading": "总体", "slots": [{"label": "总量", "metric": "m1"},
                                              {"label": "总量", "metric": "m1"}]}]
    sections += [{"heading": f"章{i}", "slots": []} for i in range(8)]
    plan = build_plan({"title": "T", "sections": sections},
                      allowed_ids={"m1"}, names={"m1": "总量"}, period=None)
    assert len(plan["sections"][0]["slots"]) == 1
    assert len(plan["sections"]) == FREE_MAX_SECTIONS
    assert plan["notes"] and f"只取前 {FREE_MAX_SECTIONS} 章" in plan["notes"][0]


def test_slots_per_chapter_are_capped():
    slots = [{"label": f"项{i}", "metric": "m1"} for i in range(FREE_MAX_SLOTS + 3)]
    plan = build_plan({"sections": [{"heading": "总体", "slots": slots}]},
                      allowed_ids={"m1"}, names={"m1": "总量"}, period=None)
    assert len(plan["sections"][0]["slots"]) == FREE_MAX_SLOTS


def test_no_usable_section_raises_instead_of_emitting_an_empty_report():
    for bad in ({"sections": []}, {"sections": [{"slots": []}]},
                {"sections": ["不是对象"]}):
        with pytest.raises(FreePlanError):
            build_plan(bad, allowed_ids=set(), names={}, period=None)


# ═══════════════════════════════════════════════════════════
#  4. plan → ReportSpec
# ═══════════════════════════════════════════════════════════

def test_time_range_only_on_metrics_that_declare_a_time_column():
    """🔴 没声明 `time_column` 的指标**保持默认口径**（`time_range == "default"`），
    并在计数里记一笔 —— 给它套范围等于改口径，报告上完全看不出来。"""
    metrics = {"ranged": _metric("ranged", time_column="stat_date"),
               "plain": _metric("plain")}
    plan = {"title": "周报", "sections": [{"heading": "总体", "slots": [
        {"label": "有时间的", "metric": "ranged"},
        {"label": "没时间的", "metric": "plain"},
    ]}]}
    period = period_of("week", today=date(2026, 10, 31))
    spec, stats = build_spec(plan, metrics_by_id=metrics, period=period)

    slots = spec.sections[0].metrics
    assert slots[0].time_range == {"field": "stat_date",
                                   "start": "2026-10-24", "end": "2026-10-30"}
    assert slots[1].time_range == "default"
    assert stats == {"ranged": 1, "unranged": 1}


def test_no_period_means_no_time_range_at_all():
    metrics = {"m1": _metric("m1", time_column="stat_date")}
    plan = {"sections": [{"heading": "总体", "slots": [{"label": "x", "metric": "m1"}]}]}
    spec, stats = build_spec(plan, metrics_by_id=metrics, period=None)
    assert spec.sections[0].metrics[0].time_range == "default"
    assert stats == {"ranged": 0, "unranged": 0}


def test_spec_id_carries_a_random_tail():
    """同一份规划跑两次 = **两份不同的报告**：`report_runs` 按 report_id 归组，
    固定 id 会把两次运行混成一坨。"""
    metrics = {"m1": _metric("m1")}
    plan = {"title": "周报", "sections": [{"heading": "总体", "slots": [
        {"label": "x", "metric": "m1"}]}]}
    a, _ = build_spec(plan, metrics_by_id=metrics, period=None)
    b, _ = build_spec(plan, metrics_by_id=metrics, period=None)
    assert a.id.startswith("free-") and b.id.startswith("free-")
    assert a.id != b.id
    assert a.title_template == "周报" and a.name == "周报"


# ═══════════════════════════════════════════════════════════
#  5. 分组维度 → 出图（2026-11-01）
# ═══════════════════════════════════════════════════════════

#: 一条普通指标的维度白名单（形状 = `free_plan.metric_dims` 的返回）。
DIMS = {"m1": {"group": ["police_unit", "case_type"], "time": "happen_time",
               "additive": True, "sql": False}}


def test_catalog_only_lists_dims_the_metric_actually_declares():
    """规划器要挂 `group_by` 就得知道哪几列真能用 —— 让它猜，回来的一定是编的。"""
    m = _metric("m1", name="案件数", time_column="happen_time",
                group_columns=["police_unit", "case_type"])
    text, _, _ = render_catalog([m])
    assert "时间列 happen_time" in text
    assert "可分组 police_unit、case_type" in text
    # 🔴 SQL 口径：执行器对外挂维度直接 400（「分组请写在 SQL 里」）⇒ 清单里一个都不给，
    #    否则规划器一挂整个槽位就没了，而它看不出为什么。
    s = _metric("m2", name="自写 SQL", time_column="d", group_columns=["a"],
                source_kind="sql")
    text2, _, _ = render_catalog([s])
    assert "时间列" not in text2 and "可分组" not in text2


def _plan_with(group_by, dims_by_id=DIMS):
    return build_plan(
        {"sections": [{"heading": "分布", "slots": [
            {"label": "各单位", "metric": "m1", "group_by": group_by}]}]},
        allowed_ids={"m1"}, names={"m1": "案件数"}, period=None,
        dims_by_id=dims_by_id)


def test_group_by_is_accepted_only_in_the_metrics_own_shape():
    assert _plan_with("police_unit")["sections"][0]["slots"][0]["group_by"] == "police_unit"
    assert (_plan_with("happen_time@month")["sections"][0]["slots"][0]["group_by"]
            == "happen_time@month")


@pytest.mark.parametrize("bad", ["case_level", "police_unit@month", "happen_time@year"])
def test_bad_group_by_drops_the_chart_but_keeps_the_slot(bad):
    """🔴 维度写错时**不就近换一列**：换掉横轴画出来的图，读者看不出来。缺图 ≠ 缺数。"""
    plan = _plan_with(bad)
    slot = plan["sections"][0]["slots"][0]
    assert "group_by" not in slot and slot["label"] == "各单位"
    assert any("不出图" in n for n in plan["notes"])


def test_group_by_without_a_server_side_whitelist_is_dropped():
    """`dims_by_id` 缺项 ⇒ 一律不认（客户端送来的规划与模型输出同等不可信）。"""
    plan = _plan_with("police_unit", dims_by_id=None)
    assert "group_by" not in plan["sections"][0]["slots"][0]
    assert plan["notes"]


def test_sql_metric_gets_a_reason_that_can_be_acted_on():
    sql_dims = {"m1": {"group": [], "time": "", "additive": False, "sql": True}}
    plan = _plan_with("police_unit", dims_by_id=sql_dims)
    assert "group_by" not in plan["sections"][0]["slots"][0]
    assert any("SQL 口径" in n and "分组要写在 SQL 里" in n for n in plan["notes"])


def test_group_by_becomes_a_dimension_and_an_auto_chart():
    metrics = {"m1": _metric("m1", name="案件数", time_column="happen_time",
                             expr="COUNT(*)", group_columns=["police_unit"])}
    plan = {"title": "周报", "sections": [{"heading": "分布", "slots": [
        {"label": "逐月", "metric": "m1", "group_by": "happen_time@month"},
        {"label": "各单位", "metric": "m1", "group_by": "police_unit"},
        {"label": "总数", "metric": "m1"},
    ]}]}
    spec, _ = build_spec(plan, metrics_by_id=metrics, period=None)
    month, unit, plain = spec.sections[0].metrics
    assert month.dimensions == ("happen_time@month",)
    # 图型**不写死**：只给两个口径提示，`pick_kind` 按数据挑（时间轴 → 折线）。
    assert month.chart == {"auto": True, "time_axis": True, "additive": True,
                           "title": "逐月"}
    assert unit.dimensions == ("police_unit",)
    assert unit.chart["time_axis"] is False and unit.chart["additive"] is True
    # 没维度 ⇒ 不出图：执行器只回 1 行 1 列，横轴推不出来。
    assert plain.dimensions == () and plain.chart == {}


def test_average_metric_is_marked_not_additive_even_with_one_dimension():
    """均值画成饼 = 换个口径讲数（各单位的"平均"加起来没有意义）。"""
    metrics = {"m1": _metric("m1", expr="AVG(duration)", group_columns=["unit"])}
    plan = {"sections": [{"heading": "分布", "slots": [
        {"label": "各单位", "metric": "m1", "group_by": "unit"}]}]}
    spec, _ = build_spec(plan, metrics_by_id=metrics, period=None)
    assert spec.sections[0].metrics[0].chart["additive"] is False


# ═══════════════════════════════════════════════════════════
#  6. 参考报告（🆕 2026-11-04：上传一份既有报告，只借结构）
# ═══════════════════════════════════════════════════════════

def test_reference_outline_keeps_headings_and_caps_each_section():
    """提纲 = 标题 + 每节**开头一句**。🔴 全文塞进提示词会顶掉指标清单。"""
    body = "警情" * 200
    text = ("某某市局周报\n" + "前言" * 10 + "\n一、总体情况\n" + body
            + "\n二、警情分析\n" + "环比上升" * 100)
    outline, info = extract_outline(text)
    assert info["headings"] == 2
    assert "【一、总体情况】" in outline and "【二、警情分析】" in outline
    # 每节只留 ≤120 字，⛔ 把整节原文搬过去
    section = outline.split("【一、总体情况】", 1)[1].split("\n", 1)[0]
    assert 0 < len(section) <= 120
    # 开头保留一小段：标题/受众线索在那里
    assert outline.startswith("（开头）")


def test_reference_outline_without_headings_falls_back_to_opening_not_empty():
    """认不出标题时**如实退回开头原文**（`headings=0`）—— ⛔ 静默给空提纲。"""
    text = "这是一份没有编号标题的报告。\n第二段继续说明背景。"
    outline, info = extract_outline(text)
    assert info["headings"] == 0
    assert outline.startswith("（未识别出章节标题")
    assert "没有编号标题" in outline


def test_reference_outline_truncation_is_reported():
    from octoever.report import free_plan as fp

    text = "\n".join(f"{i}、第 {i} 节" for i in range(1, 60))
    outline, info = extract_outline(text)
    assert info["truncated"] is True
    assert len(outline) <= fp.FREE_MAX_REFERENCE_CHARS


def test_reference_prompt_carries_the_three_prohibitions_only_when_provided():
    base = {"audience": "局领导", "decision": "判断是否加派警力", "period": None,
            "catalog": "- `m1` 案件数"}
    assert "参考报告" not in render_prompt(**base)

    ref = render_prompt(**base, reference="【一、总体情况】警情平稳")
    assert "参考报告提纲" in ref and "【一、总体情况】" in ref
    # 三条禁令缺一不可：照抄数字 / 照抄口径 / 缺口不报
    assert "不采信其中任何数字" in ref
    assert "不照抄它的取数口径" in ref
    assert "把该指标原来的名称写进" in ref


def test_reference_metric_names_are_reported_as_gaps_not_guessed():
    """对不上的指标名进 `unresolved`（给人补绑），⛔ 绝不落到槽位上。"""
    plan = build_plan(
        {"sections": [{"heading": "总体", "slots": [
            {"label": "警情数", "metric": "警情数"}]}]},
        allowed_ids={"m1"}, names={"m1": "案件数"})
    assert plan["sections"][0]["slots"] == []
    assert plan["unresolved"] == [{"heading": "总体", "metric": "警情数",
                                   "label": "警情数"}]


def test_planner_timeout_comes_from_platform_settings(monkeypatch):
    """规划时限从平台配置现读；≤0 回落默认档（⛔ 不许变成零预算）。"""
    from octoever.config import settings
    from octoever.report import free_plan as fp

    monkeypatch.setattr(settings, "agent_report_planner_timeout", 7.0)
    assert fp.planner_timeout() == 7.0
    monkeypatch.setattr(settings, "agent_report_planner_timeout", 0)
    assert fp.planner_timeout() == fp.PLANNER_TIMEOUT_S


# ── 变异装置 ──────────────────────────────────────────────

MUTATIONS = [
    ("FP1 规划时限无视平台配置（界面调大，仍按 45s 超时）",
     "src/octoever/report/free_plan.py",
     "    return value if value > 0 else PLANNER_TIMEOUT_S",
     "    return PLANNER_TIMEOUT_S",
     ["tests/test_report_free_plan.py::test_planner_timeout_comes_from_platform_settings"]),
]

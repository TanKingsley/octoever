"""```` ```chart ```` 围栏：契约、校验、取数、降级。

这一层守的是「图里的数字一定是真的」：模型只能给列名，数据由平台从最近一次
`sql_query` 的结果里取。所以每条用例都在钉**拒绝**的边界 —— 拒绝要有一句能让人改对的话，
⛔ 不能出空图、⛔ 不能猜。
"""

from __future__ import annotations

import json
from dataclasses import FrozenInstanceError

import pytest

from octoever.agent.registry import ToolCtx
from octoever.agent.tools import _remember_query
from octoever.utils.chart_spec import (
    MAX_POINTS,
    MAX_SERIES,
    build_option,
    derive_spec,
    extract_specs,
    parse_spec,
    pick_kind,
    pick_kind_with_reason,
)
from octoever.utils import map_registry as mr
from octoever.utils.doc_export import _blocks, chart_key, mermaid_key

DATASET = {
    "columns": ["month", "cases", "closed"],
    "rows": [
        {"month": "2026-06", "cases": 120, "closed": 90},
        {"month": "2026-07", "cases": 150, "closed": 130},
        {"month": "2026-08", "cases": 180, "closed": 160},
    ],
}


def _spec(**over) -> str:
    base = {"type": "bar", "title": "每月立案数", "x": "month", "series": ["cases"]}
    base.update(over)
    return json.dumps(base, ensure_ascii=False)


# ── parse_spec ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("src,needle", [
    ("不是 JSON", "合法 JSON"),
    ("[1,2,3]", "JSON 对象"),
    (_spec(type="radar"), "不支持"),
    (_spec(x=""), "缺 `x`"),
    (_spec(series=[]), "`series` 为空"),
    (_spec(series=["a", "b", "c", "d", "e"]), f"最多 {MAX_SERIES}"),
    (_spec(type="pie", series=["cases", "closed"]), "只能有 1 根序列"),
    (_spec(type="donut", series=["cases", "closed"]), "只能有 1 根序列"),
    (_spec(type="funnel", series=["cases", "closed"]), "漏斗图只能有 1 根序列"),
    (_spec(type="waterfall", series=["cases", "closed"]), "瀑布图只能有 1 根序列"),
    (_spec(type="heatmap", series=["cases"]), "需要 `group`"),
    (_spec(type="heatmap", group="month", series=["cases"]), "不能与 `x` 是同一列"),
    (_spec(type="heatmap", group="region", series=["cases", "closed"]),
     "热力图只能有 1 根序列"),
])
def test_parse_rejects(src, needle):
    spec, why = parse_spec(src)
    assert spec is None
    assert needle in why


def test_parse_only_reads_whitelisted_keys():
    """🔴 模型多写的键（尤其是 formatter 这类会被 ECharts 当 HTML 的）必须被丢弃。"""
    src = _spec(
        tooltip={"formatter": "<img src=x onerror=alert(1)>"},
        label={"formatter": "{a}"},
        rich={"a": {"color": "red"}},
    )
    spec, why = parse_spec(src)
    assert why == ""
    assert set(spec) == {"type", "x", "group", "series", "title", "unit"}
    assert "formatter" not in json.dumps(spec)


def test_parse_cleans_title_and_unit():
    spec, _ = parse_spec(_spec(title="a\nb\x00c", unit="件" * 40))
    assert "\n" not in spec["title"] and "\x00" not in spec["title"]
    assert len(spec["unit"]) <= 12


def test_extract_specs_dedupes_and_ignores_其他围栏():
    content = (
        "前言\n```chart\n" + _spec() + "\n```\n"
        "```mermaid\ngraph TD;A-->B\n```\n"
        "```chart\n" + _spec() + "\n```\n"
    )
    assert extract_specs(content) == [_spec()]


# ── build_option：取数与校验 ────────────────────────────────────────────


def test_build_uses_real_rows():
    spec, _ = parse_spec(_spec(series=["cases", "closed"]))
    option, why = build_option(spec, DATASET)
    assert why == ""
    assert option["xAxis"]["data"] == ["2026-06", "2026-07", "2026-08"]
    assert [s["data"] for s in option["series"]] == [[120, 150, 180], [90, 130, 160]]


def test_build_rejects_unknown_column_and_lists_actual_columns():
    spec, _ = parse_spec(_spec(series=["案件数"]))
    option, why = build_option(spec, DATASET)
    assert option is None
    assert "案件数" in why
    assert "month" in why and "cases" in why     # 让人能改对


def test_explicit_column_spec_without_title_or_unit_still_renders():
    """🔴 报告的计划级显式列映射（`slot_charts` 的对象值）只过
    `report/spec.py::_clean_slot_chart`，它**不补** `title` / `unit`
    （补这两个空串的只有 `parse_spec` / `derive_spec`）⇒ 这里直接
    `spec["title"]` 就抛 KeyError，报告里每张图都变成
    「图表渲染出错（KeyError）」，而保存与试跑全绿（2026-11-05 用户报障：
    「为啥在图表这边选中了地图，但是报错」）。"""
    spec = {"type": "bar", "x": "month", "series": ["cases"], "auto": False}
    option, why = build_option(spec, DATASET)
    assert why == ""
    assert option["xAxis"]["data"] == ["2026-06", "2026-07", "2026-08"]
    assert option["yAxis"]["name"] == ""


def test_build_without_query_result_says_so():
    spec, _ = parse_spec(_spec())
    option, why = build_option(spec, {})
    assert option is None
    assert "sql_query" in why


def test_bool_is_not_a_number():
    """`isinstance(True, int)` 为真 —— 不显式挡就会把 True 画成 1。"""
    spec, _ = parse_spec(_spec())
    ds = {"columns": ["month", "cases"], "rows": [
        {"month": "a", "cases": True}, {"month": "b", "cases": False}]}
    option, why = build_option(spec, ds)
    assert option is None and "没有数值" in why


def test_none_leaves_a_gap_instead_of_zero():
    spec, _ = parse_spec(_spec())
    ds = {"columns": ["month", "cases"], "rows": [
        {"month": "a", "cases": 1}, {"month": "b", "cases": None}, {"month": "c", "cases": "3"}]}
    option, why = build_option(spec, ds)
    assert why == ""
    assert option["series"][0]["data"] == [1.0, None, 3.0]


def test_numeric_strings_are_accepted_but_percent_is_not():
    spec, _ = parse_spec(_spec())
    ds = {"columns": ["month", "cases"], "rows": [
        {"month": "a", "cases": "1,200"}, {"month": "b", "cases": "35%"}]}
    option, why = build_option(spec, ds)
    assert option is None and "没有数值" in why


def test_single_row_bar_is_rejected():
    spec, _ = parse_spec(_spec())
    ds = {"columns": ["month", "cases"], "rows": [{"month": "a", "cases": 3}]}
    option, why = build_option(spec, ds)
    assert option is None and "至少需要 2 行" in why


def test_truncates_at_max_points_and_admits_it():
    rows = [{"month": f"m{i}", "cases": i} for i in range(MAX_POINTS + 20)]
    spec, _ = parse_spec(_spec())
    option, why = build_option(spec, {"columns": ["month", "cases"], "rows": rows})
    assert why == ""
    assert len(option["xAxis"]["data"]) == MAX_POINTS
    assert str(MAX_POINTS) in option["title"]["subtext"]


def test_animation_is_off():
    """截图抓的是当前帧 —— 动画没结束就会抓到柱子长到一半。"""
    spec, _ = parse_spec(_spec())
    option, _ = build_option(spec, DATASET)
    assert option["animation"] is False


def test_pie_shape():
    spec, _ = parse_spec(_spec(type="pie", series=["cases"]))
    option, why = build_option(spec, DATASET)
    assert why == ""
    assert option["series"][0]["type"] == "pie"
    assert option["series"][0]["data"][0] == {"name": "2026-06", "value": 120.0}


def test_donut_is_a_pie_with_a_hole():
    """环形图**只换形体**：数据、标签、占比口径与饼图完全一致。"""
    spec, _ = parse_spec(_spec(type="donut", series=["cases"]))
    option, why = build_option(spec, DATASET)
    assert why == ""
    assert option["series"][0]["type"] == "pie"
    assert option["series"][0]["radius"] == ["45%", "62%"]
    assert option["series"][0]["data"][0] == {"name": "2026-06", "value": 120.0}
    assert option["series"][0]["label"] == {"formatter": "{b}: {d}%"}


def test_donut_needs_exactly_one_series():
    spec, why = parse_spec(_spec(type="donut", series=["cases", "closed"]))
    assert spec is None and "只能有 1 根序列" in why
    bad, why = derive_spec(["month", "cases", "closed"],
                           [["2026-06", 120, 90], ["2026-07", 150, 130]], kind="donut")
    assert bad is None and "只能有 1 根数值列" in why


# ── 键与导出分支 ───────────────────────────────────────────────────────


def test_chart_key_stable_and_namespaced():
    a = chart_key(" {x} ")
    assert a == chart_key("{x}")
    assert a.startswith("chart:")
    assert a != mermaid_key("{x}")


def test_blocks_renders_chart_when_image_provided():
    src = _spec()
    content = f"# 标题\n```chart\n{src}\n```\n"
    ok = _blocks(content, {chart_key(src): b"\x89PNG-fake"})
    assert ("image", "数据图表", b"\x89PNG-fake") in ok


def test_blocks_keeps_source_when_not_rendered():
    src = _spec()
    blocks = _blocks(f"```chart\n{src}\n```\n", {})
    assert blocks == [("code", "chart", src)]


# ── ToolCtx 暂存 ───────────────────────────────────────────────────────


def test_remember_query_fills_frozen_ctx_in_place():
    """🔴 `ToolCtx` 是 frozen ⇒ 只能原地改 dict；赋值会抛 FrozenInstanceError。"""
    ctx = ToolCtx(tenant_id="t1")
    _remember_query(ctx, {"executed": True, **DATASET}, "8 月立案数")
    assert ctx.last_query["columns"] == ["month", "cases", "closed"]
    assert ctx.last_query["question"] == "8 月立案数"
    with pytest.raises(FrozenInstanceError):
        ctx.last_query = {}      # noqa: F841 —— 这一行就是判据


def test_remember_query_does_not_wipe_on_failed_query():
    """第二句查询失败时，第一次的真实结果仍应能用来画图。"""
    ctx = ToolCtx(tenant_id="t1")
    _remember_query(ctx, {"executed": True, **DATASET}, "第一句")
    _remember_query(ctx, {"executed": False, "execution_error": "boom"}, "第二句")
    assert ctx.last_query["question"] == "第一句"


def test_remember_query_normalizes_sequence_rows():
    ctx = ToolCtx(tenant_id="t1")
    _remember_query(ctx, {"executed": True, "columns": ["a"], "rows": [[1], [2]]}, "q")
    assert ctx.last_query["rows"] == [{"a": 1}, {"a": 2}]


# ── 对话屏内联：`build_all`（S10b-B2）─────────────────────────────────────────
# 🔴 它给的是**已建成的 option**，前端只负责画 —— ⛔ 前端不重算（与导出侧同一份实现）。

def test_build_all_pairs_each_spec_with_its_option():
    from octoever.utils.chart_spec import build_all

    content = (
        "先看柱状：\n```chart\n" + _spec() + "\n```\n"
        "再画一条线：\n```chart\n"
        '{"type":"line","x":"month","series":["closed"]}\n```\n'
    )
    charts = build_all(content, DATASET)
    assert [c["src"] for c in charts] == [
        _spec(), '{"type":"line","x":"month","series":["closed"]}']

    bar, line = charts[0]["option"], charts[1]["option"]
    assert bar["series"][0]["type"] == "bar"
    assert line["series"][0]["type"] == "line"
    # 数据是**平台**从结果集里取的，逐点可追溯
    assert bar["xAxis"]["data"] == ["2026-06", "2026-07", "2026-08"]
    assert bar["series"][0]["data"] == [120.0, 150.0, 180.0]


def test_build_all_omits_undrawable_charts():
    """画不出来的**不进数组** ⇒ 前端保留围栏源码（诚实降级）。"""
    from octoever.utils.chart_spec import build_all

    content = (
        "```chart\n" + _spec() + "\n```\n"
        "```chart\n" + _spec(x="nope") + "\n```\n"      # 列名对不上
        "```chart\nnot json\n```\n"
    )
    charts = build_all(content, DATASET)
    assert [c["src"] for c in charts] == [_spec()]


def test_build_all_without_dataset_returns_nothing():
    from octoever.utils.chart_spec import build_all

    assert build_all("```chart\n" + _spec() + "\n```\n", {}) == []


# ── pick_kind（自由生成：按数据形状挑图型，⛔ 不写死 bar） ──────────────

def _dataset(xs, *series):
    cols = ["x"] + [f"s{i + 1}" for i in range(len(series))]
    rows = []
    for i, x in enumerate(xs):
        row = {"x": x}
        for j, s in enumerate(series):
            row[f"s{j + 1}"] = s[i]
        rows.append(row)
    return cols, rows


def test_time_axis_becomes_a_line():
    assert pick_kind(*_dataset(["2026-06", "2026-07", "2026-08"], [1, 2, 3]),
                     time_axis=True) == "line"


def test_two_time_points_stay_bars():
    """两个点连成线，读者会当成"一段趋势"；此时柱状更诚实。"""
    assert pick_kind(*_dataset(["2026-07", "2026-08"], [1, 2]), time_axis=True) == "bar"


def test_additive_single_series_becomes_a_pie():
    assert pick_kind(*_dataset(["A", "B", "C", "D"], [3, 1, 1, 1]),
                     additive=True) == "pie"


@pytest.mark.parametrize("values", [
    [3, 1, -1],          # 负数进不了"构成"
    [0, 0, 0],           # 全 0 的饼图是空圆
])
def test_non_shareable_values_stay_bars(values):
    assert pick_kind(*_dataset(list("ABC"), values), additive=True) == "bar"


@pytest.mark.parametrize("n", [2, 7])
def test_pie_needs_three_to_six_slices(n):
    values = [1] * n
    assert pick_kind(*_dataset([f"c{i}" for i in range(n)], values),
                     additive=True) == "bar"


def test_non_additive_metric_is_never_a_pie():
    """均值/比率画成饼 = 换个口径讲数（`pick_kind` 只认调用方给的 `additive`）。"""
    assert pick_kind(*_dataset(["A", "B", "C"], [1.2, 1.5, 0.8]), additive=False) == "bar"


def test_multi_series_never_becomes_a_pie():
    cols, rows = _dataset(["A", "B", "C"], [1, 2, 3], [3, 2, 1])
    assert pick_kind(cols, rows, additive=True) == "bar"


def test_empty_result_falls_back_to_bar():
    assert pick_kind([], [], time_axis=True) == "bar"


@pytest.mark.parametrize("hints", [
    {"time_axis": True},
    {"time_axis": True, "additive": True},
    {"additive": True},
    {},
])
def test_pick_kind_with_reason_agrees_with_pick_kind(hints):
    """界面那颗「推荐」标记取的是第二个返回值 ⇒ 两者必须同支产生。

    🔴 另写一段"为什么选它"就是第二份判断：图是折线、理由说饼图，两边都不报错。
    """
    cols, rows = _dataset(["2026-06", "2026-07", "2026-08"], [1, 2, 3])
    kind, why = pick_kind_with_reason(cols, rows, **hints)
    assert kind == pick_kind(cols, rows, **hints)
    assert why and isinstance(why, str)


@pytest.mark.parametrize("hints,needle", [
    ({"time_axis": True}, "折线"),
    ({"additive": True}, "饼图"),
    ({"time_axis": True, "additive": False}, "折线"),
])
def test_pick_kind_reason_names_the_branch_it_took(hints, needle):
    """理由必须点出**实际走的那一支**（时间轴 / 构成 / 其余），⛔ 一句万能话。"""
    cols, rows = _dataset(["2026-06", "2026-07", "2026-08"], [3, 2, 1])
    kind, why = pick_kind_with_reason(cols, rows, **hints)
    assert kind in ("line", "pie")
    assert needle in why


def test_pick_kind_reason_on_two_time_points_says_why_not_a_line():
    cols, rows = _dataset(["2026-07", "2026-08"], [1, 2])
    kind, why = pick_kind_with_reason(cols, rows, time_axis=True)
    assert kind == "bar"
    assert "柱状" in why and "折线" in why


def test_pick_kind_never_auto_picks_a_new_kind():
    """横条 / 堆叠 / 散点是**另一种读法**（同一份数据换个轴或换个口径）⇒
    自动挑会静默改语义，所以 `pick_kind` 的返回值只能是原来那三档。"""
    cols, rows = _dataset(["A", "B", "C"], [1, 2, 3], [3, 2, 1])
    for hints in ({}, {"time_axis": True}, {"additive": True, "time_axis": False}):
        assert pick_kind(cols, rows, **hints) in ("bar", "line", "pie")


# ── 新图型：hbar / stack / stack_pct / scatter ─────────────────────────


def test_hbar_swaps_the_axes():
    spec, _ = parse_spec(_spec(type="hbar"))
    option, why = build_option(spec, DATASET)
    assert why == ""
    assert option["xAxis"]["type"] == "value"
    assert option["yAxis"]["type"] == "category"
    assert option["yAxis"]["data"] == ["2026-06", "2026-07", "2026-08"]
    assert option["series"][0]["data"] == [120.0, 150.0, 180.0]


def test_stack_piles_every_series():
    spec, _ = parse_spec(_spec(type="stack", series=["cases", "closed"]))
    option, why = build_option(spec, DATASET)
    assert why == ""
    assert all(s.get("stack") == "total" for s in option["series"])


def test_stack_pct_normalizes_each_row():
    spec, _ = parse_spec(_spec(type="stack_pct", series=["cases", "closed"]))
    option, why = build_option(spec, DATASET)
    assert why == ""
    # 第一行 120 + 90 = 210 ⇒ 57.14% / 42.86%
    assert option["series"][0]["data"][0] == 57.14
    assert option["series"][1]["data"][0] == 42.86
    assert option["yAxis"]["max"] == 100 and option["yAxis"]["name"] == "%"


def test_stack_pct_rejects_negative_values():
    ds = {"columns": ["x", "a", "b"], "rows": [
        {"x": "r1", "a": 1, "b": -1},
        {"x": "r2", "a": 2, "b": 1}]}
    spec, _ = parse_spec(_spec(type="stack_pct", x="x", series=["a", "b"]))
    option, why = build_option(spec, ds)
    assert option is None and "负数" in why


def test_scatter_uses_series_as_x_and_y():
    spec, _ = parse_spec(_spec(type="scatter", series=["cases", "closed"]))
    option, why = build_option(spec, DATASET)
    assert why == ""
    assert option["series"][0]["type"] == "scatter"
    assert option["series"][0]["data"][0] == {"name": "2026-06", "value": [120.0, 90.0]}
    assert option["xAxis"]["name"] == "cases" and option["yAxis"]["name"] == "closed"


def test_scatter_needs_exactly_two_series():
    spec, why = parse_spec(_spec(type="scatter", series=["cases"]))
    assert spec is None and "恰好 2 根" in why


def test_scatter_drops_half_points_and_needs_two():
    ds = {"columns": ["month", "cases", "closed"], "rows": [
        {"month": "a", "cases": 1, "closed": None},
        {"month": "b", "cases": 2, "closed": 3}]}
    spec, _ = parse_spec(_spec(type="scatter", series=["cases", "closed"]))
    option, why = build_option(spec, ds)
    assert option is None and "至少要 2 个" in why


def test_scatter_adds_mean_cross_from_four_points():
    rows = [{"m": f"r{i}", "a": i, "b": i * 2} for i in range(4)]
    spec, _ = parse_spec(_spec(type="scatter", x="m", series=["a", "b"]))
    option, _ = build_option(spec, {"columns": ["m", "a", "b"], "rows": rows})
    assert option["series"][0]["markLine"]["data"] == [{"xAxis": 1.5}, {"yAxis": 3.0}]


def test_scatter_has_no_mean_cross_at_three_points():
    rows = [{"m": f"r{i}", "a": i, "b": i * 2} for i in range(3)]
    spec, _ = parse_spec(_spec(type="scatter", x="m", series=["a", "b"]))
    option, _ = build_option(spec, {"columns": ["m", "a", "b"], "rows": rows})
    assert "markLine" not in option["series"][0]


def test_derive_scatter_needs_exactly_two_numeric_columns():
    good, why = derive_spec(["month", "cases", "closed"],
                            [["2026-06", 120, 90], ["2026-07", 150, 130]],
                            kind="scatter")
    assert why == "" and good["series"] == ["cases", "closed"]
    bad, why = derive_spec(["month", "a", "b", "c"], [["r", 1, 2, 3]], kind="scatter")
    assert bad is None and "恰好 2 列" in why


# ── 新图型：funnel / heatmap / waterfall ───────────────────────────────


def test_funnel_keeps_the_row_order():
    """🔴 ECharts 漏斗默认按数值降序重排 —— 阶段顺序是业务语义，必须 `sort: "none"`。"""
    spec, _ = parse_spec(_spec(type="funnel"))
    option, why = build_option(spec, DATASET)
    assert why == ""
    item = option["series"][0]
    assert item["type"] == "funnel" and item["sort"] == "none"
    assert [d["name"] for d in item["data"]] == ["2026-06", "2026-07", "2026-08"]
    assert item["data"][0]["value"] == 120.0


def test_funnel_rejects_negative_widths():
    ds = {"columns": ["stage", "n"], "rows": [
        {"stage": "访问", "n": -3}, {"stage": "下单", "n": 5}]}
    spec, _ = parse_spec(_spec(type="funnel", x="stage", series=["n"]))
    option, why = build_option(spec, ds)
    assert option is None and "负数" in why


HEATMAP_DS = {"columns": ["day", "hour", "n"], "rows": [
    {"day": "周一", "hour": "上午", "n": 3},
    {"day": "周一", "hour": "下午", "n": 5},
    {"day": "周二", "hour": "上午", "n": 1},
    {"day": "周二", "hour": "下午", "n": 2},
]}


def test_derive_spec_map_needs_a_pack_and_exactly_one_value_column():
    """🆕 2026-11-05：地图包键由图表配置带进来；没有/形状不对 ⇒ **给原因不画**。"""
    spec, why = derive_spec(["region", "n"], [["上城区", 3]], kind="map")
    assert spec is None and "地图包" in why

    good, why = derive_spec(["region", "n"], [["上城区", 3]],
                            kind="map", map_key="3301")
    assert good is not None, why
    assert good["type"] == "map" and good["map"] == "3301"
    assert good["x"] == "region" and good["series"] == ["n"]

    bad, why = derive_spec(["region", "a", "b"], [["上城区", 1, 2]],
                           kind="map", map_key="3301")
    assert bad is None and "1 根数值列" in why


def test_heatmap_crosses_two_category_columns():
    spec, _ = parse_spec(_spec(type="heatmap", x="day", group="hour", series=["n"]))
    option, why = build_option(spec, HEATMAP_DS)
    assert why == ""
    assert option["xAxis"]["data"] == ["周一", "周二"]
    assert option["yAxis"]["data"] == ["上午", "下午"]
    assert option["series"][0]["type"] == "heatmap"
    assert option["series"][0]["data"] == [[0, 0, 3.0], [0, 1, 5.0], [1, 0, 1.0], [1, 1, 2.0]]
    assert option["visualMap"]["min"] == 1.0 and option["visualMap"]["max"] == 5.0


def test_heatmap_rejects_two_values_in_one_cell():
    """一格两值 ⇒ ECharts 叠画，读者只看见其中一个 ⇒ 宁可拒绝，⛔ 不静默合并。"""
    ds = {"columns": ["day", "hour", "n"], "rows": [
        {"day": "周一", "hour": "上午", "n": 3},
        {"day": "周一", "hour": "上午", "n": 7},
        {"day": "周二", "hour": "下午", "n": 2}]}
    spec, _ = parse_spec(_spec(type="heatmap", x="day", group="hour", series=["n"]))
    option, why = build_option(spec, ds)
    assert option is None and "同一格" in why and "聚合" in why


def test_heatmap_drops_rows_missing_a_dimension():
    ds = {"columns": ["day", "hour", "n"], "rows": [
        {"day": "周一", "hour": None, "n": 3},
        {"day": "周一", "hour": "下午", "n": 5},
        {"day": "周二", "hour": "上午", "n": 1}]}
    spec, _ = parse_spec(_spec(type="heatmap", x="day", group="hour", series=["n"]))
    option, why = build_option(spec, ds)
    assert why == ""
    assert len(option["series"][0]["data"]) == 2


WATERFALL_DS = {"columns": ["month", "delta"], "rows": [
    {"month": "6月", "delta": 10},
    {"month": "7月", "delta": -4},
    {"month": "8月", "delta": 6},
]}


def test_waterfall_accumulates_and_appends_total():
    spec, _ = parse_spec(_spec(type="waterfall", x="month", series=["delta"]))
    option, why = build_option(spec, WATERFALL_DS)
    assert why == ""
    placeholder, delta = option["series"]
    # 隐含底：0 → 10 → 6 → 累计 12
    assert placeholder["data"] == [0.0, 6.0, 6.0, 0.0]
    assert [d["value"] for d in delta["data"]] == [10.0, 4.0, 6.0, 12.0]
    assert option["xAxis"]["data"] == ["6月", "7月", "8月", "合计"]
    assert option["legend"] == {"show": False}, "占位序列不能出现在图例里"
    assert option["tooltip"] == {"show": False}, "柱高是绝对值 ⇒ 提示框会把 -4 说成 4"


def test_waterfall_labels_carry_the_sign():
    spec, _ = parse_spec(_spec(type="waterfall", x="month", series=["delta"]))
    option, _ = build_option(spec, WATERFALL_DS, labels=True)
    labels = [d["label"]["formatter"] for d in option["series"][1]["data"]]
    assert labels == ["+10", "-4", "+6", "12"], "负增长必须在标签里带 minus 号"


def test_waterfall_rejects_a_gap_in_the_chain():
    ds = {"columns": ["month", "delta"], "rows": [
        {"month": "6月", "delta": 10},
        {"month": "7月", "delta": None},
        {"month": "8月", "delta": 6}]}
    spec, _ = parse_spec(_spec(type="waterfall", x="month", series=["delta"]))
    option, why = build_option(spec, ds)
    assert option is None and "断了" in why


def test_derive_heatmap_needs_two_text_and_one_numeric():
    spec, why = derive_spec(["day", "hour", "n"],
                            [["周一", "上午", 3], ["周二", "下午", 5]], kind="heatmap")
    assert why == "" and spec["x"] == "day" and spec["group"] == "hour"
    assert spec["series"] == ["n"]
    one_text, why2 = derive_spec(["day", "n"], [["周一", 3]], kind="heatmap")
    assert one_text is None and "恰好 2 个分类列" in why2
    two_num, why3 = derive_spec(["day", "hour", "a", "b"],
                                [["周一", "上午", 3, 4]], kind="heatmap")
    assert two_num is None and "只能有 1 个数值列" in why3


@pytest.mark.parametrize("kind", ["funnel", "waterfall"])
def test_derive_funnel_and_waterfall_take_one_numeric_column(kind):
    spec, why = derive_spec(["stage", "n"], [["访问", 100], ["下单", 20]], kind=kind)
    assert why == "" and spec["series"] == ["n"]
    bad, why2 = derive_spec(["stage", "a", "b"], [["x", 1, 2]], kind=kind)
    assert bad is None and "只能有 1 根数值列" in why2


def test_pick_kind_never_auto_picks_funnel_heatmap_waterfall():
    """🆕 第二排新图型同样**不自动挑**：漏斗 / 热力图 / 瀑布都是声明式读法。"""
    cols = ["stage", "n"]
    rows = [{"stage": "访问", "n": 100}, {"stage": "下单", "n": 20}]
    for hints in ({}, {"time_axis": True}, {"additive": True}):
        assert pick_kind(cols, rows, **hints) == "bar"


# ── map：离线边界包 ────────────────────────────────────────────────────

_MAP_GEOM = {"type": "Polygon", "coordinates": [[[120.0, 30.0], [120.2, 30.0],
             [120.2, 30.2], [120.0, 30.2], [120.0, 30.0]]]}


def _write_map_pack(root):
    city = root / "demo"
    city.mkdir(parents=True)
    (city / "manifest.json").write_text(json.dumps({
        "schema": 1, "city": {"code": "9901", "name": "示例市"},
        "province": {"code": "990000", "name": "示例省"},
        "crs": "WGS84", "generated_at": "2026-11-05T00:00:00+00:00",
        "stats": {"official_towns": 4, "matched": 3, "missing": 1},
        "districts": [{"code": "990101", "name": "东区"},
                      {"code": "990102", "name": "西区"}],
    }, ensure_ascii=False), encoding="utf-8")
    (city / "990101.json").write_text(json.dumps({
        "code": "990101", "name": "东区", "geometry": _MAP_GEOM,
        "towns": [{"code": "1", "name": "东湖街道", "geometry": _MAP_GEOM},
                  {"code": "2", "name": "城关镇", "geometry": _MAP_GEOM}],
        "missing": [{"code": "3", "name": "开发区"}], "osm_only": [],
    }, ensure_ascii=False), encoding="utf-8")
    (city / "990102.json").write_text(json.dumps({
        "code": "990102", "name": "西区", "geometry": _MAP_GEOM,
        "towns": [{"code": "4", "name": "城关镇", "geometry": _MAP_GEOM}],
        "missing": [], "osm_only": [],
    }, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def map_pack(tmp_path, monkeypatch):
    root = tmp_path / "maps"
    _write_map_pack(root)
    monkeypatch.setattr(mr, "maps_dir", lambda: root)
    mr.clear_cache()
    yield root
    mr.clear_cache()


def _map_src(**over):
    base = {"type": "map", "map": "9901", "x": "区域", "series": ["n"]}
    base.update(over)
    return json.dumps(base, ensure_ascii=False)


def test_map_parse_requires_pack_key_and_one_series():
    assert "缺 `map`" in parse_spec(_map_src(map=""))[1]
    assert "不能有 1 根序列" not in parse_spec(_map_src())[1]
    assert "只能有 1 根序列" in parse_spec(_map_src(series=["a", "b"]))[1]
    assert "不支持 `group`" in parse_spec(_map_src(group="g"))[1]
    spec, why = parse_spec(_map_src())
    assert why == "" and spec["map"] == "9901"


def test_map_build_district_colors_and_reports_unmatched(map_pack):
    spec, _ = parse_spec(_map_src(title="各区"))
    ds = {"columns": ["区域", "n"], "rows": [["东区", 3], ["西区", 5], ["不存在区", 9]]}
    opt, why = build_option(spec, ds)
    assert why == ""
    assert opt["series"][0]["map"] == "octo-map-district:9901"
    assert opt["series"][0]["data"] == [{"name": "东区", "value": 3.0},
                                        {"name": "西区", "value": 5.0}]
    # 🆕 区县级：**全部**区县都标名字（含没有数据的那几个）⇒ 用 series 级开关，
    #    数据项上不必逐条挂 label；叠层（乡镇轮廓）不标，否则名字全叠在一起。
    assert opt["series"][0]["label"]["show"] is True
    assert all("label" not in d for d in opt["series"][0]["data"])
    assert opt["geo"][0]["label"] == {"show": False}
    assert "z" not in opt["geo"][0], "区县级叠层留在底层（乡镇轮廓只作底纹）"
    meta = opt["_octoMap"]
    assert meta["level"] == "district"
    assert meta["unmatched"] == ["不存在区"]
    assert meta["unmatched_total"] == 1
    assert opt["geo"][0]["map"] == "octo-map-town:9901"
    assert "未匹配 1 个区域名" in opt["title"]["subtext"]


def test_map_build_town_normalizes_name_and_reports_no_boundary(map_pack):
    spec, _ = parse_spec(_map_src(x="街道"))
    ds = {"columns": ["街道", "n"],
          "rows": [["东湖", 4], ["开发区", 6]]}
    opt, why = build_option(spec, ds)
    assert why == ""
    # 「东湖」归一后对上「东湖街道」；「开发区」是官方单元但没有边界 ⇒ 不着色但要说明
    items = opt["series"][0]["data"]
    assert [{"name": d["name"], "value": d["value"]} for d in items] == [
        {"name": "东湖街道", "value": 4.0}]
    # 🆕 乡镇级（一个市两三百个）：只给**有数据**的乡镇标名字 ⇒ 逐条 label，
    #    series 级开关必须关着（打开会把没数据、没着色的乡镇也标上）。
    assert opt["series"][0]["label"] == {"show": False}
    assert [d["label"]["show"] for d in items] == [True]
    # 🆕 区县名挂到叠层上，读者才知道这一片属于哪个区。
    assert opt["geo"][0]["map"] == "octo-map-district:9901"
    assert opt["geo"][0]["label"]["show"] is True
    # 🔴 且必须抬到着色层之上（series 默认 z=2）：不抬 ⇒ 乡镇图层把整城铺灰，
    #    区县名和区县边界被整个盖住（真渲图确认过）。
    assert opt["geo"][0]["z"] == 3
    assert opt["_octoMap"]["level"] == "town"
    assert opt["_octoMap"]["noBoundary"] == [{"name": "开发区", "district": "东区"}]


def test_map_build_flags_ambiguous_and_mixed_levels(map_pack):
    spec, _ = parse_spec(_map_src(x="街道"))
    ds = {"columns": ["街道", "n"], "rows": [["城关镇", 2], ["东湖街道", 1]]}
    opt, why = build_option(spec, ds)
    assert why == ""
    assert [d["name"] for d in opt["series"][0]["data"]] == ["东湖街道"]
    assert opt["_octoMap"]["ambiguous"] == ["城关镇"]

    mixed = {"columns": ["街道", "n"], "rows": [["东区", 1], ["东湖街道", 2]]}
    bad, why2 = build_option(spec, mixed)
    assert bad is None and "混了区县名和乡镇名" in why2


def test_map_build_rejects_duplicate_region_rows(map_pack):
    spec, _ = parse_spec(_map_src(x="街道"))
    ds = {"columns": ["街道", "n"], "rows": [["东湖街道", 1], ["东湖街道", 2]]}
    opt, why = build_option(spec, ds)
    assert opt is None and "多行数据" in why


def test_map_build_strips_province_and_city_prefix(map_pack):
    """🆕 2026-11-06 用户报障：指标列是 `SUBSTRING(address,1,9)`，值长成
    「浙江省杭州市西湖区」，而包里官方名只有「西湖区」—— 剥后缀救不了带前缀的地址，
    不剥省/市前缀整张地图都会判成「一个都对不上」。"""
    spec, _ = parse_spec(_map_src(x="区域"))
    ds = {"columns": ["区域", "n"],
          "rows": [["示例省示例市东区", 3], ["示例市西区", 5]]}
    opt, why = build_option(spec, ds)
    assert why == ""
    assert [d["name"] for d in opt["series"][0]["data"]] == ["东区", "西区"]
    # 乡镇级同理：前缀剥掉后还要走后缀归一（「东湖」⇒「东湖街道」）
    town, _ = parse_spec(_map_src(x="街道"))
    ds2 = {"columns": ["街道", "n"], "rows": [["示例省示例市东湖", 4]]}
    town_opt, why2 = build_option(town, ds2)
    assert why2 == "" and town_opt["series"][0]["data"][0]["name"] == "东湖街道"


def test_map_build_unmatched_reports_reason_instead_of_raising(map_pack):
    """🔴 `dict.fromkeys(cats)` 返回 **dict**，`dict.fromkeys(cats)[:10]` 切片抛
    `TypeError: unhashable type: 'slice'` —— 而这一行恰恰是「画不出图」时报原因的
    那一行，于是用户只看到「图表渲染出错（TypeError）」，真正的原因被异常吞掉。"""
    spec, _ = parse_spec(_map_src(x="区域"))
    ds = {"columns": ["区域", "n"], "rows": [["浙江省杭州市西湖区", 3]]}
    opt, why = build_option(spec, ds)
    assert opt is None
    assert "没有任何区域名能对上山地图包（示例市）" in why
    assert "`浙江省杭州市西湖区`" in why

    # 🆕 地址型列（用户的实际数据）：值是「区县 + 街道」，不是区县名 ⇒ 说清是**粒度**
    # 问题，⛔ 不要把它画成「选错了地图包」，也⛔ 不替用户把街道并成区县。
    clipped = {"columns": ["区域", "n"],
               "rows": [["示例市东区某某街", 3], ["示例市西区某某街", 5]]}
    opt2, why2 = build_option(spec, clipped)
    assert opt2 is None
    assert "还带着街道" in why2 and "`示例市东区某某街`" in why2


def test_map_build_decodes_truncated_address_into_town(map_pack):
    """🆕 2026-11-06 用户的实际列是 `SUBSTRING(address,1,9)`，值长成
    「杭州市滨江区长河街」= **区县全名 + 乡镇名前几个字** —— 剥掉区县名后
    按乡镇再归位（唯一命中），乡镇级地图就能画出来，⛔ 不必改业务 SQL。"""
    spec, _ = parse_spec(_map_src(x="区域"))
    ds = {"columns": ["区域", "n"], "rows": [["示例市东区东湖街", 3]]}
    opt, why = build_option(spec, ds)
    assert why == ""
    assert opt["_octoMap"]["level"] == "town"
    assert opt["series"][0]["data"][0]["name"] == "东湖街道"


def test_map_build_rejects_uninstalled_pack(map_pack):
    spec, _ = parse_spec(_map_src(map="9999"))
    ds = {"columns": ["区域", "n"], "rows": [["东区", 1]]}
    opt, why = build_option(spec, ds)
    assert opt is None and "地图包 `9999` 没有安装" in why
    assert "9901" in why       # 说清已安装了哪些，模型才知道该改成什么


# ═══════════════════════════════════════════════════════════
#  变异装置（`python scripts/mutate.py tests/test_chart_spec.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("MA1 区县级不标区县名（全图只有色块，读者不知道哪块是哪个区）",
     "src/octoever/utils/chart_spec.py",
     "            series_label = dict(_map_label)\n",
     '            series_label = {"show": False}\n',
     "tests/test_chart_spec.py::test_map_build_district_colors_and_reports_unmatched"),

    ("MA2 区县级把乡镇轮廓也标上名字（名字叠成一团）",
     "src/octoever/utils/chart_spec.py",
     '            overlay_label = {"show": False}\n',
     "            overlay_label = dict(_map_label)\n",
     "tests/test_chart_spec.py::test_map_build_district_colors_and_reports_unmatched"),

    ("MA3 乡镇级打开 series 级开关 ⇒ 没数据、没着色的乡镇也被标上名字",
     "src/octoever/utils/chart_spec.py",
     '            series_label = {"show": False}\n',
     "            series_label = dict(_map_label)\n",
     "tests/test_chart_spec.py::test_map_build_town_normalizes_name_and_reports_no_boundary"),

    ("MA4 乡镇级不挂逐条 label ⇒ 有数据的乡镇也没名字",
     "src/octoever/utils/chart_spec.py",
     '            map_data = [{"name": n, "value": data[n], "label": dict(_map_label)}\n'
     '                        for n in order]\n',
     '            map_data = [{"name": n, "value": data[n]} for n in order]\n',
     "tests/test_chart_spec.py::test_map_build_town_normalizes_name_and_reports_no_boundary"),

    ("MA6 区县叠层不抬 z ⇒ 乡镇图层把它整个盖住，区县名和区县边界都看不见",
     "src/octoever/utils/chart_spec.py",
     '            overlay_z = 3\n',
     '            overlay_z = 0\n',
     "tests/test_chart_spec.py::test_map_build_town_normalizes_name_and_reports_no_boundary"),

    ("MA5 乡镇级叠层不标区县名 ⇒ 读者不知道这一片属于哪个区",
     "src/octoever/utils/chart_spec.py",
     '            overlay_label = {"show": True, "fontSize": 10, "color": "#37485e",\n'
     '                             "textBorderColor": "#ffffff", "textBorderWidth": 2}\n',
     '            overlay_label = {"show": False}\n',
     "tests/test_chart_spec.py::test_map_build_town_normalizes_name_and_reports_no_boundary"),

    ("MA7 🔴 不剥省/市前缀 ⇒ `SUBSTRING(address,1,9)` 这类列整张地图都判成对不上",
     "src/octoever/utils/chart_spec.py",
     '        def _strip_prefix(name: str) -> str:\n'
     '            s = (name or "").strip()\n'
     '            # 剥两层：整串「浙江省杭州市」一次剥完；只带一层时先剥省、再剥市。\n'
     '            for _ in range(2):\n'
     '                for p in _prefixes:\n'
     '                    if s.startswith(p) and len(s) > len(p):\n'
     '                        s = s[len(p):]\n'
     '                        break\n'
     '                else:\n'
     '                    break\n'
     '            return s\n',
     '        def _strip_prefix(name: str) -> str:\n'
     '            return (name or "").strip()\n',
     "tests/test_chart_spec.py::test_map_build_strips_province_and_city_prefix"),

    ("MA10 🔴 不拆「区县 + 乡镇」的截断地址 ⇒ 这类列连乡镇级地图都画不出",
     "src/octoever/utils/chart_spec.py",
     '            pd = _prefix_district(name)\n'
     '            if pd:\n'
     '                rest = _strip_prefix(name)[len(pd):]\n'
     '                if rest:\n'
     '                    tn2 = town_norm.get(_norm(rest)) or []\n'
     '                    if len(tn2) == 1 and len(town_index.get(tn2[0]) or []) == 1:\n'
     '                        return "town", tn2[0]\n'
     '                    if tn2:\n'
     '                        return "ambiguous", name\n',
     '',
     "tests/test_chart_spec.py::test_map_build_decodes_truncated_address_into_town"),

    ("MA9 🔴 「区县 + 街道」的截断值被当成「包选错了」⇒ 用户不知道是粒度问题",
     "src/octoever/utils/chart_spec.py",
     '            in_district = [n for n in unmatched if _prefix_district(n)]\n',
     '            in_district = []\n',
     "tests/test_chart_spec.py::test_map_build_unmatched_reports_reason_instead_of_raising"),

    ("MA8 🔴 对 dict 切片 ⇒ 报原因的那一行自己抛 TypeError，真实原因被吞掉",
     "src/octoever/utils/chart_spec.py",
     'for n in list(dict.fromkeys(cats))[:10]) or "（空）"',
     'for n in dict.fromkeys(cats)[:10]) or "（空）"',
     "tests/test_chart_spec.py::test_map_build_unmatched_reports_reason_instead_of_raising"),

    ("CT1 🔴 可选键 `title`/`unit` 不归一 ⇒ 计划级显式列映射的图全变成"
     "「图表渲染出错（KeyError）」，保存与试跑都不报",
     "src/octoever/utils/chart_spec.py",
     '    spec = {**spec,\n'
     '            "title": str(spec.get("title") or ""),\n'
     '            "unit": str(spec.get("unit") or "")}\n',
     '',
     "tests/test_chart_spec.py::test_explicit_column_spec_without_title_or_unit_still_renders"),
]

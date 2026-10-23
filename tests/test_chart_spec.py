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
    extract_specs,
    parse_spec,
)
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
    (_spec(type="pie", series=["cases", "closed"]), "饼图只能有 1 根序列"),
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
    assert set(spec) == {"type", "x", "series", "title", "unit"}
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

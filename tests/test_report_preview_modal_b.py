"""批 B：指标预览弹窗的第 4 个 Tab —— **服务端**算图（`report/wizard.py::_chart_preview`）。

## 为什么这条判据非有不可

`frontend-agent/src/lib/chart.js` 的模块头写死了一条红线：**前端不许建 ECharts option**。
option 只能由 `utils/chart_spec.build_option` 拼 —— 对话屏、导出、这份弹窗用的是**同一份**。
自己在前端拼一份的后果不是报错，而是「弹窗里的图和下周报告里的图不是同一张」，
而两边都看着挺对。所以这条判据守的是：**弹窗的图来自那一份实现**。

第二条守的是"画不出来就如实说"：⛔ 猜一个横轴。猜出来的图横轴可能是另一列，
看着比空着更让人放心，也就更坏。
"""

from __future__ import annotations

from octoever.report.wizard import _chart_preview


def test_the_modal_chart_is_built_server_side_from_the_same_option_builder():
    out = _chart_preview({"auto": True, "type": "bar"},
                         {"columns": ["辖区", "记录数"],
                          "rows": [["A区", 3], ["B区", 5]]})
    assert out["option"], out["reason"]
    series = out["option"]["series"]
    assert len(series) == 1 and series[0]["data"] == [3, 5], (
        "图上的数必须就是样例数据里那几个数 —— 否则弹窗在展示一份别处算出来的东西")
    assert out["reason"] == ""


def test_a_metric_without_dimensions_gets_a_reason_not_a_fake_chart():
    """没有分组维度 ⇒ 明细本来就是一列列看的，⛔ 硬画一张"两根柱子"的图。"""
    out = _chart_preview({}, {"columns": ["记录数"], "rows": [[42]]})
    assert out["option"] is None
    assert "维度" in out["reason"], out["reason"]


def test_an_underivable_chart_says_why_instead_of_guessing_an_axis():
    """两列都是文本 ⇒ `derive_spec` 推不出数值轴 ⇒ 如实说，⛔ 随便挑一列当纵轴。"""
    out = _chart_preview({"auto": True, "type": "bar"},
                         {"columns": ["辖区", "名称"], "rows": [["A区", "甲"], ["B区", "乙"]]})
    assert out["option"] is None
    assert out["reason"], "画不出来却连一句原因都没有 —— 界面上就是一块空白"


# ── 🆕 批 1（M5）：图表类型下拉（柱/折/饼）—— 每一种都**在服务端**算一份 ─────────
def test_every_chart_kind_the_dropdown_offers_is_built_and_drawn_as_that_kind():
    """下拉里有三种图 ⇒ 服务端就得给三份 option，且每份的 series.type **就是**那一种。

    ⚠️ 只换 `spec["type"]`、不重新 `derive_spec` 的写法能"成功"出一张图 ——
    而那张图画的是柱（或干脆画不出来），与下拉上写着"饼图"对不上。
    """
    out = _chart_preview({"auto": True, "type": "bar"},
                         {"columns": ["辖区", "记录数"],
                          "rows": [["A区", 3], ["B区", 5]]})
    assert set(out["options"]) == {"bar", "line", "pie"}, sorted(out["options"])
    assert out["options"]["bar"]["series"][0]["type"] == "bar"
    assert out["options"]["line"]["series"][0]["type"] == "line"
    assert out["options"]["pie"]["series"][0]["type"] == "pie"
    # 「表格视图」是前端画的样例表 —— 服务端⛔ 不该有这一档 option。
    assert "table" not in out["options"]


def test_a_kind_that_cannot_be_drawn_says_which_kind_and_why():
    """饼图只许一列数值：两列数值时它画不出来，而柱/折照旧能给。

    ⇒ 原因必须**按类型分开记**（`reasons["pie"]`），⛔ 一种画不出来就把整块图判死。
    """
    out = _chart_preview({"auto": True, "type": "bar"},
                         {"columns": ["辖区", "记录数", "人数"],
                          "rows": [["A区", 3, 7], ["B区", 5, 9]]})
    assert "bar" in out["options"] and "line" in out["options"]
    assert "pie" not in out["options"]
    assert out["reasons"]["pie"], "饼图画不出来却没说为什么 —— 界面上那块就是空白"


def test_the_default_option_is_the_one_the_report_would_draw():
    """弹窗一打开那张图必须就是报告里将要出现的那张（`chart.type`，向导给的是 bar）。"""
    out = _chart_preview({"auto": True, "type": "bar"},
                         {"columns": ["辖区", "记录数"],
                          "rows": [["A区", 3], ["B区", 5]]})
    assert out["option"] == out["options"]["bar"]


MUTATIONS = [
    (("B-1 图的数不再来自这一次的样例行（图上一条数据都没有，而口径与样例表都在 —— "
      "看起来只是「这张图没画好」）"),
     "src/octoever/report/wizard.py",
     '''        option, why = build_option(spec, dataset)
        if option is None:
            reasons[kind] = why
        else:
            options[kind] = option''',
     '''        options[kind] = {"series": [{"data": []}]}''',
     "tests/test_report_preview_modal_b.py::test_the_modal_chart_is_built_server_side_from_the_same_option_builder"),

    ("B-2 推不出轴时不再说原因（界面上只剩一块空白的「图表预览」）",
     "src/octoever/report/wizard.py",
     '''            if spec is None:
                reasons[kind] = why
                continue''',
     '''            if spec is None:
                continue''',
     "tests/test_report_preview_modal_b.py::test_an_underivable_chart_says_why_instead_of_guessing_an_axis"),

    ("B-3 换类型时不再重新推序列（下拉写「饼图」，画的却是柱状图 —— 而两张都不报错）",
     "src/octoever/report/wizard.py",
     '''            spec, why = derive_spec(dataset["columns"], dataset["rows"],
                                    kind=kind, title=title, unit=unit)''',
     '''            spec, why = derive_spec(dataset["columns"], dataset["rows"],
                                    kind=default_kind, title=title, unit=unit)''',
     "tests/test_report_preview_modal_b.py::test_every_chart_kind_the_dropdown_offers_is_built_and_drawn_as_that_kind"),

    ("B-4 默认那张图悄悄换成饼图（弹窗一打开就与报告里将要画的那张不一致）",
     "src/octoever/report/wizard.py",
     '''    default_kind = str(base.get("type") or "bar")''',
     '''    default_kind = "pie"''',
     "tests/test_report_preview_modal_b.py::test_the_default_option_is_the_one_the_report_would_draw"),

    (("B-5 按类型分开的原因不返回（某一种画不出来时，界面只能说"
      "「这条口径没有可画的图」—— 那句话是假的）"),
     "src/octoever/report/wizard.py",
     '''            "options": options, "reasons": reasons}''',
     '''            "options": options}''',
     "tests/test_report_preview_modal_b.py::test_a_kind_that_cannot_be_drawn_says_which_kind_and_why"),
]

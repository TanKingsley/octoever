"""批 6 · 出厂域内模板 + 码值映射（`docs/report-wizard-design.md` §3.7）。

两条判据的分工：

* **出厂模板**：五份域内模板都在注册表里、都能过自检、槽位里的 `metric` 名字**必须是
  真实存在的业务指标名**（写错了 ⇒ 每份报告都那一格标「缺数据」，而界面看不出来）。
* **码值映射**：`code_map` 只翻译**展示层**（SQL 不变），缺映射的码值必须显式写成
  `3（未登记含义）`——⛔ 不回落裸码（文档里一个孤零零的 `3` 看起来像人工编号，读者会当真）。

⚠️ 测试里的取数全部**注入**：不起服务、不查库、不调模型。
"""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from octoever.report.builder import _apply_code_map, _code_key, build_report
from octoever.report.spec import (
    REPORTS,
    MetricSlot,
    ReportSpec,
    SectionSpec,
    apply_override,
    validate_registry,
)

#: 五份**域内**模板（`data_overview` 是通用模板，不在这张表里）。
FACTORY_IDS = ("case_trend", "case_weekly", "case_type_struct", "case_fund", "data_quality")

#: 语义库里真实存在的指标名（2026-10-29 实测，租户 `default`）。
#: 🔴 出厂模板写死的是**名字**，名字打错 ⇒ 那一格永远「缺数据」而报告仍然生成成功。
KNOWN_METRICS = {
    "案件数量", "涉案受害人数量", "涉案嫌疑人数量",
    "转账总额", "转账笔数", "流入总额", "流出总额", "冻结账户数",
}


def _run(spec: ReportSpec, fetch, bindings=None):
    return asyncio.run(build_report(spec, bindings=bindings or {}, fetch_metric=fetch,
                                    title_vars={"period": "2026 年 10 月"}))


# ═══════════════════════════════════════════════════════════
#  出厂模板
# ═══════════════════════════════════════════════════════════

def test_five_domain_templates_exist_and_pass_selfcheck():
    validate_registry(REPORTS)          # 抛异常 = 红；import 时已经跑过一遍
    for rid in FACTORY_IDS:
        assert rid in REPORTS, f"缺出厂模板 {rid}"
        spec = REPORTS[rid]
        assert spec.layout == ("plain" if rid == "data_quality" else "official")
        assert spec.format == "docx"
        assert spec.version


def test_factory_slots_reference_metrics_that_actually_exist():
    """🔴 槽位里写死的指标名必须是真名 —— 打错一个字，那一格永远是「缺数据」。"""
    bad: list[str] = []
    for rid in FACTORY_IDS:
        for sec in REPORTS[rid].sections:
            for slot in sec.metrics:
                names = tuple(n for n in (slot.metric, *slot.metrics) if n)
                for name in names:
                    if name not in KNOWN_METRICS:
                        bad.append(f"{rid}/{sec.heading}/{slot.label}: {name}")
    assert bad == [], f"出厂模板引用了不存在的指标名：{bad}"


def test_data_quality_leaves_null_rate_unbound_on_purpose():
    """空值率的**表达式不许写进模板**（不变式 3）⇒ 出厂只留空槽位，且它是可选的。"""
    slots = {s.label: s for sec in REPORTS["data_quality"].sections for s in sec.metrics}
    for label in ("关键字段空值率", "已逻辑删除记录数"):
        slot = slots[label]
        assert slot.metric == "" and slot.metrics == ()
        assert slot.required is False, "没绑指标时应当整块略过，⛔ 不许标红（它不是承诺）"


# ═══════════════════════════════════════════════════════════
#  码值映射 —— 声明期自检
# ═══════════════════════════════════════════════════════════

def _one_spec(slot: MetricSlot) -> dict[str, ReportSpec]:
    # ⚠️ id 至少两个字符（`^[a-z][a-z0-9_-]{1,63}$`）—— 写成 "t" 会先被 id 形状那条拦下，
    # 于是下面两条 `pytest.raises(match=...)` 测的根本不是码表那条规则（假绿）。
    return {"tt": ReportSpec(id="tt", name="tt", description="",
                             sections=(SectionSpec(heading="章", metrics=(slot,)),))}


def test_code_map_key_must_be_one_of_its_own_dimensions():
    reg = _one_spec(MetricSlot(label="x", metric="m", dimensions=("case_type",),
                               code_map={"case_level": {"1": "一般"}}))
    with pytest.raises(ValueError, match="不在 dimensions"):
        validate_registry(reg)


def test_code_map_label_must_be_non_empty():
    reg = _one_spec(MetricSlot(label="x", metric="m", dimensions=("case_type",),
                               code_map={"case_type": {"1": "  "}}))
    with pytest.raises(ValueError, match="非空字符串"):
        validate_registry(reg)


def test_factory_code_maps_all_reference_real_dimensions():
    for rid in FACTORY_IDS:
        for sec in REPORTS[rid].sections:
            for slot in sec.metrics:
                for col in slot.code_map:
                    assert col in slot.dimensions, f"{rid}/{slot.label}: {col}"


# ═══════════════════════════════════════════════════════════
#  码值映射 —— 翻译行为
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("raw", [1, 1.0, Decimal("1.00"), "1", " 1 "])
def test_code_key_normalizes_numeric_shapes(raw):
    """驱动/聚合换了，`TINYINT` 回来可能是 int/float/Decimal/str ⇒ 必须同一个键。"""
    assert _code_key(raw) == "1"


def test_code_key_keeps_text_codes():
    assert _code_key("A") == "A"


def test_apply_code_map_translates_and_marks_unknown_codes():
    slot = MetricSlot(label="x", code_map={"case_type": {"1": "电信网络诈骗"}})
    cols, rows = _apply_code_map(slot, ("case_type", "metric_value"),
                                 [(1, 3), (9, 2), (None, 1)])
    # 🔴 缺映射 ≠ 裸码：`9（未登记含义）` 是如实的说法，`9` 会被当成人工编号。
    assert rows == (("电信网络诈骗", 3), ("9（未登记含义）", 2), (None, 1))
    assert cols == ("case_type", "metric_value")


def test_apply_code_map_is_noop_without_mapping():
    slot = MetricSlot(label="x")
    cols, rows = _apply_code_map(slot, ("a",), ((1,),))
    assert (cols, rows) == (("a",), ((1,),))


def _fake_fetch(rows, columns):
    async def _f(metric, slot):
        return {"ok": True, "sql": f"SELECT {metric}", "columns": list(columns),
                "rows": [list(r) for r in rows], "row_count": len(rows)}
    return _f


def _fake_fetch_by_dims(rows):
    """列名跟着**槽位自己的 dimensions** 走（真实执行器就是这样返回的）。

    🔴 用固定列名会让码表测试假绿：`_apply_code_map` 对**列名不匹配**是刻意静默的，
    假取数随手返回 `case_type` 时，「受害程度结构」那个 `harm_level` 映射从来没被跑到。
    """
    async def _f(metric, slot):
        cols = [*slot.dimensions, "metric_value"]
        body = []
        for r in rows:
            cells = [r[0]] + ["X"] * (len(cols) - 2) + [30]
            body.append(cells)
        return {"ok": True, "sql": f"SELECT {metric}", "columns": cols,
                "rows": body, "row_count": len(body)}
    return _f


def test_build_report_renders_chinese_labels_but_sql_keeps_codes():
    res = _run(REPORTS["case_type_struct"], _fake_fetch_by_dims([(1,), (3,), (9,)]))
    assert "电信网络诈骗" in res.markdown          # 总体结构（case_type）
    assert "轻微财产损失" in res.markdown          # 受害程度结构（harm_level）
    assert "9（未登记含义）" in res.markdown
    # 单元格是标签 ⇒ 裸码 `1` 不再作为**单元格**出现（表头仍是列名 `case_type`）
    assert "| 1 |" not in res.markdown and "| 3 |" not in res.markdown
    # ⚠️ 证据链里的 SQL 是**真实取数语句**，⛔ 不许被翻译污染
    sqls = [s.get("sql") or "" for sec in res.sections for s in sec.get("slots", [])]
    assert sqls and any(sqls), "证据链里没有 SQL ⇒ 下面那条 all(...) 是恒真的假绿"
    assert all("电信网络诈骗" not in sql for sql in sqls)


def test_code_map_is_inherited_by_label_in_plan_override():
    """计划级改结构时，同名槽位继续带码表 —— 否则「改个章节名」就静默变回 1/2/3。"""
    base = REPORTS["case_weekly"]
    bound = apply_override(base, {"sections": [
        {"heading": "等级分布", "slots": ["各等级案件数"]},
    ]})
    slot = bound.sections[0].metrics[0]
    assert slot.code_map["case_level"]["2"] == "重点案件"


def test_unbound_optional_slot_is_not_marked_red_but_is_still_reported():
    """`required=False` = **不标红**，⛔ 不是「当它不存在」。

    文档末尾那条缺口清单**照样列它** —— 没核对的东西必须让读者看见，
    否则一份「没查空值率」的巡检报告读起来像「空值率没问题」。
    """
    res = _run(REPORTS["data_quality"], _fake_fetch([(1,), (2,), (3,), (4,)], ("x",)))
    assert "⚠️ 缺数据：未绑定指标" not in res.markdown     # 章内不标红
    assert "本报告有缺口" in res.markdown                  # 末尾如实列缺口
    assert "关键字段空值率" in res.markdown

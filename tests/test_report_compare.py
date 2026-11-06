"""BR-6「上期对比」的判据（绑定签名 + 逐槽位对比 + 上期查询）。

三条要钉住的事：

1. **签名 = 模板 id + 版本 + 绑定哈希** —— 只按模板 id 找上期，会比出
   "上一期绑的是另一个指标"的假对比（两列数都在、都算得出百分比）。
2. **比不了就不比**：列名对不上 / 值不是数 / 同一期跑两遍 ⇒ 正文里**没有**那一行。
   编一个 `+0.0%` 比没有更糟 —— 读者会据此判断"这期没变化"。
3. **空签名绝不查上期**：这一列之前的历史行都是 `''`，拿空签名去查会把任意
   一份旧报告配成上期。

每个判据都配了变异（文件末尾 `MUTATIONS`），锚在**被测物**行为上。
"""

from __future__ import annotations

import asyncio
import json
import uuid

from octoever.report.bindings import binding_signature
from octoever.report.builder import build_report
from octoever.report.period import Period

_PER = Period(label="2026年第43周", start="2026-10-22", end="2026-10-28",
              source="plan")
_PREV_PER = "2026年第42周"


def _spec(report_id: str = "t_compare", version: str = "1.0.0"):
    from octoever.report.spec import MetricSlot, ReportSpec, SectionSpec

    return ReportSpec(
        id=report_id, name="对比测试", description="",
        sections=(SectionSpec(heading="总览",
                              metrics=(MetricSlot(label="核心", metric="起数"),),
                              narrative=False),),
        format="docx", title_template="测试报告（{period}）", version=version,
        requires_modules=(), periodic_default="", layout="plain",
    )


def _fetch(rows):
    async def _f(metric, slot):
        return {"ok": True, "sql": "select 1", "columns": ["起数"],
                "rows": rows, "row_count": len(rows)}
    return _f


def _prev(rows_last: float, *, period: str = _PREV_PER, column: str = "起数"):
    return {"values": {"总览.核心": {
        "values": {column: rows_last}, "run_id": "prev1", "period": period}}}


# ── 1. 签名 ────────────────────────────────────────────────


def test_signature_depends_on_bindings_and_version():
    base = binding_signature("r1", "1.0.0", {"a.核心": "起数"})
    assert len(base) == 40
    assert base == binding_signature("r1", "1.0.0", {"a.核心": "起数"})   # 稳定
    # 绑定变了 ⇒ 不同（否则会拿另一个指标的数当上期）
    assert base != binding_signature("r1", "1.0.0", {"a.核心": "死亡数"})
    # 版本变了 ⇒ 不同（结构可能已经变了）
    assert base != binding_signature("r1", "1.1.0", {"a.核心": "起数"})
    # 模板变了 ⇒ 不同
    assert base != binding_signature("r2", "1.0.0", {"a.核心": "起数"})


def test_signature_ignores_dict_order_and_blank_values():
    a = binding_signature("r1", "1.0.0", {"b.二": "乙", "a.一": "甲"})
    b = binding_signature("r1", "1.0.0", {"a.一": "甲", "b.二": "乙"})
    assert a == b
    # 空值不是绑定 —— 只改空白不该换签名
    assert a == binding_signature("r1", "1.0.0",
                                  {"a.一": "甲", "b.二": "乙", "c.三": "  "})


# ── 2. 正文里那一行 ────────────────────────────────────────


def test_comparison_line_names_the_slot_and_the_previous_period():
    """🆕 2026-11-04：那一行印**槽位名**，⛔ 不印结果列名。

    列名是执行细节：表型口径恒为 `metric_value`、SQL 型口径就是用户 SQL 里的别名
    （用户报过「总览写 metric_value、分项写 avg_accounts_per_case」）。
    """
    built = asyncio.run(build_report(_spec(), fetch_metric=_fetch([[1500]]),
                                     period=_PER, previous=_prev(1000)))
    assert "上期对比" in built.markdown
    assert "「核心」" in built.markdown, "要说清比的是哪个槽位"
    assert "「起数」" not in built.markdown, "⛔ 结果列名是执行细节，读者看不懂"
    assert _PREV_PER in built.markdown
    assert "+50.0%" in built.markdown
    assert len(built.comparisons) == 1
    assert built.comparisons[0]["delta"] == 50.0


def test_comparison_line_adds_the_column_only_when_the_slot_has_several():
    """一槽多列时列名才有区分意义 —— 那时补一个括注。"""

    async def _two_cols(metric, slot):
        return {"ok": True, "sql": "select 1", "columns": ["地区", "起数"],
                "rows": [["甲", 1500]], "row_count": 1}

    built = asyncio.run(build_report(_spec(), fetch_metric=_two_cols,
                                     period=_PER, previous=_prev(1000)))
    assert "上期对比" in built.markdown
    assert "（起数）" in built.markdown, "多列时必须说清是那一列"


def test_no_comparison_when_column_missing_or_not_numeric():
    # 列名对不上 ⇒ 不比
    built = asyncio.run(build_report(_spec(), fetch_metric=_fetch([[1500]]),
                                     period=_PER,
                                     previous=_prev(1000, column="别的列")))
    assert "上期对比" not in built.markdown
    assert built.comparisons == ()
    # 值不是数（文本/日期）⇒ 不比，⛔ 不许摆成"变化"
    built = asyncio.run(build_report(_spec(), fetch_metric=_fetch([["正常"]]),
                                     period=_PER,
                                     previous=_prev(1000, column="起数")))
    assert "上期对比" not in built.markdown


def test_same_period_is_never_compared():
    """同一期跑两遍：差异只来自数据自己在动，摆出 `+0.0%` 会读成"这期没变"。"""
    built = asyncio.run(build_report(_spec(), fetch_metric=_fetch([[1500]]),
                                     period=_PER,
                                     previous=_prev(1500, period=_PER.title())))
    assert "上期对比" not in built.markdown
    assert built.comparisons == ()


def test_zero_baseline_says_why_there_is_no_percentage():
    built = asyncio.run(build_report(_spec(), fetch_metric=_fetch([[7]]),
                                     period=_PER, previous=_prev(0)))
    assert "上期对比" in built.markdown
    assert "不计算变化率" in built.markdown
    assert built.comparisons[0]["delta"] is None


# ── 3. 上期查询 ────────────────────────────────────────────


def _add_run(tenant: str, *, sig: str, status: str = "ok", report_id: str = "t_compare",
             period_label: str = _PREV_PER, value: float = 1000.0,
             truncated: bool = False) -> str:
    from octoever.models.base import get_meta_session
    from octoever.models.report import ReportRun

    rid = uuid.uuid4().hex
    if truncated:
        # ⚠️ 刻意**带着** sections：现行写入方截断时把 sections 清空，只凭那个夹具
        # 这条守卫是不可观测的（空 sections 本来就会返回 None）—— 判据要钉的是
        # "**不完整的**证据不许拿来对比"，不是"空证据没有对比"。
        payload = json.dumps({"truncated": True, "sections": [{
            "heading": "总览",
            "slots": [{"label": "核心", "ok": True,
                       "values": {"起数": value}}]}]}, ensure_ascii=False)
    else:
        payload = json.dumps({"sections": [{
            "heading": "总览",
            "slots": [{"label": "核心", "ok": True,
                       "values": {"起数": value}}]}]}, ensure_ascii=False)
    session = get_meta_session()
    try:
        session.add(ReportRun(
            id=rid, tenant_id=tenant, report_id=report_id, report_version="1.0.0",
            trigger="manual", status=status, title="上期", username="u",
            sections_json=payload, binding_sig=sig, period_label=period_label))
        session.commit()
    finally:
        session.close()
    return rid


def test_previous_run_requires_the_same_signature_and_a_usable_status():
    from octoever.report.store import previous_run_for_sig

    tenant = "t_cmp_" + uuid.uuid4().hex[:6]
    sig = binding_signature("t_compare", "1.0.0", {"总览.核心": "起数"})
    good = _add_run(tenant, sig=sig)
    _add_run(tenant, sig="f" * 40, value=999)          # 别的签名 ⇒ 不算上期
    _add_run(tenant, sig=sig, status="failed")         # 全失败的基线只会是噪音

    got = previous_run_for_sig(tenant, "t_compare", sig)
    assert got and got["run_id"] == good
    assert got["values"]["总览.核心"]["values"] == {"起数": 1000.0}


def test_previous_run_never_uses_an_empty_signature():
    """空签名 = 这一列之前的历史行。拿它查 ⇒ 任意旧报告都会变成"上期"。"""
    from octoever.report.store import previous_run_for_sig

    tenant = "t_cmp_" + uuid.uuid4().hex[:6]
    _add_run(tenant, sig="")
    assert previous_run_for_sig(tenant, "t_compare", "") is None


def test_previous_run_gives_up_on_truncated_evidence():
    """证据超限被丢弃过 ⇒ 拿不到逐槽位快照，宁可不出对比。"""
    from octoever.report.store import previous_run_for_sig

    tenant = "t_cmp_" + uuid.uuid4().hex[:6]
    sig = binding_signature("t_compare", "1.0.0", {"总览.核心": "起数"})
    _add_run(tenant, sig=sig, truncated=True)
    assert previous_run_for_sig(tenant, "t_compare", sig) is None


def test_record_run_persists_the_signature():
    """写完那一行必须**真的带着**签名 —— 不带的话查询永远配不上，
    而屏上只会显示"没有上期"，没人会去查签名（静默的一整条链路）。"""
    from octoever.report.store import previous_run_for_sig, record_run

    tenant = "t_cmp_" + uuid.uuid4().hex[:6]
    sig = binding_signature("t_compare", "1.0.0", {"总览.核心": "起数"})
    rid = record_run(
        tenant_id=tenant, report_id="t_compare", report_version="1.0.0",
        trigger="manual", status="ok", title="本期", username="u",
        sections=[{"heading": "总览", "slots": [
            {"label": "核心", "ok": True, "values": {"起数": 42}}]}],
        period=None, binding_sig=sig)
    assert rid
    got = previous_run_for_sig(tenant, "t_compare", sig)
    assert got and got["run_id"] == rid
    assert got["values"]["总览.核心"]["values"] == {"起数": 42}


MUTATIONS = [
    ("C1 签名不看绑定（只按模板 id 找上期）", [
        ("src/octoever/report/bindings.py", [(
            '"|".join((str(report_id or "").strip(), str(version or "").strip(),\n'
            '                    json.dumps(items, ensure_ascii=False)))',
            '"|".join((str(report_id or "").strip(), str(version or "").strip(),\n'
            '                    ""))')]),
    ], ["tests/test_report_compare.py::test_signature_depends_on_bindings_and_version"]),

    ("C2 签名不看版本", [
        ("src/octoever/report/bindings.py", [(
            '"|".join((str(report_id or "").strip(), str(version or "").strip(),',
            '"|".join((str(report_id or "").strip(), "",')]),
    ], ["tests/test_report_compare.py::test_signature_depends_on_bindings_and_version"]),

    ("C3 绑定顺序影响签名（前端对象顺序不同 ⇒ 永远配不上）", [
        ("src/octoever/report/bindings.py", [(
            "    items = sorted(", "    items = list(")]),
    ], ["tests/test_report_compare.py::test_signature_ignores_dict_order_and_blank_values"]),

    ("C4 空签名也去查上期", [
        ("src/octoever/report/store.py", [(
            "    sig = str(binding_sig or \"\").strip()\n    if not sig:\n        return None",
            "    sig = str(binding_sig or \"\").strip()\n    if False:\n        return None")]),
    ], ["tests/test_report_compare.py::test_previous_run_never_uses_an_empty_signature"]),

    ("C5 失败的那份也当上期", [
        ("src/octoever/report/store.py", [(
            'ReportRun.status.in_(("ok", "partial"))',
            'ReportRun.status.in_(("ok", "partial", "failed"))')]),
    ], ["tests/test_report_compare.py::test_previous_run_requires_the_same_signature_and_a_usable_status"]),

    ("C6 截断的证据也拿来对比", [
        ("src/octoever/report/store.py", [(
            'elif isinstance(data, dict) and not data.get("truncated"):',
            'elif isinstance(data, dict):')]),
    ], ["tests/test_report_compare.py::test_previous_run_gives_up_on_truncated_evidence"]),

    ("C12 不认裸数组形状（真实落库的就是数组 ⇒ 永远「没有上期」）", [
        ("src/octoever/report/store.py", [(
            "        if isinstance(data, list):\n            secs = data",
            "        if isinstance(data, list):\n            secs = []")]),
    ], ["tests/test_report_compare.py::test_record_run_persists_the_signature"]),

    ("C7 列名对不上也硬算（拿第一列的数）", [
        # 🔴 第一版写成 `if not in pv → if False`，那是**空操作**：后面 `a is None`
        # 照样拦住了（锚在同一列上时改不改都一样）⇒ 装置绿、判据没人守。
        # 真正要钉的坏形状是「拿上一期的第一列去比本期的列」。
        ("src/octoever/report/builder.py", [(
            "    for col in res.columns:\n        if col not in pv:\n            continue\n"
            "        a, b = _as_number(pv.get(col)), _as_number(cur.get(col))",
            "    for col in res.columns:\n"
            "        a, b = _as_number(next(iter(pv.values()), None)), _as_number(cur.get(col))")]),
    ], ["tests/test_report_compare.py::test_no_comparison_when_column_missing_or_not_numeric"]),

    ("C8 同一期也摆出对比", [
        ("src/octoever/report/builder.py", [(
            "    if label and label == per.title():\n        return None",
            "    if False:\n        return None")]),
    ], ["tests/test_report_compare.py::test_same_period_is_never_compared"]),

    ("C9 上期为 0 仍算百分比", [
        ("src/octoever/report/builder.py", [(
            '"delta": (None if a == 0 else (b - a) / abs(a) * 100.0),',
            '"delta": (b - a) / abs(a) * 100.0,')]),
    ], ["tests/test_report_compare.py::test_zero_baseline_says_why_there_is_no_percentage"]),

    ("C11 落库时把签名丢掉（查询永远配不上）", [
        ("src/octoever/report/store.py", [(
            '            binding_sig=(binding_sig or "")[:40],',
            '            binding_sig="",')]),
    ], ["tests/test_report_compare.py::test_record_run_persists_the_signature"]),

    ("C10 对比行退回印结果列名（读者看到 metric_value / SQL 别名）", [
        ("src/octoever/report/builder.py", [(
            '    name = str(cmp.get("label") or cmp["column"])',
            '    name = str(cmp["column"])')]),
    ], ["tests/test_report_compare.py::test_comparison_line_names_the_slot_and_the_previous_period"]),

    ("C13 一槽多列时不说比的是哪一列", [
        ("src/octoever/report/builder.py", [(
            '    col_hint = f"（{cmp[\'column\']}）" if int(cmp.get("n_columns") or 1) > 1 else ""',
            '    col_hint = ""')]),
    ], ["tests/test_report_compare.py::test_comparison_line_adds_the_column_only_when_the_slot_has_several"]),
]

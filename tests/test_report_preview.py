"""报告「看得见」这一批（`docs/report-wizard-design.md` §1 / §3.7）：

1. **维度时间粒度**（`happen_time@month` / `@hour4` …）—— 没它趋势与高发时段出不来；
2. **计划级覆盖结构可以带槽位属性** —— 没它向导自造的新槽位永远继承不到维度；
3. **屏上预览** —— 只取数 + 画图，⛔ 不落运行记录、不导出、不发信。

⚠️ 预览那条用例把 `fetch_metric` / `render_chart_png` 换成替身：真取数要指标
执行器 + 回环令牌，那是 `test_report_spec.py` / `test_report_schedule.py` 的活。
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

TENANT = "default"


# ══════════════════════════════════════════════════════════
#  1. 维度粒度：SQL 形状 + 封闭集合
# ══════════════════════════════════════════════════════════

class _Table:
    name = "case_info"
    qualified_name = "anti_fraud_case.case_info"
    # ⚠️ 列的**形状是 dict**（`routes_metrics._columns_of` 按 `c["name"]` 取）。
    columns = [{"name": n} for n in ("case_id", "happen_time", "police_unit")]


class _Metric:
    default_table = "case_info"
    expr = "COUNT(*)"
    default_filter = ""


def _sql(*dims: str) -> str:
    from octoever.api.routes_metrics import MetricQueryRequest, build_metric_sql

    return build_metric_sql(_Metric(), MetricQueryRequest(metric="m", dimensions=list(dims)),
                            [_Table()])


def test_plain_dimension_sql_is_byte_identical():
    """🔴 普通列不加别名、不套函数 —— 现有用例逐字钉着这句 SQL。"""
    assert _sql("police_unit") == (
        "SELECT police_unit, COUNT(*) AS metric_value FROM case_info "
        "GROUP BY police_unit LIMIT 1000")


def test_month_granularity_groups_by_expression():
    sql = _sql("happen_time@month")
    assert "DATE_FORMAT(happen_time, '%Y-%m') AS 月份" in sql
    # GROUP BY 用的是**表达式本身**（MySQL 也认别名，但换方言就不认了）。
    assert "GROUP BY DATE_FORMAT(happen_time, '%Y-%m')" in sql


def test_hour4_granularity_buckets_into_four_labels():
    sql = _sql("happen_time@hour4")
    assert "AS 时段" in sql
    for label in ("00-05时", "06-11时", "12-17时", "18-23时"):
        assert label in sql
    assert "GROUP BY CASE WHEN HOUR(happen_time) < 6" in sql


def test_unknown_granularity_is_400_not_silent_drop():
    """⛔ 不认识的粒度绝不能被当成普通列名放过去（那是一条永远缺数据的报告）。"""
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as e:
        _sql("happen_time@year")
    assert e.value.status_code == 400
    assert "hour4" in str(e.value.detail)


def test_base_column_of_bad_dimension_still_checked():
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        _sql("no_such_column@month")


# ══════════════════════════════════════════════════════════
#  2. 计划级覆盖结构：槽位可带 dimensions / chart
# ══════════════════════════════════════════════════════════

def _base():
    from octoever.report.spec import REPORTS

    return REPORTS["data_overview"]


def test_override_new_slot_can_carry_dimensions_and_chart():
    from octoever.report.spec import apply_override

    spec = apply_override(_base(), {"sections": [
        {"heading": "分项",
         "slots": [{"label": "新槽位", "dimensions": ["happen_time@month"],
                    "chart": {"type": "bar", "auto": True}}]},
        {"heading": "结论"},
    ]})
    slot = spec.sections[0].metrics[0]
    assert slot.label == "新槽位"
    assert slot.dimensions == ("happen_time@month",)
    assert slot.chart == {"type": "bar", "auto": True}


def test_override_inherits_unwritten_attributes_by_label():
    """🔴 只改维度不该把「非必需」变成「必需」（`replace` 而不是重新构造）。"""
    from octoever.report.spec import apply_override

    spec = apply_override(_base(), {"sections": [
        {"heading": "分项",
         "slots": [{"label": "分项指标", "dimensions": ["police_unit"]}]},
    ]})
    slot = spec.sections[0].metrics[0]
    assert slot.required is False                     # 基础模板里 required=False
    assert slot.dimensions == ("police_unit",)


def test_override_string_slots_keep_working():
    """历史形状（`slots: ["分项指标"]`）必须逐字节照旧。"""
    from octoever.report.spec import apply_override

    spec = apply_override(_base(), {"sections": [{"heading": "分项", "slots": ["分项指标"]}]})
    slot = spec.sections[0].metrics[0]
    assert slot.dimensions == ()
    assert slot.required is False


@pytest.mark.parametrize("bad", [
    {"label": "x", "dimensions": ["happen_time@year"]},      # 粒度不在取值域
    {"label": "x", "dimensions": []},                        # 空数组
    {"label": "x", "time_range": "2026-01-01"},              # 非对象
    {"label": "x", "metric": "案件数量"},                     # 口径不许走覆盖结构
])
def test_override_rejects_bad_slot_shapes(bad):
    from octoever.report.spec import SpecOverrideError, apply_override

    with pytest.raises(SpecOverrideError):
        apply_override(_base(), {"sections": [{"heading": "X", "slots": [bad]}]})


# ══════════════════════════════════════════════════════════
#  3. 屏上预览：有数据、有图、不落库
# ══════════════════════════════════════════════════════════

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-report-preview-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore

    store = UserStore()
    if store.get("pv_analyst") is None:
        store.create("pv_analyst", "Preview@12345", TENANT, role="analyst")
    yield


def _client(user: str = "pv_analyst", role: str = "analyst") -> TestClient:
    from octoever.auth.jwt_handler import create_token

    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, TENANT, role)}"})


def _on(monkeypatch):
    import octoever.utils.tenant_features as tf

    monkeypatch.setattr(tf, "get_features",
                        lambda _tid: {"agent": True, "nl2sql": True})


def _stub_runner(monkeypatch, seen: list):
    import octoever.report.runner as runner

    async def fake_fetch(ctx, metric, slot, *, tool="report_generate"):
        seen.append({"metric": metric, "dimensions": tuple(slot.dimensions)})
        cols = ["时段", "metric_value"] if slot.dimensions else ["metric_value"]
        rows = [["06-11时", 7]] if slot.dimensions else [[42]]
        return {"ok": True, "sql": "SELECT 1", "columns": cols, "rows": rows,
                "row_count": len(rows), "rls_applied": False, "masked_columns": []}

    async def fake_chart(chart, dataset):
        return b"\x89PNG\r\n\x1a\n", ""

    monkeypatch.setattr(runner, "fetch_metric", fake_fetch)
    monkeypatch.setattr(runner, "render_chart_png", fake_chart)


def test_preview_returns_tables_charts_and_no_run_id(_users, monkeypatch):
    _on(monkeypatch)
    seen: list = []
    _stub_runner(monkeypatch, seen)

    body = _client().post("/api/v1/reports/preview", json={"report_id": "case_trend"}).json()

    assert body["title"].startswith("案件趋势报告")
    # 🔴 「不落运行记录」是这个端点存在的理由：有 run_id 就说明它偷偷生成了一份。
    assert "run_id" not in body and "attachment_id" not in body
    headings = [s["heading"] for s in body["sections"]]
    assert headings == ["总体情况", "案件趋势", "区域分布", "高发时段", "结论与建议"]
    # 图表槽位真的画了图（data URL），并且键就在那个槽位上。
    trend = body["sections"][1]["slots"][0]
    assert trend["chart_key"] and body["images"][trend["chart_key"]].startswith("data:image/png;base64,")
    # 维度确实透传到了执行器（`happen_time@month` / `police_unit` / `happen_time@hour4`）
    dims = [d for item in seen for d in item["dimensions"]]
    assert "happen_time@month" in dims and "happen_time@hour4" in dims and "police_unit" in dims
    # 预览的用途是核对数：前 N 行必须在响应里（证据链里刻意不存行）。
    assert trend["rows"] == [["06-11时", 7]]


def test_preview_reports_gap_instead_of_zero(_users, monkeypatch):
    """取不到数 ⇒ 该槽位写明原因，⛔ 不画成 0 / 不静默省略。"""
    _on(monkeypatch)
    import octoever.report.runner as runner

    async def fake_fetch(ctx, metric, slot, *, tool="report_generate"):
        return {"ok": False, "reason": "该指标未配置口径表达式（expr）"}

    monkeypatch.setattr(runner, "fetch_metric", fake_fetch)

    body = _client().post("/api/v1/reports/preview", json={"report_id": "case_trend"}).json()
    assert body["gap_count"] >= 1
    assert body["status"] in ("partial", "failed")
    first = body["sections"][0]["slots"][0]
    assert first["ok"] is False and "expr" in first["reason"]
    assert body["gaps"] and "案件总数" in body["gaps"][0]


def test_preview_honours_spec_override(_users, monkeypatch):
    """自定义结构里的新槽位：预览必须按**覆盖后**的结构跑。"""
    _on(monkeypatch)
    seen: list = []
    _stub_runner(monkeypatch, seen)

    body = _client().post("/api/v1/reports/preview", json={
        "report_id": "case_trend",
        "bindings": {"自定义.按周": "案件数量"},
        "spec_override": {"sections": [
            {"heading": "自定义",
             "slots": [{"label": "按周", "dimensions": ["happen_time@week"]}]},
        ]},
    }).json()
    assert [s["heading"] for s in body["sections"]] == ["自定义"]
    assert seen[0]["dimensions"] == ("happen_time@week",)


# ══════════════════════════════════════════════════════════
#  4. build_report 的 preview 开关（默认不填，免得证据链/正文多一份数据）
# ══════════════════════════════════════════════════════════

def _built(preview: bool):
    from octoever.report.builder import build_report
    from octoever.report.spec import REPORTS

    async def fetch(metric, slot):
        return {"ok": True, "columns": ["metric_value"], "rows": [[1]], "row_count": 1}

    return asyncio.run(build_report(
        REPORTS["data_overview"],
        bindings={"总览.核心指标": "案件数量"},
        fetch_metric=fetch, preview=preview))


def test_preview_payload_is_opt_in():
    off, on = _built(False), _built(True)
    assert off.preview == ()
    assert len(on.preview) == len(on.sections)   # 结构一致，只是多带了行
    assert on.preview[0]["slots"][0]["rows"] == [[1]]
    # 证据链（落 report_runs）**不因预览而多存行**。
    for sec in on.sections:
        assert all("rows" not in s for s in sec["slots"])


# ══════════════════════════════════════════════════════════
#  🆕 批 4：预览的叙述三态（规格 S4-1 / S4-2）
# ══════════════════════════════════════════════════════════
def test_preview_does_not_write_the_narrative_by_default_and_says_the_check_was_not_done(
        _users, monkeypatch):
    """默认不调模型，且**明说"数值核对没做"** —— `None`（没做）≠ `[]`（做了、没问题）。

    合成一句「核对通过」是最坏的那种谎：那一项检查根本没执行，而屏幕上写着绿。
    """
    _on(monkeypatch)
    _stub_runner(monkeypatch, [])
    import octoever.report.narrative as narrative_mod

    calls: list = []

    async def fake_write(payload, **kw):      # 默认这条路⛔ 一次都不该被调到
        calls.append(payload)
        return {}, ""

    monkeypatch.setattr(narrative_mod, "write_narrative", fake_write)

    body = _client().post("/api/v1/reports/preview", json={"report_id": "case_trend"}).json()

    assert calls == [], "默认预览去调了模型 —— 用户点的是「看看数」，等 45s 却不知道为什么"
    assert body["narrative_ran"] is False
    assert body["narrative_warnings"] is None, "没做核对就必须是 None，⛔ 别回来一个空列表"
    assert body["narrative_error"] == ""
    assert "生成报告时写" in body["narrative_note"]


def test_preview_with_narrative_runs_the_same_writer_and_reports_its_failure(
        _users, monkeypatch):
    """`narrative=true` ⇒ 真写一遍（与生成走同一个 `write_narrative`）。

    这里让写手**失败**：`narrative_error` 要如实回来、警告列表是空、
    ⛔ 不许因为"没写成"就把 `narrative_ran` 退回 False（那会把一次失败的模型调用
    抹成"没这项功能"，人就不会去重试）。
    """
    _on(monkeypatch)
    _stub_runner(monkeypatch, [])
    import octoever.report.narrative as narrative_mod

    calls: list = []

    async def fake_write(payload, **kw):
        calls.append(payload)
        return {}, "模型超时"

    monkeypatch.setattr(narrative_mod, "write_narrative", fake_write)

    body = _client().post("/api/v1/reports/preview",
                          json={"report_id": "case_trend", "narrative": True}).json()

    assert calls, "narrative=true 却没调叙述写手 —— 那样数值核对永远不会发生"
    assert body["narrative_ran"] is True
    assert body["narrative_error"] == "模型超时"
    assert body["narrative_warnings"] == []
    assert "一起预览" in body["narrative_note"]


def test_preview_says_which_metrics_cannot_use_the_range(_users, monkeypatch):
    """🆕 2026-11-04：填了统计区间 ⇒ 预览也要点名「哪些指标不吃它」。

    🔴 模板槽位**自己写死**的指标（如 `case_trend` 的 `案件数量`）也要算进来：
    只看请求体里那份绑定会漏掉它们，回执说「都生效」、正文却点了名。
    """
    _on(monkeypatch)
    _stub_runner(monkeypatch, [])
    import octoever.report.bindings as B

    monkeypatch.setattr(B, "metric_time_columns", lambda _tid: {})
    body = _client().post("/api/v1/reports/preview", json={
        "report_id": "case_trend",
        "range_start": "2026-10-01", "range_end": "2026-10-31"}).json()
    assert body["range_unapplied"] == ["案件数量"]
    # 没配区间 ⇒ 空列表（三态：[] = 没有要说的，⛔ 别当成"都生效"）
    plain = _client().post("/api/v1/reports/preview",
                           json={"report_id": "case_trend"}).json()
    assert plain["range_unapplied"] == []


MUTATIONS = [
    ("P4-1 🔴🔴 没做核对却回一个空列表（界面会把「没检查」画成「检查通过」）",
     "src/octoever/api/routes_reports.py",
     '''        "narrative_warnings": (list(built.narrative_warnings)
                               if req.narrative else None),''',
     '''        "narrative_warnings": list(built.narrative_warnings),''',
     "tests/test_report_preview.py::test_preview_does_not_write_the_narrative_by_default_and_says_the_check_was_not_done"),

    ("P4-2 🔴🔴 预览一律写叙述（一次「只是看看数」的点击变成 20~45s 的模型调用，而没人问过）",
     "src/octoever/api/routes_reports.py",
     '''    write = None
    if req.narrative:''',
     '''    write = None
    if True:''',
     "tests/test_report_preview.py::test_preview_does_not_write_the_narrative_by_default_and_says_the_check_was_not_done"),

    ("P4-3 🔴 预览不回「区间对哪些指标不生效」（屏上一句话没有，正文却写着区间）",
     "src/octoever/api/routes_reports.py",
     '''        "range_unapplied": (_range_unapplied(_effective_bindings(spec, _bind), _rng_cols)
                            if _rng_window else []),''',
     '''        "range_unapplied": [],''',
     "tests/test_report_preview.py::test_preview_says_which_metrics_cannot_use_the_range"),
]

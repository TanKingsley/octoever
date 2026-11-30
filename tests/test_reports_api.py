"""`/api/v1/reports/*`（B1d-2）：模板 / 运行记录 / 即时生成 / 定期计划。

本文件钉的是**运行时行为**，归属声明与闸门一致性由
`tests/test_module_routes_coverage.py` 承担（那里同时把 agent 的端点下限抬到 36）。

⚠️ 即时生成那条用例把 `report.runner.generate_report` 换成替身 —— 真生成要
指标执行器 + 回环令牌，那是 `tests/test_report_schedule.py` 与 `test_report_spec.py`
的活。这里只钉**接口层**：模板存在性、模块闸门、`trigger` 口径、结果槽位的整形。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

TENANT = "default"


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-reports-api-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore

    store = UserStore()
    for name, role in (("rep_analyst", "analyst"), ("rep_admin", "admin")):
        if store.get(name) is None:
            store.create(name, "Report@12345", TENANT, role=role)
    yield


def _client(user: str = "rep_analyst", role: str = "analyst") -> TestClient:
    from octoever.auth.jwt_handler import create_token

    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, TENANT, role)}"})


def _stub_features(monkeypatch, feats: dict):
    import octoever.utils.tenant_features as tf

    monkeypatch.setattr(tf, "get_features", lambda _tid: dict(feats))


def _metric_store(monkeypatch):
    """语义库里放一条已确认的「起数」。

    🆕 批 A 之后，**开定时**（`enabled` 默认就是真）时带着解析不到的绑定会被 400。
    这些用例考的是计划本身（创建者身份 / cron / 视觉 / 结构 / 删除），
    ⛔ 不该因为绑定没确认就一条条变红 —— 那会让「拦对了」看起来像回归。
    「解析不到就拦」另有用例：`test_report_audit_batch_a.py`。
    """
    import octoever.semantic.store as sem

    class _Store:
        metrics = [SimpleNamespace(id="m_ids", name="起数", expr="COUNT(*)",
                                   default_table="case_info")]

        def ensure_loaded(self):
            pass

    monkeypatch.setattr(sem, "get_semantic_store", lambda _tid="default": _Store())


def _on(monkeypatch):
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _metric_store(monkeypatch)


class _FakeSmtp:
    """邮件发送替身：`reason` 为空 = 发成功，否则 `send_single` 原样回它。"""

    def __init__(self, reason: str = ""):
        self.reason = reason

    def smtp_status(self) -> str:
        return self.reason

    def send_single(self, to, subject, body, attachment=None, *, attachments=None):
        return self.reason or "ok"


def _smtp_ready(monkeypatch):
    import octoever.utils.email_scheduler as es

    monkeypatch.setattr(es, "get_email_scheduler", lambda _tid: _FakeSmtp(""))


def _smtp_missing(monkeypatch):
    import octoever.utils.email_scheduler as es

    monkeypatch.setattr(
        es, "get_email_scheduler",
        lambda _tid: _FakeSmtp("SMTP 未配置（缺少账号 SMTP_USERNAME）"))


# ══════════════════════════════════════════════════════════
#  模板 / 运行记录
# ══════════════════════════════════════════════════════════

def test_templates_list_the_factory_registry(_users, monkeypatch):
    _on(monkeypatch)
    body = _client().get("/api/v1/reports/templates").json()
    ids = {t["id"] for t in body["templates"]}
    assert "data_overview" in ids
    tpl = next(t for t in body["templates"] if t["id"] == "data_overview")
    assert tpl["modules_ready"] is True
    assert tpl["sections"] and "heading" in tpl["sections"][0]


def test_template_sections_carry_required_parallel_to_metrics(_users, monkeypatch):
    """🔴 槽位签「必选 / 可选」只认服务端的 `required`（界面⛔ 自己猜）。

    🔴 `required` 必须与 `metrics` **同序等长** —— 错开一格就是「总览·核心指标」
    挂着「分项指标」的签，而屏上两边都长得对，没人会发现。
    """
    _on(monkeypatch)
    body = _client().get("/api/v1/reports/templates").json()
    seen_optional = False
    for tpl in body["templates"]:
        for sec in tpl["sections"]:
            assert len(sec["required"]) == len(sec["metrics"]), (tpl["id"], sec["heading"])
            assert all(isinstance(b, bool) for b in sec["required"]), (tpl["id"], sec["heading"])
            seen_optional = seen_optional or (False in sec["required"])
    assert seen_optional, "出厂模板里至少有一个可选槽位 —— 一个都没有，这条判据就测不出错位"


def test_every_template_declares_a_known_domain_and_order_is_server_owned(_users, monkeypatch):
    """🆕 2026-10-31：左栏按**业务域**分组（用户：「默认模板太少了，只适用于公安行业」）。

    🔴 三条都要判：
    ① 每份模板都有 `domain` 且在闭集 `DOMAINS` 里 —— 漏写/写错 ⇒ 那份模板落进「其它」，
       用户永远翻不到它，而屏上**不报错**；
    ② 分组顺序由服务端下发（`domains`），界面 ⛔ 自己按出现顺序排 —— 顺序漂了不会红；
    ③ 至少**三个**域真有模板 —— 只有一个域时，"分组"这条判据什么都测不出来。
    """
    from octoever.report.spec import DOMAINS

    _on(monkeypatch)
    body = _client().get("/api/v1/reports/templates").json()
    assert body["domains"] == list(DOMAINS)
    used = set()
    for tpl in body["templates"]:
        if tpl.get("error"):
            # 坏结构自定义模板：它没有 spec 可继承 ⇒ domain 空 ⇒ 界面归「我的模板」。
            assert tpl.get("domain") == "", tpl["id"]
            continue
        assert tpl.get("domain"), f"{tpl['id']} 没声明 domain"
        assert tpl["domain"] in DOMAINS, (tpl["id"], tpl["domain"])
        used.add(tpl["domain"])
    assert len(used) >= 3, f"有模板的业务域只有 {used} —— 分组形同虚设"


def test_cross_industry_templates_never_hardcode_metric_names(_users, monkeypatch):
    """跨行业模板的槽位**一个指标名都不许写死**（`metric=""`）。

    🔴 非公安空间没有本仓那套反诈指标字典：写死一个名字 ⇒ 那一格**永远**「缺数据」，
    而报告照样生成成功、界面上看不出来。行业模板交付的是结构与写作要求，
    指标由各空间运行期绑定（`bindings` / 按 label 同名匹配）。
    """
    from octoever.report.spec import REPORTS

    for rid in ("ops_weekly", "finance_risk_monthly", "shipping_ops_weekly"):
        spec = REPORTS[rid]
        assert spec.domain != "公共安全", f"{rid} 是跨行业模板，不该挂公安域"
        for sec in spec.sections:
            for slot in sec.metrics:
                assert slot.metric == "" and slot.metrics == (), (
                    f"{rid}/{sec.heading}/{slot.label} 写死了指标名 —— 非公安空间永远缺数据")


def test_a_template_whose_module_is_off_is_still_listed_but_marked(_users, monkeypatch):
    """🔴 依赖缺的模板**灰显而不是消失**：看不到就不知道"为什么没有我要的那份"。"""
    _stub_features(monkeypatch, {"agent": True, "nl2sql": False,
                                 "investigation": False})
    body = _client().get("/api/v1/reports/templates").json()
    tpl = next(t for t in body["templates"] if t["id"] == "data_overview")
    assert tpl["modules_ready"] is False
    assert "nl2sql" in tpl["requires_modules"]


def test_runs_are_empty_before_anything_runs(_users, monkeypatch):
    _on(monkeypatch)
    resp = _client().get("/api/v1/reports/runs")
    assert resp.status_code == 200
    assert resp.json()["runs"] == []


def _add_run(tenant: str = TENANT, *, sections_json: str | None = None,
             sections: list | None = None, title: str = "夹具周报",
             plan_id: str = "") -> str:
    """直插一行 `report_runs`（绕过生成流程，专测明细读面）。"""
    import json
    import uuid

    from octoever.models.base import get_meta_session
    from octoever.models.report import ReportRun

    rid = uuid.uuid4().hex
    payload = sections_json if sections_json is not None else json.dumps(sections or [],
                                                                        ensure_ascii=False)
    session = get_meta_session()
    try:
        session.add(ReportRun(
            id=rid, tenant_id=tenant, report_id="data_overview", report_version="1.0.0",
            trigger="manual", status="ok", title=title, username="rep_analyst",
            plan_id=plan_id, sections_json=payload, error=""))
        session.commit()
    finally:
        session.close()
    return rid


def test_run_detail_returns_the_slot_evidence(_users, monkeypatch):
    """运行记录抽屉的唯一数据源：逐槽位的 `sections` 必须原样回。"""
    _on(monkeypatch)
    sections = [{"heading": "总览", "slots": [
        {"kind": "metric", "label": "起数", "ok": True, "metric": "起数", "qid": "q1",
         "sql": "SELECT 1", "columns": ["起数"], "row_count": 1,
         "rls_applied": True, "masked_columns": [], "reason": ""},
        {"kind": "metric", "label": "结案率", "ok": False, "metric": "结案率", "qid": "",
         "sql": "", "columns": [], "row_count": 0,
         "rls_applied": False, "masked_columns": [], "reason": "绑定为空"},
    ]}]
    rid = _add_run(sections=sections)

    resp = _client().get(f"/api/v1/reports/runs/{rid}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == rid
    assert body["sections"] == sections
    assert body["sections_truncated"] is False
    assert body["sections_error"] == ""


def test_run_detail_says_which_plan_produced_it(_users, monkeypatch):
    """🆕 批 6（A1）：审计标题要能回答"这条是哪条计划跑的"。

    🔴 只给 `plan_id`，⛔ 不给计划名：计划改名之后，审计要回答的是**当时那一个**。
    """
    _on(monkeypatch)
    rid = _add_run(plan_id="plan_abc123")
    body = _client().get(f"/api/v1/reports/runs/{rid}").json()
    assert body["plan_id"] == "plan_abc123"

    # 人点的那条：空串（⛔ 不是 None —— 前端按空串判"没有计划"）
    plain = _add_run()
    assert _client().get(f"/api/v1/reports/runs/{plain}").json()["plan_id"] == ""


def test_run_detail_is_scoped_to_the_tenant(_users, monkeypatch):
    """🔴 `run_id` 不是秘密 ⇒ 按 id 直读**必须**带空间条件，否则是跨空间旁路。"""
    _on(monkeypatch)
    other = _add_run(tenant="other-space", sections=[{"heading": "别人的", "slots": []}])
    resp = _client().get(f"/api/v1/reports/runs/{other}")
    assert resp.status_code == 404, "别的空间的运行记录，读面必须与「不存在」同一个答案"


def test_run_detail_never_fakes_a_good_run_from_broken_evidence(_users, monkeypatch):
    """🔴 证据读不出来 ≠ 这次每个槽位都成功：⛔ 不许回空数组了事。"""
    _on(monkeypatch)
    rid = _add_run(sections_json="{这不是 JSON")
    body = _client().get(f"/api/v1/reports/runs/{rid}").json()
    assert body["sections"] == []
    assert body["sections_error"], "坏 JSON 必须如实上报，否则抽屉会说「全部成功」"


def test_run_detail_marks_truncated_evidence(_users, monkeypatch):
    """证据超限时落的是 `{truncated: true, note}`；读面要标明，⛔ 别当成"零槽位"。"""
    _on(monkeypatch)
    rid = _add_run(sections_json=(
        '{"truncated": true, "note": "证据超过 200000 字符，明细已丢弃",'
        ' "section_count": 3, "sections": []}'))
    body = _client().get(f"/api/v1/reports/runs/{rid}").json()
    assert body["sections_truncated"] is True
    assert "200000" in body["sections_error"]


def test_unknown_run_is_404(_users, monkeypatch):
    _on(monkeypatch)
    assert _client().get("/api/v1/reports/runs/does-not-exist").status_code == 404


# ══════════════════════════════════════════════════════════
#  即时生成
# ══════════════════════════════════════════════════════════

def test_generate_rejects_unknown_template(_users, monkeypatch):
    _on(monkeypatch)
    resp = _client().post("/api/v1/reports/generate", json={"report_id": "nope"})
    assert resp.status_code == 404


def test_generate_is_refused_when_the_template_module_is_off(_users, monkeypatch):
    _stub_features(monkeypatch, {"agent": True, "nl2sql": False,
                                 "investigation": False})
    resp = _client().post("/api/v1/reports/generate", json={"report_id": "data_overview"})
    assert resp.status_code == 403
    assert "nl2sql" in resp.json()["detail"]


def test_export_config_params_reach_the_runner_and_bad_combinations_are_refused(
        _users, monkeypatch):
    """🆕 批 5：导出配置的三个入参 + 版式/格式的两条拦法。

    🔴 拦在**接口层**（⛔ 等导出层抛）：`official + pdf` 那种组合到导出层才发现时，
    报告已经算完了 —— 而界面会显示"生成失败"，用户不知道该改哪一个开关。
    """
    _on(monkeypatch)
    import octoever.report.runner as runner_mod

    calls: list = []

    async def _fake(spec, **kw):
        calls.append((spec, kw))
        return {"ok": True, "status": "ok", "title": "夹具周报", "filename": "x.docx",
                "attachment_id": "a1", "conversation_id": "c1", "bytes": 12,
                "run_id": "r1", "gaps": [], "chart_failures": [], "error": "",
                "report_id": spec.id, "report_version": spec.version}

    monkeypatch.setattr(runner_mod, "generate_report", _fake)

    bad = _client().post("/api/v1/reports/generate", json={
        "report_id": "data_overview", "layout": "official", "format": "pdf"})
    assert bad.status_code == 400
    assert "docx" in bad.json()["detail"]

    long_unit = _client().post("/api/v1/reports/generate", json={
        "report_id": "data_overview", "sign_off_unit": "某" * 41})
    assert long_unit.status_code == 400
    assert calls == [], "被拦下的请求⛔ 不许已经跑过一次生成"

    ok = _client().post("/api/v1/reports/generate", json={
        "report_id": "data_overview",
        "layout": "official", "format": "docx",
        "sign_off_unit": "某某街道办事处",
        "include_data_range": False, "warnings_in_doc": False,
    })
    assert ok.status_code == 200, ok.text
    spec, kw = calls[0]
    # 版式/格式落在 **spec** 上（导出层读的是它），不是另一份请求字段
    assert spec.layout == "official" and spec.format == "docx"
    assert kw["sign_off_unit"] == "某某街道办事处"
    assert kw["include_data_range"] is False
    assert kw["warnings_in_doc"] is False


def test_generate_passes_manual_trigger_and_cleans_result_slots(_users, monkeypatch):
    """🔴 接口这条路的 `trigger` 必须是 `manual`（不是 chat、不是 schedule）。"""
    _on(monkeypatch)
    import octoever.report.runner as runner_mod

    calls: list = []

    async def _fake(spec, **kw):
        calls.append((spec.id, kw))
        return {"ok": True, "status": "ok", "title": "夹具周报", "filename": "x.md",
                "attachment_id": "a1", "conversation_id": "c1", "bytes": 12,
                "run_id": "r1", "gaps": [], "chart_failures": [], "error": "",
                "report_id": spec.id, "report_version": spec.version}

    monkeypatch.setattr(runner_mod, "generate_report", _fake)

    resp = _client().post("/api/v1/reports/generate", json={
        "report_id": "data_overview",
        "bindings": {"总览.起数": "起数"},
        "sources": {"明细": "r1"},
        "results": [{"columns": ["辖区", "起数"], "rows": [["A区", 3]]}],
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["attachment_id"] == "a1"

    spec_id, kw = calls[0]
    assert spec_id == "data_overview"
    assert kw["trigger"] == "manual"
    assert kw["username"] == "rep_analyst"
    assert kw["sources"] == {"明细": "r1"}
    assert kw["results"][0]["qid"] == "r1", "没给 qid 的结果按顺序编 r1..rn"
    assert kw["results"][0]["columns"] == ["辖区", "起数"]


def test_generate_derives_the_period_from_the_plan_cron(_users, monkeypatch):
    """没填 `period` 但带了计划 `cron` ⇒ 服务端推上一完整周期（与定时链路同源）。

    🔴 前端⛔ 自己算：两套算法漂了，标题上那一期就会与真正取数的那一段对不上。
    🔴 人工填了 `period` ⇒ 逐字用它（⛔ 被 cron 推导覆盖）。
    变异：`_period_with_cron` 里直接把 cron 分支改成返回空串 ⇒ 红。
    """
    _on(monkeypatch)
    import octoever.report.runner as runner_mod
    from octoever.report.period import Period

    seen: list = []

    async def _fake(spec, **kw):
        seen.append(kw.get("period"))
        return {"ok": True, "status": "ok", "title": "t", "filename": "x.md",
                "attachment_id": "a1", "conversation_id": "c1", "bytes": 1,
                "run_id": "", "gaps": [], "chart_failures": [], "error": "",
                "report_id": spec.id, "report_version": spec.version}

    monkeypatch.setattr(runner_mod, "generate_report", _fake)
    client = _client()

    client.post("/api/v1/reports/generate",
                json={"report_id": "data_overview", "cron": "0 8 * * 1"})
    client.post("/api/v1/reports/generate",
                json={"report_id": "data_overview", "period": "2026年第43周",
                      "cron": "0 8 * * 1"})
    client.post("/api/v1/reports/generate", json={"report_id": "data_overview"})

    derived = seen[0]
    assert isinstance(derived, Period) and derived.source == "plan"
    assert derived.start and derived.end and derived.label
    assert seen[1] == "2026年第43周"
    assert seen[2] == "", "没 cron 也没 period ⇒ 保持「未识别」，⛔ 猜一个自然周期"


def test_generate_uses_a_stored_range_as_the_period_and_the_window(_users, monkeypatch):
    """计划存了统计区间 ⇒ 期次是那一段，**而且**同一段作为取数窗口下发。

    🔴 只改标题不改取数 = 用排版说谎。两条入参必须同进同出。
    变异：`_period_with_cron` 里丢掉 range 那支 ⇒ 红。
    """
    _on(monkeypatch)
    import octoever.report.runner as runner_mod
    from octoever.report.period import Period

    seen: list = []

    async def _fake(spec, **kw):
        seen.append(kw)
        return {"ok": True, "status": "ok", "title": "t", "filename": "x.md",
                "attachment_id": "a1", "conversation_id": "c1", "bytes": 1,
                "run_id": "", "gaps": [], "chart_failures": [], "error": "",
                "report_id": spec.id, "report_version": spec.version}

    monkeypatch.setattr(runner_mod, "generate_report", _fake)
    resp = _client().post("/api/v1/reports/generate", json={
        "report_id": "data_overview", "cron": "0 8 * * 1",
        "range_start": "2026-10-01", "range_end": "2026-10-31"})
    assert resp.status_code == 200
    per = seen[0]["period"]
    assert isinstance(per, Period)
    assert (per.start, per.end, per.source) == ("2026-10-01", "2026-10-31", "manual")
    assert seen[0]["range_window"] == ("2026-10-01", "2026-10-31"), \
        "区间必须同时是取数窗口（⛔ 只改标题）"

    # 🆕 2026-11-04：「先试一次」也要说清**哪些指标不吃这个区间**。
    # 🔴 只有保存计划才提示 ⇒ 试跑时屏上一句话没有，而正文照写「数据区间」。
    body = _client().post("/api/v1/reports/generate", json={
        "report_id": "data_overview", "cron": "0 8 * * 1",
        "range_start": "2026-10-01", "range_end": "2026-10-31",
        "bindings": {"总览.核心指标": "m_ids"}}).json()
    assert body["range_unapplied"] == ["m_ids"], "没声明时间列的指标必须点名（与保存计划同口径）"

    # 半截 / 倒置 / 非日期 ⇒ 400（⛔ 等到跑出空报告才知道）
    for bad in ({"range_start": "2026-10-01"},
                {"range_start": "2026-10-31", "range_end": "2026-10-01"},
                {"range_start": "10/01", "range_end": "2026-10-31"}):
        r = _client().post("/api/v1/reports/generate",
                           json={"report_id": "data_overview", **bad})
        assert r.status_code == 400, bad


def test_a_plan_round_trips_its_stored_range_and_says_which_metrics_cannot_use_it(
        _users, monkeypatch):
    """统计区间写进计划（每次都用）；没声明时间列的指标要**如实回给用户**。

    🔴 夹具指标没有 `time_column` ⇒ 区间对它不生效。静默忽略 = 标题写着这一段、
    数却是它自己的默认口径。变异：创建时不落区间 ⇒ 往返断言红。
    """
    _on(monkeypatch)
    _smtp_ready(monkeypatch)
    client = _client("rep_admin", "admin")
    body = _plan_body(range_start="2026-10-01", range_end="2026-10-31")
    plan = client.post("/api/v1/reports/plans", json=body).json()
    assert plan["range_start"] == "2026-10-01" and plan["range_end"] == "2026-10-31"
    assert plan["range_unapplied"] == ["m_ids"], "没声明时间列的指标必须点名"

    listed = client.get("/api/v1/reports/plans").json()["plans"][0]
    assert (listed["range_start"], listed["range_end"]) == ("2026-10-01", "2026-10-31")

    # PATCH：两列同进同出；清空 = 改回"按周期推"
    r = client.put(f"/api/v1/reports/plans/{plan['id']}", json={"range_start": "2026-11-01"})
    assert r.status_code == 400 and "成对" in r.json()["detail"]
    kept = client.put(f"/api/v1/reports/plans/{plan['id']}",
                      json={"range_start": "", "range_end": ""}).json()
    assert kept["range_start"] == "" and kept["range_end"] == ""


def test_generate_rejects_malformed_results(_users, monkeypatch):
    _on(monkeypatch)
    resp = _client().post("/api/v1/reports/generate", json={
        "report_id": "data_overview",
        "results": [{"rows": [[1]]}],
    })
    assert resp.status_code == 400
    assert "columns" in resp.json()["detail"]


# ══════════════════════════════════════════════════════════
#  定期计划
# ══════════════════════════════════════════════════════════

def _plan_body(**kw) -> dict:
    body = {"report_id": "data_overview", "cron": "0 8 * * 1",
            "bindings": {"总览.起数": "起数"}, "recipients": ["rep_analyst"]}
    body.update(kw)
    return body


def test_creating_a_plan_requires_admin(_users, monkeypatch):
    _on(monkeypatch)
    resp = _client().post("/api/v1/reports/plans", json=_plan_body())
    assert resp.status_code == 403


def test_created_plan_records_the_creator_as_execution_identity(_users, monkeypatch):
    """🔴 `created_by` 恒为当前用户；收件人留空 ⇒ 默认发给自己。"""
    _on(monkeypatch)
    client = _client("rep_admin", "admin")
    resp = client.post("/api/v1/reports/plans", json=_plan_body(recipients=[]))
    assert resp.status_code == 200, resp.text
    plan = resp.json()
    assert plan["created_by"] == "rep_admin"
    assert plan["recipients"] == ["rep_admin"]
    assert plan["enabled"] is True
    assert plan["last_status"] == ""

    listed = client.get("/api/v1/reports/plans").json()["plans"]
    assert [p["id"] for p in listed] == [plan["id"]]


def test_plan_answers_when_it_will_run_next(_users, monkeypatch):
    """计划列表要答「下次什么时候跑」—— 用户看 cron 串是看不懂的。"""
    from datetime import datetime

    _on(monkeypatch)
    client = _client("rep_admin", "admin")
    plan = client.post("/api/v1/reports/plans", json=_plan_body(cron="0 8 * * 1")).json()

    nxt = plan["next_fire_at"]
    assert nxt, "启用的计划必须给出下次触发时间"
    at = datetime.strptime(nxt, "%Y-%m-%d %H:%M")
    assert at > datetime.now(), "下次触发必须在未来"
    assert at.hour == 8 and at.minute == 0, "cron=0 8 * * 1 ⇒ 下一个 08:00"
    assert at.isoweekday() == 1, "cron=0 8 * * 1 ⇒ 周一"

    assert client.get("/api/v1/reports/plans").json()["plans"][0]["next_fire_at"] == nxt


def test_disabled_plan_has_no_next_fire(_users, monkeypatch):
    """🔴 停用的计划永远不跑，给一个"下次时间"就是谎报 ⇒ 必须空串。"""
    _on(monkeypatch)
    client = _client("rep_admin", "admin")
    plan = client.post("/api/v1/reports/plans", json=_plan_body(enabled=False)).json()
    assert plan["enabled"] is False
    assert plan["next_fire_at"] == ""


def test_a_cron_that_never_fires_is_rejected(_users, monkeypatch):
    """语法合法但永不触发（2 月 31 日）也必须拦 —— 否则用户等一份永远不来的报告。"""
    _on(monkeypatch)
    client = _client("rep_admin", "admin")
    assert client.post("/api/v1/reports/plans",
                       json=_plan_body(cron="0 0 31 2 *")).status_code == 400
    assert client.post("/api/v1/reports/plans",
                       json=_plan_body(cron="0 8 * *")).status_code == 400


def test_unknown_recipients_are_rejected_but_emails_pass(_users, monkeypatch):
    _on(monkeypatch)
    _smtp_ready(monkeypatch)
    client = _client("rep_admin", "admin")
    resp = client.post("/api/v1/reports/plans", json=_plan_body(recipients=["nobody_here"]))
    assert resp.status_code == 400
    assert "nobody_here" in resp.json()["detail"]

    ok = client.post("/api/v1/reports/plans",
                     json=_plan_body(cron="0 9 * * 2", recipients=["a@b.com"]))
    assert ok.status_code == 200, ok.text
    assert ok.json()["recipients"] == ["a@b.com"]


def test_plan_with_an_email_is_refused_when_smtp_is_missing(_users, monkeypatch):
    """🔴 存一条**永远发不出去**的计划比没有计划更糟：它每期都跑、每期都写成功。"""
    _on(monkeypatch)
    _smtp_missing(monkeypatch)
    client = _client("rep_admin", "admin")
    resp = client.post("/api/v1/reports/plans",
                       json=_plan_body(cron="0 9 * * 2", recipients=["a@b.com"]))
    assert resp.status_code == 400, resp.text
    assert "SMTP" in resp.json()["detail"]
    # 用户名收件人不拦：它走站内通知，没邮箱也照样送到铃铛
    ok = client.post("/api/v1/reports/plans", json=_plan_body(recipients=["rep_admin"]))
    assert ok.status_code == 200, ok.text


def test_mail_status_tells_the_truth_about_smtp(_users, monkeypatch):
    """报告屏的「去配置邮件」靠这个判据 ⇒ 它必须**原样**转述 `smtp_status()`。

    🔴 为什么不是前端自己读 `GET /email-schedule` 判空：那一份只反映设置页的 json，
    `.env` 里配好的空间会被误报成「未配置」⇒ 把人送去改一个不需要改的地方。
    """
    _on(monkeypatch)
    client = _client("rep_admin", "admin")

    _smtp_missing(monkeypatch)
    bad = client.get("/api/v1/reports/mail-status")
    assert bad.status_code == 200, bad.text
    assert bad.json()["ready"] is False
    assert "SMTP" in bad.json()["reason"]

    _smtp_ready(monkeypatch)
    ok = client.get("/api/v1/reports/mail-status")
    assert ok.json() == {"ready": True, "reason": ""}


def test_mail_status_does_not_invent_a_gap_when_it_cannot_tell(_users, monkeypatch):
    """读不出来 ⇒ `ready=True`（没有缺口）。⛔ 判不了不许画成「未配置」。"""
    _on(monkeypatch)
    import octoever.utils.email_scheduler as es

    def _boom(_tid):
        raise RuntimeError("读不到")

    monkeypatch.setattr(es, "get_email_scheduler", _boom)
    body = _client("rep_admin", "admin").get("/api/v1/reports/mail-status").json()
    assert body == {"ready": True, "reason": ""}


def test_manual_delivery_is_audited(_users, monkeypatch):
    """🔴 「这次发给了谁」必须留痕。

    2026-10-28 排查「发件箱有两条、对方没收到」时，库和日志里**一条发送记录都没有**，
    只能靠"收件箱里没有 report 行 ⇒ 一定填的是裸邮箱"反推。
    """
    _on(monkeypatch)
    _smtp_ready(monkeypatch)
    from octoever.agent.attachments import AgentAttachmentStore
    import octoever.utils.audit_log as audit_mod

    monkeypatch.setattr(AgentAttachmentStore, "find",
                        lambda self, aid: {"id": aid, "ext": "docx", "filename": "r.docx"})
    monkeypatch.setattr(AgentAttachmentStore, "path_of", lambda self, aid, ext: None)
    calls: list = []
    monkeypatch.setattr(audit_mod, "audit", lambda *a, **kw: calls.append(a))

    resp = _client("rep_admin", "admin").post("/api/v1/reports/deliver", json={
        "attachment_id": "att1", "conversation_id": "c1", "filename": "r.docx",
        "title": "本期", "recipients": ["a@b.com"]})
    assert resp.status_code == 200, resp.text
    assert calls, "手动发送必须写审计（⛔ 发完在库里查不到发给谁）"
    assert calls[0][1] == "报告邮件发送"
    assert "a@b.com" in calls[0][2]
    assert "r.docx" in calls[0][2]


def test_deliver_refuses_an_attachment_that_is_not_yours(_users, monkeypatch):
    """`attachment_id` 随机 ≠ 权限：作用域在 store 里钉死，别人的附件查不到。"""
    _on(monkeypatch)
    _smtp_ready(monkeypatch)
    client = _client("rep_admin", "admin")
    resp = client.post("/api/v1/reports/deliver", json={
        "attachment_id": "nope", "conversation_id": "nope",
        "filename": "r.docx", "recipients": ["a@b.com"]})
    assert resp.status_code == 404, resp.text


def test_deliver_answers_each_recipient_verbatim(_users, monkeypatch):
    """🔴 发不出去**不许**回成"已发送"：SMTP 的原因要原样回到每个人身上。"""
    _on(monkeypatch)
    from octoever.agent.attachments import AgentAttachmentStore
    import octoever.utils.email_scheduler as es

    monkeypatch.setattr(AgentAttachmentStore, "find",
                        lambda self, aid: {"id": aid, "ext": "docx", "filename": "r.docx"})
    monkeypatch.setattr(AgentAttachmentStore, "path_of", lambda self, aid, ext: None)
    monkeypatch.setattr(es, "get_email_scheduler", lambda _tid: _FakeSmtp("SMTP 未配置（缺少账号 SMTP_USERNAME）"))

    client = _client("rep_admin", "admin")
    resp = client.post("/api/v1/reports/deliver", json={
        "attachment_id": "a1", "conversation_id": "c1", "filename": "r.docx",
        "recipients": ["a@b.com", "c@d.com"]})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["sent"] == 0 and body["failed"] == 2
    assert all("SMTP" in r["reason"] for r in body["results"])


def test_update_never_changes_the_execution_identity(_users, monkeypatch):
    _on(monkeypatch)
    client = _client("rep_admin", "admin")
    plan = client.post("/api/v1/reports/plans", json=_plan_body()).json()

    resp = client.put(f"/api/v1/reports/plans/{plan['id']}",
                      json={"name": "改名了", "created_by": "rep_analyst"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == "改名了"
    assert resp.json()["created_by"] == "rep_admin", \
        "换执行身份 = 换权限口径 ⇒ 只能删了重建，⛔ 不许 PUT 改"


# ══════════════════════════════════════════════════════════
#  自定义结构（B2）：章节 / 标题 / 槽位名
# ══════════════════════════════════════════════════════════

_OVERRIDE = {
    "title_template": "自定义周报（{period}）",
    "sections": [
        {"heading": "本周概况", "narrative": True, "slots": ["核心指标"]},
        {"heading": "尾注", "narrative": False, "slots": []},
    ],
}


def test_generate_uses_the_requested_structure(_users, monkeypatch):
    """🔴 自定义结构要真的生效：章节/标题换掉，槽位口径按 label 从基础模板继承。"""
    _on(monkeypatch)
    import octoever.report.runner as runner_mod

    calls: list = []

    async def _fake(spec, **kw):
        calls.append((spec, kw))
        return {"ok": True, "status": "ok", "title": "t", "filename": "x.docx",
                "attachment_id": "a1", "conversation_id": "c1", "bytes": 1,
                "run_id": "r1", "gaps": [], "chart_failures": [], "error": "",
                "report_id": spec.id, "report_version": spec.version}

    monkeypatch.setattr(runner_mod, "generate_report", _fake)

    resp = _client().post("/api/v1/reports/generate",
                          json={"report_id": "data_overview", "spec_override": _OVERRIDE})
    assert resp.status_code == 200, resp.text
    spec, kw = calls[0]
    assert [s.heading for s in spec.sections] == ["本周概况", "尾注"]
    assert spec.title_template == "自定义周报（{period}）"
    assert spec.sections[0].metrics[0].label == "核心指标"
    assert kw["custom"] is True, "运行记录上要能看出「这份不是出厂结构」"


def test_generate_rejects_a_broken_structure_with_400(_users, monkeypatch):
    """结构坏了是 **400**（输入坏了），⛔ 不跟"模板不存在"混成一个 404。"""
    _on(monkeypatch)
    client = _client()
    dup = {"sections": [{"heading": "A", "slots": ["x", "x"]}]}
    resp = client.post("/api/v1/reports/generate",
                       json={"report_id": "data_overview", "spec_override": dup})
    assert resp.status_code == 400, resp.text
    assert "自定义结构不合法" in resp.json()["detail"]
    assert "重复" in resp.json()["detail"]

    typo = {"sections": [{"heading": "A"}], "sectons": []}
    resp = client.post("/api/v1/reports/generate",
                       json={"report_id": "data_overview", "spec_override": typo})
    assert resp.status_code == 400
    assert "sectons" in resp.json()["detail"], \
        "⛔ 不认识的键必须报出来（静默忽略 = 用户以为改生效了）"


def test_a_plan_round_trips_its_custom_structure(_users, monkeypatch):
    _on(monkeypatch)
    client = _client("rep_admin", "admin")
    plan = client.post("/api/v1/reports/plans",
                       json=_plan_body(spec_override=_OVERRIDE)).json()
    assert [s["heading"] for s in plan["spec_override"]["sections"]] == ["本周概况", "尾注"]

    listed = client.get("/api/v1/reports/plans").json()["plans"]
    assert listed[0]["spec_override"]["sections"][1]["heading"] == "尾注", \
        "列表也要带上结构（否则编辑界面会把自定义结构显示成出厂结构）"

    plain = client.post("/api/v1/reports/plans", json=_plan_body(name="出厂结构")).json()
    assert plain["spec_override"] == {}, "没改过结构 ⇒ 空对象（界面据此显示「出厂结构」）"


def test_an_output_only_override_does_not_freeze_the_structure(_users, monkeypatch):
    """🆕 批 3b：只配「只出图」的计划，`follows_template` 必须仍是 True。"""
    _on(monkeypatch)
    client = _client("rep_admin", "admin")
    plan = client.post("/api/v1/reports/plans", json=_plan_body(
        spec_override={"slot_outputs": {"总览.核心指标": "chart"}})).json()
    assert plan["spec_override"] == {"slot_outputs": {"总览.核心指标": "chart"}}
    assert plan["follows_template"] is True, \
        "只改输出 ⛔ 不等于改了结构（模板以后改章节仍要跟着变）"
    assert "sections" not in plan["spec_override"]

    kept = client.put(f"/api/v1/reports/plans/{plan['id']}", json={"name": "改个名"}).json()
    assert kept["spec_override"]["slot_outputs"] == {"总览.核心指标": "chart"}
    assert kept["follows_template"] is True


def test_patch_resets_only_when_the_structure_is_explicitly_sent(_users, monkeypatch):
    """🔴 `spec_override: null` = 恢复出厂；**没提这个字段** = 原样保留。"""
    _on(monkeypatch)
    client = _client("rep_admin", "admin")
    plan = client.post("/api/v1/reports/plans",
                       json=_plan_body(spec_override=_OVERRIDE)).json()

    kept = client.put(f"/api/v1/reports/plans/{plan['id']}", json={"name": "改个名"}).json()
    assert kept["spec_override"]["sections"], "没提结构 ⛔ 不等于清空结构"

    reset = client.put(f"/api/v1/reports/plans/{plan['id']}",
                       json={"spec_override": None}).json()
    assert reset["spec_override"] == {}, "显式 null ⇒ 恢复出厂结构"

    assert client.get("/api/v1/reports/plans").json()["plans"][0]["spec_override"] == {}


def test_a_plan_with_a_broken_structure_is_rejected(_users, monkeypatch):
    _on(monkeypatch)
    client = _client("rep_admin", "admin")
    resp = client.post("/api/v1/reports/plans", json=_plan_body(
        spec_override={"sections": [{"heading": "A", "slots": ["x", "x"]}]}))
    assert resp.status_code == 400
    assert "自定义结构不合法" in resp.json()["detail"]


def test_a_plan_stores_its_file_format_and_empty_means_follow_template(_users, monkeypatch):
    """🆕 轴 C：`""` = 跟随模板；显式格式恒带（PATCH 判"发没发"看 `model_fields_set`）。"""
    _on(monkeypatch)
    client = _client("rep_admin", "admin")
    plan = client.post("/api/v1/reports/plans", json=_plan_body(format="pdf")).json()
    assert plan["format"] == "pdf"
    assert client.get("/api/v1/reports/plans").json()["plans"][0]["format"] == "pdf"

    kept = client.put(f"/api/v1/reports/plans/{plan['id']}", json={"name": "改个名"}).json()
    assert kept["format"] == "pdf", "没提格式 ⛔ 不等于改回跟随模板"

    # 🔴 显式 `null` 也是"改回跟随模板"（判据必须是 `model_fields_set`；
    #    `is not None` 会把这一次静默当成"没提这个字段"）。
    reset = client.put(f"/api/v1/reports/plans/{plan['id']}",
                       json={"format": None}).json()
    assert reset["format"] == "", "显式 null = 跟随模板（与 visual 同一条判据）"


def test_an_unknown_plan_format_is_refused(_users, monkeypatch):
    _on(monkeypatch)
    resp = _client("rep_admin", "admin").post(
        "/api/v1/reports/plans", json=_plan_body(format="doc"))
    assert resp.status_code == 400
    assert "docx" in resp.json()["detail"]


def test_a_plan_format_conflicting_with_layout_is_refused_at_save(_users, monkeypatch):
    """🔴 保存时就拦：存下来一条"每期都失败"的计划，用户要等到收不到报告才知道。"""
    _on(monkeypatch)
    resp = _client("rep_admin", "admin").post(
        "/api/v1/reports/plans",
        json=_plan_body(format="pdf",
                        spec_override={**_OVERRIDE, "layout": "official"}))
    assert resp.status_code == 400
    assert "只支持通用版式" in resp.json()["detail"]


def test_delete_plan_then_404(_users, monkeypatch):
    _on(monkeypatch)
    client = _client("rep_admin", "admin")
    plan = client.post("/api/v1/reports/plans", json=_plan_body()).json()
    assert client.delete(f"/api/v1/reports/plans/{plan['id']}").status_code == 200
    assert client.delete(f"/api/v1/reports/plans/{plan['id']}").status_code == 404


# ── 🆕 2026-11-04 自由生成 · 参考报告 ──

def test_reference_upload_returns_an_outline_and_never_stores_the_file(
        _users, monkeypatch):
    """上传件 ⇒ 只回提纲；🔴 原文**不落库**（存了就要回答"谁能删、谁能看"）。"""
    _on(monkeypatch)
    import octoever.utils.doc_store as ds

    def _boom(*_a, **_k):
        raise AssertionError("参考报告不应进文档库/知识库")

    monkeypatch.setattr(ds, "get_doc_store", _boom)
    body = ("某某市局周报\n\n一、总体情况\n本周警情平稳，未发生重大案件。\n"
            "二、警情分析\n环比上升 3%。")
    r = _client().post(
        "/api/v1/reports/free/reference",
        files={"file": ("上周报告.txt", body.encode("utf-8"), "text/plain")})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True and data["filename"] == "上周报告.txt"
    assert data["info"]["headings"] == 2
    assert "【一、总体情况】" in data["outline"]
    assert data["info"]["chars_out"] > 0


def test_reference_upload_refuses_an_empty_file(_users, monkeypatch):
    _on(monkeypatch)
    r = _client().post(
        "/api/v1/reports/free/reference",
        files={"file": ("空.txt", b"", "text/plain")})
    assert r.status_code == 400
    assert "空" in r.json()["detail"]


# ══════════════════════════════════════════════════════════
#  变异装置（`python scripts/mutate.py tests/test_reports_api.py`）
# ══════════════════════════════════════════════════════════

MUTATIONS = [
    ("R3 运行明细不再下发 plan_id（审计答不出是哪条计划跑的）", [
        # ⚠️ `run_file` 里也有一模一样的行（那是下载端点要的）⇒ 必须带上前两行注释才唯一。
        ("src/octoever/report/store.py", [(
            '        # ⚠️ 只给 id：计划名可能改过，界面上必须显示**当时的**那个 id 而不是现在的名字。\n'
            '        "plan_id": row.get("plan_id") or "",',
            '        # ⚠️ 只给 id：计划名可能改过，界面上必须显示**当时的**那个 id 而不是现在的名字。\n'
            '        "plan_id": "",')]),
    ], ["tests/test_reports_api.py::test_run_detail_says_which_plan_produced_it"]),

    ("R1 导出配置的版式/格式不校验（official + pdf 一路跑到导出层才炸）", [
        ("src/octoever/api/routes_reports.py", [(
            '    if _lay != "plain" and _fmt != "docx":',
            '    if False:')]),
    ], ["tests/test_reports_api.py::test_export_config_params_reach_the_runner_and_bad_combinations_are_refused"]),

    ("R2 出具单位没交给 runner（用户改的落款静默不生效）", [
        ("src/octoever/api/routes_reports.py", [(
            "        sign_off_unit=sign_off_unit,",
            '        sign_off_unit="",')]),
    ], ["tests/test_reports_api.py::test_export_config_params_reach_the_runner_and_bad_combinations_are_refused"]),

    (
        "B1d-7 建计划不判 admin",
        "src/octoever/api/routes_reports.py",
        # ⚠️ 锚点跟着建计划那段走：现在多了一行 `_require_modules`（模块门是后加的）。
        "    username = _require_admin(request)\n    tenant_id = get_tenant(request)\n"
        "    spec = _with_override(_require_spec(tenant_id, req.report_id), req.spec_override)",
        "    username = _current_user(request)\n    tenant_id = get_tenant(request)\n"
        "    spec = _with_override(_require_spec(tenant_id, req.report_id), req.spec_override)",
        "tests/test_reports_api.py::test_creating_a_plan_requires_admin",
    ),
    # ── B2 计划级自定义结构 ──
    (
        "B2-1 自定义结构被静默忽略",
        "src/octoever/api/routes_reports.py",
        "    if not override:\n        return spec\n",
        "    return spec\n",
        "tests/test_reports_api.py::test_generate_uses_the_requested_structure",
    ),
    (
        "B2-2 PATCH 用 is not None 判（恢复出厂永远不生效）",
        "src/octoever/api/routes_reports.py",
        '    if "spec_override" in req.model_fields_set:\n',
        "    if req.spec_override is not None:\n",
        "tests/test_reports_api.py::test_patch_resets_only_when_the_structure_is_explicitly_sent",
    ),
    (
        "B2-3 计划列表不回吐结构",
        "src/octoever/api/routes_reports.py",
        '        "spec_override": plan.spec_override or {},',
        '        "spec_override": {},',
        "tests/test_reports_api.py::test_a_plan_round_trips_its_custom_structure",
    ),
    (
        "B2-4 建计划不落结构",
        "src/octoever/report/plan_store.py",
        "                spec_override_json=(json.dumps(spec_override, ensure_ascii=False)\n"
        "                                    if spec_override else None),",
        "                spec_override_json=None,",
        "tests/test_reports_api.py::test_a_plan_round_trips_its_custom_structure",
    ),
    (
        "B2-5 改计划不落结构",
        "src/octoever/report/plan_store.py",
        '            if "spec_override" in data:\n',
        "            if False:\n",
        "tests/test_reports_api.py::test_patch_resets_only_when_the_structure_is_explicitly_sent",
    ),
    (
        "B1d-8 即时生成落成 trigger=chat",
        "src/octoever/api/routes_reports.py",
        '        trigger="manual",',
        '        trigger="chat",',
        "tests/test_reports_api.py::test_generate_passes_manual_trigger_and_cleans_result_slots",
    ),
    (
        "B1d-9 不验 cron 是否真会触发",
        "src/octoever/api/routes_reports.py",
        "    if not any(cron_match(text, _time.localtime(now + m * 60))\n"
        "               for m in range(1, 7 * 24 * 60 + 1)):",
        "    if False:",
        "tests/test_reports_api.py::test_a_cron_that_never_fires_is_rejected",
    ),
    (
        "B1d-10 不验收件人是否存在",
        "src/octoever/api/routes_reports.py",
        "    if err := _recipients_error(tenant_id, recipients):\n"
        "        raise HTTPException(status_code=400, detail=err)\n"
        "    if not recipients:",
        "    if False:\n"
        "        raise HTTPException(status_code=400, detail=err)\n"
        "    if not recipients:",
        "tests/test_reports_api.py::test_unknown_recipients_are_rejected_but_emails_pass",
    ),
    (
        "B1d-11 收件人留空就不发给自己",
        "src/octoever/api/routes_reports.py",
        "    if not recipients:\n        # 默认发给自己：没人被通知的定期报告 = 每周期白跑一次。\n"
        "        recipients = [username]",
        "    if False:\n        # 默认发给自己：没人被通知的定期报告 = 每周期白跑一次。\n"
        "        recipients = [username]",
        "tests/test_reports_api.py::test_created_plan_records_the_creator_as_execution_identity",
    ),
    (
        "B1e-1 运行明细不带空间条件",
        "src/octoever/report/store.py",
        '             .filter(ReportRun.tenant_id == (tenant_id or ""),\n'
        '                     ReportRun.id == str(run_id or ""))',
        '             .filter(ReportRun.id == str(run_id or ""))',
        "tests/test_reports_api.py::test_run_detail_is_scoped_to_the_tenant",
    ),
    (
        "B1e-2 坏证据吞成「没有问题」",
        "src/octoever/report/store.py",
        '        out["sections_error"] = "证据内容无法解析（可能已损坏）"',
        '        out["sections_error"] = ""',
        "tests/test_reports_api.py::test_run_detail_never_fakes_a_good_run_from_broken_evidence",
    ),
    (
        "B1e-3 不认截断标记",
        "src/octoever/report/store.py",
        # 同一句在 `_load_audit_col` 里也有 ⇒ 锚点带上后一行才唯一（出现 2 次 = 装置拒绝跑）。
        '    if isinstance(data, dict) and data.get("truncated"):\n'
        '        out["sections_truncated"] = True',
        '    if isinstance(data, dict) and False:\n'
        '        out["sections_truncated"] = True',
        "tests/test_reports_api.py::test_run_detail_marks_truncated_evidence",
    ),
    (
        "B1e-4 停用的计划也报下次时间",
        "src/octoever/api/routes_reports.py",
        '        "next_fire_at": _next_fire_at(plan.cron) if plan.enabled else "",',
        '        "next_fire_at": _next_fire_at(plan.cron),',
        "tests/test_reports_api.py::test_disabled_plan_has_no_next_fire",
    ),
    (
        "B1e-5 下次时间恒为空",
        "src/octoever/api/routes_reports.py",
        '                return _time.strftime("%Y-%m-%d %H:%M", at)',
        '                return ""',
        "tests/test_reports_api.py::test_plan_answers_when_it_will_run_next",
    ),
    (
        "B1f-1 SMTP 配不出来也存计划",
        "src/octoever/api/routes_reports.py",
        "        return get_email_scheduler(tenant_id).smtp_status()",
        '        return ""',
        "tests/test_reports_api.py::test_plan_with_an_email_is_refused_when_smtp_is_missing",
    ),
    (
        "B1f-2 送达失败不回给用户",
        "src/octoever/api/routes_reports.py",
        '            "failed": sum(1 for r in results if not r.get("ok"))}',
        '            "failed": 0}',
        "tests/test_reports_api.py::test_deliver_answers_each_recipient_verbatim",
    ),
    (
        "B1f-3 发失败也算发成功",
        "src/octoever/report/delivery.py",
        '                out.append({"who": who, "ok": status == "ok",',
        '                out.append({"who": who, "ok": True,',
        "tests/test_reports_api.py::test_deliver_answers_each_recipient_verbatim",
    ),
    (
        "B1g-1 发不了信也报「没有缺口」",
        "src/octoever/api/routes_reports.py",
        '    return {"ready": not reason, "reason": reason or ""}',
        '    return {"ready": True, "reason": reason or ""}',
        "tests/test_reports_api.py::test_mail_status_tells_the_truth_about_smtp",
    ),
    (
        "B1g-4 手动发送不留痕",
        "src/octoever/api/routes_reports.py",
        '        audit(username, "报告邮件发送",\n'
        '              f"文件={filename} 收件人={\',\'.join(recipients)} ⇒ {detail}"[:2000],\n'
        '              request.client.host if request.client else "")',
        "        pass",
        "tests/test_reports_api.py::test_manual_delivery_is_audited",
    ),
    (
        "B1g-2 判不了就凭空报缺口",
        "src/octoever/api/routes_reports.py",
        '        logger.warning(f"[report] 读取 SMTP 状态失败（按无缺口回报）: {e}")\n'
        '        return {"ready": True, "reason": ""}',
        '        logger.warning(f"[report] 读取 SMTP 状态失败（按无缺口回报）: {e}")\n'
        '        return {"ready": False, "reason": "SMTP 未配置"}',
        "tests/test_reports_api.py::test_mail_status_does_not_invent_a_gap_when_it_cannot_tell",
    ),
    (
        "REQ-1 必选签写死 True（「可选」永远标不出来，用户以为每个槽位都得绑）",
        "src/octoever/api/routes_reports.py",
        '                "required": [bool(s.required) for s in sec.metrics],',
        '                "required": [True for s in sec.metrics],',
        "tests/test_reports_api.py::test_template_sections_carry_required_parallel_to_metrics",
    ),
    (
        "REQ-2 `required` 取自 results（与 `metrics` 错开一格 ⇒ 签挂到隔壁槽位）",
        "src/octoever/api/routes_reports.py",
        '                "required": [bool(s.required) for s in sec.metrics],',
        '                "required": [bool(s.required) for s in sec.results],',
        "tests/test_reports_api.py::test_template_sections_carry_required_parallel_to_metrics",
    ),
    (
        "DOM-1 运营周报不声明业务域（左栏落进「我的模板」，用户找不到它）",
        "src/octoever/report/spec.py",
        '        id="ops_weekly",\n        domain="通用",',
        '        id="ops_weekly",\n        domain="",',
        "tests/test_reports_api.py::test_every_template_declares_a_known_domain_and_order_is_server_owned",
    ),
    (
        "DOM-2 分组顺序交给界面猜（服务端不再下发 `domains`）",
        "src/octoever/api/routes_reports.py",
        '"domains": list(DOMAINS),',
        '"domains": [],',
        "tests/test_reports_api.py::test_every_template_declares_a_known_domain_and_order_is_server_owned",
    ),
    (
        "DOM-3 跨行业模板写死公安指标名（非公安空间每格都「缺数据」）",
        "src/octoever/report/spec.py",
        '                heading="本期概览",\n                metrics=(MetricSlot(label="核心指标"),),',
        '                heading="本期概览",\n                metrics=(MetricSlot(label="核心指标", metric="案件数量"),),',
        "tests/test_reports_api.py::test_cross_industry_templates_never_hardcode_metric_names",
    ),
    # ── 轴 C：计划级文件格式 ──
    (
        "C4 建计划不落格式（用户选的 PDF 保存后消失）",
        "src/octoever/report/plan_store.py",
        '                format=(format or "")[:16],',
        '                format="",',
        "tests/test_reports_api.py::test_a_plan_stores_its_file_format_and_empty_means_follow_template",
    ),
    (
        "C5 PATCH 用 is not None 判格式（改回跟随模板永远不生效）",
        "src/octoever/api/routes_reports.py",
        '    if "format" in req.model_fields_set:',
        "    if req.format is not None:",
        "tests/test_reports_api.py::test_a_plan_stores_its_file_format_and_empty_means_follow_template",
    ),
    (
        "C6 计划列表不回吐格式",
        "src/octoever/api/routes_reports.py",
        '        "format": getattr(plan, "format", "") or "",',
        '        "format": "",',
        "tests/test_reports_api.py::test_a_plan_stores_its_file_format_and_empty_means_follow_template",
    ),
    (
        "C7 保存时不拦格式与版式冲突（存下一条每期都失败的计划）",
        "src/octoever/api/routes_reports.py",
        '    if not fmt or fmt == "docx":\n        return ""',
        '    if True:\n        return ""',
        "tests/test_reports_api.py::test_a_plan_format_conflicting_with_layout_is_refused_at_save",
    ),
    (
        "B3c-2 带了 cron 也不推期次（计划的周报全写「未识别时间区间」）",
        "src/octoever/api/routes_reports.py",
        '    from ..report.period import derive_from_cron\n\n    return derive_from_cron(cron)\n',
        '    return ""\n',
        "tests/test_reports_api.py::test_generate_derives_the_period_from_the_plan_cron",
    ),
    (
        "B3d-3 请求带了统计区间仍按 cron 推期次（标题与取数对不上）",
        "src/octoever/api/routes_reports.py",
        '    a, b = _range_pair(range_start, range_end)\n    if a and b:\n',
        '    a, b = _range_pair(range_start, range_end)\n    if False:\n',
        "tests/test_reports_api.py::test_generate_uses_a_stored_range_as_the_period_and_the_window",
    ),
    (
        "B3d-4 新建计划不落统计区间（重开就没了）",
        "src/octoever/api/routes_reports.py",
        "        range_start=range_start, range_end=range_end,\n",
        '        range_start="", range_end="",\n',
        "tests/test_reports_api.py::test_a_plan_round_trips_its_stored_range_and_says_which_metrics_cannot_use_it",
    ),

    (
        "B3d-7 「先试一次」不回区间未生效的指标（屏上一句话没有，正文却写着区间）",
        "src/octoever/api/routes_reports.py",
        '                   if str(v or "").strip()}), _rng_cols) if _rng_window else [])',
        '                   if str(v or "").strip()}), _rng_cols) if False else [])',
        "tests/test_reports_api.py::test_generate_uses_a_stored_range_as_the_period_and_the_window",
    ),

    # ── 🆕 2026-11-04 参考报告（上传既有报告，只借结构） ──
    (
        "REF1 参考提纲每节不限长（整份报告原文塞进提示词，顶掉指标清单）",
        "src/octoever/report/free_plan.py",
        '        snippet = " ".join(chunk)[:_FREE_REF_SECTION_CHARS]',
        '        snippet = " ".join(chunk)',
        "tests/test_report_free_plan.py::"
        "test_reference_outline_keeps_headings_and_caps_each_section",
    ),
    (
        "REF2 有参考件时不写「不采信数字」（模型照着上传件写别人的数）",
        "src/octoever/report/free_plan.py",
        '            "⛔ 不采信其中任何数字（数据一律从本空间重算）；⛔ 不照抄它的取数口径；"',
        '            "⛔ 数据一律从本空间重算；"',
        "tests/test_report_free_plan.py::"
        "test_reference_prompt_carries_the_three_prohibitions_only_when_provided",
    ),
    (
        "REF3 认不出标题时给空提纲（解析成功、规划却当没这回事）",
        "src/octoever/report/free_plan.py",
        '        out = ["（未识别出章节标题，以下是原文开头）",\n'
        '               " ".join(lines)[:FREE_MAX_REFERENCE_CHARS]]',
        "        out = []",
        "tests/test_report_free_plan.py::"
        "test_reference_outline_without_headings_falls_back_to_opening_not_empty",
    ),
    (
        "REF4 参考件的指标名被就近顶替成某个 id（数字对、口径错，读者看不出来）",
        "src/octoever/report/free_plan.py",
        "            if mid not in allowed_ids:\n"
        "                # 🔴 编出来的口径**不猜、不顶替**，如实回报（界面要把这条念给用户听）。\n"
        "                unresolved.append({\"heading\": heading, \"metric\": mid,\n"
        "                                   \"label\": label or mid})\n"
        "                continue\n",
        "            if mid not in allowed_ids:\n"
        "                mid = sorted(allowed_ids)[0]\n",
        "tests/test_report_free_plan.py::"
        "test_reference_metric_names_are_reported_as_gaps_not_guessed",
    ),
]


# ═══════════════════════════════════════════════════════════
#  视觉档（批 B）：模板默认 + 计划覆盖
# ═══════════════════════════════════════════════════════════

def test_templates_expose_each_visual_and_the_theme_list(_users, monkeypatch):
    """风格清单**跟着模板列表一起下发**（⛔ 不新开端点，用户就在这一屏选）。"""
    _on(monkeypatch)
    data = _client().get("/api/v1/reports/templates").json()
    names = {t["name"] for t in data["themes"]}
    assert {"business", "gov"} <= names
    labels = {t["name"]: t["label"] for t in data["themes"]}
    assert all(labels.values()), "每档都要有给人看的中文名"
    assert all(t["visual"] in names for t in data["templates"]), \
        "模板自带的视觉档必须能在清单里找到"


def test_plan_visual_round_trips_and_empty_means_follow_template(_users, monkeypatch):
    """🔴 `""` = 跟随模板，⛔ 不是"不加视觉层"：模板声明了 business 就该继承它。"""
    _on(monkeypatch)
    client = _client("rep_admin", "admin")
    plan = client.post("/api/v1/reports/plans",
                       json=_plan_body(visual="gov")).json()
    assert plan["visual"] == "gov"
    listed = {p["id"]: p for p in client.get("/api/v1/reports/plans").json()["plans"]}
    assert listed[plan["id"]]["visual"] == "gov"

    # 改回「跟随模板」
    got = client.put(f"/api/v1/reports/plans/{plan['id']}", json={"visual": ""})
    assert got.status_code == 200, got.text
    assert got.json()["visual"] == ""

    # `visual` 不在请求里 ⇒ 原值不动（判据是 `model_fields_set`）
    client.put(f"/api/v1/reports/plans/{plan['id']}", json={"visual": "gov"})
    kept = client.put(f"/api/v1/reports/plans/{plan['id']}", json={"name": "改个名"})
    assert kept.json()["visual"] == "gov"


def test_plan_rejects_unknown_visual_instead_of_silently_downgrading(_users, monkeypatch):
    _on(monkeypatch)
    client = _client("rep_admin", "admin")
    assert client.post("/api/v1/reports/plans",
                       json=_plan_body(visual="dark_magic")).status_code == 400


def test_generate_uses_request_visual_or_the_template_default(_users, monkeypatch):
    _on(monkeypatch)
    import octoever.report.runner as runner_mod

    seen: list[str] = []

    async def _fake(spec, **kw):
        seen.append(spec.visual)
        return {"ok": True, "status": "ok", "title": "t", "filename": "x.docx",
                "attachment_id": "a1", "conversation_id": "c1", "bytes": 1,
                "run_id": "", "gaps": [], "chart_failures": [], "error": "",
                "report_id": spec.id, "report_version": spec.version}

    monkeypatch.setattr(runner_mod, "generate_report", _fake)
    client = _client()

    client.post("/api/v1/reports/generate", json={"report_id": "data_overview"})
    client.post("/api/v1/reports/generate",
                json={"report_id": "data_overview", "visual": "gov"})

    # 不给 visual ⇒ 跟随模板；给了 ⇒ 覆盖（模板是 frozen dataclass，靠 replace）
    assert seen == ["business", "gov"]


# ═══════════════════════════════════════════════════════════
#  装帧（批 C）：模板默认下发 + 计划三态 + 生成分支
# ═══════════════════════════════════════════════════════════

def test_templates_expose_whether_they_carry_a_cover(_users, monkeypatch):
    """封面是**模板声明**，但界面上要看得见 ⇒ 跟着模板列表一起下发。"""
    _on(monkeypatch)
    data = _client().get("/api/v1/reports/templates").json()
    assert all(isinstance(t.get("cover"), bool) for t in data["templates"]), \
        "每份模板都要现出 cover（⛔ 缺键 ⇒ 表单只能瞎猜）"
    assert any(t["cover"] for t in data["templates"])


def test_plan_cover_is_tri_state_and_null_means_follow_template(_users, monkeypatch):
    """🔴 `None` = 跟随模板；⛔ 别把"没表态"折成 `False`（那会焊成"明确不要封面"）。"""
    _on(monkeypatch)
    client = _client("rep_admin", "admin")
    plan = client.post("/api/v1/reports/plans", json=_plan_body()).json()
    assert plan["cover"] is None

    on = client.post("/api/v1/reports/plans", json=_plan_body(cover=True)).json()
    assert on["cover"] is True

    # 不带这个键 ⇒ 原值不动；显式发 null ⇒ 恢复"跟随模板"
    kept = client.put(f"/api/v1/reports/plans/{on['id']}", json={"name": "改个名"})
    assert kept.json()["cover"] is True
    back = client.put(f"/api/v1/reports/plans/{on['id']}", json={"cover": None})
    assert back.status_code == 200, back.text
    assert back.json()["cover"] is None
    assert client.put(f"/api/v1/reports/plans/{on['id']}",
                      json={"cover": False}).json()["cover"] is False


def test_generate_uses_request_cover_or_the_template_default(_users, monkeypatch):
    _on(monkeypatch)
    import octoever.report.runner as runner_mod

    seen: list[bool] = []

    async def _fake(spec, **kw):
        seen.append(spec.cover)
        return {"ok": True, "status": "ok", "title": "t", "filename": "x.docx",
                "attachment_id": "a1", "conversation_id": "c1", "bytes": 1,
                "run_id": "", "gaps": [], "chart_failures": [], "error": "",
                "report_id": spec.id, "report_version": spec.version}

    monkeypatch.setattr(runner_mod, "generate_report", _fake)
    client = _client()

    # 公文模板自己声明了封面 ⇒ 不给 cover 就继承它
    client.post("/api/v1/reports/generate", json={"report_id": "case_trend"})
    client.post("/api/v1/reports/generate",
                json={"report_id": "case_trend", "cover": False})

    assert seen == [True, False], "不给 ⇒ 跟随模板；显式 False ⇒ 真的不要封面"


# ═══════════════════════════════════════════════════════════
#  🆕 2026-11-01：绑定预检 `/reports/bindings/check`
#
#  这条端点存在的理由：槽位的分组维度是模板给的、指标是用户挑的，两边互不相识。
#  没有它，用户只能等报告生成后在正文里看到「⚠️ 缺数据」。
#  🔴 判定必须复用 `build_metric_sql`（与真取数同一份），否则预检说行、取数说不行。
# ═══════════════════════════════════════════════════════════


def _check_env(monkeypatch, metrics):
    import octoever.db.tenant_connector as tc
    import octoever.semantic.store as sem

    class _Store:
        def __init__(self, _tid=""):
            self.metrics = metrics

        def ensure_loaded(self):
            pass

    class _Conn:
        def get_all_tables_info(self):
            return [
                SimpleNamespace(name="case_info", qualified_name="db.case_info",
                                columns=[{"name": "case_id"}, {"name": "case_type"},
                                         {"name": "case_level"}, {"name": "police_unit"}]),
                SimpleNamespace(name="case_account", qualified_name="db.case_account",
                                columns=[{"name": "account_id"},
                                         {"name": "bank_name"},
                                         {"name": "risk_level"}]),
            ]

        def _get_dialect_name(self):
            return "mysql"

    monkeypatch.setattr(sem, "SemanticStore", _Store)
    monkeypatch.setattr(tc, "get_connector", lambda *a, **k: _Conn())


def _m(mid, name, table, *, kind="table", expr="COUNT(*)", sql_text=""):
    return SimpleNamespace(id=mid, name=name, expr=expr, sql_text=sql_text,
                           source_kind=kind, default_table=table,
                           default_filter="", visible_to=lambda _r: True)


def test_bindings_check_catches_the_three_shapes(_users, monkeypatch):
    _check_env(monkeypatch, [
        _m("m_cases", "案件数量", "case_info"),
        _m("m_acct", "涉案账户数", "case_account"),
        _m("m_sql", "每个案件下平均有多少个账户？", "",
           kind="sql", expr="", sql_text="SELECT COUNT(*) AS v FROM case_info"),
        _m("m_na", "破案率", "", expr="COUNT(破案)/COUNT(立案)*100"),
    ])
    client = _client()
    res = client.post("/api/v1/reports/bindings/check", json={"items": [
        {"metric": "案件数量", "dimensions": ["case_type"]},        # 对得上
        {"metric": "案件数量", "dimensions": ["harm_level"]},       # 维度在别的表
        {"metric": "涉案账户数", "dimensions": ["case_type"]},      # 跨表
        {"metric": "每个案件下平均有多少个账户？", "dimensions": ["police_unit"]},
        {"metric": "破案率", "dimensions": []},                     # 没有默认表
        {"metric": "不存在的指标", "dimensions": []},
    ]})
    assert res.status_code == 200, res.text
    got = res.json()["results"]
    assert [r["ok"] for r in got] == [True, False, False, False, False, False], got
    assert "harm_level" in got[1]["reason"] and "case_info" in got[1]["reason"]
    assert "case_account" in got[2]["reason"]
    assert "SQL 型指标不支持外挂维度" in got[3]["reason"]
    assert "默认表" in got[4]["reason"]
    assert "不存在" in got[5]["reason"]


def test_bindings_check_learns_the_trial_window(_users, monkeypatch):
    """🆕 2026-11-28：预检必须知道「本次试跑区间」。

    🔴 不带它时，SQL 型指标里要求 `{{start}}/{{end}}` 的口径**永远**编译失败 ⇒
    候选面板把"填了区间就能用"的指标画成禁用，而界面上没有任何地方能填。
    判据两条：没给 ⇒ `ok=False` **且** `needs_window=True`（界面据此仍允许选择）；
    给了 ⇒ `ok=True`。
    """
    _check_env(monkeypatch, [
        _m("m_win", "按区域看受害人分布", "", kind="sql", expr="",
           # ⚠️ 占位符**不加引号**：`render`/预检探针自己会换成日期字面量，
           #    多一层引号会渲染成 `''2000-01-01''`（解析失败，且报错在 34 行之外）。
           sql_text=("SELECT COUNT(*) AS v FROM case_info "
                     "WHERE police_unit BETWEEN {{start}} AND {{end}}")),
    ])
    client = _client()
    res = client.post("/api/v1/reports/bindings/check", json={"items": [
        {"metric": "按区域看受害人分布", "dimensions": []},
        {"metric": "按区域看受害人分布", "dimensions": [],
         "time_range": {"start": "2026-11-01", "end": "2026-11-28"}},
    ]})
    assert res.status_code == 200, res.text
    got = res.json()["results"]
    assert got[0]["ok"] is False, got[0]
    assert got[0].get("needs_window") is True, \
        f"缺窗口要**标出来**（界面据此仍允许选），⛔ 只给一句 ok=False：{got[0]}"
    assert "本次试跑区间" in got[0]["reason"], "理由要指向用户真能操作的那一档"
    assert got[1]["ok"] is True, f"填了区间就该判通过：{got[1]}"


def test_template_payload_ships_slot_dimensions(_users, monkeypatch):
    """🔴 模板得把每个槽位的维度一起下发：不给，界面就判不了兼容性。"""
    _on(monkeypatch)
    client = _client()
    tpl = next(t for t in client.get("/api/v1/reports/templates").json()["templates"]
               if t["id"] == "case_type_struct")
    sec = next(s for s in tpl["sections"] if s["heading"] == "类型与区域交叉")
    # 与 `metrics` 同序等长的平行数组（⛔ 不是对象数组：三处消费方都按字符串列表写）
    assert sec["dims"] == [["case_type", "police_unit"]]
    assert len(sec["dims"]) == len(sec["metrics"]) == len(sec["required"])

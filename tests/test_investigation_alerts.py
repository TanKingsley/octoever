"""实时预警流（`/api/v1/investigation/alerts`）—— 读面三态 / 确认 / 角色门。

这一批咬住四处**会静默错**的地方：

1. **「没判」被画成「平安」**：最近一次运行 `labels_evaluated=false` ⇒ 读面必须回
   `unknown_reason`（前端据此显示「未判定」，⛔ 0 条 = 无预警）；
2. **`since` 坏格式静默当成全量**：必须 400；
3. **ack 只藏不删**：默认 `open` 流里消失，`status=all` 仍在；
4. **角色门**：viewer 读预警流 ⇒ 403（预警带实体值，与数据源心跳同档）。
"""

from __future__ import annotations

T = "default"


def _wipe() -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import (EntityGraphRun, InvAlert,
                                           InvAlertHit)

    s = get_meta_session()
    try:
        for model in (InvAlertHit, InvAlert, EntityGraphRun):
            s.query(model).filter(model.tenant_id == T).delete(
                synchronize_session=False)
        s.commit()
    finally:
        s.close()


def _client(role: str = "analyst", username: str = "cl_alert"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    UserStore().create(username, "Dummy@12345", "default", role=role)
    token = create_token(username, "default", role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def _done(*, hits, evaluated=True, skipped=None):
    return {
        "labels": {"defs": [], "hits": hits, "evaluated": evaluated,
                   "skipped": skipped or []},
        "clusters": {"clusters": [], "truncated": 0},
        "stats": {"nodes": 1, "edges": 0, "steps_used": 0, "elapsed_ms": 5},
    }


def _hit(node="account:6220abc", key="night_active", label="夜间活跃"):
    return {"node_id": node, "key": key, "label": label, "value": 7,
            "threshold": 3, "unit": "笔", "rule": "22:00–05:59"}


def _seed_run(evaluated=True, skipped=None, hits=None):
    from octoever.utils.entity_graph_run_store import record

    return record(tenant_id=T, done=_done(hits=hits or [], evaluated=evaluated,
                                          skipped=skipped))


def test_feed_round_trip_and_open_by_default():
    from octoever.utils.inv_alert_store import record_from_done

    _wipe()
    try:
        _seed_run(hits=[_hit()])
        record_from_done(tenant_id=T, done=_done(hits=[_hit()]), run_id="r1")
        c = _client()
        r = c.get("/api/v1/investigation/alerts")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["total"] == 1
        item = body["items"][0]
        assert item["entity_value"] == "6220abc" and item["unit"] == "笔"
        assert item["hits"] == 1 and item["status"] == "open"
        assert body["unknown_reason"] == "", "判过了 ⇒ 0 条就是平安，不该带未知"
        assert body["last_run"]["labels_evaluated"] is True
        assert body["retention_days"] >= 0
    finally:
        _wipe()


def test_not_evaluated_run_reports_unknown_reason():
    from octoever.utils.inv_alert_store import record_from_done

    _wipe()
    try:
        _seed_run(evaluated=False,
                  skipped=[{"key": "", "reason": "执行器未配置，本次未判标签"}])
        record_from_done(tenant_id=T, done=_done(hits=[], evaluated=False,
                                                 skipped=[{"key": "",
                                                           "reason": "执行器未配置"}]))
        body = _client().get("/api/v1/investigation/alerts").json()
        assert body["items"] == []
        assert "未判定标签" in body["unknown_reason"]
        assert "执行器未配置" in body["unknown_reason"], (
            "没判的原因要透出来，⛔ 只回一句笼统的「未知」")
    finally:
        _wipe()


def test_legacy_run_without_labels_column_is_unknown_not_safe():
    """升级前的老行 `labels_evaluated=None` ⇒ 未知（⛔ 当 False/平安）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import EntityGraphRun
    from datetime import datetime

    _wipe()
    try:
        s = get_meta_session()
        try:
            s.add(EntityGraphRun(id="legacyrow1", tenant_id=T, created_at=datetime.now()))
            s.commit()
        finally:
            s.close()
        body = _client().get("/api/v1/investigation/alerts").json()
        assert "无法确认已判" in body["unknown_reason"]
    finally:
        _wipe()


def test_no_run_at_all_is_empty_feed_without_unknown_reason():
    _wipe()
    try:
        body = _client().get("/api/v1/investigation/alerts").json()
        assert body["items"] == [] and body["last_run"] is None
        assert body["unknown_reason"] == "", "还没跑过 ≠ 没判"
    finally:
        _wipe()


def test_bad_since_is_400():
    _wipe()
    try:
        r = _client().get("/api/v1/investigation/alerts", params={"since": "昨天"})
        assert r.status_code == 400
    finally:
        _wipe()


def test_ack_hides_from_open_feed_but_keeps_the_row():
    from octoever.utils.inv_alert_store import recent, record_from_done

    _wipe()
    try:
        _seed_run(hits=[_hit()])
        record_from_done(tenant_id=T, done=_done(hits=[_hit()]), run_id="r1")
        alert_id = recent(T)["items"][0]["id"]
        c = _client()
        r = c.post(f"/api/v1/investigation/alerts/{alert_id}/ack")
        assert r.status_code == 200 and r.json()["item"]["status"] == "ack"
        assert r.json()["item"]["acked_by"] == "cl_alert"
        assert c.get("/api/v1/investigation/alerts").json()["items"] == []
        allp = c.get("/api/v1/investigation/alerts",
                     params={"status": "all"}).json()
        assert [i["id"] for i in allp["items"]] == [alert_id]
        missing = c.post("/api/v1/investigation/alerts/nope/ack")
        assert missing.status_code == 404
    finally:
        _wipe()


def test_record_run_funnel_writes_the_alert_with_the_ledger_row_id():
    """🔴 预警只从 `_record_run`（`iter_events` 唯一漏斗）写，`run_id` = 台账行 id。

    两层写入互不依赖：台账关掉仍要写预警（由 `test_not_evaluated…` 之外的单测钉住
    写入本身，这里钉接线）。
    """
    from types import SimpleNamespace

    from octoever.entity_graph import session
    from octoever.models.utilities import InvAlert
    from octoever.utils.entity_graph_run_store import recent as runs_recent

    _wipe()
    try:
        ctx = SimpleNamespace(tenant_id=T, username="u", request_id="req1",
                              question="q", datasource_id="", db_name="",
                              trigger="schedule", plan_id="plan_x")
        session._record_run(ctx, None, _done(hits=[_hit()]))
        run_id = runs_recent(T, limit=1)["items"][0]["id"]
        from octoever.utils.inv_alert_store import recent

        item = recent(T)["items"][0]
        assert item["run_id"] == run_id, "预警要能跳回产出它的那次运行"
        assert item["plan_id"] == "plan_x"
        from octoever.models.base import get_meta_session

        s = get_meta_session()
        try:
            assert s.query(InvAlert).filter(
                InvAlert.tenant_id == T).count() == 1
        finally:
            s.close()
    finally:
        _wipe()


def test_viewer_is_forbidden():
    _wipe()
    try:
        assert _client(role="viewer", username="cl_alert_v").get(
            "/api/v1/investigation/alerts").status_code == 403
    finally:
        _wipe()

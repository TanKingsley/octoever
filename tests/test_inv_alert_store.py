"""研判预警流（`inv_alerts` / `inv_alert_hits`）—— 去重 / 三态 / 排除 / 保留期。

本文件咬住六处**会静默错**的地方：

1. **每次重跑变成新预警**：去重键必须实体级（⛔ 含运行 id），重复命中只 `hits+1`；
2. **没判标签读成「没有预警」**：`evaluated=False` ⇒ 0 行，原因进台账（`labels_*`）；
3. **人工排除的簇又被弹回来**：写入跳过（⛔ 也不改已有行状态）；
4. **跨租户串**：甲空间的预警出现在乙空间；
5. **「本次图里没有」自动关闭**：本实现**没有**关闭路径 —— 这条用断言钉死；
6. **保留期清理连别的租户一起删**。
"""

from __future__ import annotations

from datetime import datetime, timedelta

T1 = "test-inv-alert-a"
T2 = "test-inv-alert-b"


def _wipe(*tenants: str) -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import (EntityGraphClusterDecision,
                                           InvAlert, InvAlertHit)

    s = get_meta_session()
    try:
        for tenant in tenants:
            for model in (InvAlertHit, InvAlert):
                s.query(model).filter(model.tenant_id == tenant).delete(
                    synchronize_session=False)
            s.query(EntityGraphClusterDecision).filter(
                EntityGraphClusterDecision.tenant_id == tenant).delete(
                    synchronize_session=False)
        s.commit()
    finally:
        s.close()


def _done(*, hits=None, evaluated=True, skipped=None, clusters=None):
    return {
        "labels": {"defs": [], "hits": hits or [], "evaluated": evaluated,
                   "skipped": skipped or []},
        "clusters": {"clusters": clusters or [], "truncated": 0},
        # 台账/预警都**不许**把这些带出去
        "steps": [{"step_id": 1, "state": "ok", "sql": "SELECT secret_col FROM t",
                   "columns": ["secret_col"], "rows": [{"secret_col": 42}]}],
        "stats": {"nodes": 3, "edges": 2, "steps_used": 1, "elapsed_ms": 10},
        "failure_buckets": {"primary": "", "counts": {}, "total": 0, "items": []},
        "summary": "不应进预警",
        "brief": "# 不应进预警",
    }


def _hit(node="account:6220abc", key="night_active", label="夜间活跃",
         value=7, threshold=3, unit="笔"):
    return {"node_id": node, "key": key, "label": label, "value": value,
            "threshold": threshold, "unit": unit, "rule": "22:00–05:59"}


def _cluster(cid="cluster:deadbeef", label="共用号码 · 3 起案件", nodes=None):
    nodes = nodes or ["phone:138", "phone:139", "account:1"]
    return {"id": cid, "label": label, "type": "phone", "nodes": nodes,
            "cases": ["case:1", "case:2", "case:3"], "bridges": [], "size": len(nodes)}


# ---------------------------------------------------------------- 去重 / 幂等


def test_same_entity_twice_increments_hits_without_a_new_row():
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import InvAlert, InvAlertHit
    from octoever.utils.inv_alert_store import record_from_done

    _wipe(T1)
    try:
        out1 = record_from_done(tenant_id=T1, done=_done(hits=[_hit()]), run_id="r1")
        out2 = record_from_done(tenant_id=T1, done=_done(hits=[_hit(value=8)]),
                                run_id="r2")
        assert out1["created"] == 1 and out1["hits"] == 1
        assert out2["created"] == 0 and out2["hits"] == 1, "同键不该新建行"
        s = get_meta_session()
        try:
            rows = s.query(InvAlert).filter(InvAlert.tenant_id == T1).all()
            assert len(rows) == 1
            assert rows[0].hits == 2
            assert rows[0].status == "open", "重复命中 ⛔ 重置已确认状态"
            assert rows[0].value == 8, "值应被最新一次覆盖（阈值/单位不变）"
            assert rows[0].run_id == "r2"
            assert s.query(InvAlertHit).filter(
                InvAlertHit.tenant_id == T1).count() == 2, "每次触发一条明细"
        finally:
            s.close()
    finally:
        _wipe(T1)


def test_dedupe_key_is_entity_level_not_run_level():
    from octoever.utils.inv_alert_store import dedupe_key

    a = dedupe_key(T1, "label", "night_active", "account:1")
    b = dedupe_key(T1, "label", "night_active", "account:1")
    assert a == b
    assert a != dedupe_key(T1, "label", "night_active", "account:2")
    assert a != dedupe_key(T2, "label", "night_active", "account:1")
    assert len(a) == 40


# ---------------------------------------------------------------- 三态 / 未判


def test_not_evaluated_writes_nothing_and_reports_reason():
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import InvAlert
    from octoever.utils.inv_alert_store import record_from_done

    _wipe(T1)
    try:
        out = record_from_done(
            tenant_id=T1,
            done=_done(evaluated=False,
                       skipped=[{"key": "", "reason": "执行器未配置，本次未判标签"}]))
        assert out["ok"] is True
        assert out["events"] == 0 and out["created"] == 0
        assert "执行器未配置" in out["skipped"], (
            "没判的原因必须回吐（界面据此显示「未知」，⛔ 0 条=平安）")
        s = get_meta_session()
        try:
            assert s.query(InvAlert).filter(
                InvAlert.tenant_id == T1).count() == 0
        finally:
            s.close()
    finally:
        _wipe(T1)


def test_run_ledger_keeps_the_labels_tristate():
    """台账必须能回答「最近一次运行判没判标签」——老行 `None` = 未知。"""
    from octoever.utils import entity_graph_run_store as rs

    _wipe(T1)
    try:
        row = rs.record(tenant_id=T1, done=_done(
            evaluated=False, skipped=[{"key": "", "reason": "本领域包没有标签规则"}]))
        assert row is not None
        page = rs.recent(T1, limit=5)
        item = page["items"][0]
        assert item["labels_evaluated"] is False
        assert "没有标签规则" in item["labels_reason"]

        row2 = rs.record(tenant_id=T1, done=_done(hits=[_hit()]))
        assert row2["labels_evaluated"] is True
        assert rs.recent(T1, limit=1)["items"][0]["labels_evaluated"] is True
    finally:
        from octoever.models.base import get_meta_session
        from octoever.models.utilities import EntityGraphRun

        s = get_meta_session()
        try:
            s.query(EntityGraphRun).filter(
                EntityGraphRun.tenant_id == T1).delete(synchronize_session=False)
            s.commit()
        finally:
            s.close()
        _wipe(T1)


# ---------------------------------------------------------------- 簇 / 排除


def test_cluster_alert_carries_members_and_no_value():
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import InvAlert
    from octoever.utils.inv_alert_store import record_from_done

    _wipe(T1)
    try:
        record_from_done(tenant_id=T1, done=_done(clusters=[_cluster()]))
        s = get_meta_session()
        try:
            row = s.query(InvAlert).filter(InvAlert.tenant_id == T1).one()
            assert row.source == "cluster" and row.category == "cluster"
            assert row.member_count == 3
            assert row.value is None and row.threshold is None, (
                "簇没有值/阈值 ⇒ NULL（⛔ 写 0：0 是一个真实的数）")
            assert row.entity_type == "cluster"
            assert row.entity_value == ""
            assert row.entity_id == "cluster:deadbeef"
        finally:
            s.close()
    finally:
        _wipe(T1)


def test_excluded_cluster_is_skipped_and_existing_row_is_not_rewritten():
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import (EntityGraphClusterDecision, InvAlert)
    from octoever.utils.inv_alert_store import record_from_done

    _wipe(T1)
    try:
        record_from_done(tenant_id=T1, done=_done(clusters=[_cluster()]))
        s = get_meta_session()
        try:
            s.add(EntityGraphClusterDecision(
                id="dec1", tenant_id=T1, cluster_id="cluster:deadbeef",
                decision="excluded", username="u", created_at=datetime.now()))
            s.commit()
            before = s.query(InvAlert).filter(InvAlert.tenant_id == T1).one()
            before_hits = before.hits
        finally:
            s.close()

        out = record_from_done(tenant_id=T1, done=_done(clusters=[_cluster()]))
        assert out["hits"] == 0, "排除的簇⛔ 再写"
        s = get_meta_session()
        try:
            row = s.query(InvAlert).filter(InvAlert.tenant_id == T1).one()
            assert row.hits == before_hits, "已有行⛔ 自动改状态/次数"
        finally:
            s.close()
    finally:
        _wipe(T1)


# ---------------------------------------------------------------- 关闭路径


def test_absence_from_a_later_run_never_closes_an_alert():
    """「本次图里没有」≠ 风险消失：再跑一次空结果，已有预警必须原样留着。"""
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import InvAlert
    from octoever.utils.inv_alert_store import record_from_done

    _wipe(T1)
    try:
        record_from_done(tenant_id=T1, done=_done(hits=[_hit()], clusters=[_cluster()]))
        record_from_done(tenant_id=T1, done=_done(hits=[], clusters=[]))
        s = get_meta_session()
        try:
            rows = s.query(InvAlert).filter(InvAlert.tenant_id == T1).all()
            assert len(rows) == 2
            assert {r.status for r in rows} == {"open"}
        finally:
            s.close()
    finally:
        _wipe(T1)


# ---------------------------------------------------------------- 租户隔离 / 清理


def test_tenant_isolation_and_purge():
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import InvAlert
    from octoever.utils.inv_alert_store import purge_expired, record_from_done

    _wipe(T1, T2)
    try:
        old = datetime.now() - timedelta(days=120)
        # ⚠️ 不能直接「用旧时间写入」：写入路径自己就会清过期行（那正是设计）。
        # 先写新行，再把最后命中时间改成旧的，然后显式清理。
        record_from_done(tenant_id=T1, done=_done(hits=[_hit()]))
        record_from_done(tenant_id=T2, done=_done(hits=[_hit()]))
        s = get_meta_session()
        try:
            s.query(InvAlert).filter(InvAlert.tenant_id.in_([T1, T2])).update(
                {InvAlert.last_seen_at: old}, synchronize_session=False)
            s.commit()
        finally:
            s.close()
        # T1 过期清理只删 T1
        purge_expired(T1, days=90, hit_days=0)
        s = get_meta_session()
        try:
            assert s.query(InvAlert).filter(
                InvAlert.tenant_id == T1).count() == 0
            assert s.query(InvAlert).filter(
                InvAlert.tenant_id == T2).count() == 1, "清理越界删了别的租户"
        finally:
            s.close()
    finally:
        _wipe(T1, T2)


def test_read_is_scoped_and_payload_has_no_step_evidence():
    from octoever.utils.inv_alert_store import record_from_done, recent

    _wipe(T1, T2)
    try:
        record_from_done(tenant_id=T1, done=_done(hits=[_hit()], clusters=[_cluster()]))
        a = recent(T1)
        b = recent(T2)
        assert len(a["items"]) == 2 and b["items"] == []
        blob = repr(a)
        for leaked in ("SELECT", "secret_col", "不应进预警", "steps"):
            assert leaked not in blob, f"预警流混进了 {leaked}"
    finally:
        _wipe(T1)


def test_since_filters_and_ack_hides_from_the_default_feed():
    from octoever.utils.inv_alert_store import ack, record_from_done, recent

    _wipe(T1)
    try:
        t0 = datetime.now() - timedelta(hours=2)
        record_from_done(tenant_id=T1, done=_done(hits=[_hit(node="account:AAA")]),
                         run_id="r1", now=t0)
        record_from_done(tenant_id=T1, done=_done(hits=[_hit(node="account:BBB")]),
                         run_id="r2", now=t0 + timedelta(hours=1))
        page = recent(T1, since=t0 + timedelta(minutes=30))
        assert [i["entity_value"] for i in page["items"]] == ["BBB"]

        target = recent(T1)["items"][0]["id"]
        assert ack(T1, target, "analyst1")["status"] == "ack"
        assert [i["id"] for i in recent(T1)["items"]] != [target], (
            "已确认的预警⛔ 留在默认（open）流里")
        assert target in [i["id"] for i in recent(T1, status="all")["items"]]
        assert ack(T1, "nope", "u") is None
        assert ack(T2, target, "u") is None, "跨租户 ack 必须 404"
    finally:
        _wipe(T1)


def test_record_from_done_is_fail_soft_on_bad_input():
    from octoever.utils.inv_alert_store import record_from_done

    assert record_from_done(tenant_id="", done={})["ok"] is False
    out = record_from_done(tenant_id=T1, done=None)
    assert out["events"] == 0 and out["ok"] is True

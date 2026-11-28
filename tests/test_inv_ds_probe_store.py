"""数据源探测史（`inv_ds_probes`）—— 24h 可用率 / p50 / 三态 / 租户隔离。

三条会静默错的判据：

1. **窗口内没有探测被画成 100% / 0%**：`total_24h = 0` 必须是 `None`（未知）；
2. **失败后又成功，却还挂着旧错误**：`last_error` 只回**最近一次失败之后**的文案；
3. **一批失败/一条都没**：读失败 = 没有史（`{}`），⛔ 500、⛔ 伪造空史。
"""

from __future__ import annotations

from datetime import datetime, timedelta

T = "test-inv-probe-a"
T2 = "test-inv-probe-b"


def _wipe(*tenants: str) -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import InvDsProbe

    s = get_meta_session()
    try:
        for tenant in tenants:
            s.query(InvDsProbe).filter(
                InvDsProbe.tenant_id == tenant).delete(synchronize_session=False)
        s.commit()
    finally:
        s.close()


def test_summary_counts_p50_and_error_clears_after_a_success():
    from octoever.utils.inv_probe_store import record, summaries

    _wipe(T)
    try:
        now = datetime.now()
        record(tenant_id=T, datasource_id="ds_1", ok=False, latency_ms=0,
               error="Access denied", checked_at=now - timedelta(hours=3))
        record(tenant_id=T, datasource_id="ds_1", ok=True, latency_ms=10,
               checked_at=now - timedelta(hours=2))
        record(tenant_id=T, datasource_id="ds_1", ok=True, latency_ms=30,
               checked_at=now - timedelta(hours=1))
        out = summaries(T)
        item = out["ds_1"]
        assert item["total_24h"] == 3 and item["ok_24h"] == 2
        assert item["p50_ms"] == 10, "p50 只算成功样本（失败没有延迟）"
        assert item["last_error"] == "", "先失败后成功 ⛔ 还挂着旧错误"
        assert item["since"], "since 要给出探测史的真实起点"
    finally:
        _wipe(T)


def test_no_probe_in_window_is_unknown_not_zero_or_hundred_percent():
    from octoever.utils.inv_probe_store import record, summaries

    _wipe(T)
    try:
        old = datetime.now() - timedelta(days=2)
        record(tenant_id=T, datasource_id="ds_old", ok=True, latency_ms=5,
               checked_at=old)
        item = summaries(T)["ds_old"]
        assert item["total_24h"] is None and item["ok_24h"] is None
        assert item["p50_ms"] is None
        assert item["since"], "窗口外也有史 ⇒ since 仍要如实给"
    finally:
        _wipe(T)


def test_unknown_datasource_has_no_entry_at_all():
    from octoever.utils.inv_probe_store import summaries

    _wipe(T)
    try:
        assert summaries(T) == {}, "没有史 ⇒ 连键都没有（界面显示 —）"
    finally:
        _wipe(T)


def test_tenant_isolation_and_purge():
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import InvDsProbe
    from octoever.utils.inv_probe_store import purge_expired, record, summaries

    _wipe(T, T2)
    try:
        old = datetime.now() - timedelta(days=30)
        # 写入路径自己会清过期行（那是设计），所以先写新行再改时间。
        record(tenant_id=T, datasource_id="ds", ok=True)
        record(tenant_id=T2, datasource_id="ds", ok=True)
        s = get_meta_session()
        try:
            s.query(InvDsProbe).filter(InvDsProbe.tenant_id.in_([T, T2])).update(
                {InvDsProbe.checked_at: old}, synchronize_session=False)
            s.commit()
        finally:
            s.close()
        purge_expired(T, days=7)
        s = get_meta_session()
        try:
            assert s.query(InvDsProbe).filter(
                InvDsProbe.tenant_id == T).count() == 0
            assert s.query(InvDsProbe).filter(
                InvDsProbe.tenant_id == T2).count() == 1, "清理越界删了别的租户"
        finally:
            s.close()
        assert summaries(T) == {}
    finally:
        _wipe(T, T2)


def test_record_is_fail_soft_without_tenant_or_datasource():
    from octoever.utils.inv_probe_store import record

    assert record(tenant_id="", datasource_id="ds", ok=True) is False
    assert record(tenant_id=T, datasource_id="", ok=True) is False

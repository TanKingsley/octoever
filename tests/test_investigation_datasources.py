"""数据源接入（`/investigation/datasources`）—— 探测史 + 惰性表清单。

本批四条**会静默错**的判据：

1. **没有探测史画成 100%**：`probe=null`，窗口内 0 条 ⇒ 各数字为 `null`（未知）；
2. **读面漏出凭据**：`host / port / user / pass / db_name` 一个都不许出现在 items 里；
3. **心跳循环没接流水**：`_datasource_heartbeat_once()` 跑完必须有 `inv_ds_probes` 行
   （只写 `health` 的话「24h 可用率」永远是 `—` 且没人报错）；
4. **表清单失败被画成空列表**：模块关 / 未知库 / 连接失败都必须给 `status` + `reason`。
"""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

T = "default"


def _wipe_probes() -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import InvDsProbe

    s = get_meta_session()
    try:
        s.query(InvDsProbe).filter(InvDsProbe.tenant_id == T).delete(
            synchronize_session=False)
        s.commit()
    finally:
        s.close()


def _client(role: str = "analyst", username: str = "cl_ds"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    UserStore().create(username, "Dummy@12345", "default", role=role)
    token = create_token(username, "default", role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def _seed_tenant(tenant_id: str = T) -> None:
    """meta 库里要有 Tenant 行，数据源台账才写得进去（同 `test_datasources.py`）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

    s = get_meta_session()
    try:
        if s.query(Tenant).filter(Tenant.tenant_id == tenant_id).first() is None:
            s.add(Tenant(tenant_id=tenant_id, name=tenant_id, database_url=""))
            s.commit()
    finally:
        s.close()


def _mk_sqlite_ds() -> tuple[str, tempfile.TemporaryDirectory]:
    """建一个只含一张表的 sqlite 数据源；返回 (ds_id, tmpdir)。"""
    from octoever.utils.datasource_store import get_datasource_store

    _seed_tenant()

    tmp = tempfile.TemporaryDirectory()
    db = Path(tmp.name) / "biz.db"
    conn = sqlite3.connect(db)
    try:
        conn.execute("CREATE TABLE cases (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("CREATE TABLE phones (id INTEGER PRIMARY KEY, num TEXT)")
        conn.commit()
    finally:
        conn.close()
    store = get_datasource_store()
    item = store.create(T, {"name": "inv-test-sqlite", "db_type": "sqlite",
                            "db_name": str(db)})
    assert item, "测试数据源没建出来"
    return item["id"], tmp


def test_probe_is_null_without_history_then_aggregates():
    from octoever.utils.inv_probe_store import record

    _wipe_probes()
    ds_id, tmp = _mk_sqlite_ds()
    try:
        c = _client()
        items = c.get("/api/v1/investigation/datasources").json()["items"]
        mine = [i for i in items if i["id"] == ds_id][0]
        assert mine["probe"] is None, "没有探测史 ⇒ null（⛔ 0/0 或 100%）"

        record(tenant_id=T, datasource_id=ds_id, ok=True, latency_ms=8)
        record(tenant_id=T, datasource_id=ds_id, ok=False, latency_ms=0,
               error="Access denied")
        record(tenant_id=T, datasource_id=ds_id, ok=True, latency_ms=12)
        mine = [i for i in c.get(
            "/api/v1/investigation/datasources").json()["items"] if i["id"] == ds_id][0]
        p = mine["probe"]
        assert p["total_24h"] == 3 and p["ok_24h"] == 2
        assert p["p50_ms"] == 8, "p50 只算成功样本"
        assert p["last_error"] == "", "先失败后成功 ⇒ 不回旧错误"
        assert p["since"], "要给出探测史起点"
    finally:
        from octoever.utils.datasource_store import get_datasource_store

        get_datasource_store().delete(T, ds_id)
        tmp.cleanup()
        _wipe_probes()


def test_items_never_leak_credentials():
    ds_id, tmp = _mk_sqlite_ds()
    try:
        items = _client().get("/api/v1/investigation/datasources").json()["items"]
        mine = [i for i in items if i["id"] == ds_id][0]
        for leaked in ("host", "port", "user", "pass", "db_name"):
            assert leaked not in mine, f"读面漏出了 {leaked}（凭据面在超管）"
    finally:
        from octoever.utils.datasource_store import get_datasource_store

        get_datasource_store().delete(T, ds_id)
        tmp.cleanup()


def test_tables_ok_for_real_datasource_and_scope_is_honest():
    ds_id, tmp = _mk_sqlite_ds()
    try:
        body = _client().get(
            f"/api/v1/investigation/datasources/{ds_id}/tables").json()
        assert body["status"] == "ok", body
        names = {t["name"] for t in body["tables"]}
        assert {"cases", "phones"} <= names
        assert body["total"] == 2 and body["outside"] == 0
        assert all(t["in_scope"] for t in body["tables"]), "无表白名单 ⇒ 全部在范围内"
        assert all("columns" in t and t["columns"] >= 2 for t in body["tables"])
    finally:
        from octoever.utils.datasource_store import get_datasource_store

        get_datasource_store().delete(T, ds_id)
        tmp.cleanup()


def test_tables_unavailable_when_nl2sql_module_is_off(monkeypatch):
    ds_id, tmp = _mk_sqlite_ds()
    try:
        import octoever.utils.tenant_features as tf

        monkeypatch.setattr(tf, "is_enabled",
                            lambda tenant_id, module: module != "nl2sql")
        body = _client().get(
            f"/api/v1/investigation/datasources/{ds_id}/tables").json()
        assert body["status"] == "unavailable"
        assert "问答模块" in body["reason"], "要说清为什么不可用，⛔ 空列表"
    finally:
        from octoever.utils.datasource_store import get_datasource_store

        get_datasource_store().delete(T, ds_id)
        tmp.cleanup()


def test_tables_unknown_datasource_is_404():
    assert _client().get(
        "/api/v1/investigation/datasources/ds_nope/tables").status_code == 404


def test_tables_connection_error_is_status_error_not_empty_list():
    from octoever.utils.datasource_store import get_datasource_store

    _seed_tenant()
    store = get_datasource_store()
    item = store.create(T, {"name": "inv-test-bad", "db_type": "bogus",
                            "db_name": "x", "host": "127.0.0.1"})
    try:
        body = _client().get(
            f"/api/v1/investigation/datasources/{item['id']}/tables").json()
        assert body["status"] == "error" and body["reason"], (
            "连接失败必须给 status=error + reason，⛔ 画成「0 张表」")
    finally:
        store.delete(T, item["id"])


def test_heartbeat_loop_records_the_probe_stream(monkeypatch):
    """心跳每轮都要落一条探测流水（只写 health ⇒ 可用率永远「—」）。"""
    import octoever.tenant as tenant_mod
    import octoever.utils.datasource_heartbeat as hb
    import octoever.utils.datasource_store as ds_mod

    class _Store:
        def list(self, tenant_id):
            return [{"id": "ds_wire", "name": "接线库", "db_type": "mysql",
                     "db_name": "demo"}]

        def set_health(self, tenant_id, ds_id, health):
            return True

    class _Reg:
        def iter_active(self):
            return [T]

    _wipe_probes()
    monkeypatch.setattr(tenant_mod, "get_tenant_registry", lambda: _Reg())
    monkeypatch.setattr(ds_mod, "get_datasource_store", lambda: _Store())
    monkeypatch.setattr(hb, "probe", lambda item: {
        "ok": True, "checked_at": "2026-11-29T10:00:00+00:00",
        "latency_ms": 7, "error": ""})
    try:
        import asyncio

        from octoever.background import _datasource_heartbeat_once

        asyncio.run(_datasource_heartbeat_once())
        from octoever.utils.inv_probe_store import summaries

        item = summaries(T)["ds_wire"]
        assert item["total_24h"] == 1 and item["ok_24h"] == 1
        assert item["p50_ms"] == 7
    finally:
        _wipe_probes()

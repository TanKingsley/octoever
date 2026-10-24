"""资产台账（批 1）测试 —— 三条护栏 + 接口形状。

对应 `docs/archive/platform-capability-batch1-design.md` §1.6：

- 内省失败 **不改变**台账（⛔ 不许把资产标成 missing）；
- UPSERT **不覆盖人工字段**（description/owner/tags 一个字节都不动）；
- 表消失**只标 missing、不删行**；`deprecated` 不会被内省自动改回来。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.admin.asset_catalog import (
    asset_ref, assets_for_tables, get_asset, list_assets, update_asset, upsert_assets,
)
from octoever.auth.jwt_handler import create_token
from octoever.db.connector import TableInfo
from octoever.main import app
from octoever.models.base import get_meta_session
from octoever.models.core import Tenant
from octoever.utils.datasource_store import get_datasource_store


def _seed_tenant(tenant_id: str = "default") -> None:
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=tenant_id, name=tenant_id, database_url=""))
        session.commit()
    finally:
        session.close()


def _seed_datasource(item: dict, tenant_id: str = "default") -> dict:
    created = get_datasource_store().create(tenant_id, item)
    assert created is not None
    return created


def _tables(*names: str, comment: str = "") -> list[TableInfo]:
    return [TableInfo(name=n, columns=[
        {"name": "id", "type": "INTEGER", "nullable": False, "primary_key": True, "comment": ""},
    ], foreign_keys=[], comment=comment, is_view=False) for n in names]


class TestUpsert:
    def test_creates_then_refreshes_without_duplicates(self):
        _seed_tenant()
        first = upsert_assets("default", "ds1", "x.db", _tables("orders", "users"))
        assert first == {"created": 2, "refreshed": 0, "missing": 0}

        second = upsert_assets("default", "ds1", "x.db", _tables("orders", "users"))
        assert second["created"] == 0 and second["refreshed"] == 2
        assert list_assets("default")["total"] == 2

    def test_manual_fields_are_never_overwritten(self):
        """UPSERT 只刷内省侧；描述/责任人/标签由人维护。"""
        _seed_tenant()
        upsert_assets("default", "ds1", "x.db", _tables("orders"))
        row = list_assets("default")["assets"][0]

        update_asset("default", row["id"], {
            "description": "订单主表", "owner": "数据组", "tags": "核心,交易",
        })
        upsert_assets("default", "ds1", "x.db", _tables("orders", comment="订单"))

        after = get_asset("default", row["id"])
        assert after["description"] == "订单主表"
        assert after["owner"] == "数据组"
        assert after["tags"] == "核心,交易"
        # 显示名原值为空 ⇒ 允许内省补
        assert after["display_name"] == "订单"

    def test_display_name_filled_only_when_empty(self):
        _seed_tenant()
        upsert_assets("default", "ds1", "x.db", _tables("orders", comment="订单"))
        row = list_assets("default")["assets"][0]
        assert row["display_name"] == "订单"

        update_asset("default", row["id"], {"display_name": "交易订单"})
        upsert_assets("default", "ds1", "x.db", _tables("orders", comment="别的注释"))
        assert get_asset("default", row["id"])["display_name"] == "交易订单"

    def test_missing_is_marked_not_deleted(self):
        _seed_tenant()
        upsert_assets("default", "ds1", "x.db", _tables("orders", "users"))
        stat = upsert_assets("default", "ds1", "x.db", _tables("orders"), mark_missing=True)
        assert stat["missing"] == 1

        by_name = {a["table_name"]: a for a in list_assets("default")["assets"]}
        assert set(by_name) == {"orders", "users"}          # 🔴 行没删
        assert by_name["users"]["status"] == "missing"

        # 表又出现 ⇒ 自动恢复
        upsert_assets("default", "ds1", "x.db", _tables("orders", "users"))
        by_name = {a["table_name"]: a for a in list_assets("default")["assets"]}
        assert by_name["users"]["status"] == "active"

    def test_deprecated_is_not_resurrected_by_introspection(self):
        """`deprecated` 是人定的：内省见到这张表也不许自动改回 active。"""
        _seed_tenant()
        upsert_assets("default", "ds1", "x.db", _tables("orders"))
        row = list_assets("default")["assets"][0]
        update_asset("default", row["id"], {"status": "deprecated"})

        upsert_assets("default", "ds1", "x.db", _tables("orders"))
        assert get_asset("default", row["id"])["status"] == "deprecated"

    def test_catalog_path_must_not_mark_missing(self):
        """目录页传的是过滤+截断后的列表 ⇒ 默认 False 时不许把别的表标 missing。"""
        _seed_tenant()
        upsert_assets("default", "ds1", "x.db", _tables("orders", "users"))
        upsert_assets("default", "ds1", "x.db", _tables("orders"))   # mark_missing 默认 False
        statuses = {a["table_name"]: a["status"] for a in list_assets("default")["assets"]}
        assert statuses == {"orders": "active", "users": "active"}

    def test_tenant_isolation(self):
        _seed_tenant("default")
        _seed_tenant("t2")
        upsert_assets("default", "ds1", "x.db", _tables("orders"))
        assert list_assets("t2")["total"] == 0

    def test_ref_format(self):
        assert asset_ref("ds1", "x.db", "orders") == "asset:ds1:x.db.orders"
        assert asset_ref("", "", "orders") == "asset:space:.orders"


class TestUpdateGuards:
    def test_unknown_field_rejected(self):
        _seed_tenant()
        upsert_assets("default", "ds1", "x.db", _tables("orders"))
        row = list_assets("default")["assets"][0]
        with pytest.raises(ValueError, match="不可编辑"):
            update_asset("default", row["id"], {"last_seen_at": "x"})

    def test_invalid_status_rejected(self):
        _seed_tenant()
        upsert_assets("default", "ds1", "x.db", _tables("orders"))
        row = list_assets("default")["assets"][0]
        with pytest.raises(ValueError, match="非法状态"):
            update_asset("default", row["id"], {"status": "deleted"})

    def test_missing_asset_returns_none(self):
        _seed_tenant()
        assert get_asset("default", "nope") is None
        assert update_asset("default", "nope", {"owner": "x"}) is None


class TestCatalogApi:
    @pytest.fixture
    def client(self):
        # 🔴 JWT 路径会校验"用户仍存在"（`middleware/tenant.py`）⇒ 光签 token 不够，
        # 必须在用户库里真的有这行；密钥也要钉死，否则签名与校验两边取的 settings 不同。
        import octoever.config as _config
        _config.settings.jwt_secret = "test-secret-for-asset-tests"
        from octoever.auth.user_store import UserStore

        UserStore().create("admin", "Admin@12345", "default", role="admin")
        token = create_token("admin", "default", "admin")
        return TestClient(app, headers={"Authorization": f"Bearer {token}"})

    @pytest.fixture
    def patch_catalog(self, monkeypatch):
        import octoever.admin.datasource_routes as dr

        state = {"tables": _tables("orders", "users"), "raise": None}

        def _fake_introspect(tenant_id, ds_id, db_name, refresh):
            if state["raise"] is not None:
                raise state["raise"]
            return state["tables"], "2026-10-25 10:00:00"

        monkeypatch.setattr(dr, "_introspect_tables", _fake_introspect)
        monkeypatch.setattr(dr, "collect_refs", lambda tid: {
            "metrics": [], "terms": [], "relations": [], "favorites": [], "fewshot": [],
        })
        return state

    def _url(self, ds_id: str) -> str:
        return f"/api/v1/admin/datasources/{ds_id}/catalog"

    def test_catalog_populates_ledger_and_returns_asset(self, client, patch_catalog):
        _seed_tenant()
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": "x.db"})

        body = client.get(self._url(ds["id"]), params={"db_name": "x.db"}).json()
        assets = {t["name"]: t["asset"] for t in body["tables"]}
        # 单库类型（sqlite）在台账/响应里的 db_name 恒为空串 —— 与目录页 `db_name` 字段一致
        assert assets["orders"] is not None
        assert assets["orders"]["ref"] == f"asset:{ds['id']}:.orders"
        assert assets["orders"]["db_name"] == ""
        assert list_assets("default")["total"] == 2

        # 再开一次：不产生重复行
        client.get(self._url(ds["id"]), params={"db_name": "x.db"})
        assert list_assets("default")["total"] == 2

        # 🔴 同步端点必须落进**同一批**行（两条写入路径共用 db 口径），⛔ 不是再建两行
        client.post("/api/v1/admin/catalog/sync", json={"datasource_id": ds["id"]})
        assert list_assets("default")["total"] == 2

    def test_introspection_failure_leaves_ledger_untouched(self, client, patch_catalog):
        _seed_tenant()
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": "x.db"})
        client.get(self._url(ds["id"]), params={"db_name": "x.db"})
        before = list_assets("default")

        patch_catalog["raise"] = RuntimeError("connection refused")
        r = client.get(self._url(ds["id"]), params={"db_name": "x.db"})
        assert r.status_code == 400

        after = list_assets("default")
        assert after["total"] == before["total"]
        assert [a["status"] for a in after["assets"]] == [a["status"] for a in before["assets"]]

    def test_put_get_roundtrip(self, client, patch_catalog):
        _seed_tenant()
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": "x.db"})
        client.get(self._url(ds["id"]), params={"db_name": "x.db"})
        asset_id = list_assets("default")["assets"][0]["id"]

        r = client.put(f"/api/v1/admin/catalog/assets/{asset_id}",
                       json={"owner": "数据组", "description": "主表"})
        assert r.status_code == 200, r.text
        assert r.json()["owner"] == "数据组"

        got = client.get(f"/api/v1/admin/catalog/assets/{asset_id}").json()
        assert got["owner"] == "数据组" and got["description"] == "主表"

    def test_put_rejects_unknown_field(self, client):
        _seed_tenant()
        r = client.put("/api/v1/admin/catalog/assets/nope", json={"table_name": "x"})
        assert r.status_code == 400

    def test_sync_marks_missing_and_reports_per_source(self, client, patch_catalog):
        _seed_tenant()
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": "x.db"})
        client.get(self._url(ds["id"]), params={"db_name": "x.db"})

        patch_catalog["tables"] = _tables("orders")            # users 消失
        body = client.post("/api/v1/admin/catalog/sync",
                           json={"datasource_id": ds["id"]}).json()
        assert body["results"][0]["ok"] is True and body["results"][0]["missing"] == 1

        statuses = {a["table_name"]: a["status"] for a in list_assets("default")["assets"]}
        assert statuses["users"] == "missing" and statuses["orders"] == "active"

    def test_sync_skips_instance_level_datasource(self, client, patch_catalog):
        _seed_tenant()
        ds = _seed_datasource({"name": "M", "db_type": "mysql", "host": "h",
                               "port": "3306", "user": "u", "pass": "p"})
        body = client.post("/api/v1/admin/catalog/sync",
                           json={"datasource_id": ds["id"]}).json()
        assert body["results"] == []
        assert body["skipped"][0]["datasource_id"] == ds["id"]

    def test_sync_single_source_failure_is_isolated(self, client, patch_catalog):
        _seed_tenant()
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": "x.db"})
        patch_catalog["raise"] = RuntimeError("boom")
        r = client.post("/api/v1/admin/catalog/sync", json={"datasource_id": ds["id"]})
        assert r.status_code == 200                     # 整体不 500
        assert r.json()["results"][0]["ok"] is False
        assert "boom" in r.json()["results"][0]["error"]

"""数据地图（P1b）测试 —— 接口形状、白名单、引用边界匹配、失败=未知。

红线对应 `docs/archive/data-governance-product-design.md` §7.4：
- 表范围之外不出现；
- 引用用标识符边界（`orders` ⛔ 命中 `orders_archive`）；
- 引用失败 = `None`（界面「—」），⛔ 不是 0。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.admin.datasource_catalog import (
    _collect, collect_refs, is_crawl_landing, refs_for_table, sql_identifiers,
)
from octoever.db.connector import TableInfo
from octoever.main import app
from octoever.utils.datasource_store import get_datasource_store


def _seed_tenant(tenant_id: str = "default") -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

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


def _tables(*names: str) -> list[TableInfo]:
    return [TableInfo(name=n, columns=[
        {"name": "id", "type": "INTEGER", "nullable": False, "primary_key": True, "comment": ""},
        {"name": "phone", "type": "VARCHAR(20)", "nullable": True, "primary_key": False, "comment": "电话"},
    ], foreign_keys=[], comment="", is_view=False) for n in names]


# ---- 纯函数：标识符边界 / 引用聚合 / 落地表标注 ----

class TestIdentifierBoundary:
    def test_does_not_match_prefix(self):
        """orders ⛔ 命中 orders_archive（子串包含会制造假引用）。"""
        idents = sql_identifiers("SELECT * FROM orders_archive")
        assert "orders_archive" in idents
        assert "orders" not in idents

    def test_qualified_and_quoted(self):
        idents = sql_identifiers("SELECT * FROM `db`.`orders` o JOIN users u ON 1=1")
        assert {"db", "orders", "users"} <= idents

    def test_relation_column_splits_table(self):
        idents = sql_identifiers("orders.user_id")
        assert {"orders", "user_id"} <= idents

    def test_empty(self):
        assert sql_identifiers("") == set()

    def test_chinese_column_names_are_extracted(self):
        """🔴 中文列名必须能被抠出来 —— 否则中文库上的**影响面恒为空集**。

        空集在界面上长得像"没人引用"，而"删列/停用前先看影响面"的整个决策就建在这个数上。
        同 `utils/column_acl.py` 的标识符词法，两处必须一起收汉字。
        """
        idents = sql_identifiers("SELECT SUM(发生时间) FROM accidents WHERE 辖区='城区'")
        assert {"发生时间", "辖区"} <= idents
        # 引号形式本来就是逐字收，不该因为放开裸标识符而退化
        assert "发生时间" in sql_identifiers("SELECT `发生时间` FROM accidents")
        # 边界仍是标识符粒度：中文列名的**前缀**不能被算成一次命中
        assert "辖区" not in sql_identifiers("SELECT * FROM accidents_辖区")


class TestRefsForTable:
    def test_boundary_and_total(self):
        refs = {
            "metrics": [("毛利率", {"orders"}), ("归档指标", {"orders_archive"})],
            "terms": [("大单", {"orders"})],
            "relations": [("orders.user_id → users.id", {"orders", "users"})],
            "favorites": [("我的订单", {"orders"})],
            "fewshot": [("查订单", {"orders"})],
        }
        out = refs_for_table("orders", "", refs)
        assert out["metrics"] == ["毛利率"] and out["metrics_total"] == 1
        assert out["terms_total"] == 1
        assert out["relations_total"] == 1
        assert out["favorites_total"] == 1 and out["fewshot_total"] == 1

    def test_capped_names_but_full_total(self):
        refs = {"metrics": [(f"m{i}", {"orders"}) for i in range(5)],
                "terms": [], "relations": [], "favorites": [], "fewshot": []}
        out = refs_for_table("orders", "", refs)
        assert len(out["metrics"]) == 3 and out["metrics_total"] == 5

    def test_failure_is_none_not_zero(self):
        """来源失败 ⇒ None（「—」），⛔ 不是 0（「没人用」）。"""
        refs = {k: None for k in ("metrics", "terms", "relations", "favorites", "fewshot")}
        out = refs_for_table("orders", "", refs)
        for key in ("metrics", "terms", "relations", "favorites", "fewshot"):
            assert out[key] is None
            assert out[f"{key}_total"] is None

    def test_sql_metric_refs_come_from_sql_text(self, monkeypatch):
        """SQL 型指标（`source_kind="sql"`）的口径在 `sql_text` 里，`expr` 恒空。

        只看 `expr` / `default_table` ⇒ 这条指标在数据地图上显示成「不引用任何表」，
        看着像没有依赖，其实跨了几张 —— 而这张图正是"能不能删列/停表"的唯一依据。
        """
        from types import SimpleNamespace

        from octoever.admin import datasource_catalog as DC

        metric = SimpleNamespace(
            id="m1", name="跨表销售额", expr="", default_table="",
            sql_text="SELECT SUM(o.amount) FROM orders o JOIN users u ON u.id = o.user_id")
        store = SimpleNamespace(metrics=[metric], terms=[], relations=[],
                                ensure_loaded=lambda: None)
        monkeypatch.setattr("octoever.semantic.store.get_semantic_store",
                            lambda t="default": store)
        refs = DC.collect_refs("default")
        assert {"orders", "users"} <= dict(refs["metrics"])["跨表销售额"]

    def test_collect_swallows_single_source(self):
        assert _collect("probe", lambda: 1 / 0) is None


class TestCrawlLanding:
    def test_shape(self):
        assert is_crawl_landing("crawl_def456")
        assert not is_crawl_landing("crawl_landing")   # 回退名，不是自动命名
        assert not is_crawl_landing("crawl_def45600")
        assert not is_crawl_landing("case_info")


# ---- 接口 ----

class TestCatalogRoutes:
    @pytest.fixture
    def admin_token(self):
        import octoever.config as _config
        _config.settings.jwt_secret = "test-secret-for-catalog-tests"
        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore

        UserStore().create("admin", "Admin@12345", "default", role="admin")
        return create_token("admin", "default", "admin")

    @pytest.fixture
    def client(self, admin_token):
        return TestClient(app, headers={"Authorization": f"Bearer {admin_token}"})

    @pytest.fixture
    def patch_catalog(self, monkeypatch):
        """把内省与引用都换成固定数据，接口测试不碰真库。"""
        import octoever.admin.datasource_routes as dr

        state = {"tables": _tables("orders", "users"), "cached_at": "2026-10-23 10:00:00",
                 "refresh": [], "raise": None}

        def _fake_introspect(tenant_id, ds_id, db_name, refresh):
            state["refresh"].append(refresh)
            if state["raise"] is not None:
                raise state["raise"]
            return state["tables"], state["cached_at"]

        monkeypatch.setattr(dr, "_introspect_tables", _fake_introspect)
        monkeypatch.setattr(dr, "collect_refs", lambda tid: {
            "metrics": [("毛利率", {"orders"})],
            "terms": [("大单", {"orders_archive"})],   # 边界：⛔ 不应命中 orders
            "relations": [],
            "favorites": [("我的订单", {"orders"})],
            "fewshot": [],
        })
        return state

    def test_catalog_shape_and_refs(self, client, patch_catalog):
        _seed_tenant()
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": "x.db"})

        r = client.get(f"/api/v1/admin/datasources/{ds['id']}/catalog", params={"db_name": "x.db"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["db_name"] == "x.db"
        assert [t["name"] for t in body["tables"]] == ["orders", "users"]
        assert body["scope_limited"] is False and body["truncated"] is False
        assert body["cached_at"] == "2026-10-23 10:00:00"
        assert body["tables"][0]["column_count"] == 2
        assert body["tables"][0]["columns"][1]["name"] == "phone"
        # 引用边界：terms 里的 orders_archive ⛔ 不能算到 orders 头上
        assert body["refs"]["orders"]["metrics_total"] == 1
        assert body["refs"]["orders"]["terms"] == []
        assert body["refs"]["users"]["metrics_total"] == 0

    def test_scope_whitelist_hides_other_tables(self, client, patch_catalog):
        """表范围之外的表不出现 —— 与问答可见性同一把尺子，⛔ 没有显示全部的后门。"""
        _seed_tenant()
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": "x.db"})
        client.put(f"/api/v1/admin/datasources/{ds['id']}/table-scope",
                   json={"db_name": "x.db", "tables": ["orders"]})

        body = client.get(f"/api/v1/admin/datasources/{ds['id']}/catalog",
                          params={"db_name": "x.db"}).json()
        assert [t["name"] for t in body["tables"]] == ["orders"]
        assert body["scope_limited"] is True and body["scope_size"] == 1

    def test_refresh_penetrates_cache(self, client, patch_catalog):
        _seed_tenant()
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": "x.db"})
        url = f"/api/v1/admin/datasources/{ds['id']}/catalog"

        client.get(url, params={"db_name": "x.db"})
        client.get(url, params={"db_name": "x.db", "refresh": 1})
        assert patch_catalog["refresh"] == [False, True]

    def test_refresh_reports_schema_changes(self, client, patch_catalog, monkeypatch):
        """O-10#5：刷新时把表/列增删报出来；**没有基线 ⇒ null**（⛔ 不谎报「无变化」）。"""
        import octoever.admin.datasource_routes as dr

        _seed_tenant()
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": "x.db"})
        url = f"/api/v1/admin/datasources/{ds['id']}/catalog"

        monkeypatch.setattr(dr, "_cached_tables", lambda *a: None)
        body = client.get(url, params={"db_name": "x.db", "refresh": 1}).json()
        assert body["schema_changes"] is None

        monkeypatch.setattr(dr, "_cached_tables",
                            lambda *a: _tables("orders", "users", "legacy_t"))
        body = client.get(url, params={"db_name": "x.db", "refresh": 1}).json()
        assert body["schema_changes"]["removed_tables"] == ["legacy_t"]
        assert body["schema_changes"]["added_tables"] == []

        # 非刷新请求一律 null（否则界面会把一份旧差集当成「刚刚变化」）
        body = client.get(url, params={"db_name": "x.db"}).json()
        assert body["schema_changes"] is None

    def test_truncated(self, client, patch_catalog, monkeypatch):
        import octoever.admin.datasource_routes as dr

        monkeypatch.setattr(dr, "MAX_TABLES", 1)
        _seed_tenant()
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": "x.db"})
        body = client.get(f"/api/v1/admin/datasources/{ds['id']}/catalog",
                          params={"db_name": "x.db"}).json()
        assert body["truncated"] is True and body["total_tables"] == 2
        assert len(body["tables"]) == 1

    def test_connect_failure_is_error_not_empty(self, client, patch_catalog):
        """连不上 ⇒ 明确报错；⛔ 返回空列表（那会被读成「这个库没有表」）。"""
        patch_catalog["raise"] = RuntimeError("connection refused")
        _seed_tenant()
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": "x.db"})
        r = client.get(f"/api/v1/admin/datasources/{ds['id']}/catalog", params={"db_name": "x.db"})
        assert r.status_code == 400
        assert "connection refused" in r.json()["detail"]

    def test_instance_level_requires_db(self, client, patch_catalog):
        _seed_tenant()
        ds = _seed_datasource({"name": "M", "db_type": "mysql", "host": "h",
                               "port": "3306", "user": "u", "pass": "p"})
        r = client.get(f"/api/v1/admin/datasources/{ds['id']}/catalog")
        assert r.status_code == 400
        assert "db_name" in r.json()["detail"]

    def test_missing_datasource_404(self, client):
        _seed_tenant()
        r = client.get("/api/v1/admin/datasources/ds_nope/catalog", params={"db_name": "x"})
        assert r.status_code == 404

    def test_mask_rules_injected(self, client, patch_catalog, monkeypatch):
        import octoever.utils.data_masking as dm

        class _M:
            def get_config(self):
                return {"orders": {"phone": "手机号"}}

        monkeypatch.setattr(dm, "get_masker", lambda tid: _M())
        _seed_tenant()
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": "x.db"})
        body = client.get(f"/api/v1/admin/datasources/{ds['id']}/catalog",
                          params={"db_name": "x.db"}).json()
        cols = {c["name"]: c for c in body["tables"][0]["columns"]}
        assert cols["phone"]["mask"] == "手机号"
        assert cols["id"]["mask"] == ""

    def test_real_sqlite_introspection_and_refresh(self, client, tmp_path):
        """真内省：`cached_at` 有值；TTL 内看不到新建表，`refresh=1` 才看得到。"""
        from sqlalchemy import create_engine, text

        db_path = str(tmp_path / "biz.db")
        eng = create_engine(f"sqlite:///{db_path}")
        with eng.connect() as conn:
            conn.execute(text("CREATE TABLE orders (id INTEGER PRIMARY KEY, phone TEXT)"))
            conn.commit()

        _seed_tenant()
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": db_path})
        url = f"/api/v1/admin/datasources/{ds['id']}/catalog"

        body = client.get(url, params={"db_name": db_path}).json()
        assert [t["name"] for t in body["tables"]] == ["orders"]
        assert body["cached_at"], "内省后必须带墙钟时间"
        assert body["tables"][0]["columns"][1]["name"] == "phone"

        # 连接器缓存 TTL 内新建的表不可见（内省真实走缓存）
        with eng.connect() as conn:
            conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
            conn.commit()
        assert [t["name"] for t in client.get(url, params={"db_name": db_path}).json()["tables"]] == ["orders"]

        # 刷新穿透缓存
        assert [t["name"] for t in client.get(url, params={"db_name": db_path, "refresh": 1}).json()["tables"]] == \
            ["orders", "users"]

    def test_levels_injected_and_unrated_is_empty(self, client, patch_catalog, monkeypatch):
        """分级跟着列走；没配的列必须是空串（未分级），⛔ 不是 public。"""
        import octoever.utils.data_levels as dl

        class _L:
            def get_levels(self):
                return {"orders": {"phone": "sensitive"}}

        monkeypatch.setattr(dl, "get_levels_store", lambda tid: _L())
        _seed_tenant()
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": "x.db"})
        body = client.get(f"/api/v1/admin/datasources/{ds['id']}/catalog",
                          params={"db_name": "x.db"}).json()
        cols = {c["name"]: c for c in body["tables"][0]["columns"]}
        assert cols["phone"]["level"] == "sensitive"
        assert cols["id"]["level"] == ""

    def test_other_tenant_datasource_404(self, client, patch_catalog):
        """空间隔离（§7.7）：登录在 default 的管理员，拿不到 other 空间的数据源。"""
        _seed_tenant("default")
        _seed_tenant("other")
        ds = _seed_datasource({"name": "S", "db_type": "sqlite", "db_name": "x.db"},
                              tenant_id="other")
        r = client.get(f"/api/v1/admin/datasources/{ds['id']}/catalog", params={"db_name": "x.db"})
        assert r.status_code == 404

    def test_requires_admin(self):
        c = TestClient(app)
        assert c.get("/api/v1/admin/datasources/ds_x/catalog", params={"db_name": "x"}).status_code in (401, 403)


# ---- 真 store：四类引用逐类命中 ----

class TestCollectRefsRealStores:
    @pytest.fixture(autouse=True)
    def _reset_fewshot_cache(self):
        """few-shot store 是 lru_cache 单例 —— 不清会跨用例串数据。"""
        import octoever.api.deps as deps

        deps._get_fewshot_store_cached.cache_clear()
        yield
        deps._get_fewshot_store_cached.cache_clear()

    def test_four_sources_hit(self, monkeypatch):
        """指标/术语/关联/收藏/语料各自命中，且 `orders` ⛔ 不算到 `orders_archive` 头上。

        ⚠️ 这条用例的存在理由：`collect_refs` 对单个来源是 **fail-soft**（失败 → None），
        导入路径写错也会被吞成「—」。只有喂真 store 才拿得住。
        """
        import octoever.semantic.store as ss
        import octoever.utils.favorites_store as fs

        monkeypatch.setattr(ss, "_stores", {})
        monkeypatch.setattr(fs, "_stores", {})

        sem = ss.get_semantic_store("default")
        sem.add_term("大单", sql_fragment="orders.amount > 1000")
        sem.add_metric("订单数", expr="COUNT(*)", default_table="orders")
        sem.add_metric("归档数", expr="COUNT(*)", default_table="orders_archive")
        sem.add_relation(from_col="orders.user_id", to_col="users.id")

        fs.get_favorites_store("default").add("我的订单", "查订单", "SELECT * FROM orders")

        from octoever.api.deps import get_fewshot_store
        from octoever.fewshot.store import FewShotExample

        fs_store = get_fewshot_store("default")
        fs_store.add(FewShotExample(id="fs1", question="查用户", sql="SELECT * FROM users"))
        fs_store.save()

        refs = collect_refs("default")
        assert refs["metrics"] is not None and refs["favorites"] is not None, \
            "来源导入失败会被 fail-soft 吞成 None —— 界面全成「—」"
        assert [n for n, _ in refs["metrics"]] == ["订单数", "归档数"]

        out = refs_for_table("orders", "", refs)
        assert out["metrics"] == ["订单数"] and out["metrics_total"] == 1
        assert out["terms_total"] == 1
        assert out["relations_total"] == 1
        assert out["favorites_total"] == 1
        assert out["fewshot_total"] == 0

        users = refs_for_table("users", "", refs)
        assert users["relations_total"] == 1
        assert users["fewshot_total"] == 1
        assert users["metrics_total"] == 0


MUTATIONS = [
    ("DC1 标识符词法退回 ASCII-only（中文列抠不出 ⇒ 影响面空集）",
     "src/octoever/admin/datasource_catalog.py",
     r'_BARE_RE = re.compile(r"[A-Za-z_一-鿿][A-Za-z0-9_$一-鿿]*")',
     r'_BARE_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")',
     "tests/test_datasource_catalog.py::TestIdentifierBoundary::test_chinese_column_names_are_extracted"),
]

"""
数据源管理测试 —— 存储层 CRUD、URL 解析、collection 隔离、管理 API。
"""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.utils.datasource_store import (
    DatasourceStore, compose_db_url, get_datasource_store, to_public,
)
from octoever.db import tenant_connector
from octoever.db.tenant_connector import resolve_datasource_url


# ---- 工具 ----

def _seed_tenant(tenant_id: str = "default", database_url: str = "") -> None:
    """向 meta 库（conftest 已隔离为临时 SQLite）写入一个 Tenant 行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(
            tenant_id=tenant_id,
            name=tenant_id,
            database_url=database_url,
        ))
        session.commit()
    finally:
        session.close()


def _seed_datasource(tenant_id: str, item: dict) -> dict:
    """向 meta 库写入数据源，返回带 id 的完整 item。"""
    created = get_datasource_store().create(tenant_id, item)
    assert created is not None
    return created


# ---- compose_db_url / to_public ----

class TestComposeDbUrl:
    def test_sqlite(self):
        assert compose_db_url({"db_type": "sqlite", "db_name": "data/dev.db"}) == "sqlite:///data/dev.db"

    def test_mysql(self):
        url = compose_db_url({"db_type": "mysql", "host": "127.0.0.1", "port": "3306",
                              "user": "root", "pass": "pwd", "db_name": "mydb"})
        assert url == "mysql+pymysql://root:pwd@127.0.0.1:3306/mydb"

    def test_postgresql(self):
        url = compose_db_url({"db_type": "postgresql", "host": "localhost", "port": "5432",
                              "user": "pg", "pass": "pw", "db_name": "pgdb"})
        assert url == "postgresql+psycopg2://pg:pw@localhost:5432/pgdb"

    def test_no_password(self):
        # 无密码时 auth 段仍带冒号（SQLAlchemy 解析合法）
        url = compose_db_url({"db_type": "mysql", "host": "h", "port": "3306",
                              "user": "u", "pass": "", "db_name": "db"})
        assert url == "mysql+pymysql://u:@h:3306/db"

    def test_to_public_masks_password(self):
        item = {"id": "ds_x", "name": "n", "db_type": "mysql", "pass": "secret"}
        pub = to_public(item)
        assert "pass" not in pub
        assert pub["has_password"] is True
        assert to_public({**item, "pass": ""})["has_password"] is False


# ---- DatasourceStore CRUD（meta 库） ----

class TestDatasourceStore:
    def test_crud_roundtrip(self):
        _seed_tenant("default")
        store = get_datasource_store()

        # 初始为空
        assert store.list("default") == []

        # 创建
        created = store.create("default", {"name": "PG 测试", "db_type": "postgresql",
                                           "host": "localhost", "port": "5432",
                                           "user": "pg", "pass": "pw", "db_name": "octoever_pg_test"})
        assert created and created["id"].startswith("ds_")
        assert created["name"] == "PG 测试"

        # 列表 / 获取
        assert len(store.list("default")) == 1
        assert store.get("default", created["id"])["db_type"] == "postgresql"

        # 更新（pass 为空 = 保留原密码）
        updated = store.update("default", created["id"], {"name": "PG 改名", "pass": ""})
        assert updated["name"] == "PG 改名"
        assert updated["pass"] == "pw"
        updated2 = store.update("default", created["id"], {"pass": "newpw"})
        assert updated2["pass"] == "newpw"

        # 删除
        assert store.delete("default", created["id"]) is True
        assert store.get("default", created["id"]) is None
        assert store.delete("default", created["id"]) is False  # 已不存在

    def test_update_persists(self):
        """更新（改名/改字段）必须真正落库，而非只改内存返回对象。"""
        _seed_tenant("default")
        store = get_datasource_store()
        ds = store.create("default", {"name": "S", "db_type": "mysql", "host": "h",
                                      "port": "3306", "user": "u", "pass": "p", "db_name": "mydb"})
        store.update("default", ds["id"], {"name": "改名"})
        # 从持久层重读必须看到新名字
        assert store.get("default", ds["id"])["name"] == "改名"

    def test_create_requires_tenant(self):
        # 无 Tenant 行 → create 返回 None
        assert get_datasource_store().create("ghost", {"name": "x", "db_type": "mysql"}) is None

    def test_update_unknown(self):
        _seed_tenant("default")
        assert get_datasource_store().update("default", "ds_nope", {"name": "x"}) is None
        assert get_datasource_store().delete("default", "ds_nope") is False


# ---- 业务表白名单（table_scope） ----

class TestTableScopeStore:
    def _seed_ds(self, tenant_id="default", db_name="mydb") -> dict:
        _seed_tenant(tenant_id)
        return _seed_datasource(tenant_id, {"name": "S", "db_type": "mysql", "host": "h",
                                            "port": "3306", "user": "u", "pass": "p",
                                            "db_name": db_name})

    def test_set_get_roundtrip(self):
        ds = self._seed_ds()
        store = get_datasource_store()
        assert store.get_table_scope("default", ds["id"], "mydb") is None  # 未配置 = 全部表

        store.set_table_scope("default", ds["id"], "mydb", ["case_info", "case_victim"])
        assert store.get_table_scope("default", ds["id"], "mydb") == {"case_info", "case_victim"}

        # item 上透传 table_scope（前端徽标用）
        item = store.get("default", ds["id"])
        assert item["table_scope"] == {"mydb": ["case_info", "case_victim"]}
        assert to_public(item)["table_scope"] == {"mydb": ["case_info", "case_victim"]}

    def test_overwrite(self):
        ds = self._seed_ds()
        store = get_datasource_store()
        store.set_table_scope("default", ds["id"], "mydb", ["a"])
        store.set_table_scope("default", ds["id"], "mydb", ["b", "c"])
        assert store.get_table_scope("default", ds["id"], "mydb") == {"b", "c"}

    def test_empty_list_clears(self):
        ds = self._seed_ds()
        store = get_datasource_store()
        store.set_table_scope("default", ds["id"], "mydb", ["a"])
        store.set_table_scope("default", ds["id"], "mydb", [])  # 空 = 全部表
        assert store.get_table_scope("default", ds["id"], "mydb") is None
        assert "table_scope" not in store.get("default", ds["id"])  # 不留空 dict

    def test_cleanup_strips_invalid(self):
        ds = self._seed_ds()
        store = get_datasource_store()
        store.set_table_scope("default", ds["id"], "mydb", ["a", "  ", None, "b", "c "])
        assert store.get_table_scope("default", ds["id"], "mydb") == {"a", "b", "c"}

    def test_instance_level_per_db_scope(self):
        """实例级数据源（db_name 空）：各库范围独立。"""
        ds = self._seed_ds(db_name="")
        store = get_datasource_store()
        store.set_table_scope("default", ds["id"], "anti_fraud", ["case_info"])
        store.set_table_scope("default", ds["id"], "crawler", ["doc"])
        assert store.get_table_scope("default", ds["id"], "anti_fraud") == {"case_info"}
        assert store.get_table_scope("default", ds["id"], "crawler") == {"doc"}
        assert store.get_table_scope("default", ds["id"], "other") is None  # 未配置库 = 全部表

    def test_fallback_to_item_db_name(self):
        """单库数据源：查询 db_name 与 item.db_name 不一致时兜底 item.db_name 的配置。"""
        ds = self._seed_ds(db_name="mydb")
        store = get_datasource_store()
        store.set_table_scope("default", ds["id"], "mydb", ["case_info"])
        assert store.get_table_scope("default", ds["id"], None) == {"case_info"}
        assert store.get_table_scope("default", ds["id"], "") == {"case_info"}
        assert store.get_table_scope("default", ds["id"], "other") is None

    def test_missing_ds_returns_none(self):
        store = get_datasource_store()
        assert store.get_table_scope("default", "ds_ghost", "mydb") is None
        assert store.set_table_scope("default", "ds_ghost", "mydb", ["a"]) is None

    def test_multiple_dbs_cleanup_removes_key(self):
        ds = self._seed_ds(db_name="")
        store = get_datasource_store()
        store.set_table_scope("default", ds["id"], "db1", ["a"])
        store.set_table_scope("default", ds["id"], "db2", ["b"])
        store.set_table_scope("default", ds["id"], "db1", [])  # 清掉 db1
        assert store.get("default", ds["id"])["table_scope"] == {"db2": ["b"]}
        store.set_table_scope("default", ds["id"], "db2", [])
        assert "table_scope" not in store.get("default", ds["id"])


# ---- 多库选择（db_selection，实例级数据源持久化的参与问答库列表） ----

class TestDbSelectionStore:
    def _seed_ds(self, tenant_id="default", db_name="") -> dict:
        _seed_tenant(tenant_id)
        return _seed_datasource(tenant_id, {"name": "M", "db_type": "mysql", "host": "h",
                                            "port": "3306", "user": "u", "pass": "p",
                                            "db_name": db_name})

    def test_set_get_roundtrip(self):
        ds = self._seed_ds()
        store = get_datasource_store()
        assert store.get_db_selection("default", ds["id"]) == []  # 未配置 = 空

        store.set_db_selection("default", ds["id"], ["crawler", "anti_fraud"])
        assert store.get_db_selection("default", ds["id"]) == ["anti_fraud", "crawler"]  # 排序
        # item + to_public 透传（前端初始化选中集用）
        item = store.get("default", ds["id"])
        assert item["db_selection"] == ["anti_fraud", "crawler"]
        assert to_public(item)["db_selection"] == ["anti_fraud", "crawler"]

    def test_overwrite(self):
        ds = self._seed_ds()
        store = get_datasource_store()
        store.set_db_selection("default", ds["id"], ["a", "b"])
        store.set_db_selection("default", ds["id"], ["b", "c"])
        assert store.get_db_selection("default", ds["id"]) == ["b", "c"]

    def test_empty_list_clears_key(self):
        ds = self._seed_ds()
        store = get_datasource_store()
        store.set_db_selection("default", ds["id"], ["a", "b"])
        store.set_db_selection("default", ds["id"], [])  # 空 = 清掉（不预选）
        assert store.get_db_selection("default", ds["id"]) == []
        assert "db_selection" not in store.get("default", ds["id"])

    def test_cleanup_strips_invalid(self):
        ds = self._seed_ds()
        store = get_datasource_store()
        store.set_db_selection("default", ds["id"], [" a ", "a", "", None, "b", "b"])
        assert store.get_db_selection("default", ds["id"]) == ["a", "b"]

    def test_missing_ds_returns_none(self):
        store = get_datasource_store()
        assert store.get_db_selection("default", "ds_ghost") == []
        assert store.set_db_selection("default", "ds_ghost", ["a"]) is None

    def test_no_tenant_returns_none(self):
        assert get_datasource_store().set_db_selection("ghost", "ds_x", ["a"]) is None


# ---- resolve_datasource_url ----

class TestResolveDatasourceUrl:
    def test_empty_datasource_uses_default(self):
        _seed_tenant("default", database_url="")
        # 无数据源 → 回退默认库解析（与现状一致）
        assert resolve_datasource_url("default", None) == tenant_connector.resolve_tenant_database_url("default")

    def test_with_datasource(self):
        _seed_tenant("default")
        ds = _seed_datasource("default", {"name": "M", "db_type": "mysql", "host": "h",
                                          "port": "3306", "user": "u", "pass": "p", "db_name": "db"})
        assert resolve_datasource_url("default", ds["id"]) == "mysql+pymysql://u:p@h:3306/db"

    def test_unknown_datasource_falls_back(self):
        _seed_tenant("default", database_url="")
        assert resolve_datasource_url("default", "ds_ghost") == tenant_connector.resolve_tenant_database_url("default")

    def test_sqlite_datasource(self):
        _seed_tenant("default")
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "x.db")
            ds = _seed_datasource("default", {"name": "S", "db_type": "sqlite", "db_name": db_path})
            assert resolve_datasource_url("default", ds["id"]) == f"sqlite:///{db_path}"

    def test_db_override(self):
        """db_name 非空 → 覆盖数据源自身库名（实例级数据源 + 库选择器）。"""
        _seed_tenant("default")
        ds = _seed_datasource("default", {"name": "M", "db_type": "mysql", "host": "h",
                                          "port": "3306", "user": "u", "pass": "p", "db_name": "db"})
        assert resolve_datasource_url("default", ds["id"], "mydb") == "mysql+pymysql://u:p@h:3306/mydb"
        # db_name 为空 → 数据源自身库名不变
        assert resolve_datasource_url("default", ds["id"], None) == "mysql+pymysql://u:p@h:3306/db"
        assert resolve_datasource_url("default", ds["id"], "") == "mysql+pymysql://u:p@h:3306/db"


# ---- 连接按数据源隔离 ----

class TestConnectorByDatasource:
    def test_get_connector_uses_datasource_url(self):
        _seed_tenant("default")
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "biz.db")
            sqlite3.connect(db_path).close()
            ds = _seed_datasource("default", {"name": "S", "db_type": "sqlite", "db_name": db_path})
            conn = tenant_connector.get_connector("default", ds["id"])
            url = conn.engine.url.render_as_string(hide_password=False)
            assert f"sqlite:///{db_path}" in url

    def test_dispose_tenant_connections_clears_only_that_tenant(self):
        _seed_tenant("default")
        with tempfile.TemporaryDirectory() as tmp:
            ds = _seed_datasource("default", {"name": "S", "db_type": "sqlite", "db_name": str(Path(tmp) / "a.db")})
            tenant_connector.get_connector("default", ds["id"])
            tenant_connector.get_connector("default")
            key_ds = f"default\0{ds['id']}\0"
            assert any(k.startswith(key_ds) for k in tenant_connector._connectors)
            tenant_connector.dispose_tenant_connections("default")
            assert not any(k.startswith(key_ds) for k in tenant_connector._connectors)

    def test_get_connector_db_override_isolated(self):
        """db_name 不同 → 连接按 URL（含库）隔离，互不串库。"""
        _seed_tenant("default")
        with tempfile.TemporaryDirectory() as tmp:
            base = str(Path(tmp) / "base.db")
            alt = str(Path(tmp) / "alt.db")
            for p in (base, alt):
                sqlite3.connect(p).close()
            ds = _seed_datasource("default", {"name": "S", "db_type": "sqlite", "db_name": base})
            c_default = tenant_connector.get_connector("default", ds["id"])
            c_alt = tenant_connector.get_connector("default", ds["id"], alt)
            u_default = c_default.engine.url.render_as_string(hide_password=False)
            u_alt = c_alt.engine.url.render_as_string(hide_password=False)
            assert base in u_default and alt in u_alt
            assert u_default != u_alt
            assert c_default is not c_alt
            assert len(tenant_connector._connectors) >= 2


# ---- Chroma collection 隔离 ----

class TestCollectionIsolation:
    def test_schema_retriever_collection_per_datasource(self, mock_embedding_provider, tmp_path):
        from octoever.schema.retriever import SchemaRetriever
        r1 = SchemaRetriever(provider=mock_embedding_provider, tenant_id="t1", persist_dir=str(tmp_path))
        r2 = SchemaRetriever(provider=mock_embedding_provider, tenant_id="t1", datasource_id="ds_a", persist_dir=str(tmp_path))
        r3 = SchemaRetriever(provider=mock_embedding_provider, tenant_id="t1", datasource_id="ds_b", persist_dir=str(tmp_path))
        assert r1._collection_name == "t1_default_default_table_schemas"
        assert r2._collection_name == "t1_ds_a_default_table_schemas"
        assert r3._collection_name == "t1_ds_b_default_table_schemas"
        assert len({r1._collection_name, r2._collection_name, r3._collection_name}) == 3

    def test_semantic_cache_collection_per_datasource(self, mock_embedding_provider, tmp_path):
        from octoever.cache.semantic_cache import SemanticCache
        c1 = SemanticCache(provider=mock_embedding_provider, tenant_id="t1", persist_dir=str(tmp_path))
        c2 = SemanticCache(provider=mock_embedding_provider, tenant_id="t1", datasource_id="ds_a", persist_dir=str(tmp_path))
        assert c1._collection_name == "t1_default_default_sql_cache"
        assert c2._collection_name == "t1_ds_a_default_sql_cache"

    def test_schema_retriever_collection_includes_db(self, mock_embedding_provider, tmp_path):
        """collection 名并入 db_name 维度：同一数据源不同库 → 不同集合。"""
        from octoever.schema.retriever import SchemaRetriever
        r1 = SchemaRetriever(provider=mock_embedding_provider, tenant_id="t1", datasource_id="ds_a",
                             db_name="mydb", persist_dir=str(tmp_path))
        r2 = SchemaRetriever(provider=mock_embedding_provider, tenant_id="t1", datasource_id="ds_a",
                             persist_dir=str(tmp_path))
        assert r1._collection_name == "t1_ds_a_mydb_table_schemas"
        assert r2._collection_name == "t1_ds_a_default_table_schemas"

    def test_semantic_cache_collection_includes_db(self, mock_embedding_provider, tmp_path):
        from octoever.cache.semantic_cache import SemanticCache
        c = SemanticCache(provider=mock_embedding_provider, tenant_id="t1", datasource_id="ds_a",
                          db_name="mydb", persist_dir=str(tmp_path))
        assert c._collection_name == "t1_ds_a_mydb_sql_cache"

    def test_deps_retriever_and_cache_isolated(self, monkeypatch):
        """deps 层按 (tenant, datasource) 缓存：不同 ds 得到不同实例，ds 透传正确。

        用桩替换真实 SchemaRetriever/SemanticCache/get_embedding_provider，
        避免测试加载真实 embedding 模型或触碰真实 ChromaDB。
        """
        from octoever.api import deps

        class _StubRetriever:
            def __init__(self, provider=None, tenant_id="default", datasource_id="", **kw):
                self.provider = provider
                self.tenant_id = tenant_id
                self.datasource_id = datasource_id
                self._collection_name = f"{tenant_id}_{datasource_id or 'default'}_table_schemas"

        class _StubCache:
            def __init__(self, provider=None, tenant_id="default", datasource_id="", **kw):
                self.tenant_id = tenant_id
                self.datasource_id = datasource_id
                self._collection_name = f"{tenant_id}_{datasource_id or 'default'}_sql_cache"

        monkeypatch.setattr(deps, "SchemaRetriever", _StubRetriever)
        monkeypatch.setattr(deps, "SemanticCache", _StubCache)
        monkeypatch.setattr(deps, "get_embedding_provider", lambda: object())

        deps._clear_tenant_caches()
        try:
            a = deps.get_schema_retriever("t1", "ds_a")
            b = deps.get_schema_retriever("t1", "ds_b")
            c = deps.get_schema_retriever("t1", None)
            assert a is not b and b is not c and a is not c
            assert a.datasource_id == "ds_a" and b.datasource_id == "ds_b"
            assert c.datasource_id == ""
            assert a._collection_name == "t1_ds_a_table_schemas"

            ca = deps.get_cache("t1", "ds_a")
            cb = deps.get_cache("t1", "ds_b")
            assert ca is not cb
            assert ca._collection_name == "t1_ds_a_sql_cache"
        finally:
            deps._clear_tenant_caches()


# ---- 管理 API ----

class TestDatasourceRoutes:
    @pytest.fixture
    def admin_token(self):
        import octoever.config as _config
        _config.settings.jwt_secret = "test-secret-for-ds-tests"
        from octoever.auth.user_store import UserStore
        UserStore().create("admin", "Admin@12345", "default", role="admin")
        from octoever.auth.jwt_handler import create_token
        return create_token("admin", "default", "admin")

    @pytest.fixture
    def client(self, admin_token):
        return TestClient(app, headers={"Authorization": f"Bearer {admin_token}"})

    def test_crud(self, client):
        _seed_tenant("default")

        # 初始为空
        r = client.get("/api/v1/admin/datasources")
        assert r.status_code == 200
        assert r.json() == []

        # 新增（密码不回显）
        r = client.post("/api/v1/admin/datasources", json={
            "name": "PG 测试", "db_type": "postgresql", "host": "localhost",
            "port": "5432", "user": "pg", "pass": "secret", "db_name": "pgdb",
        })
        assert r.status_code == 200, r.text
        ds = r.json()
        assert "pass" not in ds and ds["has_password"] is True
        ds_id = ds["id"]

        # 列表
        assert len(client.get("/api/v1/admin/datasources").json()) == 1

        # 更新（不带 pass = 保留）
        r = client.put(f"/api/v1/admin/datasources/{ds_id}", json={"name": "PG 改名"})
        assert r.status_code == 200 and r.json()["name"] == "PG 改名"

        # 删除
        assert client.delete(f"/api/v1/admin/datasources/{ds_id}").json()["status"] == "deleted"
        assert client.get("/api/v1/admin/datasources").json() == []

    def test_list_marks_generated_datasource(self, client):
        """生成库的数据源本体带 `is_generated`：crawl 落库下拉据此避重复（哨兵已占一格）。"""
        from octoever.utils.generated_data import GENERATED_DS_NAME

        _seed_tenant("default")
        _seed_datasource("default", {"name": "普通库", "db_type": "sqlite", "db_name": "/tmp/a.db"})
        _seed_datasource("default", {"name": GENERATED_DS_NAME, "db_type": "sqlite", "db_name": "/tmp/g.db"})

        items = client.get("/api/v1/admin/datasources").json()
        flags = {it["name"]: it.get("is_generated") for it in items}
        assert flags == {"普通库": False, GENERATED_DS_NAME: True}

    def test_list_marks_space_default_datasource(self, client):
        """空间默认库的**自动注册行**带 `is_space_default`：按名字 + 库身份认。

        同库但不同名的用户自建源**不算**（它可能带不同的写权限凭据，藏掉会让人没法选）。
        """
        _seed_tenant("default", database_url="sqlite:////tmp/biz_default.db")
        _seed_datasource("default", {"name": "业务库（空间默认）", "db_type": "sqlite",
                                     "db_name": "/tmp/biz_default.db"})
        _seed_datasource("default", {"name": "同库但自建（可写）", "db_type": "sqlite",
                                     "db_name": "/tmp/biz_default.db"})
        _seed_datasource("default", {"name": "别的库", "db_type": "sqlite", "db_name": "/tmp/other.db"})

        items = client.get("/api/v1/admin/datasources").json()
        flags = {it["name"]: it.get("is_space_default") for it in items}
        assert flags == {"业务库（空间默认）": True, "同库但自建（可写）": False, "别的库": False}

    def test_invalid_db_type_rejected(self, client):
        _seed_tenant("default")
        r = client.post("/api/v1/admin/datasources", json={
            "name": "Bad", "db_type": "nosql", "db_name": "x",
        })
        assert r.status_code == 400

    def test_requires_admin(self):
        c = TestClient(app)
        assert c.get("/api/v1/admin/datasources").status_code in (401, 403)

    def test_schema_endpoint_follows_datasource(self, client):
        """GET /schema?datasource_id=... 解析到数据源库而非空间默认库。"""
        from sqlalchemy import create_engine, text

        _seed_tenant("default")
        with tempfile.TemporaryDirectory() as tmp:
            ds_path = str(Path(tmp) / "ds.db")
            eng = create_engine(f"sqlite:///{ds_path}")
            with eng.connect() as conn:
                conn.execute(text("CREATE TABLE ds_users (id INTEGER, name TEXT)"))
                conn.commit()
            ds = _seed_datasource("default", {"name": "DS", "db_type": "sqlite", "db_name": ds_path})

            r = client.get(f"/api/v1/schema?datasource_id={ds['id']}")
            assert r.status_code == 200, r.text
            names = [t.get("name") for t in r.json().get("tables", [])]
            assert "ds_users" in names

    def test_schema_endpoint_default_db_without_datasource(self, client):
        """不带 datasource_id → 回退空间默认库（现状不变，列表非空即可，不硬编码表）。"""
        _seed_tenant("default")
        r = client.get("/api/v1/schema")
        assert r.status_code == 200

    def test_create_instance_level_datasource(self, client):
        """db_name 留空（实例级数据源）→ 保存成功，不再报「数据库名不能为空」。"""
        _seed_tenant("default")
        r = client.post("/api/v1/admin/datasources", json={
            "name": "MySQL 实例", "db_type": "mysql", "host": "127.0.0.1",
            "port": "3306", "user": "root", "pass": "pw",
        })
        assert r.status_code == 200, r.text
        ds = r.json()
        assert (ds.get("db_name") or "") == ""
        assert ds["has_password"] is True

    def test_list_databases_endpoint(self, client):
        """GET /datasources/{ds}/databases：带库名返回 [db_name]，实例级返回 []，不存在 404。"""
        _seed_tenant("default")
        ds = _seed_datasource("default", {"name": "S", "db_type": "sqlite", "db_name": "/tmp/x.db"})
        r = client.get(f"/api/v1/admin/datasources/{ds['id']}/databases")
        assert r.status_code == 200, r.text
        assert r.json() == {"databases": ["/tmp/x.db"]}

        # mysql 实例级：连接失败/不可达 → 空列表（不阻塞查询控件）
        ds2 = _seed_datasource("default", {"name": "M", "db_type": "mysql", "host": "127.0.0.1",
                                           "port": "9", "user": "u", "pass": "p"})
        r2 = client.get(f"/api/v1/admin/datasources/{ds2['id']}/databases")
        assert r2.status_code == 200, r2.text
        assert r2.json() == {"databases": []}

        # 不存在 → 404
        assert client.get("/api/v1/admin/datasources/ds_nope/databases").status_code == 404

    def test_schema_endpoint_db_override(self, client):
        """/schema?datasource_id=X&db_name=Y → 解析到 Y 库而非 X 自身库。"""
        from sqlalchemy import create_engine, text

        _seed_tenant("default")
        with tempfile.TemporaryDirectory() as tmp:
            base = str(Path(tmp) / "base.db")
            alt = str(Path(tmp) / "alt.db")
            eng = create_engine(f"sqlite:///{base}")
            with eng.connect() as conn:
                conn.execute(text("CREATE TABLE base_t (id INTEGER)"))
                conn.commit()
            eng2 = create_engine(f"sqlite:///{alt}")
            with eng2.connect() as conn:
                conn.execute(text("CREATE TABLE alt_t (id INTEGER)"))
                conn.commit()
            ds = _seed_datasource("default", {"name": "DS", "db_type": "sqlite", "db_name": base})

            # 不带 db_name → 数据源自身库
            r = client.get(f"/api/v1/schema?datasource_id={ds['id']}")
            assert r.status_code == 200, r.text
            assert "base_t" in [t.get("name") for t in r.json().get("tables", [])]

            # 带 db_name → 覆盖到 alt 库
            r2 = client.get(f"/api/v1/schema?datasource_id={ds['id']}&db_name={alt}")
            assert r2.status_code == 200, r2.text
            names2 = [t.get("name") for t in r2.json().get("tables", [])]
            assert "alt_t" in names2 and "base_t" not in names2

    def test_schema_instance_level_no_db_returns_empty(self, client, monkeypatch):
        """实例级数据源（db_name 留空）未选中库 → /schema 返回空而非 500。

        服务器级连接无默认库，连表都列不出来；前端应先引导选库。
        """
        import octoever.api.routes_query as rq
        from octoever.db.connector import TableInfo

        _seed_tenant("default")
        ds = _seed_datasource("default", {"name": "M", "db_type": "mysql", "host": "127.0.0.1",
                                          "port": "9", "user": "u", "pass": "p"})  # db_name 留空 = 实例级
        ds_id = ds["id"]

        class _ProbeConnector:
            def get_all_tables_info(self):
                return [TableInfo(name="probe", columns=[], foreign_keys=[])]

        # 未选库 → 空 schema，不触碰连接
        monkeypatch.setattr(rq, "get_connector",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("未选库不应走到 get_connector")))
        r = client.get(f"/api/v1/schema?datasource_id={ds_id}")
        assert r.status_code == 200, r.text
        assert r.json() == {"tables": [], "ddl": ""}

        # 指定了库名 → 不再短路，走正常连接（实例级 + db_name 覆盖）
        monkeypatch.setattr(rq, "get_connector", lambda *a, **k: _ProbeConnector())
        r2 = client.get(f"/api/v1/schema?datasource_id={ds_id}&db_name=anydb")
        assert r2.status_code == 200, r2.text
        assert [t.get("name") for t in r2.json()["tables"]] == ["probe"]

    def test_schema_index_instance_level_no_db_skips(self, client):
        """实例级数据源未选中库 → /schema/index 直接返回空索引，不尝试连接。"""
        _seed_tenant("default")
        ds = _seed_datasource("default", {"name": "M", "db_type": "mysql", "host": "127.0.0.1",
                                          "port": "9", "user": "u", "pass": "p"})
        ds_id = ds["id"]

        r = client.post(f"/api/v1/schema/index?datasource_id={ds_id}")
        assert r.status_code == 200, r.text
        assert r.json()["indexed_tables"] == 0

    # ---- 业务表白名单（table-scope API）----

    def test_table_scope_put_get(self, client):
        """PUT/GET table-scope：配置、读取、透传、清空（空列表 = 全部表）。"""
        _seed_tenant("default")
        ds = _seed_datasource("default", {"name": "S", "db_type": "mysql", "host": "h",
                                          "port": "3306", "user": "u", "pass": "p", "db_name": "mydb"})
        ds_id = ds["id"]

        # 初始未配置
        r = client.get(f"/api/v1/admin/datasources/{ds_id}/table-scope", params={"db_name": "mydb"})
        assert r.status_code == 200
        assert r.json() == {"db_name": "mydb", "tables": [], "limited": False}

        # 配置
        r = client.put(f"/api/v1/admin/datasources/{ds_id}/table-scope",
                       json={"db_name": "mydb", "tables": ["case_info", "case_victim"]})
        assert r.status_code == 200, r.text
        assert r.json()["tables"] == ["case_info", "case_victim"]

        # 读取回
        r = client.get(f"/api/v1/admin/datasources/{ds_id}/table-scope", params={"db_name": "mydb"})
        assert r.json()["tables"] == ["case_info", "case_victim"]
        assert r.json()["limited"] is True

        # 列表接口透传 table_scope（前端徽标用）
        ds_list = client.get("/api/v1/admin/datasources").json()
        assert ds_list[0]["table_scope"] == {"mydb": ["case_info", "case_victim"]}

        # 清空（空列表 = 全部表）
        r = client.put(f"/api/v1/admin/datasources/{ds_id}/table-scope", json={"db_name": "mydb", "tables": []})
        assert r.json()["tables"] == []
        r = client.get(f"/api/v1/admin/datasources/{ds_id}/table-scope", params={"db_name": "mydb"})
        assert r.json() == {"db_name": "mydb", "tables": [], "limited": False}

    def test_table_scope_rejects_bad_body(self, client):
        _seed_tenant("default")
        ds = _seed_datasource("default", {"name": "S", "db_type": "mysql", "host": "h",
                                          "port": "3306", "user": "u", "pass": "p", "db_name": "mydb"})
        r = client.put(f"/api/v1/admin/datasources/{ds['id']}/table-scope", json={"db_name": "mydb", "tables": "case_info"})
        assert r.status_code == 400

    def test_table_scope_404(self, client):
        assert client.get("/api/v1/admin/datasources/ds_nope/table-scope", params={"db_name": "x"}).status_code == 404
        r = client.put("/api/v1/admin/datasources/ds_nope/table-scope", json={"db_name": "x", "tables": []})
        assert r.status_code == 404

    def test_table_scope_requires_admin(self):
        c = TestClient(app)
        assert c.get("/api/v1/admin/datasources/ds_x/table-scope").status_code in (401, 403)

    def test_table_scope_put_resets_schema_index(self, client, monkeypatch):
        """PUT table-scope 后调用 reset_schema_index（下次查询按新范围重建）。"""
        _seed_tenant("default")
        ds = _seed_datasource("default", {"name": "S", "db_type": "mysql", "host": "h",
                                          "port": "3306", "user": "u", "pass": "p", "db_name": "mydb"})
        import octoever.api.deps as deps_mod
        calls = []
        monkeypatch.setattr(deps_mod, "reset_schema_index", lambda *a, **k: calls.append((a, k)))
        r = client.put(f"/api/v1/admin/datasources/{ds['id']}/table-scope", json={"db_name": "mydb", "tables": ["a"]})
        assert r.status_code == 200
        assert calls, "PUT table-scope 应触发 reset_schema_index"
        assert calls[0][0] == ("default", ds["id"], "mydb")

    # ---- 多库选择（database-selection API）----

    def test_db_selection_put_get(self, client):
        """PUT/GET database-selection：配置、读取、透传、清空。"""
        _seed_tenant("default")
        ds = _seed_datasource("default", {"name": "M", "db_type": "mysql", "host": "h",
                                          "port": "3306", "user": "u", "pass": "p"})
        ds_id = ds["id"]

        # 初始未配置
        r = client.get(f"/api/v1/admin/datasources/{ds_id}/database-selection")
        assert r.status_code == 200
        assert r.json() == {"db_selection": []}

        # 配置两个库（返回排序后的列表）
        r = client.put(f"/api/v1/admin/datasources/{ds_id}/database-selection",
                       json={"db_selection": ["crawler", "anti_fraud"]})
        assert r.status_code == 200, r.text
        assert r.json()["db_selection"] == ["anti_fraud", "crawler"]

        # 读取回
        r = client.get(f"/api/v1/admin/datasources/{ds_id}/database-selection")
        assert r.json()["db_selection"] == ["anti_fraud", "crawler"]

        # 列表接口透传 db_selection（前端初始化选中集用）
        ds_list = client.get("/api/v1/admin/datasources").json()
        assert ds_list[0]["db_selection"] == ["anti_fraud", "crawler"]

        # 清空（空列表 = 不预选）
        r = client.put(f"/api/v1/admin/datasources/{ds_id}/database-selection", json={"db_selection": []})
        assert r.json()["db_selection"] == []
        assert client.get(f"/api/v1/admin/datasources/{ds_id}/database-selection").json() == {"db_selection": []}

    def test_db_selection_rejects_bad_body(self, client):
        _seed_tenant("default")
        ds = _seed_datasource("default", {"name": "M", "db_type": "mysql", "host": "h",
                                          "port": "3306", "user": "u", "pass": "p"})
        r = client.put(f"/api/v1/admin/datasources/{ds['id']}/database-selection",
                       json={"db_selection": "anti_fraud"})
        assert r.status_code == 400
        r2 = client.put(f"/api/v1/admin/datasources/{ds['id']}/database-selection",
                        json={"db_selection": [1, 2]})
        assert r2.status_code == 400

    def test_db_selection_404(self, client):
        assert client.get("/api/v1/admin/datasources/ds_nope/database-selection").status_code == 404
        assert client.put("/api/v1/admin/datasources/ds_nope/database-selection",
                          json={"db_selection": ["a"]}).status_code == 404

    def test_db_selection_requires_admin(self):
        c = TestClient(app)
        assert c.get("/api/v1/admin/datasources/ds_x/database-selection").status_code in (401, 403)

    def test_db_selection_non_mysql_multi_rejected(self, client):
        """非 MySQL 实例级数据源选多个库 → 400（PG 无法跨库；SQLite 无多库）。"""
        _seed_tenant("default")
        ds = _seed_datasource("default", {"name": "PG", "db_type": "postgresql", "host": "h",
                                          "port": "5432", "user": "u", "pass": "p"})
        r = client.put(f"/api/v1/admin/datasources/{ds['id']}/database-selection",
                       json={"db_selection": ["a", "b"]})
        assert r.status_code == 400
        assert "MySQL" in r.json()["detail"]
        # 单库选择对非 MySQL 仍允许（= 普通选库）
        r2 = client.put(f"/api/v1/admin/datasources/{ds['id']}/database-selection",
                        json={"db_selection": ["a"]})
        assert r2.status_code == 200

    def test_db_selection_put_resets_schema_index_for_datasource(self, client, monkeypatch):
        """PUT database-selection 后调用 reset_schema_index_for_datasource（前缀清 m{hash} 键）。"""
        _seed_tenant("default")
        ds = _seed_datasource("default", {"name": "M", "db_type": "mysql", "host": "h",
                                          "port": "3306", "user": "u", "pass": "p"})
        import octoever.api.deps as deps_mod
        calls = []
        monkeypatch.setattr(deps_mod, "reset_schema_index_for_datasource", lambda *a, **k: calls.append((a, k)))
        r = client.put(f"/api/v1/admin/datasources/{ds['id']}/database-selection",
                       json={"db_selection": ["a", "b"]})
        assert r.status_code == 200
        assert calls, "PUT database-selection 应触发 reset_schema_index_for_datasource"
        assert calls[0][0] == ("default", ds["id"])

    def test_schema_filters_by_table_scope(self, client):
        """配置业务表白名单后，/schema 只返回范围内表且 DDL 不含被排除表；ignore_scope=1 返回全部。"""
        from sqlalchemy import create_engine, text
        _seed_tenant("default")
        with tempfile.TemporaryDirectory() as tmp:
            ds_path = str(Path(tmp) / "ds.db")
            eng = create_engine(f"sqlite:///{ds_path}")
            with eng.connect() as conn:
                conn.execute(text("CREATE TABLE case_info (id INTEGER, name TEXT)"))
                conn.execute(text("CREATE TABLE case_victim (id INTEGER)"))
                conn.execute(text("CREATE TABLE internal_log (id INTEGER)"))
                conn.commit()
            ds = _seed_datasource("default", {"name": "DS", "db_type": "sqlite", "db_name": ds_path})
            ds_id = ds["id"]

            # 未配置 → 全部表
            r = client.get(f"/api/v1/schema?datasource_id={ds_id}")
            assert {t.get("name") for t in r.json()["tables"]} == {"case_info", "case_victim", "internal_log"}

            # 配置范围：只留 case_info / case_victim
            r = client.put(f"/api/v1/admin/datasources/{ds_id}/table-scope",
                           json={"db_name": ds_path, "tables": ["case_info", "case_victim"]})
            assert r.status_code == 200, r.text
            r = client.get(f"/api/v1/schema?datasource_id={ds_id}")
            names = {t.get("name") for t in r.json()["tables"]}
            assert names == {"case_info", "case_victim"}
            assert "internal_log" not in names
            assert "internal_log" not in r.json()["ddl"]  # DDL 不含被排除表
            assert "case_info" in r.json()["ddl"]

            # ignore_scope=1 → 返回全部表（表范围弹窗用，便于重新勾选）
            r2 = client.get(f"/api/v1/schema?datasource_id={ds_id}&ignore_scope=1")
            assert {t.get("name") for t in r2.json()["tables"]} == {"case_info", "case_victim", "internal_log"}

    def test_schema_index_manual_respects_scope(self, client, monkeypatch):
        """手动 /schema/index 重建索引时同样按业务表白名单过滤。"""
        from sqlalchemy import create_engine, text
        _seed_tenant("default")
        with tempfile.TemporaryDirectory() as tmp:
            ds_path = str(Path(tmp) / "ds.db")
            eng = create_engine(f"sqlite:///{ds_path}")
            with eng.connect() as conn:
                conn.execute(text("CREATE TABLE case_info (id INTEGER)"))
                conn.execute(text("CREATE TABLE internal_log (id INTEGER)"))
                conn.commit()
            ds = _seed_datasource("default", {"name": "DS", "db_type": "sqlite", "db_name": ds_path})
            ds_id = ds["id"]
            client.put(f"/api/v1/admin/datasources/{ds_id}/table-scope",
                       json={"db_name": ds_path, "tables": ["case_info"]})

            indexed = []
            class _FakeRetriever:
                def clear_index(self): pass
                async def index_tables(self, tables): indexed.append([t.name for t in tables])

            import octoever.api.routes_query as rq
            monkeypatch.setattr(rq, "get_schema_retriever", lambda *a, **k: _FakeRetriever())
            r = client.post(f"/api/v1/schema/index?datasource_id={ds_id}")
            assert r.status_code == 200, r.text
            assert indexed and indexed[0] == ["case_info"], f"应只索引范围内表，实得 {indexed}"

    def test_schema_index_invalidates_introspection_cache(self, client, monkeypatch):
        """落库建表后 30 秒内点「重建索引」也必须索引到新表。

        `get_all_tables_info()` 默认走 `_schema_cache_ttl`（30s）缓存，`get_connector` 又按
        (租户, ds, db, url) 缓存**实例** ⇒ 不清缓存时 `POST /schema/index` 拿的是**建表前**的
        清单：接口照回 200、前端照提示「已重建」，可新表根本不在索引里（点了跟没点一样，
        而且不报错）。两次 POST 走同一端点 ⇒ 同一个 connector 实例，缓存是真的会被命中的。
        """
        from sqlalchemy import create_engine, text
        _seed_tenant("default")
        with tempfile.TemporaryDirectory() as tmp:
            ds_path = str(Path(tmp) / "ds.db")
            eng = create_engine(f"sqlite:///{ds_path}")
            with eng.begin() as conn:
                conn.execute(text("CREATE TABLE case_info (id INTEGER)"))
            ds = _seed_datasource("default", {"name": "DS", "db_type": "sqlite", "db_name": ds_path})
            ds_id = ds["id"]

            indexed = []
            class _FakeRetriever:
                def clear_index(self): pass
                async def index_tables(self, tables): indexed.append([t.name for t in tables])

            import octoever.api.routes_query as rq
            monkeypatch.setattr(rq, "get_schema_retriever", lambda *a, **k: _FakeRetriever())

            # 第一次重建：把内省缓存热起来（此后 30s 内不再内省）
            r = client.post(f"/api/v1/schema/index?datasource_id={ds_id}")
            assert r.status_code == 200, r.text
            assert indexed[0] == ["case_info"], f"首次索引实得 {indexed}"

            with eng.begin() as conn:  # 模拟提取/采集落库新建一张自动结果表
                conn.execute(text("CREATE TABLE extract_result_20261025_ab12cd (id INTEGER)"))

            r = client.post(f"/api/v1/schema/index?datasource_id={ds_id}")
            assert r.status_code == 200, r.text
            assert "extract_result_20261025_ab12cd" in indexed[1], (
                f"新表没进索引 —— 读到的是建表前的内省缓存: {indexed}")
            assert r.json()["indexed_tables"] == 2


# ---------------------------------------------------------------- 变异

MUTATIONS = [
    ("MS1 /schema/index 不清内省缓存（建表后 30 秒内点「重建索引」索引不到新表，且照回 200）",
     "src/octoever/api/routes_query.py",
     "    connector.invalidate_schema_cache()\n"
     "    retriever = get_schema_retriever(tenant_id, datasource_id, _db_name)",
     "    retriever = get_schema_retriever(tenant_id, datasource_id, _db_name)",
     "tests/test_datasources.py::TestDatasourceRoutes::test_schema_index_invalidates_introspection_cache"),
    ("MS2 多库分支 /schema/index 不清缓存（`_multi_db_cache` 同样 TTL 内不会过期）",
     "src/octoever/api/routes_query.py",
     "        connector.invalidate_schema_cache()\n"
     "        retriever = get_schema_retriever(tenant_id, datasource_id, None, _db_names)",
     "        retriever = get_schema_retriever(tenant_id, datasource_id, None, _db_names)",
     "tests/test_multi_db_schema.py::test_schema_index_multi"),
]

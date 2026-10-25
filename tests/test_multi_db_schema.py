"""
多库 NL2SQL 支持测试 —— 连接层折叠、限定名校验、/schema 多库路由、多库索引。

全部使用 fake connector / fake retriever / fake scope store，不接触真实 ChromaDB / MySQL。
核心规则：`len(db_names) >= 2` 才进入多库路径；0/1 个全部折叠回单库路径。
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.api import deps
from octoever.db import tenant_connector as tc
from octoever.db.connector import TableInfo, split_qualified
from octoever.validator.sql_validator import SQLValidator


# ---- 工具 ----

def _mk(name: str, db: str = "", cols: tuple = ("id",)) -> TableInfo:
    """构造带列的表（多库模式传 db_name）。"""
    return TableInfo(name=name, db_name=db,
                     columns=[{"name": c, "type": "INT", "nullable": True,
                               "primary_key": False, "comment": None} for c in cols],
                     foreign_keys=[])


class FakeMultiConnector:
    """记录调用行为的假连接：get_multi_db_tables_info / get_all_tables_info。"""

    def __init__(self, tables: list[TableInfo]):
        self._tables = tables
        self.multi_calls = []
        self.invalidate_calls = 0

    def invalidate_schema_cache(self) -> None:
        # 真连接器上它同时清 `_multi_db_cache`：手动重建前**必须**调（否则 TTL 内重建的是
        # 建表前那份清单）。这里只记次数，供 `test_schema_index_multi` 断言。
        self.invalidate_calls += 1

    def get_multi_db_tables_info(self, db_names: list[str]) -> list[TableInfo]:
        self.multi_calls.append(list(db_names))
        return self._tables

    def get_all_tables_info(self) -> list[TableInfo]:
        return self._tables


class FakeRetriever:
    """记录调用行为的假检索器：一致性比对 + clear/rebuild/index。"""

    def __init__(self, indexed: set[str]):
        self._indexed = set(indexed)
        self.rebuild_calls = 0
        self.clear_calls = 0
        self.index_calls = 0

    def get_indexed_table_names(self) -> set[str]:
        return set(self._indexed)

    async def rebuild_index(self, tables: list[TableInfo]) -> None:
        self._indexed = {t.qualified_name for t in tables}
        self.rebuild_calls += 1

    def clear_index(self) -> None:
        self._indexed = set()
        self.clear_calls += 1

    async def index_tables(self, tables: list[TableInfo]) -> None:
        self._indexed = {t.qualified_name for t in tables}
        self.index_calls += 1


class _ScopeStore:
    """按 db_name 返回预置表范围的桩 store（未配置的库返回 None = 全部表）。"""

    def __init__(self, scope_by_db: dict[str, set[str] | None] | None = None):
        self._scope = scope_by_db or {}

    def get_table_scope(self, tid, ds_id, db_name=None):
        return self._scope.get(db_name)


@pytest.fixture(autouse=True)
def _reset_index_flag(monkeypatch):
    """每个测试前清空 _SCHEMA_INDEXED + 换新锁，避免跨测试污染。

    锁须每测换新：pytest-asyncio 每测新建事件循环，模块级 asyncio.Lock 首次
    acquire 即绑定旧循环，跨测复用会抛「bound to a different event loop」。
    """
    deps._SCHEMA_INDEXED.clear()
    deps._SCHEMA_INDEX_LOCK = asyncio.Lock()
    yield
    deps._SCHEMA_INDEXED.clear()
    deps._SCHEMA_INDEX_LOCK = asyncio.Lock()


def _seed_tenant(tenant_id: str = "default") -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=tenant_id, name=tenant_id, database_url=""))
        session.commit()
    finally:
        session.close()


# ---- 连接层：_multi_db_key / resolve_db_scope / split_qualified / TableInfo ----

class TestMultiDbKey:
    def test_deterministic_ignores_order(self):
        assert tc._multi_db_key(["a", "b"]) == tc._multi_db_key(["b", "a"])
        assert tc._multi_db_key(["crawler", "anti_fraud"]) == tc._multi_db_key(["anti_fraud", "crawler"])

    def test_distinct_sets_distinct_keys(self):
        assert tc._multi_db_key(["a", "b"]) != tc._multi_db_key(["a", "c"])

    def test_shape(self):
        key = tc._multi_db_key(["anti_fraud_case", "crawler"])
        assert key.startswith("m") and len(key) == 11


class TestResolveDbScope:
    def test_no_db_names_single_path(self):
        assert tc.resolve_db_scope("mydb", None) == ("mydb", None)
        assert tc.resolve_db_scope(None, None) == (None, None)

    def test_empty_folds_to_single(self):
        assert tc.resolve_db_scope(None, []) == (None, None)
        assert tc.resolve_db_scope("mydb", []) == ("mydb", None)

    def test_one_folds_to_single(self):
        assert tc.resolve_db_scope(None, ["a"]) == ("a", None)

    def test_dedupe_trim(self):
        assert tc.resolve_db_scope("", [" a ", "a", "", "a"]) == ("a", None)

    def test_two_or_more_multi(self):
        # 去重保序（键排序在 _multi_db_key 内部做，此处保持输入序）
        db, names = tc.resolve_db_scope(None, ["b", "a", "b"])
        assert db is None and names == ["b", "a"]
        assert tc.resolve_db_scope("x", ["a", "b"]) == (None, ["a", "b"])


class TestQualifiedNames:
    def test_split_qualified(self):
        assert split_qualified("anti_fraud.case_info") == ("anti_fraud", "case_info")
        assert split_qualified("case_info") == ("", "case_info")

    def test_tableinfo_qualified_name(self):
        assert _mk("case_info", "anti_fraud").qualified_name == "anti_fraud.case_info"
        assert _mk("case_info").qualified_name == "case_info"  # 单库 = 裸名

    def test_ddl_qualified(self):
        ddl = _mk("case_info", "anti_fraud", ("id", "name")).to_ddl()
        assert ddl.startswith("CREATE TABLE anti_fraud.case_info (")
        # 单库 DDL 与现状一致
        assert _mk("users", cols=("id",)).to_ddl().startswith("CREATE TABLE users (")


# ---- 校验器：限定名全兼容 + 单库回归 ----

class TestValidatorQualified:
    def test_validate_tables_qualified(self):
        v = SQLValidator(dialect="mysql")
        missing = v.validate_tables(
            "SELECT a.name FROM anti_fraud_case.case_info a JOIN crawler.doc d ON d.id = a.doc_id",
            {"anti_fraud_case.case_info", "crawler.doc"})
        assert missing == []

    def test_validate_tables_bare_does_not_match_qualified(self):
        """多库白名单是限定名 → 裸表名会被判缺失（由 repair 改写为限定名）。"""
        v = SQLValidator(dialect="mysql")
        missing = v.validate_tables("SELECT * FROM case_info", {"anti_fraud_case.case_info"})
        assert missing == ["case_info"]

    def test_validate_tables_single_db_regression(self):
        v = SQLValidator()
        assert v.validate_tables("SELECT * FROM users JOIN departments d ON d.id = users.department_id",
                                 {"users", "departments"}) == []

    def test_repair_tables_qualified_rewrite(self):
        """裸表名幻觉 → 本地强匹配改写为 `db.table` 限定名（set db + this）。"""
        v = SQLValidator(dialect="mysql")
        rep = v.repair_tables("SELECT * FROM case_info", {"anti_fraud_case.case_info"})
        assert rep is not None
        assert "anti_fraud_case.case_info" in rep
        assert "case_info" in rep  # 只保留限定引用，不误伤

    def test_repair_tables_no_missing_returns_none(self):
        v = SQLValidator()
        assert v.repair_tables("SELECT * FROM users", {"users"}) is None

    def test_validate_columns_cross_db(self):
        v = SQLValidator(dialect="mysql")
        schema_columns = {
            "anti_fraud_case.case_info": {"id", "name", "doc_id"},
            "crawler.doc": {"id", "title"},
        }
        # 别名 + 跨库 JOIN
        errs = v.validate_columns(
            "SELECT ci.name, d.title FROM anti_fraud_case.case_info ci JOIN crawler.doc d ON d.id = ci.doc_id",
            schema_columns)
        assert errs == []
        # 限定全名列 `db.table.col`
        errs = v.validate_columns(
            "SELECT anti_fraud_case.case_info.name FROM anti_fraud_case.case_info", schema_columns)
        assert errs == []
        # 裸表名但列在库内 → 经 alias_map 裸名回退解析
        errs = v.validate_columns("SELECT title FROM crawler.doc", schema_columns)
        assert errs == []
        # 幻觉列被拦截
        errs = v.validate_columns("SELECT ci.region FROM anti_fraud_case.case_info ci", schema_columns)
        assert errs and "region" in errs[0]

    def test_validate_columns_single_db_regression(self):
        v = SQLValidator()
        errs = v.validate_columns(
            "SELECT u.name, d.dept_name FROM users u JOIN departments d ON d.id = u.department_id",
            {"users": {"id", "name", "department_id"}, "departments": {"id", "dept_name"}})
        assert errs == []

    def test_get_referenced_tables_qualified(self):
        v = SQLValidator(dialect="mysql")
        refs = v.get_referenced_tables(
            "SELECT * FROM anti_fraud_case.case_info JOIN crawler.doc ON crawler.doc.id = anti_fraud_case.case_info.doc_id")
        assert refs == ["anti_fraud_case.case_info", "crawler.doc"]


# ---- /schema 多库路由（fake connector）----

def _admin_client():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-multi-db"
    from octoever.auth.user_store import UserStore
    UserStore().create("admin", "Admin@12345", "default", role="admin")
    from octoever.auth.jwt_handler import create_token
    token = create_token("admin", "default", "admin")
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def test_schema_multi_db_returns_qualified(monkeypatch):
    """/schema?db_names=a,b → 表带限定名 + db_name 分组键，DDL 用限定名。"""
    import octoever.api.routes_query as rq
    conn = FakeMultiConnector([
        _mk("case_info", "anti_fraud", ("id", "name")),
        _mk("doc", "crawler", ("id", "title")),
        _mk("internal_log", "anti_fraud", ("id",)),
    ])
    monkeypatch.setattr(rq, "get_connector",
                        lambda tid="default", datasource_id=None, db_name=None, db_names=None: conn)
    client = _admin_client()
    r = client.get("/api/v1/schema", params={"db_names": "anti_fraud,crawler"})
    assert r.status_code == 200, r.text
    tables = r.json()["tables"]
    names = {t["name"] for t in tables}
    assert names == {"anti_fraud.case_info", "crawler.doc", "anti_fraud.internal_log"}
    by_name = {t["name"]: t for t in tables}
    assert by_name["anti_fraud.case_info"]["db_name"] == "anti_fraud"
    assert by_name["crawler.doc"]["db_name"] == "crawler"
    assert "columns" in by_name["anti_fraud.case_info"]
    ddl = r.json()["ddl"]
    assert "CREATE TABLE anti_fraud.case_info" in ddl
    assert "CREATE TABLE crawler.doc" in ddl
    assert conn.multi_calls == [["anti_fraud", "crawler"]]


def test_schema_multi_db_respects_per_db_scope(monkeypatch):
    """业务表白名单按每表 db_name 套范围；ignore_scope=1 返回全部。"""
    import octoever.api.routes_query as rq
    from octoever.utils.datasource_store import get_datasource_store
    _seed_tenant("default")
    ds = get_datasource_store().create("default", {"name": "M", "db_type": "mysql",
                                                   "host": "h", "port": "3306",
                                                   "user": "u", "pass": "p"})
    get_datasource_store().set_table_scope("default", ds["id"], "anti_fraud", ["case_info"])
    conn = FakeMultiConnector([
        _mk("case_info", "anti_fraud", ("id",)),
        _mk("internal_log", "anti_fraud", ("id",)),
        _mk("doc", "crawler", ("id",)),
    ])
    monkeypatch.setattr(rq, "get_connector",
                        lambda tid="default", datasource_id=None, db_name=None, db_names=None: conn)
    client = _admin_client()

    r = client.get("/api/v1/schema", params={"datasource_id": ds["id"], "db_names": "anti_fraud,crawler"})
    assert r.status_code == 200, r.text
    assert {t["name"] for t in r.json()["tables"]} == {"anti_fraud.case_info", "crawler.doc"}

    r2 = client.get("/api/v1/schema", params={"datasource_id": ds["id"], "db_names": "anti_fraud,crawler",
                                              "ignore_scope": "1"})
    assert {t["name"] for t in r2.json()["tables"]} == {"anti_fraud.case_info", "crawler.doc", "anti_fraud.internal_log"}


def test_schema_one_db_name_folds_to_single(monkeypatch):
    """/schema?db_names=单库 → 折叠回单库路径（3 参连接，裸表名返回），与流水线一致。"""
    import octoever.api.routes_query as rq
    calls = []
    conn = FakeMultiConnector([_mk("users", cols=("id",))])

    def _fake_connector(tid="default", datasource_id=None, db_name=None, db_names=None):
        calls.append((db_name, db_names))
        return conn

    monkeypatch.setattr(rq, "get_connector", _fake_connector)
    client = _admin_client()
    r = client.get("/api/v1/schema", params={"db_names": "crawler"})
    assert r.status_code == 200, r.text
    tables = r.json()["tables"]
    assert [t["name"] for t in tables] == ["users"]  # 裸名，非 crawler.users
    assert calls == [("crawler", None)]  # 折叠后 3 参单库调用


def test_schema_index_multi(monkeypatch):
    """POST /schema/index?db_names=a,b → 多库重建，键含多库集合哈希。"""
    import octoever.api.routes_query as rq
    conn = FakeMultiConnector([_mk("case_info", "anti_fraud"), _mk("doc", "crawler")])
    retriever = FakeRetriever(indexed=set())
    monkeypatch.setattr(rq, "get_connector",
                        lambda tid="default", datasource_id=None, db_name=None, db_names=None: conn)
    monkeypatch.setattr(rq, "get_schema_retriever",
                        lambda tid="default", datasource_id=None, db_name=None, db_names=None: retriever)
    client = _admin_client()
    r = client.post("/api/v1/schema/index", params={"db_names": "anti_fraud,crawler"})
    assert r.status_code == 200, r.text
    assert r.json()["indexed_tables"] == 2
    assert retriever.clear_calls == 1
    # 多库分支同样必须清内省缓存（`_multi_db_cache` 也是它清的）
    assert conn.invalidate_calls == 1
    assert retriever._indexed == {"anti_fraud.case_info", "crawler.doc"}
    from octoever.db.tenant_connector import _multi_db_key
    marker = deps._SCHEMA_INDEXED.get(f"default\0\0{_multi_db_key(['anti_fraud', 'crawler'])}")
    # 值必须是 (时间戳, 表集合)：写 `True` 会让下一次 `_schema_fresh_hit` 的 `ts, names = hit` 解包炸掉
    assert isinstance(marker, tuple)
    assert marker[1] == {"anti_fraud.case_info", "crawler.doc"}


# ---- deps.ensure_schema_indexed 多库 ----

@pytest.mark.asyncio
async def test_ensure_schema_indexed_multi(monkeypatch):
    """多库一致性：限定名集合比对，键含多库集合哈希。"""
    retriever = FakeRetriever(indexed=set())
    conn = FakeMultiConnector([_mk("case_info", "anti_fraud"), _mk("doc", "crawler")])
    monkeypatch.setattr(deps, "get_schema_retriever",
                        lambda tid="default", datasource_id=None, db_name=None, db_names=None: retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default", datasource_id=None, db_name=None, db_names=None: conn)

    result = await deps.ensure_schema_indexed("default", "ds_a", None, ["anti_fraud", "crawler"])
    assert result is retriever
    assert retriever.rebuild_calls == 1
    assert retriever._indexed == {"anti_fraud.case_info", "crawler.doc"}
    from octoever.db.tenant_connector import _multi_db_key
    assert deps._SCHEMA_INDEXED.get(f"default\0ds_a\0{_multi_db_key(['anti_fraud', 'crawler'])}") is not None


@pytest.mark.asyncio
async def test_ensure_schema_indexed_multi_consistent_no_rebuild(monkeypatch):
    """索引与限定名集合一致 → 不重建。"""
    retriever = FakeRetriever(indexed={"anti_fraud.case_info", "crawler.doc"})
    conn = FakeMultiConnector([_mk("case_info", "anti_fraud"), _mk("doc", "crawler")])
    monkeypatch.setattr(deps, "get_schema_retriever",
                        lambda tid="default", datasource_id=None, db_name=None, db_names=None: retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default", datasource_id=None, db_name=None, db_names=None: conn)
    from octoever.db.tenant_connector import _multi_db_key
    deps._schema_mark(f"default\0ds_a\0{_multi_db_key(['anti_fraud', 'crawler'])}",
                      frozenset({"anti_fraud.case_info", "crawler.doc"}))

    await deps.ensure_schema_indexed("default", "ds_a", None, ["anti_fraud", "crawler"])
    assert retriever.rebuild_calls == 0


@pytest.mark.asyncio
async def test_ensure_schema_indexed_multi_respects_per_db_scope(monkeypatch):
    """多库模式按每表 db_name 套表范围（未配置的库 = 全部表）。"""
    retriever = FakeRetriever(indexed=set())
    conn = FakeMultiConnector([
        _mk("case_info", "anti_fraud"), _mk("internal_log", "anti_fraud"), _mk("doc", "crawler"),
    ])
    monkeypatch.setattr(deps, "get_schema_retriever",
                        lambda tid="default", datasource_id=None, db_name=None, db_names=None: retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default", datasource_id=None, db_name=None, db_names=None: conn)
    import octoever.utils.datasource_store as ds_mod
    monkeypatch.setattr(ds_mod, "get_datasource_store",
                        lambda: _ScopeStore({"anti_fraud": {"case_info"}, "crawler": None}))

    await deps.ensure_schema_indexed("default", "ds_a", None, ["anti_fraud", "crawler"])
    assert retriever._indexed == {"anti_fraud.case_info", "crawler.doc"}

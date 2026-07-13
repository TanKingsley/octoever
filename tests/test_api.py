"""
API 集成测试 —— 端到端测试 FastAPI 路由，完整 Mock LLM 和 DB。
"""

from __future__ import annotations

import tempfile
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text


# ---- 独立的测试数据库（不与其他测试共享） ----

TEST_DB_SQL = """
CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    total REAL NOT NULL
);
INSERT INTO users VALUES (1, 'Alice', 'alice@example.com');
INSERT INTO users VALUES (2, 'Bob', 'bob@example.com');
INSERT INTO orders VALUES (1, 1, 99.9);
INSERT INTO orders VALUES (2, 2, 199.0);
"""


def _create_test_engine():
    # 用文件数据库而非 :memory:，确保多次连接访问同一份数据
    tmpfile = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    db_url = f"sqlite:///{tmpfile.name}"
    engine = create_engine(db_url, echo=False)
    for stmt in TEST_DB_SQL.strip().split(";\n"):
        stmt = stmt.strip()
        if stmt:
            with engine.connect() as conn:
                conn.execute(text(stmt))
                conn.commit()
    return engine, db_url


# ---- Mock LLM ----

MOCK_SQL = "SELECT * FROM users"
MOCK_EXPLANATION = "查询所有用户及其信息。"


class MockEngine:
    mode = "direct"
    model = "mock-model"

    async def generate_sql(self, question, schema_prompt, fewshot_prompt="", dialect="SQL",
                           conversation_history="", system_prompt_template=None,
                           user_prompt_template=None, temperature=None, last_sql=""):
        from octoever.llm.base import GenerationResult
        return GenerationResult(
            sql=MOCK_SQL, explanation="",
            raw_response=f"```sql\n{MOCK_SQL}\n```",
            tokens_used=42, model="mock-model",
        )

    async def explain_sql(self, sql, schema_prompt):
        return MOCK_EXPLANATION

    async def fix_sql(self, sql, error_message, schema_prompt):
        from octoever.llm.base import GenerationResult
        return GenerationResult(sql=sql, tokens_used=10, model="mock-model")


# ---- Client Fixture ----

@pytest.fixture
def client(monkeypatch, mock_embedding_provider):
    """构建独立 TestClient，注入 mock engine 和测试 DB。"""
    from octoever.api import deps
    from octoever.config import settings as _s
    from octoever.db.connector import DatabaseConnector
    from octoever.db.executor import SQLExecutor
    from octoever.schema.retriever import SchemaRetriever
    from octoever.fewshot.retriever import FewShotRetriever
    from octoever.fewshot.store import FewShotStore

    engine, db_url = _create_test_engine()
    import tempfile as _tmp
    _chroma_tmpdir = _tmp.mkdtemp(prefix="nl2sql_test_chroma_")

    def _mock_connector():
        if deps._connector is None:
            deps._connector = DatabaseConnector(db_url)
        return deps._connector

    def _mock_executor():
        if deps._executor is None:
            deps._executor = SQLExecutor(_mock_connector().engine)
        return deps._executor

    _schema_retriever_cache = None
    def _mock_schema_retriever(tid="default"):
        nonlocal _schema_retriever_cache
        if _schema_retriever_cache is None:
            sr = SchemaRetriever(provider=mock_embedding_provider, tenant_id=tid,
                                 persist_dir=_chroma_tmpdir)
            _schema_retriever_cache = sr
        return _schema_retriever_cache

    _fewshot_store_cache = None
    def _mock_fewshot_store(tid="default"):
        nonlocal _fewshot_store_cache
        if _fewshot_store_cache is None:
            # 使用临时文件，避免 data/default/fewshot.json 的持久化数据污染
            import tempfile as _tmp_fs
            _fewshot_store_cache = FewShotStore(
                file_path=str(Path(_tmp_fs.mkdtemp(prefix="fewshot_test_")) / "fewshot.json")
            )
        return _fewshot_store_cache

    _fewshot_retriever_cache = None
    def _mock_fewshot_retriever(tid="default"):
        nonlocal _fewshot_retriever_cache
        if _fewshot_retriever_cache is None:
            _fewshot_retriever_cache = FewShotRetriever(
                store=_mock_fewshot_store(),
                provider=mock_embedding_provider,
                tenant_id=tid,
                persist_dir=_chroma_tmpdir,
            )
            _fewshot_retriever_cache._ensure_init()
        return _fewshot_retriever_cache

    mock_engine = MockEngine()
    monkeypatch.setattr("octoever.api.deps.get_engine", lambda: mock_engine)
    # routes_query / pipeline 通过 from .deps import get_engine 直接绑定了引用，
    # 单独 patch deps 不生效，需同时 patch 各模块中的本地引用
    monkeypatch.setattr("octoever.api.routes_query.get_engine", lambda: mock_engine)
    monkeypatch.setattr("octoever.api.pipeline.get_engine", lambda: mock_engine)
    monkeypatch.setattr("octoever.api.deps.get_connector", _mock_connector)
    monkeypatch.setattr("octoever.api.deps.get_executor", _mock_executor)
    monkeypatch.setattr("octoever.api.deps.get_schema_retriever", _mock_schema_retriever)
    monkeypatch.setattr("octoever.api.deps.get_fewshot_store", _mock_fewshot_store)
    monkeypatch.setattr("octoever.api.deps.get_fewshot_retriever", _mock_fewshot_retriever)
    monkeypatch.setattr("octoever.api.deps.get_cache", lambda tid="default": None)
    monkeypatch.setattr("octoever.api.deps.get_conversation_store", lambda tid="default": None)
    monkeypatch.setattr("octoever.api.deps.get_prompt_store", lambda tid="default": None)
    monkeypatch.setattr("octoever.api.deps.get_annotation_store", lambda tid="default": None)
    monkeypatch.setattr("octoever.api.deps.get_stats_aggregator", lambda tid="default": None)
    monkeypatch.setattr("octoever.api.deps._SCHEMA_INDEXED", {"default": False})

    # routes_crud / routes_query 等直接 import 了这些函数，需额外 patch 本地引用
    monkeypatch.setattr("octoever.api.routes_crud.get_fewshot_store", _mock_fewshot_store)
    monkeypatch.setattr("octoever.api.routes_crud.get_fewshot_retriever", _mock_fewshot_retriever)
    monkeypatch.setattr("octoever.api.routes_query.get_fewshot_store", _mock_fewshot_store)
    monkeypatch.setattr("octoever.api.routes_query.get_fewshot_retriever", _mock_fewshot_retriever)

    for attr_name in ("_connector", "_executor", "_engine", "_validator"):
        monkeypatch.setattr(deps, attr_name, None)
    deps._clear_tenant_caches()

    monkeypatch.setattr(_s, "cache_enabled", False)
    monkeypatch.setattr(_s, "api_key", "")
    monkeypatch.setattr(_s, "rate_limit_per_minute", 0)
    monkeypatch.setattr(_s, "openai_api_key", "")
    monkeypatch.setattr(_s, "anthropic_api_key", "")
    monkeypatch.setattr(_s, "jwt_secret", "test-bypass")
    monkeypatch.setattr(_s, "test_auth_bypass", "1")
    # SchemaRetriever.retrieve_prompt() 内部 new DatabaseConnector() 用此 URL
    monkeypatch.setattr(_s, "database_url", db_url)

    from octoever.main import app
    return TestClient(app)


# ---- Tests ----

class TestHealthEndpoint:
    def test_health_ok(self, client):
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["database_connected"] is True
        assert data["database_dialect"] in ("sqlite", "mysql")
        assert data["table_count"] >= 2  # 测试数据库至少有 2 张表
        assert data["engine"] == "direct"
        assert data["model"] == "mock-model"
        # llm_configured: mock 环境无真实 API Key，为 False
        assert data["llm_configured"] is False
        assert data["chroma_ok"] is True
        assert data["embedding_ok"] is True


class TestSchemaEndpoint:
    def test_get_schema(self, client):
        resp = client.get("/api/v1/schema")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["tables"]) >= 2

    def test_index_schema(self, client):
        resp = client.post("/api/v1/schema/index")
        assert resp.status_code == 200
        assert resp.json()["indexed_tables"] >= 2


class TestQueryEndpoint:
    def test_basic_query(self, client):
        resp = client.post("/api/v1/query", json={
            "question": "查询所有用户",
            "execute": False,
            "include_explanation": False,
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["sql"] == MOCK_SQL
        assert data["executed"] is False
        assert data["validation_errors"] == []
        assert data["retry_count"] == 0
        assert data["from_cache"] is False

    def test_query_with_explanation(self, client):
        resp = client.post("/api/v1/query", json={
            "question": "查询所有用户",
            "include_explanation": True,
        })
        assert resp.status_code == 200
        assert resp.json()["explanation"] == MOCK_EXPLANATION

    def test_query_with_execution(self, client):
        resp = client.post("/api/v1/query", json={
            "question": "查询所有用户",
            "execute": True,
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["executed"] is True
        assert data["row_count"] == 2  # Alice + Bob

    def test_validation_failure_blocks_execution(self, client, monkeypatch):
        """DELETE 等禁止语句应被 AST 校验拦截。"""
        import octoever.api.routes as m

        class BadSQLEngine(MockEngine):
            async def generate_sql(self, *args, **kwargs):
                from octoever.llm.base import GenerationResult
                return GenerationResult(
                    sql="DELETE FROM users WHERE id=1",
                    tokens_used=10, model="mock",
                )

        monkeypatch.setattr("octoever.api.deps.get_engine", lambda: BadSQLEngine())
        monkeypatch.setattr("octoever.api.pipeline.get_engine", lambda: BadSQLEngine())
        resp = client.post("/api/v1/query", json={
            "question": "查询所有用户",
            "execute": True,
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["sql"] == "DELETE FROM users WHERE id=1"
        has_error = data["execution_error"] is not None or len(data["validation_errors"]) > 0
        assert has_error or not data["executed"], \
            f"DELETE should be blocked, got exec_err={data['execution_error']!r}, val_errs={data['validation_errors']}"


class TestExecuteEndpoint:
    def test_execute_select(self, client):
        resp = client.post("/api/v1/execute", json={"sql": "SELECT * FROM users"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["executed"] is True
        assert data["row_count"] == 2

    def test_execute_rejected(self, client):
        resp = client.post("/api/v1/execute", json={"sql": "DROP TABLE users"})
        assert resp.status_code == 200
        data = resp.json()
        # 执行器拦截了危险 SQL，应返回错误
        assert data["execution_error"] is not None
        assert "禁止" in data["execution_error"] or "DROP" in data["execution_error"]


class TestCacheEndpoint:
    """语义缓存管理接口。"""

    def test_cache_stats(self, client):
        resp = client.get("/api/v1/cache/stats")
        assert resp.status_code == 200
        data = resp.json()
        assert data["enabled"] is False  # 测试环境禁用缓存

    def test_clear_cache(self, client):
        resp = client.delete("/api/v1/cache")
        assert resp.status_code == 200
        assert resp.json()["status"] == "disabled"


class TestExamplesEndpoint:
    def test_list_empty(self, client):
        resp = client.get("/api/v1/examples")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_add_and_list(self, client):
        client.post("/api/v1/examples", json={
            "question": "查询所有用户",
            "sql": "SELECT * FROM users;",
            "tag": "basic",
        })
        resp = client.get("/api/v1/examples")
        data = resp.json()
        assert len(data) == 1
        assert data[0]["question"] == "查询所有用户"

    def test_delete(self, client):
        resp = client.post("/api/v1/examples", json={
            "question": "test", "sql": "SELECT 1;",
        })
        ex_id = resp.json()["id"]
        resp = client.delete(f"/api/v1/examples/{ex_id}")
        assert resp.json()["status"] == "deleted"

    def test_delete_not_found(self, client):
        resp = client.delete("/api/v1/examples/nonexistent")
        assert resp.status_code == 404

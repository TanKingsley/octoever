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

    async def generate_sql(self, question, schema_prompt, fewshot_prompt="", dialect="SQL", conversation_history="", system_prompt_template=None, user_prompt_template=None):
        from nl2sql.llm.base import GenerationResult
        return GenerationResult(
            sql=MOCK_SQL, explanation="",
            raw_response=f"```sql\n{MOCK_SQL}\n```",
            tokens_used=42, model="mock-model",
        )

    async def explain_sql(self, sql, schema_prompt):
        return MOCK_EXPLANATION

    async def fix_sql(self, sql, error_message, schema_prompt):
        from nl2sql.llm.base import GenerationResult
        return GenerationResult(sql=sql, tokens_used=10, model="mock-model")


# ---- Client Fixture ----

@pytest.fixture
def client(monkeypatch, mock_embedding_provider):
    """构建独立 TestClient，注入 mock engine 和测试 DB。"""
    import nl2sql.api.routes as m
    from nl2sql.db.connector import DatabaseConnector
    from nl2sql.db.executor import SQLExecutor
    from nl2sql.schema.retriever import SchemaRetriever
    from nl2sql.fewshot.retriever import FewShotRetriever
    from nl2sql.fewshot.store import FewShotStore

    engine, db_url = _create_test_engine()

    def _mock_connector():
        if m._connector is None:
            m._connector = DatabaseConnector(db_url)
        return m._connector

    def _mock_executor():
        if m._executor is None:
            m._executor = SQLExecutor(_mock_connector().engine)
        return m._executor

    _schema_retriever_cache = None
    def _mock_schema_retriever(tid="default"):
        nonlocal _schema_retriever_cache
        if _schema_retriever_cache is None:
            sr = SchemaRetriever(provider=mock_embedding_provider, tenant_id="default")
            # 清掉可能残留的 384 维旧数据
            try: sr._client.delete_collection(f"{tid}_table_schemas")
            except: pass
            sr._collection = sr._client.get_or_create_collection(
                name=f"{tid}_table_schemas", metadata={"hnsw:space": "cosine"})
            _schema_retriever_cache = sr
        return _schema_retriever_cache

    _fewshot_store_cache = None
    def _mock_fewshot_store(tid="default"):
        nonlocal _fewshot_store_cache
        if _fewshot_store_cache is None:
            _fewshot_store_cache = FewShotStore(tenant_id="default")
        return _fewshot_store_cache

    _fewshot_retriever_cache = None
    def _mock_fewshot_retriever(tid="default"):
        nonlocal _fewshot_retriever_cache
        if _fewshot_retriever_cache is None:
            _fewshot_retriever_cache = FewShotRetriever(
                store=_mock_fewshot_store(),
                provider=mock_embedding_provider,
                tenant_id="default",
            )
            # 延迟初始化 ChromaDB
            _fewshot_retriever_cache._ensure_init()
            try: _fewshot_retriever_cache._client.delete_collection(f"{tid}_fewshots")
            except: pass
            _fewshot_retriever_cache._collection = _fewshot_retriever_cache._client.get_or_create_collection(
                name=f"{tid}_fewshots", metadata={"hnsw:space": "cosine"})
        return _fewshot_retriever_cache

    # 用 monkeypatch 替换所有懒加载函数
    monkeypatch.setattr(m, "_get_engine", lambda: MockEngine())
    monkeypatch.setattr(m, "_get_connector", _mock_connector)
    monkeypatch.setattr(m, "_get_executor", _mock_executor)
    monkeypatch.setattr(m, "_get_schema_retriever", _mock_schema_retriever)
    monkeypatch.setattr(m, "_get_fewshot_store", _mock_fewshot_store)
    monkeypatch.setattr(m, "_get_fewshot_retriever", _mock_fewshot_retriever)
    monkeypatch.setattr(m, "_get_cache", lambda tid="default": None)
    monkeypatch.setattr(m, "_get_conversation_store", lambda tid="default": None)
    _prompt_store_cache = None
    def _mock_prompt_store(tid="default"):
        nonlocal _prompt_store_cache
        if _prompt_store_cache is None:
            from nl2sql.prompt.store import PromptTemplateStore
            import tempfile
            _prompt_store_cache = PromptTemplateStore(file_path=str(Path(tempfile.mkdtemp()) / "prompts.json"))
        return _prompt_store_cache
    monkeypatch.setattr(m, "_get_prompt_store", _mock_prompt_store)
    monkeypatch.setattr(m, "_get_annotation_store", lambda tid="default": None)
    monkeypatch.setattr(m, "_get_stats_aggregator", lambda tid="default": None)
    # 重置单例 + 清除 LRU 缓存（适配 v0.10.3 重构）
    for attr_name in ("_connector", "_executor", "_engine", "_validator"):
        monkeypatch.setattr(m, attr_name, None)
    m._clear_tenant_caches()
    monkeypatch.setattr(m.settings, "cache_enabled", False)

    # Mock PromptTemplateStore 以避免文件系统依赖（lru_cache 已处理）

    # 跳过 JWT 鉴权（测试环境直接注入默认租户）
    monkeypatch.setattr(m.settings, "api_key", "")
    monkeypatch.setattr(m.settings, "rate_limit_per_minute", 0)
    monkeypatch.setattr(m.settings, "openai_api_key", "")
    monkeypatch.setattr(m.settings, "anthropic_api_key", "")
    monkeypatch.setattr(m, "_get_tenant", lambda r: "default")
    monkeypatch.setattr(m, "_SCHEMA_INDEXED", {"default": False})
    # 测试模式：跳过 JWT 鉴权
    monkeypatch.setattr(m.settings, "jwt_secret", "test-bypass")

    from nl2sql.main import app
    return TestClient(app)


# ---- Tests ----

class TestHealthEndpoint:
    def test_health_ok(self, client):
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["database_connected"] is True
        assert data["database_dialect"] == "sqlite"
        assert data["table_count"] == 2  # users, orders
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
        assert len(data["tables"]) == 2

    def test_index_schema(self, client):
        resp = client.post("/api/v1/schema/index")
        assert resp.status_code == 200
        assert resp.json()["indexed_tables"] == 2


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

    def test_validation_failure_blocks_execution(self, client):
        """DELETE 等禁止语句应被 AST 校验拦截。"""
        import nl2sql.api.routes as m

        class BadSQLEngine(MockEngine):
            async def generate_sql(self, *args, **kwargs):
                from nl2sql.llm.base import GenerationResult
                return GenerationResult(
                    sql="DELETE FROM users WHERE id=1",
                    tokens_used=10, model="mock",
                )

        orig = m._get_engine
        m._get_engine = lambda: BadSQLEngine()
        try:
            resp = client.post("/api/v1/query", json={
                "question": "查询所有用户",
                "execute": True,
            })
            assert resp.status_code == 200
            data = resp.json()
            # DELETE 应被 executor AST 校验拦截，或至少 SQL 已生成
            assert data["sql"] == "DELETE FROM users WHERE id=1"
            # 如果执行了，应该有错误；如果没执行，校验应该失败
            has_error = data["execution_error"] is not None or len(data["validation_errors"]) > 0
            assert has_error or not data["executed"], \
                f"DELETE should be blocked, got exec_err={data['execution_error']!r}, val_errs={data['validation_errors']}"
        finally:
            m._get_engine = orig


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

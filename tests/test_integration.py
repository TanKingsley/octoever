"""
集成测试 —— 端到端测试新 API 端点。
"""

import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


def _make_test_app():
    """构建独立测试应用，不依赖真实数据库。"""
    from fastapi import FastAPI

    app = FastAPI()

    @app.get("/api/v1/health")
    async def health():
        return {"status": "ok"}

    return app


class TestExportEndpoint:
    """测试数据导出端点。"""

    def test_export_csv(self):
        """CSV 导出应返回带 BOM 的 UTF-8 文本。"""
        from octoever.main import app

        # 使用 monkeypatch 避免真实依赖
        client = TestClient(app)

        # 直接 POST 到导出端点
        # 注意：此测试需要完整的 app context。用独立测试:
        from octoever.api.routes import router
        test_app = FastAPI()
        test_app.include_router(router)
        client = TestClient(test_app)

        resp = client.post("/api/v1/export", json={
            "columns": ["id", "name", "email"],
            "rows": [[1, "Alice", "alice@e.com"], [2, "Bob", "bob@e.com"]],
            "format": "csv",
        })
        assert resp.status_code == 200
        assert "id" in resp.text
        assert "Alice" in resp.text
        assert "text/csv" in resp.headers.get("content-type", "")

    def test_export_xlsx(self):
        """XLSX 导出应返回有效的 Excel 文件。"""
        from octoever.api.routes import router
        test_app = FastAPI()
        test_app.include_router(router)
        client = TestClient(test_app)

        resp = client.post("/api/v1/export", json={
            "columns": ["id", "name"],
            "rows": [[1, "Alice"], [2, "Bob"]],
            "format": "xlsx",
        })
        assert resp.status_code == 200
        assert "spreadsheet" in resp.headers.get("content-type", "")
        # 验证是有效的 xlsx (ZIP 文件头)
        assert resp.content[:2] == b"PK"

    def test_export_xlsx_empty_rows(self):
        """空行 XLSX 也应正常导出。"""
        from octoever.api.routes import router
        test_app = FastAPI()
        test_app.include_router(router)
        client = TestClient(test_app)

        resp = client.post("/api/v1/export", json={
            "columns": ["col1", "col2"],
            "rows": [],
            "format": "xlsx",
        })
        assert resp.status_code == 200


class TestConfigValidator:
    """测试启动配置校验。"""

    def test_validate_empty_db_url(self, monkeypatch):
        from octoever.config_validator import validate_config
        monkeypatch.setattr("octoever.config_validator.settings.database_url", "")
        monkeypatch.setattr("octoever.config_validator.settings.llm_provider", "openai")
        monkeypatch.setattr("octoever.config_validator.settings.openai_api_key", "sk-test")
        monkeypatch.setattr("octoever.config_validator.settings.embedding_provider", "local")
        monkeypatch.setattr("octoever.config_validator.settings.chroma_persist_dir", "/tmp/nl2sql_test_chroma")
        monkeypatch.setattr("octoever.config_validator.settings.sql_timeout", 30)
        monkeypatch.setattr("octoever.config_validator.settings.max_result_rows", 1000)
        monkeypatch.setattr("octoever.config_validator.settings.cache_enabled", True)
        monkeypatch.setattr("octoever.config_validator.settings.cache_similarity_threshold", 0.08)
        monkeypatch.setattr("octoever.config_validator.settings.api_key", "")

        result = validate_config()
        assert result.ok is False  # 空 DB URL 是错误
        assert any("DATABASE_URL" in e for e in result.errors)

    def test_validate_missing_api_key(self, monkeypatch):
        from octoever.config_validator import validate_config
        monkeypatch.setattr("octoever.config_validator.settings.database_url", "sqlite:///:memory:")
        monkeypatch.setattr("octoever.config_validator.settings.llm_provider", "openai")
        monkeypatch.setattr("octoever.config_validator.settings.openai_api_key", "")
        monkeypatch.setattr("octoever.config_validator.settings.embedding_provider", "local")
        monkeypatch.setattr("octoever.config_validator.settings.chroma_persist_dir", "/tmp/nl2sql_test_chroma")
        monkeypatch.setattr("octoever.config_validator.settings.sql_timeout", 30)
        monkeypatch.setattr("octoever.config_validator.settings.max_result_rows", 1000)
        monkeypatch.setattr("octoever.config_validator.settings.cache_enabled", True)
        monkeypatch.setattr("octoever.config_validator.settings.cache_similarity_threshold", 0.08)
        monkeypatch.setattr("octoever.config_validator.settings.api_key", "")

        result = validate_config()
        assert result.ok is False
        assert any("OPENAI_API_KEY" in e for e in result.errors)

    def test_validate_all_ok(self, monkeypatch, tmp_path):
        from octoever.config_validator import validate_config
        monkeypatch.setattr("octoever.config_validator.settings.database_url", "sqlite:///:memory:")
        monkeypatch.setattr("octoever.config_validator.settings.llm_provider", "openai")
        monkeypatch.setattr("octoever.config_validator.settings.openai_api_key", "sk-test-key-12345")
        monkeypatch.setattr("octoever.config_validator.settings.embedding_provider", "local")
        monkeypatch.setattr("octoever.config_validator.settings.chroma_persist_dir", str(tmp_path / "chroma"))
        monkeypatch.setattr("octoever.config_validator.settings.sql_timeout", 30)
        monkeypatch.setattr("octoever.config_validator.settings.max_result_rows", 1000)
        monkeypatch.setattr("octoever.config_validator.settings.cache_enabled", True)
        monkeypatch.setattr("octoever.config_validator.settings.cache_similarity_threshold", 0.08)
        monkeypatch.setattr("octoever.config_validator.settings.api_key", "")

        result = validate_config()
        assert result.ok is True
        assert len(result.errors) == 0

    def test_validate_warns_on_small_api_key(self, monkeypatch, tmp_path):
        from octoever.config_validator import validate_config
        monkeypatch.setattr("octoever.config_validator.settings.database_url", "sqlite:///:memory:")
        monkeypatch.setattr("octoever.config_validator.settings.llm_provider", "openai")
        monkeypatch.setattr("octoever.config_validator.settings.openai_api_key", "sk-12")
        monkeypatch.setattr("octoever.config_validator.settings.embedding_provider", "local")
        monkeypatch.setattr("octoever.config_validator.settings.chroma_persist_dir", str(tmp_path / "chroma"))
        monkeypatch.setattr("octoever.config_validator.settings.sql_timeout", 30)
        monkeypatch.setattr("octoever.config_validator.settings.max_result_rows", 1000)
        monkeypatch.setattr("octoever.config_validator.settings.cache_enabled", True)
        monkeypatch.setattr("octoever.config_validator.settings.cache_similarity_threshold", 0.08)
        monkeypatch.setattr("octoever.config_validator.settings.api_key", "short")

        result = validate_config()
        assert any("API Key" in w for w in result.warnings)


class TestConversationAPI:
    """测试对话 API 端点。"""

    def test_list_conversations_empty(self):

        import octoever.api.deps as m
        import octoever.api.routes_crud as rc
        from octoever.api.routes import router
        from octoever.conversation.store import ConversationStore

        # Reset LRU cache in deps
        m._get_conversation_store_cached.cache_clear()

        with tempfile.TemporaryDirectory() as tmp:
            store = ConversationStore(file_path=str(Path(tmp)))
            # 同时替换 deps 和 routes_crud 的 getter（routes_crud 直接 import 了引用）
            m.get_conversation_store = lambda tid="default": store
            rc.get_conversation_store = lambda tid="default": store

            test_app = FastAPI()
            test_app.include_router(router)
            client = TestClient(test_app)

            resp = client.get("/api/v1/conversations")
            assert resp.status_code == 200
            assert resp.json() == []

    def test_create_and_list(self):

        import octoever.api.deps as m
        import octoever.api.routes_crud as rc
        from octoever.api.routes import router
        from octoever.conversation.store import ConversationStore

        m._get_conversation_store_cached.cache_clear()

        with tempfile.TemporaryDirectory() as tmp:
            store = ConversationStore(file_path=str(Path(tmp)))
            m.get_conversation_store = lambda tid="default": store
            rc.get_conversation_store = lambda tid="default": store

            test_app = FastAPI()
            test_app.include_router(router)
            client = TestClient(test_app)

            # Create
            resp = client.post("/api/v1/conversations")
            assert resp.status_code == 200
            conv_id = resp.json()["id"]

            # List
            resp = client.get("/api/v1/conversations")
            assert len(resp.json()) == 1

            # Delete
            resp = client.delete(f"/api/v1/conversations/{conv_id}")
            assert resp.status_code == 200

            # List again
            resp = client.get("/api/v1/conversations")
            assert resp.json() == []


class TestPromptAPI:
    """测试 Prompt 模板 API 端点。"""

    def test_list_prompts(self):

        import octoever.api.deps as m
        import octoever.api.routes_crud as rc
        from octoever.api.routes import router
        from octoever.prompt.store import PromptTemplateStore

        m._get_prompt_store_cached.cache_clear()

        with tempfile.TemporaryDirectory() as tmp:
            store = PromptTemplateStore(file_path=str(Path(tmp) / "prompts.json"))
            m.get_prompt_store = lambda tid="default": store
            rc.get_prompt_store = lambda tid="default": store

            test_app = FastAPI()
            test_app.include_router(router)
            client = TestClient(test_app)

            resp = client.get("/api/v1/prompts")
            assert resp.status_code == 200
            data = resp.json()
            assert len(data) >= 1  # 至少内置默认
            assert data[0]["id"] == "builtin_default"
            assert data[0]["is_default"] is True

    def test_get_variables(self):

        import octoever.api.deps as m
        import octoever.api.routes_crud as rc
        from octoever.api.routes import router
        from octoever.prompt.store import PromptTemplateStore

        m._get_prompt_store_cached.cache_clear()

        with tempfile.TemporaryDirectory() as tmp:
            store = PromptTemplateStore(file_path=str(Path(tmp) / "prompts.json"))
            m.get_prompt_store = lambda tid="default": store
            rc.get_prompt_store = lambda tid="default": store

            test_app = FastAPI()
            test_app.include_router(router)
            client = TestClient(test_app)

            resp = client.get("/api/v1/prompts/variables")
            assert resp.status_code == 200
            vars = resp.json()["variables"]
            assert "schema_prompt" in vars
            assert "question" in vars


class TestSSEStreaming:
    """测试 SSE 流式查询端点。"""

    def test_sse_returns_event_stream(self):
        """SSE 端点应返回 text/event-stream 并包含阶段事件。"""
        import tempfile
        from pathlib import Path

        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        import octoever.api.deps as m
        from octoever.api.routes import router as _sse_router
        from octoever.conversation.store import ConversationStore
        from octoever.db.connector import DatabaseConnector
        from octoever.db.executor import SQLExecutor
        from octoever.fewshot.retriever import FewShotRetriever
        from octoever.fewshot.store import FewShotStore
        from octoever.prompt.store import PromptTemplateStore
        from octoever.schema.retriever import SchemaRetriever

        # Setup mocks similar to test_api.py
        class MockEngine:
            mode, model = "direct", "mock"
            async def generate_sql(self, question, schema_prompt, fewshot_prompt="", dialect="SQL",
                             conversation_history="", system_prompt_template=None,
                             user_prompt_template=None, temperature=None, last_sql="",
                             on_chunk=None):
                from octoever.llm.base import GenerationResult
                return GenerationResult(sql="SELECT * FROM users", tokens_used=10, model="mock")
            async def explain_sql(self, sql, schema_prompt):
                return "explanation"
            async def fix_sql(self, sql, error_message, schema_prompt, on_chunk=None):
                from octoever.llm.base import GenerationResult
                return GenerationResult(sql=sql, tokens_used=5, model="mock")

        # Reset globals（monkeypatch 提前创建，用于受管重置 deps 模块级缓存）
        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(m, "_validator", None)
        monkeypatch.setattr(m, "_engine", {})
        m._clear_tenant_caches()
        m._SCHEMA_INDEXED = {}

        with tempfile.TemporaryDirectory() as tmp:
            # Setup test DB
            import tempfile as tf
            dbfile = tf.NamedTemporaryFile(suffix=".db", delete=False)
            from sqlalchemy import create_engine, text
            eng = create_engine(f"sqlite:///{dbfile.name}")
            with eng.connect() as conn:
                conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)"))
                conn.execute(text("INSERT INTO users VALUES (1, 'Alice')"))
                conn.commit()

            mock_emb = __import__('tests.conftest', fromlist=['MockEmbeddingProvider']).MockEmbeddingProvider(dimension=64)

            # Wire up singletons
            _connector = DatabaseConnector(f"sqlite:///{dbfile.name}")
            # deps 模块无 _connector/_executor 属性（已迁 tenant_connector），用 raising=False 动态注入
            monkeypatch.setattr(m, "_connector", _connector, raising=False)
            monkeypatch.setattr(m, "_executor", SQLExecutor(_connector.engine), raising=False)
            _schema_retriever = SchemaRetriever(provider=mock_emb, persist_dir=str(Path(tmp)/"chroma"))
            _fewshot_store = FewShotStore(file_path=str(Path(tmp)/"fewshot.json"))
            _fewshot_store._examples = {}
            _fewshot_retriever = FewShotRetriever(store=_fewshot_store, provider=mock_emb, persist_dir=str(Path(tmp)/"chroma"))
            _conversation_store = ConversationStore(file_path=str(Path(tmp)))
            _prompt_store = PromptTemplateStore(file_path=str(Path(tmp)/"prompts.json"))
            m._SCHEMA_INDEXED = {"default\0\0": False}
            # SchemaRetriever.retrieve_prompt() 内部 new DatabaseConnector() 使用此 URL
            monkeypatch.setattr("octoever.config.settings.database_url", f"sqlite:///{dbfile.name}")
            monkeypatch.setattr(m, "get_connector", lambda tid="default", datasource_id=None, db_name=None: m._connector)
            monkeypatch.setattr(m, "get_executor", lambda tid="default", datasource_id=None, db_name=None: m._executor)
            monkeypatch.setattr(m, "get_schema_retriever", lambda tid="default", datasource_id=None, db_name=None: _schema_retriever)
            monkeypatch.setattr(m, "get_fewshot_store", lambda tid="default": _fewshot_store)
            monkeypatch.setattr(m, "get_fewshot_retriever", lambda tid="default": _fewshot_retriever)
            monkeypatch.setattr(m, "get_conversation_store", lambda tid="default": _conversation_store)
            monkeypatch.setattr(m, "get_prompt_store", lambda tid="default": _prompt_store)
            monkeypatch.setattr(m, "get_cache", lambda tid="default", datasource_id=None, db_name=None: None)
            monkeypatch.setattr(m, "get_history_store", lambda tid="default": None)
            monkeypatch.setattr(m, "get_annotation_store", lambda tid="default": None)
            monkeypatch.setattr(m, "get_stats_aggregator", lambda tid="default": None)
            monkeypatch.setattr(m, "get_engine", lambda tid="default", datasource_id=None, db_name=None: MockEngine())
            # pipeline.py 直接 import 了这些函数，需额外 patch
            monkeypatch.setattr("octoever.api.pipeline.get_engine", lambda tid="default", datasource_id=None, db_name=None: MockEngine())
            monkeypatch.setattr("octoever.api.pipeline.get_connector", lambda tid="default", datasource_id=None, db_name=None: m._connector)
            monkeypatch.setattr("octoever.api.pipeline.get_executor", lambda tid="default", datasource_id=None, db_name=None: m._executor)

            test_app = FastAPI()
            test_app.include_router(_sse_router)
            client = TestClient(test_app)

            # Perform SSE request
            with client.stream("POST", "/api/v1/query/stream", json={
                "question": "查询所有用户", "execute": False, "dialect": "SQL",
            }) as resp:
                assert resp.status_code == 200
                assert "text/event-stream" in resp.headers.get("content-type", "")

                # Read all events
                body = b""
                for chunk in resp.iter_bytes():
                    body += chunk
                text = body.decode("utf-8")

                # Verify event structure
                assert "stage" in text
                assert "schema" in text
                assert "llm" in text
                assert "validation" in text
                assert "done" in text
                assert "SELECT * FROM users" in text

            monkeypatch.undo()


class TestTemplatePageCacheHeaders:
    """模板页统一禁用浏览器缓存。

    回归背景：/board 等模板页不以 .html 结尾，既走不到 NoCacheStaticMiddleware 的 html
    分支，_PAGES 路由此前又只为部分页面显式设 Cache-Control，导致这些页面被浏览器启发式
    缓存——前端改动后用户刷新仍看到旧页面（例如分享按钮一直不出现）。
    """

    def test_board_page_no_cache(self):
        from octoever.main import app

        client = TestClient(app)
        r = client.get("/board")
        assert r.status_code == 200
        assert "no-cache, no-store, must-revalidate" in r.headers.get("cache-control", "")

    def test_login_page_no_cache(self):
        from octoever.main import app

        client = TestClient(app)
        r = client.get("/login")
        assert r.status_code == 200
        assert "no-cache, no-store, must-revalidate" in r.headers.get("cache-control", "")


# Helper for test apps
from fastapi import FastAPI

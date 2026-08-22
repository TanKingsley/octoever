"""
API 集成测试 —— 端到端测试 FastAPI 路由，完整 Mock LLM 和 DB。
"""

from __future__ import annotations

import tempfile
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
                           user_prompt_template=None, temperature=None, last_sql="",
                           on_chunk=None):
        from octoever.llm.base import GenerationResult
        return GenerationResult(
            sql=MOCK_SQL, explanation="",
            raw_response=f"```sql\n{MOCK_SQL}\n```",
            tokens_used=42, model="mock-model",
        )

    async def explain_sql(self, sql, schema_prompt):
        return MOCK_EXPLANATION

    async def fix_sql(self, sql, error_message, schema_prompt, on_chunk=None):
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
    from octoever.fewshot.retriever import FewShotRetriever
    from octoever.fewshot.store import FewShotStore
    from octoever.schema.retriever import SchemaRetriever

    _, db_url = _create_test_engine()
    import tempfile as _tmp
    _chroma_tmpdir = _tmp.mkdtemp(prefix="nl2sql_test_chroma_")

    _connector_cache = None
    def _mock_connector():
        nonlocal _connector_cache
        if _connector_cache is None:
            _connector_cache = DatabaseConnector(db_url)
        return _connector_cache

    _executor_cache = None
    def _mock_executor():
        nonlocal _executor_cache
        if _executor_cache is None:
            _executor_cache = SQLExecutor(_mock_connector().engine)
        return _executor_cache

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
    monkeypatch.setattr("octoever.api.deps.get_engine", lambda tid="default": mock_engine)
    # routes_query / pipeline 通过 from .deps import get_engine 直接绑定了引用，
    # 单独 patch deps 不生效，需同时 patch 各模块中的本地引用
    monkeypatch.setattr("octoever.api.routes_query.get_engine", lambda tid="default": mock_engine)
    monkeypatch.setattr("octoever.api.pipeline.get_engine", lambda tid="default": mock_engine)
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

    # 表概览隔离：meta/SQL 测试不触发 db_profile 的 LLM 生成与 data/ 落盘
    # （get_db_profile 名字在 routes_query/pipeline import 时已绑定，需各模块分别 patch）
    async def _no_db_profile(tenant_id="default", *, persist_dir=None):
        return ""
    monkeypatch.setattr("octoever.db.db_profile.get_db_profile", _no_db_profile)
    monkeypatch.setattr("octoever.api.routes_query.get_db_profile", _no_db_profile)
    monkeypatch.setattr("octoever.api.pipeline.get_db_profile", _no_db_profile)

    # routes_query / routes_crud_training 直接 import 了这些函数，需额外 patch 本地引用
    # （routes_crud 现在是纯 router 聚合，不再持有 store 函数，无需 patch）
    monkeypatch.setattr("octoever.api.routes_query.get_fewshot_store", _mock_fewshot_store)
    monkeypatch.setattr("octoever.api.routes_query.get_fewshot_retriever", _mock_fewshot_retriever)
    monkeypatch.setattr("octoever.api.routes_crud_training.get_fewshot_store", _mock_fewshot_store)
    monkeypatch.setattr("octoever.api.routes_crud_training.get_fewshot_retriever", _mock_fewshot_retriever)

    # 重置 deps 模块级缓存单例（_engine 现在是 dict；_connector/_executor 已迁 tenant_connector）
    monkeypatch.setattr(deps, "_validator", None)
    monkeypatch.setattr(deps, "_engine", {})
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
        assert data["confidence"] is not None

    def test_compute_signals_called_once(self, client, monkeypatch):
        """回归：6.6 置信度预评分已删除，compute_signals 每个查询只调一次（此前 2 次）。"""
        from octoever.confidence import scorer as scorer_mod

        calls: list = []
        orig = scorer_mod.compute_signals

        def counting(*args, **kwargs):
            calls.append(args)
            return orig(*args, **kwargs)

        monkeypatch.setattr(scorer_mod, "compute_signals", counting)

        resp = client.post("/api/v1/query", json={
            "question": "查询所有用户",
            "execute": False,
            "include_explanation": False,
        })
        assert resp.status_code == 200
        assert len(calls) == 1, f"compute_signals 应只调用 1 次，实际 {len(calls)} 次"

    def test_multi_candidate_parallel_count(self, client, monkeypatch):
        """回归：sql_gen_candidates=3 时应并行生成 3 路候选（wall-clock 不变，提升选对概率）。"""
        from octoever.config import settings as _s

        monkeypatch.setattr(_s, "sql_gen_candidates", 3)
        orig = MockEngine.generate_sql
        gen_calls: list = []

        async def counting(self, *args, **kwargs):
            gen_calls.append(args)
            return await orig(self, *args, **kwargs)

        monkeypatch.setattr(MockEngine, "generate_sql", counting)

        resp = client.post("/api/v1/query", json={
            "question": "查询所有用户",
            "execute": False,
            "include_explanation": False,
        })
        assert resp.status_code == 200
        assert len(gen_calls) == 3, f"应生成 3 路候选，实际 {len(gen_calls)} 次"

    def test_semantic_check_runs_on_medium_confidence(self, client, monkeypatch):
        """中间分置信度触发 LLM 语义校验（与解读/追问并行），结果收敛到最终置信度。"""
        from octoever.confidence import scorer as scorer_mod

        class BadColumnEngine(MockEngine):
            async def generate_sql(self, *args, **kwargs):
                from octoever.llm.base import GenerationResult
                return GenerationResult(sql="SELECT bad_col FROM users", tokens_used=10, model="mock")

        monkeypatch.setattr("octoever.api.deps.get_engine", lambda tid="default": BadColumnEngine())
        monkeypatch.setattr("octoever.api.pipeline.get_engine", lambda tid="default": BadColumnEngine())

        sem_calls: list = []
        orig = scorer_mod.semantic_check

        async def fake_semantic_check(*args, **kwargs):
            sem_calls.append(kwargs)
            return "REJECT", "字段不存在"

        monkeypatch.setattr(scorer_mod, "semantic_check", fake_semantic_check)

        resp = client.post("/api/v1/query", json={
            "question": "查询所有用户",
            "execute": False,
            "include_explanation": False,
        })
        assert resp.status_code == 200
        assert len(sem_calls) == 1, f"medium 置信度应触发语义校验，实际 {len(sem_calls)} 次"
        data = resp.json()
        assert data["confidence"] is not None
        assert data["confidence"]["semantic_check"] == "REJECT"
        assert data["confidence"]["score"] <= 39, "REJECT 应把最终分压到 39 以下"

    def test_deterministic_table_repair_skips_llm(self, client, monkeypatch):
        """回归：幻觉表（order→orders）由本地确定性修复改对，不触发 LLM 修复。"""
        class HallucinatedTableEngine(MockEngine):
            async def generate_sql(self, *args, **kwargs):
                from octoever.llm.base import GenerationResult
                return GenerationResult(sql="SELECT * FROM order", tokens_used=10, model="mock")

        fix_calls: list = []
        orig_fix = MockEngine.fix_sql

        async def counting_fix(self, *args, **kwargs):
            fix_calls.append(args)
            return await orig_fix(self, *args, **kwargs)

        monkeypatch.setattr(MockEngine, "fix_sql", counting_fix)
        monkeypatch.setattr("octoever.api.deps.get_engine",
                            lambda tid="default": HallucinatedTableEngine())
        monkeypatch.setattr("octoever.api.pipeline.get_engine",
                            lambda tid="default": HallucinatedTableEngine())

        resp = client.post("/api/v1/query", json={
            "question": "查询所有用户",
            "execute": True,
            "include_explanation": False,
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["sql"] == "SELECT * FROM orders"
        assert data["validation_errors"] == []
        assert data["retry_count"] == 1
        assert data["executed"] is True
        assert fix_calls == [], f"确定性修复应跳过 LLM 修复，实际调用 {len(fix_calls)} 次"

    def test_repair_fixes_table_but_bad_column_falls_to_llm(self, client, monkeypatch):
        """回归（P0）：确定性修复只改表名不改字段——order→orders 后 order_id 仍幻觉，
        必须交 LLM 修复且修复不过不得执行（此前字段错误一路穿透到数据库才暴露）。"""
        class HallucinatedColEngine(MockEngine):
            async def generate_sql(self, *args, **kwargs):
                from octoever.llm.base import GenerationResult
                return GenerationResult(
                    sql="SELECT order_id, total FROM order WHERE user_id = 1",
                    tokens_used=10, model="mock")

        fix_calls: list = []
        orig_fix = MockEngine.fix_sql

        async def counting_fix(self, *args, **kwargs):
            fix_calls.append((kwargs.get("sql"), kwargs.get("error_message")))
            return await orig_fix(self, *args, **kwargs)

        monkeypatch.setattr(MockEngine, "fix_sql", counting_fix)
        monkeypatch.setattr("octoever.api.deps.get_engine",
                            lambda tid="default": HallucinatedColEngine())
        monkeypatch.setattr("octoever.api.pipeline.get_engine",
                            lambda tid="default": HallucinatedColEngine())

        resp = client.post("/api/v1/query", json={
            "question": "查询订单金额",
            "execute": True,
            "include_explanation": False,
        })
        assert resp.status_code == 200
        data = resp.json()
        # 确定性修复把 order→orders（基底交给 LLM），字段 order_id 幻觉被字段校验拦下
        assert len(fix_calls) == 1, f"字段幻觉应触发 LLM 修复，实际 {len(fix_calls)} 次"
        fixed_base, err_msg = fix_calls[0]
        assert "orders" in fixed_base, f"LLM 修复应以修复版为基底，实际: {fixed_base}"
        assert "order_id" in err_msg, f"错误信息应包含幻觉字段，实际: {err_msg}"
        # MockEngine.fix_sql 原样返回 → 校验仍失败 → 不得执行
        assert data["executed"] is False
        assert any("order_id" in e for e in data["validation_errors"])

    def test_cache_hit_invalid_regenerates_then_repairs(self, client, monkeypatch):
        """回归（P0 缓存分支兜底）：缓存命中但 SQL 非法 → 重生成仍非法 → 必须走
        确定性修复/LLM 修复，不得 retries=0 直接放弃（15:02 现场场景）。"""
        from octoever.cache.semantic_cache import CacheResult

        class StaleCacheEngine(MockEngine):
            async def generate_sql(self, *args, **kwargs):
                from octoever.llm.base import GenerationResult
                # 重生成仍带幻觉字段（同现场：缓存脏 + 重生成继续编）
                return GenerationResult(
                    sql="SELECT order_id, total FROM orders WHERE user_id = 1",
                    tokens_used=10, model="mock")

        class StaleCache:
            async def lookup(self, question):
                # demo 时代残留脏缓存：表 order 不存在 + 字段 order_id 幻觉
                return CacheResult(
                    sql="SELECT order_id, total FROM order WHERE user_id = 1",
                    source="cache_direct")

            async def store(self, question, sql):
                pass

        fix_calls: list = []
        orig_fix = MockEngine.fix_sql

        async def counting_fix(self, *args, **kwargs):
            fix_calls.append((kwargs.get("sql"), kwargs.get("error_message")))
            return await orig_fix(self, *args, **kwargs)

        monkeypatch.setattr(MockEngine, "fix_sql", counting_fix)
        monkeypatch.setattr("octoever.api.deps.get_engine", lambda tid="default": StaleCacheEngine())
        monkeypatch.setattr("octoever.api.pipeline.get_engine", lambda tid="default": StaleCacheEngine())
        monkeypatch.setattr("octoever.api.deps.get_cache", lambda tid="default": StaleCache())
        monkeypatch.setattr("octoever.api.pipeline.get_cache", lambda tid="default": StaleCache())

        resp = client.post("/api/v1/query", json={
            "question": "查询用户订单",
            "execute": True,
            "include_explanation": False,
        })
        assert resp.status_code == 200
        data = resp.json()
        # 缓存 SQL 非法 → 已退出 from_cache；重生成仍非法 → 走修复兜底（不再 retries=0 放弃）
        assert data["from_cache"] is False
        assert len(fix_calls) == 1, f"缓存重生成失败后应触发修复兜底，实际 {len(fix_calls)} 次"
        assert "order_id" in fix_calls[0][1], f"修复错误信息应含幻觉字段: {fix_calls[0][1]}"
        assert data["retry_count"] == 1
        # MockEngine.fix_sql 原样返回 → 校验仍失败 → 不得执行
        assert data["executed"] is False
        assert any("order_id" in e for e in data["validation_errors"])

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

        class BadSQLEngine(MockEngine):
            async def generate_sql(self, *args, **kwargs):
                from octoever.llm.base import GenerationResult
                return GenerationResult(
                    sql="DELETE FROM users WHERE id=1",
                    tokens_used=10, model="mock",
                )

        monkeypatch.setattr("octoever.api.deps.get_engine", lambda tid="default": BadSQLEngine())
        monkeypatch.setattr("octoever.api.pipeline.get_engine", lambda tid="default": BadSQLEngine())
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

    def test_multiturn_followup_uses_effective_question(self, client, monkeypatch):
        """多轮追问：Step 0.5 判别为 follow_up 后改写为自包含问题，驱动生成；历史仍记原问题。"""
        from types import SimpleNamespace

        from octoever.conversation import contextualizer as ctx_mod
        from octoever.conversation.store import ConversationTurn

        turn = ConversationTurn(
            id="t1", conversation_id="conv-test", created_at="2026-08-20 10:00:00",
            question="不同地区的流入分布哪里最高？",
            sql="SELECT native_place, SUM(total_in_flow) FROM case_account GROUP BY native_place",
            row_count=10, key_insight="安徽省最高",
        )

        class FakeConvStore:
            def __init__(self):
                self.added = []

            def get_query_turns(self, conv_id, limit=5):
                return [turn]

            def build_context_prompt(self, conv_id):
                return "## 对话上下文"

            def get_turns(self, conv_id, limit=1):
                return [turn]

            def create(self, title=""):
                return SimpleNamespace(id="conv-test")

            def add_turn(self, *a, **k):
                self.added.append(a)

        fake_store = FakeConvStore()
        # Step 0.5 走 conversation.store.get_conversation_store（独立导入路径），
        # Step 4/8 走 pipeline 模块级引用
        monkeypatch.setattr("octoever.conversation.store.get_conversation_store", lambda tid="default": fake_store)
        monkeypatch.setattr("octoever.api.pipeline.get_conversation_store", lambda tid="default": fake_store)

        # 固定上下文理解结果：判别 follow_up → 改写为自包含问题（含紧凑检索关键词）
        async def _fake_ctx(question, turns, *, intent="query", llm=None):
            from octoever.conversation.contextualizer import ContextResult
            return ContextResult(intent="query", relation="follow_up",
                                 effective_question="浙江省的流入分布情况如何",
                                 retrieval_query="浙江 地区 流入 分布", rewritten=True)

        monkeypatch.setattr(ctx_mod, "contextualize", _fake_ctx)

        # 捕获生成阶段实际拿到的 question
        orig_gen = MockEngine.generate_sql
        captured: dict = {}

        async def _spy_gen(self, question, *a, **k):
            captured["question"] = question
            return await orig_gen(self, question, *a, **k)

        monkeypatch.setattr(MockEngine, "generate_sql", _spy_gen)

        # 捕获 few-shot 检索收到的关键词（方案 b：应为紧凑 retrieval_query）
        retrieval_captured: dict = {}

        class _SpyRetriever:
            async def retrieve_prompt(self, question, top_k=5, **k):
                retrieval_captured["question"] = question
                return "-- ref: SELECT native_place, SUM(total_in_flow) FROM case_account GROUP BY native_place"

        monkeypatch.setattr("octoever.api.pipeline.get_fewshot_retriever",
                            lambda tid="default": _SpyRetriever())

        resp = client.post("/api/v1/query", json={
            "question": "那浙江的呢？",
            "conversation_id": "conv-test",
            "execute": False,
            "include_explanation": False,
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["question"] == "那浙江的呢？"                          # 展示用原问题
        assert data["effective_question"] == "浙江省的流入分布情况如何"      # 改写后问题透出
        assert data["retrieval_query"] == "浙江 地区 流入 分布"             # 检索关键词透出
        assert captured["question"] == "浙江省的流入分布情况如何"            # 生成用的是改写后问题
        assert retrieval_captured["question"] == "浙江 地区 流入 分布"       # few-shot 检索用紧凑关键词
        assert any("那浙江的呢？" in str(a) for a in fake_store.added)     # 历史记录用原问题

    def test_multiturn_independent_keeps_question(self, client, monkeypatch):
        """多轮自包含/换话题问题：不改写，effective == 原问题。"""
        from types import SimpleNamespace

        from octoever.conversation import contextualizer as ctx_mod
        from octoever.conversation.store import ConversationTurn

        turn = ConversationTurn(
            id="t1", conversation_id="conv-test", created_at="2026-08-20 10:00:00",
            question="不同地区的流入分布哪里最高？",
            sql="SELECT native_place, SUM(total_in_flow) FROM case_account GROUP BY native_place",
            row_count=10, key_insight="安徽省最高",
        )

        class FakeConvStore:
            def get_query_turns(self, conv_id, limit=5):
                return [turn]

            def build_context_prompt(self, conv_id):
                return ""

            def get_turns(self, conv_id, limit=1):
                return [turn]

            def create(self, title=""):
                return SimpleNamespace(id="conv-test")

            def add_turn(self, *a, **k):
                return None

        monkeypatch.setattr("octoever.conversation.store.get_conversation_store", lambda tid="default": FakeConvStore())
        monkeypatch.setattr("octoever.api.pipeline.get_conversation_store", lambda tid="default": FakeConvStore())

        async def _fake_ctx(question, turns, *, intent="query", llm=None):
            from octoever.conversation.contextualizer import ContextResult
            return ContextResult(intent="query", relation="independent",
                                 effective_question=question, rewritten=False)

        monkeypatch.setattr(ctx_mod, "contextualize", _fake_ctx)

        orig_gen = MockEngine.generate_sql
        captured: dict = {}

        async def _spy_gen(self, question, *a, **k):
            captured["question"] = question
            return await orig_gen(self, question, *a, **k)

        monkeypatch.setattr(MockEngine, "generate_sql", _spy_gen)

        resp = client.post("/api/v1/query", json={
            "question": "帮我查一下张某的涉案流水",
            "conversation_id": "conv-test",
            "execute": False,
            "include_explanation": False,
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["effective_question"] == "帮我查一下张某的涉案流水"
        assert data["retrieval_query"] == "帮我查一下张某的涉案流水"   # 独立问题：检索词回退到完整问题
        assert captured["question"] == "帮我查一下张某的涉案流水"


class TestMetaShortCircuit:
    """元数据/闲聊问题在路由层短路：不触发 SQL 生成流水线（普通 + SSE 端点都要）。"""

    def _spy_engine(self, monkeypatch):
        """给 MockEngine.generate_sql 加调用计数（meta 短路时不应被调用）。"""
        calls = []
        orig_gen = MockEngine.generate_sql

        async def _spy_gen(self, question, *a, **k):
            calls.append(question)
            return await orig_gen(self, question, *a, **k)

        monkeypatch.setattr(MockEngine, "generate_sql", _spy_gen)
        return calls

    def test_meta_short_circuits_non_stream(self, client, monkeypatch):
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={"question": "数据库有多少张表？"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["executed"] is True
        assert data["explanation"] == "数据库共有 2 张表"          # 测试库 users + orders
        assert sorted(r[0] for r in data["rows"]) == ["orders", "users"]  # 实时内省，无需 SQL
        assert data["row_count"] == 2
        assert calls == [], "meta 问题不应触发 SQL 生成"

    def test_meta_short_circuits_stream(self, client, monkeypatch):
        """SSE 端点同样短路 meta —— 回归：UI 走 /query/stream，此前 meta 会漏进 SQL 生成。"""
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query/stream", json={"question": "有多少张表？"})
        assert resp.status_code == 200
        body = resp.content.decode("utf-8")
        # 收集所有 SSE 事件
        events = []
        for line in body.split("\n"):
            if line.startswith("data: "):
                import json as _json
                events.append(_json.loads(line[6:]))
        assert len(events) >= 1
        done = [e for e in events if e.get("stage") == "done"]
        assert len(done) == 1, f"应恰好一个 done 事件，实际 {len(done)} 个"
        d = done[0]
        assert d["sql"].startswith("--")                     # 内省注释，非真实 SQL
        assert d["explanation"] == "数据库共有 2 张表"
        assert sorted(r[0] for r in d["rows"]) == ["orders", "users"]
        assert calls == [], "SSE 端点 meta 也不应触发 SQL 生成"

    def test_data_query_still_generates(self, client, monkeypatch):
        """回归：普通数据查询不被短路，仍走 SQL 生成。"""
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={"question": "查询所有用户的姓名", "execute": False})
        assert resp.status_code == 200
        assert resp.json()["sql"] == "SELECT * FROM users"
        assert len(calls) >= 1, "数据查询应触发 SQL 生成（不被短路）"

    def _patch_chat_llm(self, monkeypatch, text):
        """把闲聊/meta LLM 换成固定回复的 fake，避免真实 LLM 不稳定。"""
        from types import SimpleNamespace as _NS

        class _FakeChatLLM:
            async def ainvoke(self, messages):
                return _NS(content=text)

        monkeypatch.setattr("octoever.interpreter._get_light_llm",
                            lambda role="chat": _FakeChatLLM())

    def _patch_meta_llm(self, monkeypatch, chat_text, precheck_intent="meta"):
        """按 role 分发：precheck → 固定意图（让"介绍下X表"被判 meta），chat → meta 内容。"""
        from types import SimpleNamespace as _NS

        class _FakeLLM:
            def __init__(self, role):
                self._role = role

            async def ainvoke(self, messages):
                if self._role == "precheck":
                    return _NS(content=precheck_intent)
                return _NS(content=chat_text)

        monkeypatch.setattr("octoever.interpreter._get_light_llm",
                            lambda role="chat": _FakeLLM(role))

    def test_meta_specific_table_returns_single_card(self, client, monkeypatch):
        """回归：'介绍下XX表' 应返回该表的结构卡片，而非全表清单。
        meta 的 LLM 输出 `## TABLE users` 标记 → 切换到单表详情卡片。"""
        self._patch_meta_llm(monkeypatch, "用户表，存放用户基本信息。\n## TABLE users")
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={"question": "介绍下用户表吧"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["sql"] == "-- 表结构介绍：users"
        assert data["explanation"] == "用户表，存放用户基本信息。"
        assert data["columns"] == ["字段名", "类型", "说明"]
        names = [r[0] for r in data["rows"]]
        assert names == ["id", "name", "email"], f"应返回 users 的字段，实际 {names}"
        assert all(len(r) == 3 for r in data["rows"])
        assert calls == [], "单表介绍不应触发 SQL 生成"

    def test_meta_specific_table_unknown_falls_back_to_list(self, client, monkeypatch):
        """LLM 输出不存在的表名 → 安全回退为全表清单，不报错。"""
        self._patch_meta_llm(monkeypatch, "用户表介绍\n## TABLE not_exist")
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={"question": "介绍下用户表吧"})
        assert resp.status_code == 200
        data = resp.json()
        assert sorted(r[0] for r in data["rows"]) == ["orders", "users"]
        assert data["explanation"] == "数据库共有 2 张表"
        assert calls == []

    def test_meta_general_list_still_full_list(self, client, monkeypatch):
        """回归：泛指'有哪些表'仍输出全表清单，不因 meta LLM 有说明能力就切成单表。"""
        self._patch_chat_llm(monkeypatch, "users|用户表\norders|订单表")
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={"question": "数据库有哪些表？"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["explanation"] == "数据库共有 2 张表"
        assert sorted(r[0] for r in data["rows"]) == ["orders", "users"]
        # 全表清单模式：说明来自 LLM 的行 `表名|说明`
        desc_by_name = {r[0]: r[2] for r in data["rows"]}
        assert desc_by_name["users"] == "用户表"
        assert desc_by_name["orders"] == "订单表"
        assert calls == []

    def test_chat_short_circuits_non_stream(self, client, monkeypatch):
        """闲聊短路：返回纯文本回复，sql 为空，不触发 SQL 生成。"""
        self._patch_chat_llm(monkeypatch, "你好呀！有什么想查的？")
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={"question": "你好"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["sql"] == ""
        assert data["explanation"] == "你好呀！有什么想查的？"
        assert calls == [], "闲聊不应触发 SQL 生成"

    def test_chat_short_circuits_stream(self, client, monkeypatch):
        """SSE 端点闲聊同样短路（回归：UI 主走流式端点）。"""
        self._patch_chat_llm(monkeypatch, "在的，有什么数据要查？")
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query/stream", json={"question": "谢谢"})
        assert resp.status_code == 200
        import json as _json
        events = [_json.loads(l[6:]) for l in resp.content.decode("utf-8").split("\n") if l.startswith("data: ")]
        done = [e for e in events if e.get("stage") == "done"]
        assert len(done) == 1
        assert done[0]["sql"] == ""
        assert done[0]["explanation"] == "在的，有什么数据要查？"
        assert calls == [], "SSE 闲聊也不应触发 SQL 生成"


class TestBuildFixSchema:
    """_build_fix_schema 精简修复 schema 的行为（P0：fix_sql 提示词瘦身）。"""

    @staticmethod
    def _make_connector(db_path):
        from sqlalchemy import create_engine, text
        engine = create_engine(f"sqlite:///{db_path}")
        with engine.connect() as conn:
            conn.execute(text(
                "CREATE TABLE case_account (id INTEGER, account_type TEXT, total REAL)"
            ))
            conn.execute(text(
                "CREATE TABLE case_info (id INTEGER, name TEXT, amount REAL)"
            ))
            conn.execute(text(
                "CREATE TABLE orders (id INTEGER, account_id INTEGER, "
                "FOREIGN KEY (account_id) REFERENCES case_account(id))"
            ))
            conn.commit()
        from octoever.db.connector import DatabaseConnector
        return DatabaseConnector(f"sqlite:///{db_path}")

    def _patch_connector(self, monkeypatch, connector):
        monkeypatch.setattr("octoever.api.deps.get_connector", lambda tid="default": connector)
        monkeypatch.setattr("octoever.api.pipeline.get_connector", lambda tid="default": connector)

    def test_referenced_table_only(self, monkeypatch, tmp_path):
        """正常路径：只含 SQL 引用的真实表 + FK 邻居，不含 fallback 全量 schema。"""
        from octoever.api import pipeline
        db_path = tmp_path / "fix.db"
        self._patch_connector(monkeypatch, self._make_connector(str(db_path)))
        fallback = "FALLBACK-FULL-SCHEMA-MARKER"
        slim = pipeline._build_fix_schema(
            "SELECT account_type FROM case_account", "default", fallback)
        assert "[case_account]" in slim
        assert "FALLBACK-FULL-SCHEMA-MARKER" not in slim
        assert "-- 样例:" not in slim  # 修复 schema 不带样例行

    def test_fk_neighbor_included(self, monkeypatch, tmp_path):
        """FK 邻居纳入：修复 JOIN 需要关联表结构。"""
        from octoever.api import pipeline
        db_path = tmp_path / "fix.db"
        self._patch_connector(monkeypatch, self._make_connector(str(db_path)))
        slim = pipeline._build_fix_schema("SELECT o.id FROM orders o", "default", "FALLBACK")
        assert "[orders]" in slim
        assert "[case_account]" in slim  # orders.account_id -> case_account.id

    def test_hallucinated_table_lists_available(self, monkeypatch, tmp_path):
        """幻觉表：SQL 引用不存在的表时，附可用表清单 + 全量 DDL 防再编造。"""
        from octoever.api import pipeline
        db_path = tmp_path / "fix.db"
        self._patch_connector(monkeypatch, self._make_connector(str(db_path)))
        slim = pipeline._build_fix_schema(
            "SELECT account_type FROM accounts", "default", "FALLBACK")
        assert "accounts" in slim and "不存在" in slim
        assert "可用表:" in slim
        assert "[case_account]" in slim  # 全量 DDL 让模型从真实表里选对
        assert "FALLBACK" not in slim

    def test_no_references_falls_back(self, monkeypatch, tmp_path):
        """解析不到表引用时回退完整 schema_prompt，不劣化。"""
        from octoever.api import pipeline
        db_path = tmp_path / "fix.db"
        self._patch_connector(monkeypatch, self._make_connector(str(db_path)))
        fallback = "FALLBACK-UNUSED"
        assert pipeline._build_fix_schema("SELECT 1", "default", fallback) == fallback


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

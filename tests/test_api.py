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
                           on_chunk=None, on_prompt=None):
        # on_prompt：「原始完整 Prompt」事件用；替身不真调模型，所以不回调（只是别让形参对不上）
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
    def _mock_connector(tid="default", datasource_id=None, db_name=None):
        nonlocal _connector_cache
        if _connector_cache is None:
            _connector_cache = DatabaseConnector(db_url)
        return _connector_cache

    _executor_cache = None
    def _mock_executor(tid="default", datasource_id=None, db_name=None):
        nonlocal _executor_cache
        if _executor_cache is None:
            _executor_cache = SQLExecutor(_mock_connector().engine)
        return _executor_cache

    _schema_retriever_cache = None
    def _mock_schema_retriever(tid="default", datasource_id=None, db_name=None):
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
    monkeypatch.setattr("octoever.api.deps.get_engine", lambda tid="default", datasource_id=None, db_name=None: mock_engine)
    # routes_query / pipeline 通过 from .deps import get_engine 直接绑定了引用，
    # 单独 patch deps 不生效，需同时 patch 各模块中的本地引用
    monkeypatch.setattr("octoever.api.routes_query.get_engine", lambda tid="default", datasource_id=None, db_name=None: mock_engine)
    monkeypatch.setattr("octoever.api.pipeline.get_engine", lambda tid="default", datasource_id=None, db_name=None: mock_engine)
    monkeypatch.setattr("octoever.api.deps.get_connector", _mock_connector)
    monkeypatch.setattr("octoever.api.deps.get_executor", _mock_executor)
    monkeypatch.setattr("octoever.api.deps.get_schema_retriever", _mock_schema_retriever)
    monkeypatch.setattr("octoever.api.deps.get_fewshot_store", _mock_fewshot_store)
    monkeypatch.setattr("octoever.api.deps.get_fewshot_retriever", _mock_fewshot_retriever)
    monkeypatch.setattr("octoever.api.deps.get_cache", lambda tid="default", datasource_id=None, db_name=None: None)
    monkeypatch.setattr("octoever.api.deps.get_conversation_store", lambda tid="default": None)
    monkeypatch.setattr("octoever.api.deps.get_prompt_store", lambda tid="default": None)
    monkeypatch.setattr("octoever.api.deps.get_annotation_store", lambda tid="default": None)
    monkeypatch.setattr("octoever.api.deps.get_stats_aggregator", lambda tid="default": None)
    monkeypatch.setattr("octoever.api.deps._SCHEMA_INDEXED", {"default\0\0": False})

    # 表概览隔离：meta/SQL 测试不触发 db_profile 的 LLM 生成与 data/ 落盘
    # （get_db_profile 名字在 routes_query/pipeline import 时已绑定，需各模块分别 patch）
    async def _no_db_profile(tenant_id="default", *, datasource_id="", persist_dir=None):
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
    # ⚠️ 这里原本还有一行 `monkeypatch.setattr(_s, "api_key", "")` —— ② P0 删掉了
    # `settings.api_key`（死代码：只被从未注册的 `APIKeyMiddleware` 引用），但漏改了本行。
    # `monkeypatch.setattr` 对**不存在的属性**抛 `AttributeError` ⇒ 不是断言失败而是
    # **fixture 异常**，整个文件的用例全部 ERROR（64 个）。P0 的验收是人工 curl/界面，
    # 没跑全量 pytest，所以一直没人发现。设计稿 E18 当时数了 3 处，**这是漏掉的第 4 处**。
    monkeypatch.setattr(_s, "rate_limit_per_minute", 0)
    # 隔离真实 .env 的 LLM_MODELS：RAG 走池的测试在自己用例里显式覆盖（否则现有打桩 _get_light_llm 的用例会 build 真实池）
    monkeypatch.setattr(_s, "llm_models", "")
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

        monkeypatch.setattr("octoever.api.deps.get_engine", lambda tid="default", datasource_id=None, db_name=None: BadColumnEngine())
        monkeypatch.setattr("octoever.api.pipeline.get_engine", lambda tid="default", datasource_id=None, db_name=None: BadColumnEngine())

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
                            lambda tid="default", datasource_id=None, db_name=None: HallucinatedTableEngine())
        monkeypatch.setattr("octoever.api.pipeline.get_engine",
                            lambda tid="default", datasource_id=None, db_name=None: HallucinatedTableEngine())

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
                            lambda tid="default", datasource_id=None, db_name=None: HallucinatedColEngine())
        monkeypatch.setattr("octoever.api.pipeline.get_engine",
                            lambda tid="default", datasource_id=None, db_name=None: HallucinatedColEngine())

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
        monkeypatch.setattr("octoever.api.deps.get_engine", lambda tid="default", datasource_id=None, db_name=None: StaleCacheEngine())
        monkeypatch.setattr("octoever.api.pipeline.get_engine", lambda tid="default", datasource_id=None, db_name=None: StaleCacheEngine())
        monkeypatch.setattr("octoever.api.deps.get_cache", lambda tid="default", datasource_id=None, db_name=None: StaleCache())
        monkeypatch.setattr("octoever.api.pipeline.get_cache", lambda tid="default", datasource_id=None, db_name=None: StaleCache())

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

    def test_query_with_max_rows(self, client):
        """max_rows 端到端生效：请求透传到执行器并限制返回行数。"""
        resp = client.post("/api/v1/query", json={
            "question": "查询所有用户",
            "execute": True,
            "max_rows": 1,
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["executed"] is True
        assert data["row_count"] == 1
        assert data["truncated"] is True

    def test_validation_failure_blocks_execution(self, client, monkeypatch):
        """DELETE 等禁止语句应被 AST 校验拦截。"""

        class BadSQLEngine(MockEngine):
            async def generate_sql(self, *args, **kwargs):
                from octoever.llm.base import GenerationResult
                return GenerationResult(
                    sql="DELETE FROM users WHERE id=1",
                    tokens_used=10, model="mock",
                )

        monkeypatch.setattr("octoever.api.deps.get_engine", lambda tid="default", datasource_id=None, db_name=None: BadSQLEngine())
        monkeypatch.setattr("octoever.api.pipeline.get_engine", lambda tid="default", datasource_id=None, db_name=None: BadSQLEngine())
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

            # 🔴 两口径**刻意不同**：Step 0.5 必须从 get_context_turns 拿轮次。
            # 这里把 get_query_turns 置空 —— 一旦有人把 Step 0.5 改回去，
            # 改写就不会发生，本用例当场变红（否则两个方法返回值相同，改回去也叫不醒任何人）。
            def get_query_turns(self, conv_id, limit=5):
                return []

            # Step 0.5 走 get_context_turns（含 meta 轮），与 get_query_turns 是两个口径
            def get_context_turns(self, conv_id, limit=5):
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

            # Step 0.5 走 get_context_turns（含 meta 轮），与 get_query_turns 是两个口径
            def get_context_turns(self, conv_id, limit=5):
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


class TestPipelineDocInjection:
    """NL2SQL 管线业务文档注入：仅当请求显式指定 kb_id/folder_id 才注入，
    绝不隐式使用租户默认知识库（默认库只服务 RAG 问答）。"""

    def _patch_pipeline_store(self, monkeypatch):
        """打桩 DocStore.retrieve：记录 kb_id 调用并返回固定文档。"""
        class _Spy:
            seen: list = []

            def __init__(self, provider=None):
                pass

            async def retrieve(self, question, kb_id=None, top_k=None, search_method=None):
                _Spy.seen.append(kb_id)
                return "业务文档：受害人账户按 victim_account 字段统计，受理部门为经侦大队。"

        _Spy.seen = []
        monkeypatch.setattr("octoever.utils.doc_store.DocStore", _Spy)
        return _Spy

    def test_resolve_folder_kb_ids_unit(self):
        """共享解析函数：文件夹 → 其下全部知识库 id 列表，跨租户隔离。"""
        from datetime import datetime as _dt
        from octoever.models.base import get_meta_session
        from octoever.models.kb import DocFolder, KnowledgeBase

        session = get_meta_session()
        try:
            session.add(DocFolder(id='fld_unit_1', tenant_id='default', name='单位夹'))
            session.add(KnowledgeBase(id='kb_unit_a', tenant_id='default', name='库A',
                                      folder_id='fld_unit_1', created_at=_dt.utcnow()))
            session.add(KnowledgeBase(id='kb_unit_b', tenant_id='default', name='库B',
                                      folder_id='fld_unit_1', created_at=_dt.utcnow()))
            session.add(KnowledgeBase(id='kb_other', tenant_id='default', name='库C',
                                      created_at=_dt.utcnow()))
            session.commit()
        finally:
            session.close()

        from octoever.utils.doc_store import resolve_folder_kb_ids
        assert sorted(resolve_folder_kb_ids("default", "fld_unit_1")) == ["kb_unit_a", "kb_unit_b"]
        assert resolve_folder_kb_ids("default", "fld_unit_ghost") == []

    def test_explicit_kb_id_injects_doc(self, client, monkeypatch):
        """显式 kb_id：retrieve 收到该 kb_id（SQL 生成注入业务背景）。"""
        _Spy = self._patch_pipeline_store(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "查询所有用户", "execute": False,
            "include_explanation": False, "kb_id": "kb_doc1"})
        assert resp.status_code == 200
        assert resp.json()["sql"] == MOCK_SQL
        assert _Spy.seen == ["kb_doc1"], "显式 kb_id 应传给 DocStore.retrieve"

    def test_folder_resolves_to_kb_list_in_pipeline(self, client, monkeypatch):
        """显式 folder_id：解析为其下全部知识库 id 列表，跨库检索。"""
        from datetime import datetime as _dt
        from octoever.models.base import get_meta_session
        from octoever.models.kb import DocFolder, KnowledgeBase

        session = get_meta_session()
        try:
            session.add(DocFolder(id='fld_pipe_1', tenant_id='default', name='管线测试夹'))
            session.add(KnowledgeBase(id='kb_pipe_a', tenant_id='default', name='库甲',
                                      folder_id='fld_pipe_1', created_at=_dt.utcnow()))
            session.add(KnowledgeBase(id='kb_pipe_b', tenant_id='default', name='库乙',
                                      folder_id='fld_pipe_1', created_at=_dt.utcnow()))
            session.commit()
        finally:
            session.close()

        _Spy = self._patch_pipeline_store(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "查询所有用户", "execute": False, "folder_id": "fld_pipe_1"})
        assert resp.status_code == 200
        assert resp.json()["sql"] == MOCK_SQL
        assert _Spy.seen == [["kb_pipe_a", "kb_pipe_b"]], "文件夹应解析为 kb_id 列表跨库检索"

    def test_no_kb_selected_skips_retrieve(self, client, monkeypatch):
        """未显式选择知识库：绝不用默认库检索（默认库只服务 RAG 问答）。"""
        class _Never:
            def __init__(self, provider=None):
                pass

            async def retrieve(self, question, kb_id=None, top_k=None, search_method=None):
                raise AssertionError("未显式选择知识库时不应调用 retrieve（禁止隐式默认库）")

        monkeypatch.setattr("octoever.utils.doc_store.DocStore", _Never)
        resp = client.post("/api/v1/query", json={
            "question": "查询所有用户", "execute": False,
            "include_explanation": False})
        assert resp.status_code == 200
        assert resp.json()["sql"] == MOCK_SQL

    def test_empty_folder_skips_retrieve(self, client, monkeypatch):
        """显式 folder 但其下无知识库：跳过检索、不回退默认库。"""
        from octoever.models.base import get_meta_session
        from octoever.models.kb import DocFolder

        session = get_meta_session()
        try:
            session.add(DocFolder(id='fld_pipe_empty', tenant_id='default', name='空夹'))
            session.commit()
        finally:
            session.close()

        class _Never:
            def __init__(self, provider=None):
                pass

            async def retrieve(self, question, kb_id=None, top_k=None, search_method=None):
                raise AssertionError("空文件夹不应触发检索")

        monkeypatch.setattr("octoever.utils.doc_store.DocStore", _Never)
        resp = client.post("/api/v1/query", json={
            "question": "查询所有用户", "execute": False, "folder_id": "fld_pipe_empty"})
        assert resp.status_code == 200
        assert resp.json()["sql"] == MOCK_SQL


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


class TestRagMode:
    """RAG 问答模式：直接基于知识库文档回答，跳过意图分类与 SQL 管线。

    核心断言：sql 恒为空、sources 正确、绝不触发 MockEngine.generate_sql。
    """

    HITS = [
        {"text": "受害人账户按案发金额排序统计……", "score": 0.87, "source": "vector",
         "doc_id": "doc_a", "doc_name": "反诈预警处置流程.md", "chunk_index": 3},
        {"text": "涉案银行卡号归属规则……", "score": 0.74, "source": "hybrid",
         "doc_id": "doc_b", "doc_name": "常见诈骗话术清单.xlsx", "chunk_index": 12},
    ]

    def _spy_engine(self, monkeypatch):
        """给 MockEngine.generate_sql 加调用计数（RAG 短路时不应被调用）。"""
        calls = []
        orig_gen = MockEngine.generate_sql

        async def _spy_gen(self, question, *a, **k):
            calls.append(question)
            return await orig_gen(self, question, *a, **k)

        monkeypatch.setattr(MockEngine, "generate_sql", _spy_gen)
        return calls

    def _patch_rag_llm(self, monkeypatch, text, context_text=None, context_log=None):
        """把 _get_light_llm 换成固定回复的 fake。

        - role=rag / 其它 → 返回 text（RAG 生成答案 / 自检）；
        - role=context（多轮改写）且给了 context_text → 返回该 JSON 文本；
          context_log 非 None 时记录每次 context 调用的完整 prompt（供断言改写发生与否）。
        """
        from types import SimpleNamespace as _NS

        class _FakeLLM:
            def __init__(self, answer, log=None):
                self._answer = answer
                self._log = log
                self.model_name = "fake-rag-model"
                self.temperature = 0.3

            async def ainvoke(self, messages):
                if self._log is not None:
                    prompt = (messages[-1].content
                              if hasattr(messages[-1], "content") else str(messages[-1]))
                    self._log.append(prompt)
                return _NS(content=self._answer)

            @property
            def async_client(self):
                # 支持 astream_completion（RAG SSE 流式生成答案）：create 一次性吐回整段 answer
                answer = self._answer

                class _Delta:
                    content = answer
                    reasoning_content = ""

                class _Choice:
                    def __init__(self):
                        self.delta = _Delta()

                class _Chunk:
                    def __init__(self):
                        self.choices = [_Choice()]
                        self.usage = None

                class _Client:
                    async def create(self, **payload):
                        async def _gen():
                            yield _Chunk()
                        return _gen()

                return _Client()

        def _factory(role="rag"):
            if role == "context" and context_text is not None:
                return _FakeLLM(context_text, context_log)
            return _FakeLLM(text)

        monkeypatch.setattr("octoever.interpreter._get_light_llm", _factory)

    def _patch_doc_store(self, monkeypatch, hits):
        """打桩 get_doc_store：test_retrieve 返回固定 hits；hits 为异常实例时抛出。"""
        class _FakeDocStore:
            def __init__(self, h):
                self._h = h

            async def test_retrieve(self, question, rerank=False, kb_id=None,
                                    top_k=None, search_method=None):
                if isinstance(self._h, Exception):
                    raise self._h
                return self._h

        monkeypatch.setattr("octoever.utils.doc_store.get_doc_store",
                            lambda tenant_id="default": _FakeDocStore(hits))

    def _patch_doc_store_spy(self, monkeypatch):
        """打桩 get_doc_store 并记录 test_retrieve 调用（验证检索开关）。"""
        calls = []

        class _FakeDocStore:
            async def test_retrieve(self, *a, **k):
                calls.append((a, k))
                return []

        monkeypatch.setattr("octoever.utils.doc_store.get_doc_store",
                            lambda tenant_id="default": _FakeDocStore())
        return calls

    def test_rag_non_stream_hit_returns_sources(self, client, monkeypatch):
        self._patch_rag_llm(monkeypatch, "知识库答案：受害人账户……")
        self._patch_doc_store(monkeypatch, self.HITS)
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "受害人账户怎么统计？", "qa_mode": "rag"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["sql"] == ""
        assert data["executed"] is False
        assert data["explanation"] == "知识库答案：受害人账户……"
        assert len(data["sources"]) == 2
        assert data["sources"][0]["doc_name"] == "反诈预警处置流程.md"
        assert data["sources"][0]["score"] == 0.87
        assert data["sources"][1]["doc_name"] == "常见诈骗话术清单.xlsx"
        assert calls == [], "RAG 不应触发 SQL 生成"

    def test_rag_persists_evidence_to_db(self, client, monkeypatch):
        """RAG 召回证据（snippets/sources/reliability/self_check）应随轮次落库，
        重放会话时能完整还原知识库问答卡。"""
        self._patch_rag_llm(monkeypatch, "知识库答案：受害人账户……")
        self._patch_doc_store(monkeypatch, self.HITS)
        resp = client.post("/api/v1/query", json={
            "question": "受害人账户怎么统计？", "qa_mode": "rag"})
        assert resp.status_code == 200

        from octoever.api.deps import get_history_store
        from octoever.conversation.store import get_conversation_store
        # 历史走 deps（未 patch）；对话走 conversation.store 真实实现
        # （client fixture 把 deps.get_conversation_store patch 成 None 以隔离上下文）
        hist = get_history_store("default").list_all()
        rag_entries = [e for e in hist if e.analysis_type == "rag"]
        assert len(rag_entries) == 1, "RAG 回答应写入历史"
        rm = rag_entries[0].rag_meta
        assert rm.get("snippets"), "历史应落库召回片段"
        assert rm["snippets"][0]["doc_name"] == "反诈预警处置流程.md"
        assert rm["snippets"][0]["text"] == self.HITS[0]["text"]
        assert rm.get("reliability"), "历史应落库可靠性/依据召回"
        assert "self_check" in rm, "历史应落库自检键（值可为空——模型自检降级时为空 dict）"

        turns = get_conversation_store("default").get_all_turns(
            get_conversation_store("default").list_all()[0].id)
        rag_turns = [t for t in turns if t.analysis_type == "rag"]
        assert len(rag_turns) == 1, "RAG 轮次应写入对话"
        t_rm = rag_turns[0].rag_meta
        assert t_rm.get("snippets") and t_rm["snippets"][0]["doc_name"] == "反诈预警处置流程.md"
        assert t_rm.get("reliability") and "self_check" in t_rm

    def test_rag_stream_hit_returns_sources_in_done(self, client, monkeypatch):
        """SSE 端点：done 事件携带 sources，且先有 stage=rag 检索事件。"""
        self._patch_rag_llm(monkeypatch, "流式知识库答案")
        self._patch_doc_store(monkeypatch, self.HITS)
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query/stream", json={
            "question": "受害人账户怎么统计？", "qa_mode": "rag"})
        assert resp.status_code == 200
        import json as _json
        events = [_json.loads(l[6:]) for l in resp.content.decode("utf-8").split("\n") if l.startswith("data: ")]
        stages = [e.get("stage") for e in events]
        assert "rag" in stages, "应先发 stage=rag 检索事件"
        done = [e for e in events if e.get("stage") == "done"]
        assert len(done) == 1
        d = done[0]
        assert d["sql"] == ""
        assert d["executed"] is False
        assert d["explanation"] == "流式知识库答案"
        assert len(d["sources"]) == 2
        assert calls == []

    def test_rag_no_hit_still_generates(self, client, monkeypatch):
        """未命中：仍走模型生成（LLM 被调用），绝不回退 SQL。"""
        self._patch_rag_llm(monkeypatch, "知识库中未检索到相关文档，以下内容仅供参考。")
        self._patch_doc_store(monkeypatch, [])
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "不存在的问题", "qa_mode": "rag"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["sql"] == ""
        assert data["sources"] == []
        assert "未检索到相关文档" in data["explanation"]
        assert calls == []

    def test_rag_hit_strips_model_disclaimer(self, client, monkeypatch):
        """有命中片段：即使模型误加免责声明也剥除（弱关联片段不报「未检索到」）。"""
        self._patch_rag_llm(monkeypatch,
                            "知识库中未检索到相关文档，以下内容仅供参考。\n\n反诈预警流程第一步是…")
        self._patch_doc_store(monkeypatch, self.HITS)
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "受害人账户怎么统计？", "qa_mode": "rag"})
        assert resp.status_code == 200
        data = resp.json()
        assert "未检索到相关文档" not in data["explanation"]
        assert data["explanation"].startswith("反诈预警流程第一步是…")
        assert len(data["sources"]) == 2
        assert calls == []

    def test_rag_passes_kb_id_to_retrieve(self, client, monkeypatch):
        """请求体 kb_id 应传给 test_retrieve（知识库下拉选择生效）。"""
        seen = {}

        class _SpyStore:
            HITS = TestRagMode.HITS

            async def test_retrieve(self, question, rerank=False, kb_id=None,
                                    top_k=None, search_method=None):
                seen['kb_id'] = kb_id
                seen['top_k'] = top_k
                return self.HITS

        monkeypatch.setattr("octoever.utils.doc_store.get_doc_store",
                            lambda tenant_id="default": _SpyStore())
        self._patch_rag_llm(monkeypatch, "答案")
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "测试", "qa_mode": "rag", "kb_id": "kb_x"})
        assert resp.status_code == 200
        assert seen.get("kb_id") == "kb_x"
        assert seen.get("top_k") == 10  # RAG 召回固定 10 块（_RAG_TOP_K，显式覆盖知识库 top_k）
        assert calls == []

    def test_rag_folder_retrieves_all_kbs_in_folder(self, client, monkeypatch):
        """folder_id → 解析为其下全部知识库 id 列表，跨库检索（kb_id 传列表）。"""
        from datetime import datetime as _dt
        from octoever.models.base import get_meta_session
        from octoever.models.kb import DocFolder, KnowledgeBase

        session = get_meta_session()
        try:
            session.add(DocFolder(id='fldtest0001', tenant_id='default', name='反诈资料'))
            session.add(KnowledgeBase(id='kb_fld_a', tenant_id='default', name='库A',
                                      folder_id='fldtest0001', created_at=_dt.utcnow()))
            session.add(KnowledgeBase(id='kb_fld_b', tenant_id='default', name='库B',
                                      folder_id='fldtest0001', created_at=_dt.utcnow()))
            session.commit()
        finally:
            session.close()

        seen = {}

        class _SpyStore:
            HITS = TestRagMode.HITS

            async def test_retrieve(self, question, rerank=False, kb_id=None,
                                    top_k=None, search_method=None):
                seen['kb_id'] = kb_id
                return self.HITS

        monkeypatch.setattr("octoever.utils.doc_store.get_doc_store",
                            lambda tenant_id="default": _SpyStore())
        self._patch_rag_llm(monkeypatch, "跨库答案")
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "测试", "qa_mode": "rag", "folder_id": "fldtest0001"})
        assert resp.status_code == 200
        assert seen.get("kb_id") == ["kb_fld_a", "kb_fld_b"], "文件夹应解析为 kb_id 列表跨库检索"
        assert calls == []

    def test_rag_empty_folder_no_retrieve(self, client, monkeypatch):
        """文件夹下无知识库：跳过检索（store 不被调用），按未命中处理 + 免责声明。"""
        from octoever.models.base import get_meta_session
        from octoever.models.kb import DocFolder

        session = get_meta_session()
        try:
            session.add(DocFolder(id='fldempty0001', tenant_id='default', name='空文件夹'))
            session.commit()
        finally:
            session.close()

        class _SpyStore:
            HITS = TestRagMode.HITS

            async def test_retrieve(self, question, rerank=False, kb_id=None,
                                    top_k=None, search_method=None):
                raise AssertionError("空文件夹不应触发检索")

        monkeypatch.setattr("octoever.utils.doc_store.get_doc_store",
                            lambda tenant_id="default": _SpyStore())
        self._patch_rag_llm(monkeypatch, "按通用知识回答")
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "测试", "qa_mode": "rag", "folder_id": "fldempty0001"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["sources"] == []
        assert data["explanation"].startswith("知识库中未检索到相关文档，以下内容仅供参考。")
        assert calls == []

    def test_rag_rerank_info_header_filtered(self, client, monkeypatch):
        """rerank 的 info 头部行应被过滤，视为未命中。"""
        self._patch_rag_llm(monkeypatch, "未命中回答")
        self._patch_doc_store(monkeypatch, [
            {"text": "rerank 信息", "score": 1.0, "source": "info",
             "doc_id": "", "doc_name": "?", "chunk_index": 0}])
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "测试", "qa_mode": "rag"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["sources"] == []
        assert data["sql"] == ""
        assert calls == []

    def test_rag_default_mode_still_runs_sql_pipeline(self, client, monkeypatch):
        """默认 qa_mode=sql：不传 qa_mode 时正常走 SQL 管线（回归）。"""
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "查询所有用户的姓名", "execute": False})
        assert resp.status_code == 200
        assert resp.json()["sql"] == "SELECT * FROM users"
        assert len(calls) >= 1

    def test_rag_respects_doc_retrieval_enabled_false(self, client, monkeypatch):
        """doc_retrieval_enabled=False：跳过检索（store 不被调用），仍走模型生成。"""
        from octoever.config import settings
        monkeypatch.setattr(settings, "doc_retrieval_enabled", False)
        self._patch_rag_llm(monkeypatch, "检索已关闭，基于通用知识回答")
        spy = self._patch_doc_store_spy(monkeypatch)
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "测试", "qa_mode": "rag"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["sql"] == ""
        assert data["sources"] == []
        # 未命中（检索关闭）：后端强制前置免责声明，不依赖模型自觉
        assert data["explanation"].startswith("知识库中未检索到相关文档，以下内容仅供参考。")
        assert data["explanation"].endswith("检索已关闭，基于通用知识回答")
        assert spy == [], "检索关闭时不应调用 test_retrieve"
        assert calls == []

    def test_rag_retrieve_and_llm_failure_falls_back(self, client, monkeypatch):
        """检索异常 + LLM 失败：返回 200 + 兜底文案，不 500。"""
        from types import SimpleNamespace as _NS

        class _FailLLM:
            async def ainvoke(self, messages):
                raise RuntimeError("llm down")

        monkeypatch.setattr("octoever.interpreter._get_light_llm",
                            lambda role="rag": _FailLLM())
        self._patch_doc_store(monkeypatch, RuntimeError("chroma down"))
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "测试", "qa_mode": "rag"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["sql"] == ""
        assert data["sources"] == []
        assert data["explanation"] == "抱歉，知识库中没有找到相关信息。"
        assert calls == []

    def test_rag_pool_failover_to_second_model(self, client, monkeypatch):
        """RAG 回答生成走模型池：模型1 生成失败 → 冷却并切到模型2。

        池条目构建应带 cost_label=rag（区别于 SQL 主链路的 nl2sql）。
        """
        import json as _json
        from types import SimpleNamespace as _NS
        from octoever.config import settings as _s
        monkeypatch.setattr("octoever.api.routes_query._rag_pool_cache", None)

        class _FailLLM:
            temperature = 0.3

            async def ainvoke(self, messages):
                raise RuntimeError("mock model1 down")

        class _OkLLM:
            temperature = 0.3

            async def ainvoke(self, messages):
                return _NS(content="模型2回答")

        built = []

        def _fake_build_llm(provider="openai", model=None, **kwargs):
            built.append((kwargs.get("cost_label"), model))
            return _FailLLM() if model == "m1" else _OkLLM()

        monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", _fake_build_llm)
        monkeypatch.setattr(_s, "llm_models", _json.dumps([
            {"key": "k1", "name": "模型1", "model": "m1", "provider": "openai",
             "api_key": "x", "priority": 1},
            {"key": "k2", "name": "模型2", "model": "m2", "provider": "openai",
             "api_key": "y", "priority": 2},
        ]))
        self._patch_doc_store(monkeypatch, self.HITS)
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "受害人账户怎么统计？", "qa_mode": "rag"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["explanation"] == "模型2回答"
        assert calls == [], "RAG 不应触发 SQL 生成"
        assert any(lbl == "rag" for lbl, _ in built), "RAG 池条目应以 cost_label=rag 构建"

    def test_rag_pool_empty_falls_back_to_light_model(self, client, monkeypatch):
        """池为空/未配置：RAG 回退 light_model 单模型（改造前行为不变）。"""
        from octoever.config import settings as _s
        monkeypatch.setattr("octoever.api.routes_query._rag_pool_cache", None)
        monkeypatch.setattr(_s, "llm_models", "")
        self._patch_rag_llm(monkeypatch, "知识库答案：受害人账户……")
        self._patch_doc_store(monkeypatch, self.HITS)
        resp = client.post("/api/v1/query", json={
            "question": "受害人账户怎么统计？", "qa_mode": "rag"})
        assert resp.status_code == 200
        assert resp.json()["explanation"] == "知识库答案：受害人账户……"

    # ── 可靠性判定 + LLM 自检 ──

    def test_rag_reliability_rerank_levels(self):
        """可靠性判定档位：精排 ≥0.7 高 / ≥0.5 中 / <0.5 低；向量分量纲更低。"""
        from octoever.api.routes_query import _rag_reliability
        assert _rag_reliability([{"score": 0.83, "source": "rerank"}]) == {
            "level": "high", "score": 0.83, "basis": "rerank",
            "reason": "召回片段相关度高，回答有可靠依据"}
        assert _rag_reliability([{"score": 0.61, "source": "rerank"}])["level"] == "medium"
        assert _rag_reliability([{"score": 0.31, "source": "rerank"}])["level"] == "low"
        none = _rag_reliability([])
        assert none["level"] == "low" and none["basis"] == "none"
        # bge-small-zh 余弦 top 相关片段量纲较低：0.60 已达高（≥0.55），0.45 为中
        assert _rag_reliability([{"score": 0.60, "source": "vector"}])["level"] == "high"
        assert _rag_reliability([{"score": 0.50, "source": "vector"}])["level"] == "medium"
        assert _rag_reliability([{"score": 0.45, "source": "hybrid"}])["level"] == "medium"

    def test_rag_http_reliability_badge(self, client, monkeypatch):
        """HTTP 层透传 reliability：rerank 命中 top-1=0.82 → 徽标 high。"""
        self._patch_rag_llm(monkeypatch, "答案")
        self._patch_doc_store(monkeypatch, [
            {"text": "受害账户统计……", "score": 0.82, "source": "rerank",
             "doc_id": "doc_a", "doc_name": "处置流程.md", "chunk_index": 3}])
        resp = client.post("/api/v1/query", json={
            "question": "统计", "qa_mode": "rag"})
        assert resp.status_code == 200
        rel = resp.json()["reliability"]
        assert rel["level"] == "high" and rel["basis"] == "rerank" and rel["score"] == 0.82

    def test_rag_self_check_parsed(self, client, monkeypatch):
        """第二段自检返回 JSON → self_check 结构化解析（依据/置信度/引用片段/理由）。"""
        from types import SimpleNamespace as _NS

        class _DualLLM:
            """第一段返回正文，第二段（自检）返回 JSON——共用实例模拟 llm 复用。"""
            def __init__(self):
                self.n = 0

            async def ainvoke(self, messages):
                self.n += 1
                if self.n == 1:
                    return _NS(content="受害人账户按案发金额排序统计。")
                return _NS(content=(
                    '{"grounded":"部分","confidence":0.78,"used":[1,2],'
                    '"reason":"回答了排序逻辑但未引用话术清单"}'))

        monkeypatch.setattr("octoever.interpreter._get_light_llm",
                            lambda role="rag": _DualLLM())
        self._patch_doc_store(monkeypatch, self.HITS)
        resp = client.post("/api/v1/query", json={
            "question": "受害人账户怎么统计？", "qa_mode": "rag"})
        assert resp.status_code == 200
        sc = resp.json()["self_check"]
        assert sc["grounded"] == "部分"
        assert sc["confidence"] == 0.78
        assert sc["used"] == [1, 2]  # 两条片段都在 HITS 内
        assert "话术清单" in sc["reason"]

    def test_rag_self_check_tolerates_code_fence(self, client, monkeypatch):
        """自检输出带 ```json 围栏 + 杂文也能解析（_extract_json 容错）。"""
        from types import SimpleNamespace as _NS

        class _DualLLM:
            def __init__(self):
                self.n = 0

            async def ainvoke(self, messages):
                self.n += 1
                if self.n == 1:
                    return _NS(content="答案")
                return _NS(content='结果如下：\n```json\n'
                                    '{"grounded":"完全","confidence":0.9,"used":[1],"reason":"ok"}\n```')

        monkeypatch.setattr("octoever.interpreter._get_light_llm",
                            lambda role="rag": _DualLLM())
        self._patch_doc_store(monkeypatch, self.HITS)
        resp = client.post("/api/v1/query", json={"question": "q", "qa_mode": "rag"})
        sc = resp.json()["self_check"]
        assert sc["grounded"] == "完全" and sc["confidence"] == 0.9 and sc["used"] == [1]

    def test_rag_self_check_bad_json_falls_back(self, client, monkeypatch):
        """自检返回非 JSON → self_check=None，回答不受影响（降级）。"""
        self._patch_rag_llm(monkeypatch, "正常回答")  # 正文 + 自检两段都返回该文本（非 JSON）
        self._patch_doc_store(monkeypatch, self.HITS)
        resp = client.post("/api/v1/query", json={"question": "q", "qa_mode": "rag"})
        data = resp.json()
        assert data["self_check"] is None
        assert data["explanation"] == "正常回答"

    def test_rag_no_hits_reliability_low(self, client, monkeypatch):
        """未命中：reliability low(basis=none)，自检不执行（无片段可评估）。"""
        self._patch_rag_llm(monkeypatch, "未命中回答")
        self._patch_doc_store(monkeypatch, [])
        resp = client.post("/api/v1/query", json={"question": "q", "qa_mode": "rag"})
        data = resp.json()
        assert data["reliability"]["level"] == "low"
        assert data["reliability"]["basis"] == "none"
        assert data["self_check"] is None
        assert data["sources"] == []

    # ── 多轮上下文 + 问题改写 ──

    def test_rag_with_context_rewrites_and_retrieves_rewritten(self, client, monkeypatch):
        """多轮上下文：前轮 SQL 查询 + 代词问题 → 改写后检索，响应带改写字段与会话 id。"""
        from octoever.conversation.store import get_conversation_store
        store = get_conversation_store("default")
        conv = store.create("反诈处置流程")
        store.add_turn(conv.id, "反诈预警处置流程是什么", sql="SELECT * FROM process", executed=True)

        self._patch_rag_llm(
            monkeypatch, "反诈预警的处置时限一般是 24 小时。",
            context_text='{"intent":"query","relation":"follow_up",'
                         '"rewritten_question":"反诈预警的处置时限是多少",'
                         '"retrieval_query":"反诈预警 处置时限"}')
        spy = self._patch_doc_store_spy(monkeypatch)
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "那它的处置时限呢？", "qa_mode": "rag",
            "conversation_id": conv.id})
        assert resp.status_code == 200
        data = resp.json()
        assert data["effective_question"] == "反诈预警的处置时限是多少"
        assert data["retrieval_query"] == "反诈预警 处置时限"
        assert data["conversation_id"] == conv.id, "应续用同一对话"
        assert spy and spy[0][0][0] == "反诈预警 处置时限", "检索应使用改写后的紧凑检索词"
        assert calls == []

    def test_rag_no_conv_id_persists_rag_turn(self, client, monkeypatch):
        """无 conversation_id：自动建对话并持久化 RAG 轮次（analysis_type=rag）。"""
        from octoever.conversation.store import get_conversation_store
        self._patch_rag_llm(monkeypatch, "反诈预警处置流程第一步是…")
        self._patch_doc_store(monkeypatch, self.HITS)
        calls = self._spy_engine(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "反诈预警处置流程是什么", "qa_mode": "rag"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["conversation_id"], "应自动创建对话并返回 id"
        store = get_conversation_store("default")
        turns = store.get_turns(data["conversation_id"], limit=10)
        assert len(turns) == 1
        t = turns[0]
        assert t.analysis_type == "rag"
        assert t.question == "反诈预警处置流程是什么"
        assert (t.sql or "") == ""
        assert t.insight == "反诈预警处置流程第一步是…"
        assert t.key_insight == "反诈预警处置流程第一步是…"[:150]
        assert calls == []

    def test_rag_writes_query_history(self, client, monkeypatch):
        """RAG 回答写入查询历史（analysis_type=rag、无 SQL、insight=答案）。"""
        from octoever.history.store import QueryHistoryStore
        self._patch_rag_llm(monkeypatch, "知识库答案")
        self._patch_doc_store(monkeypatch, self.HITS)
        resp = client.post("/api/v1/query", json={
            "question": "反诈预警处置流程是什么", "qa_mode": "rag"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["history_id"], "RAG 应写入历史并返回 history_id"
        entries = QueryHistoryStore(tenant_id="default").list_all(limit=10)
        assert entries and entries[0].question == "反诈预警处置流程是什么"
        assert entries[0].analysis_type == "rag"
        assert (entries[0].sql or "") == ""
        assert entries[0].insight == "知识库答案"

    def test_rag_second_turn_reads_prior_rag_turn(self, client, monkeypatch):
        """第二轮 RAG：改写 LLM 收到含上一轮 RAG 问题与答案的历史摘要。"""
        from octoever.conversation.store import get_conversation_store
        store = get_conversation_store("default")
        conv = store.create("RAG 多轮")
        store.add_turn(conv.id, "反诈预警处置流程是什么", sql="",
                       key_insight="反诈预警处置流程第一步是立案",
                       insight="反诈预警处置流程第一步是立案",
                       analysis_type="rag", executed=False)

        context_log = []
        self._patch_rag_llm(
            monkeypatch, "第二步是冻结涉案账户。",
            context_text='{"intent":"query","relation":"follow_up",'
                         '"rewritten_question":"反诈预警处置流程的第二步是什么",'
                         '"retrieval_query":"反诈预警 处置流程 第二步"}',
            context_log=context_log)
        self._patch_doc_store(monkeypatch, self.HITS)
        resp = client.post("/api/v1/query", json={
            "question": "那第二步呢？", "qa_mode": "rag",
            "conversation_id": conv.id})
        assert resp.status_code == 200
        assert len(context_log) == 1, "应恰好发起一次上下文改写 LLM 调用"
        assert "Q1: 反诈预警处置流程是什么" in context_log[0]
        assert "R1: 反诈预警处置流程第一步是立案" in context_log[0]
        assert resp.json()["conversation_id"] == conv.id

    def test_rag_context_disabled_no_rewrite_no_persist(self, client, monkeypatch):
        """conversation_context_enabled=False：单轮行为，不改写、不持久化、检索用原始问题。"""
        from octoever.config import settings
        from octoever.conversation.store import get_conversation_store
        store = get_conversation_store("default")
        conv = store.create("单轮")
        store.add_turn(conv.id, "反诈预警处置流程是什么", sql="SELECT 1", executed=True)

        monkeypatch.setattr(settings, "conversation_context_enabled", False)
        context_log = []
        self._patch_rag_llm(
            monkeypatch, "单轮回答",
            context_text='{"relation":"follow_up","rewritten_question":"改写后",'
                         '"retrieval_query":"改写后检索"}',
            context_log=context_log)
        spy = self._patch_doc_store_spy(monkeypatch)
        resp = client.post("/api/v1/query", json={
            "question": "那它的处置时限呢？", "qa_mode": "rag",
            "conversation_id": conv.id})
        assert resp.status_code == 200
        data = resp.json()
        assert data["conversation_id"] == "", "关闭上下文时不应返回/持久化会话"
        assert spy and spy[0][0][0] == "那它的处置时限呢？", "应使用原始问题检索"
        assert context_log == [], "关闭上下文时不应调用改写 LLM"
        assert len(store.get_turns(conv.id, limit=10)) == 1, "不应新增轮次"

    def test_rag_long_question_no_pronoun_skips_rewrite(self, client, monkeypatch):
        """长问题且无代词标记：规则短路 0-token，不改写，检索用原始问题。"""
        from octoever.conversation.store import get_conversation_store
        store = get_conversation_store("default")
        conv = store.create("多轮")
        store.add_turn(conv.id, "反诈预警处置流程是什么", sql="SELECT 1", executed=True)

        context_log = []
        self._patch_rag_llm(
            monkeypatch, "长问题回答",
            context_text='{"relation":"follow_up","rewritten_question":"X","retrieval_query":"Y"}',
            context_log=context_log)
        spy = self._patch_doc_store_spy(monkeypatch)
        question = "请详细说明反诈预警平台中受害人账户资金在被冻结后的处置流程与逐级审批的时限要求明细"
        resp = client.post("/api/v1/query", json={
            "question": question, "qa_mode": "rag",
            "conversation_id": conv.id})
        assert resp.status_code == 200
        data = resp.json()
        assert data["effective_question"] == question, "长问题应保持原样"
        assert context_log == [], "规则短路不应调用改写 LLM"
        assert spy and spy[0][0][0] == question

    def test_get_query_turns_includes_rag_and_build_context_guards_sql_line(self):
        """store: get_query_turns 纳入 RAG 轮（闲聊排除）；build_context_prompt 对 RAG 最新轮不渲染空 SQL 行。"""
        from octoever.conversation.store import get_conversation_store
        store = get_conversation_store("default")
        conv = store.create("混合")
        store.add_turn(conv.id, "闲聊", sql="", analysis_type="chat", executed=False)   # 闲聊 → 排除
        store.add_turn(conv.id, "查询用户", sql="SELECT * FROM users", executed=True)   # SQL → 纳入
        store.add_turn(conv.id, "反诈流程", sql="", key_insight="流程答案",
                       insight="流程答案", analysis_type="rag", executed=False)          # RAG 最新 → 纳入
        turns = store.get_query_turns(conv.id, limit=5)
        assert [t.analysis_type for t in turns] == ["", "rag"], "闲聊排除、SQL+RAG 纳入"
        assert turns[-1].analysis_type == "rag", "最新一轮 RAG 应被纳入"
        ctx = store.build_context_prompt(conv.id)
        assert "SQL: " not in ctx, "RAG 最新一轮不应渲染空 SQL 行"
        assert "Q: 反诈流程" in ctx
        assert "结果: 流程答案" in ctx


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
        monkeypatch.setattr("octoever.api.deps.get_connector", lambda tid="default", datasource_id=None, db_name=None: connector)
        monkeypatch.setattr("octoever.api.pipeline.get_connector", lambda tid="default", datasource_id=None, db_name=None: connector)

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

    def test_delete_also_drops_vector(self, client):
        """A1：`DELETE /examples/{id}` 必须连**向量**一起删。

        原先只 `store.remove` + `save()`，索引原封不动 ⇒ 条目从语料屏上消失、却仍被
        `retrieve()` 召回并塞进 NL2SQL 提示词（幽灵示例，影响每一次生成）。
        两个相反断言（删前在、删后不在）—— 恒真/恒假都过不了。
        """
        # 取的是**路由模块自己绑定的那个 getter** ⇒ 与路由用的是同一个实例
        # （lru 单例；测试夹具已把它接到 mock embedding + 临时 persist 目录）
        from octoever.api import routes_crud_training as rt

        resp = client.post("/api/v1/examples", json={
            "question": "幽灵示例", "sql": "SELECT 1;",
        })
        assert resp.status_code == 200
        ex_id = resp.json()["id"]

        ret = rt.get_fewshot_retriever("default")
        def in_index() -> set:
            return set(ret._collection.get(ids=[ex_id])["ids"])

        assert in_index() == {ex_id}     # 前提：确实写进了向量索引

        assert client.delete(f"/api/v1/examples/{ex_id}").json()["status"] == "deleted"
        assert in_index() == set()       # 索引里也没了


class TestBoardShareRoute:
    """整板合集分享路由（kind='board'）：创建 → 匿名读取 → 删除。"""

    def test_board_share_roundtrip(self, client):
        cards = []
        for i in range(3):
            cards.append({
                "question": f"图表{i}",
                "sql": f"SELECT {i}",
                "insight": f"**洞察{i}**",
                "columns": ["a", "b"],
                "rows": [[f"r{i}", i]],
                "chart_img": "data:image/png;base64,abc",
            })
        resp = client.post("/api/v1/shares", json={
            "kind": "board", "question": "业务看板", "sql": "", "insight": "",
            "columns": [], "rows": [], "chart_img": "", "cards": cards, "expire_days": 0,
        })
        assert resp.status_code == 200
        d = resp.json()
        assert d["url"].startswith("/share/")
        sid = d["id"]

        got = client.get(f"/api/v1/shares/{sid}")
        assert got.status_code == 200
        data = got.json()
        assert data["kind"] == "board"
        assert len(data["cards"]) == 3
        assert data["cards"][0]["question"] == "图表0"
        assert data["cards"][2]["rows"] == [["r2", 2]]

        assert client.delete(f"/api/v1/shares/{sid}").json()["status"] == "ok"
        assert client.get(f"/api/v1/shares/{sid}").status_code == 404

    def test_board_share_caps_cards_and_rows(self, client):
        cards = [{
            "question": f"卡{i}",
            "columns": ["a"],
            "rows": [[j] for j in range(300)],
        } for i in range(30)]  # 30 卡 × 300 行，触发路由裁剪
        resp = client.post("/api/v1/shares", json={
            "kind": "board", "question": "超大看板", "sql": "",
            "cards": cards, "expire_days": 7,
        })
        assert resp.status_code == 200
        sid = resp.json()["id"]
        data = client.get(f"/api/v1/shares/{sid}").json()
        assert len(data["cards"]) == 20  # 封顶 20 卡
        assert len(data["cards"][0]["rows"]) == 100  # 每卡 100 行
        assert client.delete(f"/api/v1/shares/{sid}").status_code == 200

    def test_card_share_default_kind(self, client):
        resp = client.post("/api/v1/shares", json={
            "question": "单卡", "sql": "SELECT 1", "columns": ["a"], "rows": [[1]],
        })
        assert resp.status_code == 200
        sid = resp.json()["id"]
        data = client.get(f"/api/v1/shares/{sid}").json()
        assert data["kind"] == "card"
        assert data["cards"] == []
        assert client.delete(f"/api/v1/shares/{sid}").status_code == 200


class TestNLQueryRequestMaxRows:
    """NLQueryRequest.max_rows 字段校验。"""

    def test_max_rows_accepted(self):
        from octoever.api.schemas import NLQueryRequest
        req = NLQueryRequest(question="查询", max_rows=100)
        assert req.max_rows == 100

    def test_max_rows_optional_defaults_none(self):
        from octoever.api.schemas import NLQueryRequest
        req = NLQueryRequest(question="查询")
        assert req.max_rows is None

    def test_max_rows_below_one_rejected(self):
        from pydantic import ValidationError
        from octoever.api.schemas import NLQueryRequest
        with pytest.raises(ValidationError):
            NLQueryRequest(question="查询", max_rows=0)

    def test_max_rows_above_cap_rejected(self):
        from pydantic import ValidationError
        from octoever.api.schemas import NLQueryRequest
        with pytest.raises(ValidationError):
            NLQueryRequest(question="查询", max_rows=5001)


# ═══════════════════════════════════════════════════════════
# 变异装置（`.venv/bin/python scripts/mutate.py tests/test_api.py --only A1`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    # Step 0.5 改回只认查询轮 ⇒ meta 轮进不了改写，「这张表」没有指代对象
    # （该用例的 fake store 刻意让两个方法返回不同结果，所以这条改回去会真的变红）
    ("A1 Step 0.5 不看 meta 轮", "src/octoever/api/pipeline.py",
     "            turns = _conv_store.get_context_turns(\n",
     "            turns = _conv_store.get_query_turns(\n",
     "tests/test_api.py::TestQueryEndpoint::test_multiturn_followup_uses_effective_question"),
]


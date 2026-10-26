"""NL2SQL as-of 时间回溯问答测试（Phase 3 最后一项）。

覆盖：
- versioning：latest_snapshot_before 命中/未命中/边界；list_versions(table=) 过滤。
- materialize：sqlite 影子表镜像现网 schema + 行数 + DROP 自愈。
- apply_asof：FROM 改写 / JOIN 局部 / CTE+子查询 / 无匹配 / 多库前缀 / 大小写不敏感。
- schemas：NLQueryRequest.as_of / SQLResult.as_of_note 解析。
- pipeline 注入：真实 SSE 全链路 execute:True + as_of → 返回快照数据 + 影子清理 + 原 SQL 不动。
"""

import json
import tempfile
from datetime import datetime

import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine

from octoever.crawl.asof import apply_asof, drop_shadow_tables, materialize_snapshot
from octoever.crawl.versioning import (
    latest_snapshot_before,
    list_versions,
    record_snapshot,
)


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每个测试先清空 meta 库，此处补回 default 租户行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()


def _version_at(table, at, rows, tenant="default", source="cs_asof"):
    """直接插 CrawlVersion 行，控制 snapshot_at（record_snapshot 用 now()，无法定时刻）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.crawl import CrawlVersion
    session = get_meta_session()
    v = CrawlVersion(tenant_id=tenant, source_id=source, source_name="回溯源",
                     target_table=table, datasource_id="", task_id="t_asof",
                     snapshot_at=at, row_count=len(rows), data=rows)
    session.add(v)
    session.commit()
    session.refresh(v)
    vid = v.id
    session.close()
    return vid


def _snap(rows, table="crawl_cases", source="cs_asof"):
    return record_snapshot("default", source, "回溯源", table, "", "t_asof", rows)


def _landing(tmp_path, table="crawl_cases", create=True):
    engine = create_engine(f"sqlite:///{tmp_path}/asof.db")
    if create:
        with engine.connect() as conn:
            conn.execute(sa.text(
                f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, title TEXT, score FLOAT, source_ref TEXT, note TEXT)"
            ))
            conn.execute(sa.text(
                f"INSERT INTO {table} (id, title, score, source_ref, note) VALUES (1, '现网', 1.5, 'crawl:live', 'now')"
            ))
            conn.commit()
    return engine


# ───────────────────────── versioning：latest_snapshot_before / 过滤 ─────────────────────────

class TestVersioningLatest:
    def test_latest_snapshot_before_hit_and_boundary(self):
        v1 = _version_at("crawl_cases", datetime(2026, 8, 1, 10, 0),
                         [{"source_ref": "crawl:a", "title": "甲"}])
        v2 = _version_at("crawl_cases", datetime(2026, 8, 2, 10, 0),
                         [{"source_ref": "crawl:b", "title": "乙"}])
        v = latest_snapshot_before("default", "crawl_cases", datetime(2026, 8, 2, 9, 59))
        assert v["id"] == v1 and v["data"][0]["title"] == "甲"  # dt 之前 → 旧快照
        v_eq = latest_snapshot_before("default", "crawl_cases", datetime(2026, 8, 2, 10, 0))
        assert v_eq["id"] == v2  # 边界：snapshot_at == dt 命中
        v_late = latest_snapshot_before("default", "crawl_cases", datetime(2026, 8, 5))
        assert v_late["id"] == v2  # dt 更晚 → 最新快照

    def test_latest_snapshot_before_miss(self):
        _version_at("crawl_cases", datetime(2026, 8, 2, 10, 0), [{"title": "甲"}])
        assert latest_snapshot_before("default", "crawl_cases", datetime(2026, 8, 1)) is None
        assert latest_snapshot_before("default", "other_tbl", datetime(2026, 8, 5)) is None
        assert latest_snapshot_before("other_tenant", "crawl_cases", datetime(2026, 8, 5)) is None

    def test_list_versions_table_filter(self):
        v1 = _snap([{"title": "a"}], table="crawl_cases")
        _snap([{"title": "b"}], table="crawl_people")
        lst = list_versions("default", target_table="crawl_cases")
        assert [v["id"] for v in lst] == [v1]
        # 不加过滤仍返回全部（向后兼容）
        assert len(list_versions("default")) == 2


# ───────────────────────── materialize：影子表物化 ─────────────────────────

class TestMaterialize:
    def test_mirror_live_schema_and_rows(self, tmp_path):
        engine = _landing(tmp_path)
        rows = [
            {"source_ref": "crawl:a", "title": "甲", "score": 2.0, "_crawled_at": "2026-08-01 00:00:00"},
            {"source_ref": "crawl:b", "title": "乙", "score": 3.5, "_crawled_at": "2026-08-01 00:00:00"},
        ]
        materialize_snapshot(engine, rows, "__asof_1", live_table="crawl_cases")
        insp = sa.inspect(engine)
        assert "__asof_1" in insp.get_table_names()
        shadow_cols = {c["name"] for c in insp.get_columns("__asof_1")}
        assert shadow_cols == {"id", "title", "score", "source_ref", "note"}  # 镜像现网 schema
        assert "_crawled_at" not in shadow_cols  # `_` 前缀内部键不物化
        with engine.connect() as conn:
            assert conn.execute(sa.text("SELECT COUNT(*) FROM __asof_1")).scalar() == 2
            vals = dict(conn.execute(sa.text("SELECT title, score FROM __asof_1 ORDER BY title")).fetchall())
            assert vals == {"甲": 2.0, "乙": 3.5}  # Float 类型保持
        drop_shadow_tables(engine, ["__asof_1"])
        assert "__asof_1" not in sa.inspect(engine).get_table_names()  # 清理生效

    def test_fallback_typed_when_live_missing(self, tmp_path):
        engine = _landing(tmp_path, create=False)  # 无现网表（已删场景）
        materialize_snapshot(engine, [{"source_ref": "crawl:a", "title": "甲"}], "__asof_7", live_table="crawl_cases")
        assert "__asof_7" in sa.inspect(engine).get_table_names()
        with engine.connect() as conn:
            assert conn.execute(sa.text("SELECT COUNT(*) FROM __asof_7")).scalar() == 1

    def test_recreate_is_idempotent(self, tmp_path):
        """同影子名二次物化（崩溃残留）→ 先 DROP 再建，行数正确。"""
        engine = _landing(tmp_path)
        materialize_snapshot(engine, [{"title": "甲"}], "__asof_1", live_table="crawl_cases")
        materialize_snapshot(engine, [{"title": "甲"}, {"title": "乙"}], "__asof_1", live_table="crawl_cases")
        with engine.connect() as conn:
            assert conn.execute(sa.text("SELECT COUNT(*) FROM __asof_1")).scalar() == 2


# ───────────────────────── apply_asof：SQL 改写 ─────────────────────────

class TestApplyAsof:
    def _env(self, tmp_path, rows=None, table="crawl_cases"):
        engine = _landing(tmp_path, table=table)
        vid = _snap(rows or [{"source_ref": "crawl:a", "title": "历史", "score": 2.0}], table=table)
        return engine, vid

    def test_rewrite_from(self, tmp_path):
        engine, vid = self._env(tmp_path)
        rewritten, shadows, warns = apply_asof(
            "SELECT * FROM crawl_cases", as_of=str(vid), engine=engine, tenant_id="default")
        assert shadows == [f"__asof_{vid}"]
        assert "__asof_" in rewritten and "crawl_cases" not in rewritten
        assert warns == []

    def test_request_token_makes_shadow_unique(self, tmp_path):
        """P2-A4：request_token 让影子表名含每请求唯一 token，并发回溯同一版本不互踩。"""
        engine, vid = self._env(tmp_path)
        rewritten, shadows, _ = apply_asof(
            "SELECT * FROM crawl_cases", as_of=str(vid), engine=engine,
            tenant_id="default", request_token="a1b2c3d4")
        assert shadows == [f"__asof_{vid}_a1b2c3d4"]
        assert "__asof_" in rewritten and "a1b2c3d4" in rewritten
        # 两个不同 token 的请求 → 两张影子表并存（各自物化互不覆盖）
        apply_asof("SELECT * FROM crawl_cases", as_of=str(vid), engine=engine,
                   tenant_id="default", request_token="zz99")
        names = [t for t in sa.inspect(engine).get_table_names() if t.startswith("__asof_")]
        assert f"__asof_{vid}_a1b2c3d4" in names
        assert f"__asof_{vid}_zz99" in names
        assert f"__asof_{vid}" not in names  # 无 token 的默认名不再出现
        # 无 token（旧调用方/测试）→ 保持原样，向后兼容
        _, shadows_no_token, _ = apply_asof("SELECT * FROM crawl_cases", as_of=str(vid),
                                           engine=engine, tenant_id="default")
        assert shadows_no_token == [f"__asof_{vid}"]

    def test_join_only_crawler_table(self, tmp_path):
        engine, vid = self._env(tmp_path)
        with engine.connect() as conn:  # 另一张非爬虫表不匹配
            conn.execute(sa.text("CREATE TABLE cases_meta (cid INTEGER, note TEXT)"))
            conn.commit()
        sql = "SELECT c.title, m.note FROM crawl_cases c JOIN cases_meta m ON c.id = m.cid"
        rewritten, shadows, warns = apply_asof(sql, as_of=str(vid), engine=engine, tenant_id="default")
        assert "__asof_" in rewritten
        assert "cases_meta" in rewritten and "crawl_cases" not in rewritten  # 另一表不动
        assert any("cases_meta" in w for w in warns)  # 非爬虫表无版本 → WARN

    def test_cte_and_subquery_rewritten(self, tmp_path):
        engine, vid = self._env(tmp_path)
        sql = "WITH t AS (SELECT * FROM crawl_cases WHERE score > 1) SELECT COUNT(*) FROM t"
        rewritten, shadows, warns = apply_asof(sql, as_of=str(vid), engine=engine, tenant_id="default")
        assert "__asof_" in rewritten and "crawl_cases" not in rewritten  # CTE 内引用改写
        assert "COUNT(*)" in rewritten and "FROM t" in rewritten  # CTE 名保留
        sql2 = "SELECT * FROM (SELECT title FROM crawl_cases) sub"
        rewritten2, _, _ = apply_asof(sql2, as_of=str(vid), engine=engine, tenant_id="default")
        assert "__asof_" in rewritten2 and "crawl_cases" not in rewritten2  # 子查询引用改写

    def test_no_match_keeps_original(self, tmp_path):
        engine = _landing(tmp_path, create=False)
        sql = "SELECT * FROM plain_table"
        rewritten, shadows, warns = apply_asof(sql, as_of="2026-08-20", engine=engine, tenant_id="default")
        assert rewritten == sql and shadows == []
        assert any("plain_table" in w for w in warns)  # 未命中 → WARN 说明
        # 空 as_of → 原样返回，无副作用
        r2, s2, w2 = apply_asof(sql, as_of="", engine=engine, tenant_id="default")
        assert r2 == sql and s2 == [] and w2 == []

    def test_version_belongs_other_table(self, tmp_path):
        """版本 id 属于另一张表 → 不匹配，原 SQL + WARN。"""
        engine, vid = self._env(tmp_path)
        rewritten, shadows, warns = apply_asof(
            "SELECT * FROM other_tbl", as_of=str(vid), engine=engine, tenant_id="default")
        assert rewritten == "SELECT * FROM other_tbl" and shadows == []
        assert any("other_tbl" in w for w in warns)

    def test_multidb_prefix_preserved(self, tmp_path):
        engine, vid = self._env(tmp_path)
        rewritten, shadows, _ = apply_asof(
            "SELECT * FROM analytics.crawl_cases", as_of=str(vid), engine=engine, tenant_id="default")
        assert f"analytics.__asof_{vid}" in rewritten  # db 前缀保留
        assert "crawl_cases" not in rewritten

    def test_case_insensitive_table(self, tmp_path):
        engine, vid = self._env(tmp_path)
        rewritten, shadows, _ = apply_asof(
            "SELECT * FROM CRAWL_CASES", as_of=str(vid), engine=engine, tenant_id="default")
        assert "__asof_" in rewritten
        assert "crawl_cases" not in rewritten.lower()

    def test_materialize_then_execute_returns_snapshot(self, tmp_path):
        """真实可执行验证：改写后 SQL 在影子表上返回快照行（≠ 现网 1 行）。"""
        engine, vid = self._env(tmp_path, rows=[
            {"source_ref": "crawl:a", "title": "历史甲", "score": 2.0},
            {"source_ref": "crawl:b", "title": "历史乙", "score": 3.0},
        ])
        rewritten, shadows, _ = apply_asof(
            "SELECT title FROM crawl_cases ORDER BY id", as_of=str(vid), engine=engine, tenant_id="default")
        with engine.connect() as conn:
            rows = [r[0] for r in conn.execute(sa.text(rewritten)).fetchall()]
        assert rows == ["历史甲", "历史乙"]  # 快照 2 行，而非现网 1 行


# ───────────────────────── schemas：请求/结果字段 ─────────────────────────

class TestSchemas:
    def test_asof_field_parses(self):
        from octoever.api.schemas import NLQueryRequest, SQLResult
        assert NLQueryRequest(question="统计", as_of="12").as_of == "12"
        assert NLQueryRequest(question="统计", as_of="2026-08-20").as_of == "2026-08-20"
        assert NLQueryRequest(question="统计").as_of is None
        assert SQLResult(sql="x", as_of_note="按版本快照回溯执行（影子表 __asof_1）").as_of_note


# ───────────────────────── pipeline 注入：真实 SSE 全链路 ─────────────────────────

class TestPipelineInjection:
    def test_execute_uses_asof_snapshot_and_cleans_shadow(self):
        """execute:True + as_of → 返回快照(2行)而非现网(1行)；原 SQL 不动；影子表清理；现网表未污染。"""
        import octoever.api.deps as m
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from pathlib import Path
        from sqlalchemy import text

        from octoever.api.routes import router as _sse_router
        from octoever.conversation.store import ConversationStore
        from octoever.db.connector import DatabaseConnector
        from octoever.db.executor import SQLExecutor
        from octoever.fewshot.retriever import FewShotRetriever
        from octoever.fewshot.store import FewShotStore
        from octoever.prompt.store import PromptTemplateStore
        from octoever.schema.retriever import SchemaRetriever

        class MockEngine:
            mode, model = "direct", "mock"

            async def generate_sql(self, question, schema_prompt, fewshot_prompt="", dialect="SQL",
                                   conversation_history="", system_prompt_template=None,
                                   user_prompt_template=None, temperature=None, last_sql="",
                                   on_chunk=None, on_prompt=None):
                from octoever.llm.base import GenerationResult
                return GenerationResult(sql="SELECT * FROM crawl_cases", tokens_used=10, model="mock")

            async def explain_sql(self, sql, schema_prompt):
                return "explanation"

            async def fix_sql(self, sql, error_message, schema_prompt, on_chunk=None):
                from octoever.llm.base import GenerationResult
                return GenerationResult(sql=sql, tokens_used=5, model="mock")

        # 快照版本（2 行）在 meta 库
        vid = _snap([
            {"source_ref": "crawl:a", "title": "历史甲"},
            {"source_ref": "crawl:b", "title": "历史乙"},
        ])

        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(m, "_validator", None)
        monkeypatch.setattr(m, "_engine", {})
        m._clear_tenant_caches()
        m._SCHEMA_INDEXED = {}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                import tempfile as tf
                dbfile = tf.NamedTemporaryFile(suffix=".db", delete=False)
                eng = create_engine(f"sqlite:///{dbfile.name}")
                with eng.connect() as conn:
                    conn.execute(text("CREATE TABLE crawl_cases (id INTEGER PRIMARY KEY, title TEXT, source_ref TEXT)"))
                    conn.execute(text("INSERT INTO crawl_cases (id, title, source_ref) VALUES (1, '现网', 'crawl:live')"))
                    conn.commit()

                mock_emb = __import__('tests.conftest', fromlist=['MockEmbeddingProvider']).MockEmbeddingProvider(dimension=64)
                _connector = DatabaseConnector(f"sqlite:///{dbfile.name}")
                monkeypatch.setattr(m, "_connector", _connector, raising=False)
                monkeypatch.setattr(m, "_executor", SQLExecutor(_connector.engine), raising=False)
                _schema_retriever = SchemaRetriever(provider=mock_emb, persist_dir=str(Path(tmp) / "chroma"))
                _fewshot_store = FewShotStore(file_path=str(Path(tmp) / "fewshot.json"))
                _fewshot_store._examples = {}
                _fewshot_retriever = FewShotRetriever(store=_fewshot_store, provider=mock_emb, persist_dir=str(Path(tmp) / "chroma"))
                _conversation_store = ConversationStore(file_path=str(Path(tmp)))
                _prompt_store = PromptTemplateStore(file_path=str(Path(tmp) / "prompts.json"))
                m._SCHEMA_INDEXED = {"default\0\0": False}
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
                monkeypatch.setattr("octoever.api.pipeline.get_engine", lambda tid="default", datasource_id=None, db_name=None: MockEngine())
                monkeypatch.setattr("octoever.api.pipeline.get_connector", lambda tid="default", datasource_id=None, db_name=None: m._connector)
                monkeypatch.setattr("octoever.api.pipeline.get_executor", lambda tid="default", datasource_id=None, db_name=None: m._executor)

                test_app = FastAPI()
                test_app.include_router(_sse_router)
                client = TestClient(test_app)

                with client.stream("POST", "/api/v1/query/stream", json={
                    "question": "统计 crawl_cases 全部行", "execute": True, "dialect": "SQL",
                    "as_of": str(vid),
                }) as resp:
                    assert resp.status_code == 200
                    body = b""
                    for chunk in resp.iter_bytes():
                        body += chunk
                text_body = body.decode("utf-8")

                done = None
                for line in text_body.splitlines():
                    if line.startswith("data:"):
                        ev = json.loads(line[5:].strip())
                        if ev.get("stage") == "done":
                            done = ev
                assert done is not None, f"无 done 事件: {text_body[:500]}"
                assert done.get("row_count") == 2, done  # 快照 2 行，而非现网 1 行
                assert done.get("as_of_note") and "回溯" in done["as_of_note"]
                assert done.get("sql") == "SELECT * FROM crawl_cases"  # API 返回原始 SQL，gen_result.sql 一字未动
                assert "__asof_" not in done.get("sql", "")

                # 影子表已清理；现网表未被污染
                assert not [t for t in sa.inspect(eng).get_table_names() if t.startswith("__asof_")]
                with eng.connect() as conn:
                    assert conn.execute(text("SELECT COUNT(*) FROM crawl_cases")).scalar() == 1
        finally:
            monkeypatch.undo()

    def test_execute_without_asof_runs_live(self):
        """execute:True 无 as_of → 走原 SQL 不炸（回归：回溯字段缺省时零影响）。"""
        import octoever.api.deps as m
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from pathlib import Path
        from sqlalchemy import text

        from octoever.api.routes import router as _sse_router
        from octoever.conversation.store import ConversationStore
        from octoever.db.connector import DatabaseConnector
        from octoever.db.executor import SQLExecutor
        from octoever.fewshot.retriever import FewShotRetriever
        from octoever.fewshot.store import FewShotStore
        from octoever.prompt.store import PromptTemplateStore
        from octoever.schema.retriever import SchemaRetriever

        class MockEngine:
            mode, model = "direct", "mock"

            async def generate_sql(self, question, schema_prompt, fewshot_prompt="", dialect="SQL",
                                   conversation_history="", system_prompt_template=None,
                                   user_prompt_template=None, temperature=None, last_sql="",
                                   on_chunk=None, on_prompt=None):
                from octoever.llm.base import GenerationResult
                return GenerationResult(sql="SELECT * FROM crawl_cases", tokens_used=10, model="mock")

            async def explain_sql(self, sql, schema_prompt):
                return "explanation"

            async def fix_sql(self, sql, error_message, schema_prompt, on_chunk=None):
                from octoever.llm.base import GenerationResult
                return GenerationResult(sql=sql, tokens_used=5, model="mock")

        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(m, "_validator", None)
        monkeypatch.setattr(m, "_engine", {})
        m._clear_tenant_caches()
        m._SCHEMA_INDEXED = {}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                import tempfile as tf
                dbfile = tf.NamedTemporaryFile(suffix=".db", delete=False)
                eng = create_engine(f"sqlite:///{dbfile.name}")
                with eng.connect() as conn:
                    conn.execute(text("CREATE TABLE crawl_cases (id INTEGER PRIMARY KEY, title TEXT)"))
                    conn.execute(text("INSERT INTO crawl_cases VALUES (1, '现网')"))
                    conn.commit()

                mock_emb = __import__('tests.conftest', fromlist=['MockEmbeddingProvider']).MockEmbeddingProvider(dimension=64)
                _connector = DatabaseConnector(f"sqlite:///{dbfile.name}")
                monkeypatch.setattr(m, "_connector", _connector, raising=False)
                monkeypatch.setattr(m, "_executor", SQLExecutor(_connector.engine), raising=False)
                _schema_retriever = SchemaRetriever(provider=mock_emb, persist_dir=str(Path(tmp) / "chroma"))
                _fewshot_store = FewShotStore(file_path=str(Path(tmp) / "fewshot.json"))
                _fewshot_store._examples = {}
                _fewshot_retriever = FewShotRetriever(store=_fewshot_store, provider=mock_emb, persist_dir=str(Path(tmp) / "chroma"))
                _conversation_store = ConversationStore(file_path=str(Path(tmp)))
                _prompt_store = PromptTemplateStore(file_path=str(Path(tmp) / "prompts.json"))
                m._SCHEMA_INDEXED = {"default\0\0": False}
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
                monkeypatch.setattr("octoever.api.pipeline.get_engine", lambda tid="default", datasource_id=None, db_name=None: MockEngine())
                monkeypatch.setattr("octoever.api.pipeline.get_connector", lambda tid="default", datasource_id=None, db_name=None: m._connector)
                monkeypatch.setattr("octoever.api.pipeline.get_executor", lambda tid="default", datasource_id=None, db_name=None: m._executor)

                test_app = FastAPI()
                test_app.include_router(_sse_router)
                client = TestClient(test_app)

                with client.stream("POST", "/api/v1/query/stream", json={
                    "question": "统计 crawl_cases 全部行", "execute": True, "dialect": "SQL",
                }) as resp:
                    assert resp.status_code == 200
                    body = b""
                    for chunk in resp.iter_bytes():
                        body += chunk
                text_body = body.decode("utf-8")

                done = None
                for line in text_body.splitlines():
                    if line.startswith("data:"):
                        ev = json.loads(line[5:].strip())
                        if ev.get("stage") == "done":
                            done = ev
                assert done is not None, f"无 done 事件: {text_body[:500]}"
                assert done.get("row_count") == 1, done  # 现网 1 行
                assert done.get("as_of_note", "") == ""  # 无回溯徽章
        finally:
            monkeypatch.undo()

"""
Schema 检索器测试。
"""

import tempfile
from pathlib import Path

import pytest

from octoever.db.connector import TableInfo
from octoever.schema.retriever import SchemaRetriever


def _make_table(name: str, columns: list[str], fks: list[dict] | None = None) -> TableInfo:
    """快速构造 TableInfo 测试对象。"""
    cols = [
        {"name": c, "type": "TEXT" if c != "id" else "INTEGER",
         "nullable": c != "id", "primary_key": c == "id", "comment": None}
        for c in columns
    ]
    return TableInfo(name=name, columns=cols, foreign_keys=fks or [])


SAMPLE_TABLES = [
    _make_table("users", ["id", "name", "email", "department_id"]),
    _make_table("departments", ["id", "dept_name"]),
    _make_table("orders", ["id", "user_id", "total", "created_at"],
                [{"column": "user_id", "referred_table": "users", "referred_column": "id"}]),
]


class TestSchemaRetriever:
    """测试 Schema 检索器（使用 Mock Embedding）。"""

    @pytest.fixture
    def retriever(self, mock_embedding_provider):
        with tempfile.TemporaryDirectory() as tmpdir:
            ret = SchemaRetriever(
                provider=mock_embedding_provider,
                persist_dir=tmpdir,
            )
            yield ret
            # 清理 ChromaDB 客户端
            try:
                ret._client.delete_collection(ret._collection_name)
            except Exception:
                pass

    @pytest.mark.asyncio
    async def test_index_tables(self, retriever):
        await retriever.index_tables(SAMPLE_TABLES)
        # 索引后应该能检索到
        tables = await retriever.retrieve("find all users", top_k=3)
        assert len(tables) > 0

    @pytest.mark.asyncio
    async def test_retrieve_returns_tableinfo(self, retriever):
        await retriever.index_tables(SAMPLE_TABLES)
        tables = await retriever.retrieve("user email address", top_k=2)
        assert len(tables) <= 2
        for t in tables:
            assert isinstance(t, TableInfo)
            assert t.name

    @pytest.mark.asyncio
    async def test_retrieve_prompt(self, retriever):
        await retriever.index_tables(SAMPLE_TABLES)
        prompt = await retriever.retrieve_prompt("order total", top_k=3)
        assert isinstance(prompt, str)
        # 应该包含表结构描述
        assert "[" in prompt

    @pytest.mark.asyncio
    async def test_clear_index(self, retriever):
        await retriever.index_tables(SAMPLE_TABLES)
        retriever.clear_index()
        tables = await retriever.retrieve("users", top_k=5)
        # 清空后应该返回空结果
        assert len(tables) == 0

    @pytest.mark.asyncio
    async def test_empty_tables(self, retriever):
        """索引空列表不应报错。"""
        await retriever.index_tables([])
        tables = await retriever.retrieve("anything", top_k=5)
        assert len(tables) == 0

    @pytest.mark.asyncio
    async def test_get_indexed_table_names(self, retriever):
        """get_indexed_table_names 应返回当前索引的表名集合。"""
        await retriever.index_tables(SAMPLE_TABLES)
        assert retriever.get_indexed_table_names() == {"users", "departments", "orders"}
        retriever.clear_index()
        assert retriever.get_indexed_table_names() == set()

    @pytest.mark.asyncio
    async def test_rebuild_index_clears_stale_tables(self, retriever):
        """rebuild_index 应清空旧表再写入，杜绝陈旧/演示表残留。"""
        await retriever.index_tables([_make_table("users", ["id", "name"]),
                                      _make_table("departments", ["id", "dept_name"])])
        assert retriever.get_indexed_table_names() == {"users", "departments"}

        # 库结构变化：旧表 users/departments 被 orders 取代 → 重建后不应残留旧表
        await retriever.rebuild_index([_make_table("orders", ["id", "total"])])
        assert retriever.get_indexed_table_names() == {"orders"}
        tables = await retriever.retrieve("old users table", top_k=5, expand_fk=False)
        assert all(t.name == "orders" for t in tables)

    @pytest.mark.asyncio
    async def test_provider_access(self, retriever, mock_embedding_provider):
        assert retriever.provider is mock_embedding_provider

    @pytest.mark.asyncio
    async def test_rerank_skipped_when_few_candidates(self, retriever, monkeypatch):
        """候选集 < rerank_min_count（默认 6）时跳过 HTTP 精排，直接余弦排序。"""
        from octoever.schema.retriever import RerankerClient
        calls: list[int] = []

        async def _fake_aretank(self, question, docs, model=None):
            calls.append(len(docs))
            return [1.0 / (i + 1) for i in range(len(docs))]

        monkeypatch.setattr(RerankerClient, "aretank", _fake_aretank)
        five = [_make_table(f"t{i}", ["id", "name"]) for i in range(5)]
        await retriever.index_tables(five)
        tables = await retriever.retrieve("query about t", top_k=5, expand_fk=False)
        assert len(tables) == 5
        assert calls == [], f"5 个候选不应触发精排，实际调用 {len(calls)} 次"

    @pytest.mark.asyncio
    async def test_rerank_called_when_enough_candidates(self, retriever, monkeypatch):
        """候选数 ≥ rerank_min_count 时启用 HTTP 精排。"""
        from octoever.schema.retriever import RerankerClient
        calls: list[int] = []

        async def _fake_aretank(self, question, docs, model=None):
            calls.append(len(docs))
            return [1.0 / (i + 1) for i in range(len(docs))]

        monkeypatch.setattr(RerankerClient, "aretank", _fake_aretank)
        six = [_make_table(f"t{i}", ["id", "name"]) for i in range(6)]
        await retriever.index_tables(six)
        tables = await retriever.retrieve("query about t", top_k=6, expand_fk=False)
        assert len(tables) > 0
        assert calls == [6], f"6 个候选应触发精排，实际调用 {len(calls)} 次"

    @pytest.mark.asyncio
    async def test_retrieve_prompt_sample_rows_config(self, retriever, monkeypatch):
        """schema_sample_rows 控制每表样例行数；0 表示不带样例。"""
        from octoever.config import settings as _s

        calls: list[tuple[str, int]] = []

        class _FakeConnector:
            def get_all_tables_info(self, use_cache=True):
                return SAMPLE_TABLES

            def get_table_sample(self, name, limit=3):
                calls.append((name, limit))
                return [["Alice", "alice@example.com"], ["Bob", "bob@example.com"]]

        fake = _FakeConnector()
        monkeypatch.setattr("octoever.db.tenant_connector.get_connector",
                            lambda tid="default", datasource_id=None, db_name=None: fake)
        await retriever.index_tables(SAMPLE_TABLES)

        monkeypatch.setattr(_s, "schema_sample_rows", 0)
        prompt0 = await retriever.retrieve_prompt("user email", top_k=3)
        assert "-- 样例:" not in prompt0
        assert calls == [], f"schema_sample_rows=0 不应采样，实际 {len(calls)} 次"

        calls.clear()
        monkeypatch.setattr(_s, "schema_sample_rows", 2)
        prompt2 = await retriever.retrieve_prompt("user email", top_k=3)
        assert "-- 样例:" in prompt2
        assert calls and all(lim == 2 for _, lim in calls), f"应按 limit=2 采样: {calls}"

    @pytest.mark.asyncio
    async def test_retrieve_prompt_drops_samples_when_rls_active(self, retriever, monkeypatch):
        """🔴 有行级权限策略 ⇒ schema 提示词**不带样例行**（批 1-5 设计稿 §6）。

        理由：本函数拿不到用户身份，没法逐角色注入；而掩码后的样例对模型没有教学价值。
        变异：删掉 `retriever.py` 里 `if allow_samples and rls_restricts_samples(...)` 那段
        ⇒ 本用例红（样例又进了提示词）。
        """
        from octoever.config import settings as _s
        import octoever.utils.sample_rows as sr

        calls: list[str] = []

        class _FakeConnector:
            def get_all_tables_info(self, use_cache=True):
                return SAMPLE_TABLES

            def get_table_sample(self, name, limit=3):
                calls.append(name)
                return [["Alice", "alice@example.com"]]

        monkeypatch.setattr("octoever.db.tenant_connector.get_connector",
                            lambda *a, **k: _FakeConnector())
        await retriever.index_tables(SAMPLE_TABLES)

        monkeypatch.setattr(_s, "schema_sample_rows", 2)
        monkeypatch.setattr(sr, "rls_restricts_samples", lambda *a, **k: True)

        prompt = await retriever.retrieve_prompt("user email", top_k=3)
        assert "-- 样例:" not in prompt, prompt
        assert calls == [], f"有 RLS 时不应采样，实际 {len(calls)} 次"

    @pytest.mark.asyncio
    async def test_stale_handle_self_heal(self, retriever):
        """孤儿句柄自愈：集合被外部删库后，旧句柄 query 抛 NotFound，应自动刷新并重试而非抛错。"""
        name = retriever._collection_name
        await retriever.index_tables(SAMPLE_TABLES)
        assert len(await retriever.retrieve("users", top_k=5, expand_fk=False)) > 0

        # 模拟外部删库：同一客户端删除同名集合，缓存句柄变成孤儿
        retriever._client.delete_collection(name)
        with pytest.raises(Exception) as exc_info:
            retriever._collection.query(
                query_embeddings=[[0.0] * 64], n_results=1,
                include=["metadatas", "documents", "distances"],
            )
        assert "does not exist" in str(exc_info.value).lower()

        # 检索应自愈：刷新句柄后重试，新集合为空 → 空结果（不抛错）
        tables = await retriever.retrieve("users", top_k=5, expand_fk=False)
        assert isinstance(tables, list) and len(tables) == 0
        # 重新建索引（走自愈后的句柄）应能重新写入并检索到
        await retriever.index_tables(SAMPLE_TABLES)
        tables = await retriever.retrieve("users", top_k=5, expand_fk=False)
        assert len(tables) > 0

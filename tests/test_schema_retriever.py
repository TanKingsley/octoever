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
                ret._client.delete_collection(ret.COLLECTION_NAME)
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
    async def test_provider_access(self, retriever, mock_embedding_provider):
        assert retriever.provider is mock_embedding_provider

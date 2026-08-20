"""
Few-shot 检索器测试。
"""

import tempfile
from pathlib import Path

import pytest

from octoever.fewshot.retriever import FewShotRetriever
from octoever.fewshot.store import FewShotExample, FewShotStore


SAMPLE_EXAMPLES = [
    FewShotExample(
        question="查询所有用户",
        sql="SELECT * FROM users;",
        tags=["users", "basic"],
    ),
    FewShotExample(
        question="统计每个部门的员工人数",
        sql="SELECT department_id, COUNT(*) AS cnt FROM users GROUP BY department_id;",
        tags=["users", "aggregate", "group_by"],
    ),
    FewShotExample(
        question="查询订单总金额大于100的用户",
        sql="SELECT u.name, SUM(o.total) AS total_spent FROM users u JOIN orders o ON u.id = o.user_id GROUP BY u.id HAVING SUM(o.total) > 100;",
        tags=["orders", "join", "aggregate", "having"],
    ),
    FewShotExample(
        question="查看最近7天下单的用户",
        sql="SELECT DISTINCT u.name FROM users u JOIN orders o ON u.id = o.user_id WHERE o.created_at >= date('now', '-7 days');",
        tags=["orders", "join", "date"],
    ),
]


class TestFewShotRetriever:
    """测试 Few-shot 检索器（使用 Mock Embedding）。"""

    @pytest.fixture
    def store(self):
        s = FewShotStore()
        for ex in SAMPLE_EXAMPLES:
            s.add(ex)
        return s

    @pytest.fixture
    def retriever(self, store, mock_embedding_provider):
        with tempfile.TemporaryDirectory() as tmpdir:
            ret = FewShotRetriever(
                store=store,
                provider=mock_embedding_provider,
                persist_dir=tmpdir,
            )
            yield ret
            try:
                ret._client.delete_collection(ret.COLLECTION_NAME)
            except Exception:
                pass

    @pytest.mark.asyncio
    async def test_build_index(self, retriever):
        await retriever.build_index()
        examples = await retriever.retrieve("统计用户数量", top_k=2)
        assert len(examples) == 2

    @pytest.mark.asyncio
    async def test_retrieve_returns_examples(self, retriever):
        await retriever.build_index()
        examples = await retriever.retrieve("各部门人数", top_k=3)
        assert len(examples) <= 3
        for ex in examples:
            assert isinstance(ex, FewShotExample)
            assert ex.question
            assert ex.sql

    @pytest.mark.asyncio
    async def test_retrieve_prompt(self, retriever):
        await retriever.build_index()
        prompt = await retriever.retrieve_prompt("订单统计", top_k=2)
        assert "-- 以下是一些参考示例" in prompt
        assert "SELECT" in prompt

    @pytest.mark.asyncio
    async def test_add_example(self, retriever):
        await retriever.build_index()
        new_ex = FewShotExample(
            question="新增的查询示例",
            sql="SELECT 1;",
            tags=["test"],
        )
        await retriever.add_example(new_ex)
        examples = await retriever.retrieve("新增查询", top_k=1)
        assert len(examples) == 1

    @pytest.mark.asyncio
    async def test_retrieve_empty_when_no_index(self, retriever):
        """未建索引时检索应返回空。"""
        examples = await retriever.retrieve("anything", top_k=5)
        assert len(examples) == 0

    @pytest.mark.asyncio
    async def test_retrieve_prompt_empty(self, retriever):
        """空结果时 prompt 应为空字符串。"""
        prompt = await retriever.retrieve_prompt("anything", top_k=5)
        assert prompt == ""

    @pytest.mark.asyncio
    async def test_provider_access(self, retriever, mock_embedding_provider):
        assert retriever.provider is mock_embedding_provider

    @pytest.mark.asyncio
    async def test_stale_handle_self_heal(self, retriever):
        """孤儿句柄自愈：集合被外部删库后，旧句柄检索/写入应自动刷新而非抛错。"""
        name = f"{retriever._tenant_id}_{retriever.COLLECTION_NAME}"
        await retriever.build_index()
        assert len(await retriever.retrieve("统计用户数量", top_k=2)) > 0

        # 模拟外部删库：同一客户端删除同名集合，缓存句柄变成孤儿
        retriever._client.delete_collection(name)
        with pytest.raises(Exception) as exc_info:
            retriever._collection.query(
                query_embeddings=[[0.0] * 64], n_results=1,
                include=["metadatas", "documents", "distances"],
            )
        assert "does not exist" in str(exc_info.value).lower()

        # 检索自愈：刷新句柄 → 新集合为空 → 空结果（不抛错）
        examples = await retriever.retrieve("统计用户数量", top_k=2)
        assert isinstance(examples, list) and len(examples) == 0
        # 重新 build_index（自愈句柄写入）后能检索到
        await retriever.build_index()
        examples = await retriever.retrieve("统计用户数量", top_k=2)
        assert len(examples) > 0

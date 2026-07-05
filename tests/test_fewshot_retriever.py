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

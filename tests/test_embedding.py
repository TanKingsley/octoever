"""
Embedding Provider 测试。
"""

import pytest

from octoever.embedding import SentenceTransformerProvider


class TestSentenceTransformerProvider:
    """测试本地 SentenceTransformer embedding 提供者。"""

    @pytest.fixture
    def provider(self):
        # SentenceTransformer 内部有模型缓存，函数级 scope 不会重复加载
        return SentenceTransformerProvider(model_name="all-MiniLM-L6-v2")

    def test_dimension(self, provider):
        """显式指定的 all-MiniLM-L6-v2 应为 384 维（系统默认已是 bge-small-zh-v1.5/512）。"""
        assert provider.dimension == 384

    @pytest.mark.asyncio
    async def test_embed_single(self, provider):
        emb = await provider.embed_single("SELECT * FROM users")
        assert len(emb) == 384
        assert all(isinstance(v, float) for v in emb)

    @pytest.mark.asyncio
    async def test_embed_batch(self, provider):
        texts = ["query one", "query two", "query three"]
        embeddings = await provider.embed(texts)
        assert len(embeddings) == 3
        assert all(len(e) == 384 for e in embeddings)

    @pytest.mark.asyncio
    async def test_embed_empty_list(self, provider):
        embeddings = await provider.embed([])
        assert embeddings == []


class TestMockEmbeddingProvider:
    """测试 Mock embedding 提供者（用于其他测试的 mock）。"""

    @pytest.mark.asyncio
    async def test_embed_returns_correct_dimension(self, mock_embedding_provider):
        embeddings = await mock_embedding_provider.embed(["test"])
        assert len(embeddings) == 1
        assert len(embeddings[0]) == 64

    @pytest.mark.asyncio
    async def test_embed_is_deterministic(self, mock_embedding_provider):
        a = await mock_embedding_provider.embed_single("hello")
        b = await mock_embedding_provider.embed_single("hello")
        assert a == b

    @pytest.mark.asyncio
    async def test_embed_different_texts_different_vectors(self, mock_embedding_provider):
        a = await mock_embedding_provider.embed_single("SELECT * FROM users")
        b = await mock_embedding_provider.embed_single("SELECT * FROM orders")
        assert a != b

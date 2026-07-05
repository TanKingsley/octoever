"""
OpenAI Embedding Provider 测试。
"""

import pytest

from octoever.embedding.openai import OpenAIEmbeddingProvider, _OPENAI_DIMS


class TestOpenAIEmbeddingProvider:
    """测试 OpenAI embedding 提供者（不实际调用 API）。"""

    def test_dimension_known_models(self):
        """已知模型应返回正确维度。"""
        assert OpenAIEmbeddingProvider(model="text-embedding-3-small").dimension == 1536
        assert OpenAIEmbeddingProvider(model="text-embedding-3-large").dimension == 3072
        assert OpenAIEmbeddingProvider(model="text-embedding-ada-002").dimension == 1536

    def test_dimension_unknown_model_fallback(self):
        """未知模型应使用默认 1536 维。"""
        provider = OpenAIEmbeddingProvider(model="unknown-model")
        assert provider.dimension == 1536

    def test_dimension_lookup_table(self):
        """维度查找表应覆盖所有常见模型。"""
        assert "text-embedding-3-small" in _OPENAI_DIMS
        assert "text-embedding-3-large" in _OPENAI_DIMS
        assert "text-embedding-ada-002" in _OPENAI_DIMS

    @pytest.mark.asyncio
    async def test_embed_empty_list(self):
        """空列表应返回空结果。"""
        provider = OpenAIEmbeddingProvider(api_key="sk-test")
        result = await provider.embed([])
        assert result == []

    def test_close_noop(self):
        """close() 应为无操作。"""
        provider = OpenAIEmbeddingProvider(api_key="sk-test")
        provider.close()  # 不应抛出


class TestEmbeddingFactory:
    """测试 create_embedding_provider 工厂函数。"""

    def test_create_local_provider(self):
        from octoever.embedding import create_embedding_provider
        provider = create_embedding_provider(provider="local", model="all-MiniLM-L6-v2")
        from octoever.embedding.local import SentenceTransformerProvider
        assert isinstance(provider, SentenceTransformerProvider)

    def test_create_openai_provider(self):
        from octoever.embedding import create_embedding_provider
        provider = create_embedding_provider(provider="openai", model="text-embedding-3-small")
        assert isinstance(provider, OpenAIEmbeddingProvider)
        assert provider.dimension == 1536

    def test_create_default(self):
        """默认应返回本地 provider。"""
        from octoever.embedding import create_embedding_provider
        provider = create_embedding_provider()
        from octoever.embedding.local import SentenceTransformerProvider
        assert isinstance(provider, SentenceTransformerProvider)

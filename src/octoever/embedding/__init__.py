"""
Embedding 提供者 —— 本地模型 + 远程 API，统一异步接口。
"""

from .base import EmbeddingProvider
from .http import HTTPEmbeddingProvider
from .local import SentenceTransformerProvider
from .openai import OpenAIEmbeddingProvider


def create_embedding_provider(provider: str | None = None, model: str | None = None) -> EmbeddingProvider:
    """根据配置创建 embedding 提供者实例。

    Args:
        provider: "local" | "openai" | "http"（默认从 settings 读取）
        model: 模型名（默认从 settings 读取）

    Returns:
        EmbeddingProvider 实例
    """
    from ..config import settings

    provider = provider or settings.embedding_provider
    model = model or settings.embedding_model

    if provider == "http":
        return HTTPEmbeddingProvider(model=model or settings.embedding_model)
    if provider == "openai":
        return OpenAIEmbeddingProvider(model=model or "text-embedding-3-small")
    return SentenceTransformerProvider(model_name=model or "BAAI/bge-small-zh-v1.5")


__all__ = [
    "EmbeddingProvider",
    "HTTPEmbeddingProvider",
    "SentenceTransformerProvider",
    "OpenAIEmbeddingProvider",
    "create_embedding_provider",
]

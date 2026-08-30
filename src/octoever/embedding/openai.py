"""
OpenAI Embedding 提供者 —— 基于 OpenAI / 兼容 API 的异步编码。
"""

from __future__ import annotations

import logging

from openai import AsyncOpenAI

from .base import EmbeddingProvider
from ..config import settings

logger = logging.getLogger(__name__)

# text-embedding-3-small → 1536, text-embedding-3-large → 3072, ada-002 → 1536
_OPENAI_DIMS: dict[str, int] = {
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-ada-002": 1536,
}


class OpenAIEmbeddingProvider(EmbeddingProvider):
    """使用 OpenAI Embeddings API 进行文本编码。

    支持 openai 官方 API 及兼容代理（如 Azure、本地 vLLM）。
    通过 openai_base_url 配置代理地址。
    """

    def __init__(
        self,
        model: str = "text-embedding-3-small",
        api_key: str | None = None,
        base_url: str | None = None,
        batch_size: int = 20,
    ):
        self._model = model
        self._batch_size = batch_size
        self._dimension = _OPENAI_DIMS.get(model, 1536)
        self._api_key = api_key or settings.openai_api_key
        self._base_url = base_url or settings.openai_base_url
        self._client: AsyncOpenAI | None = None

    def _get_client(self) -> AsyncOpenAI:
        """延迟初始化 AsyncOpenAI 客户端（避免无 key 时立即报错）。"""
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self._api_key or "sk-placeholder",
                base_url=self._base_url,
            )
        return self._client

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """异步批量编码。支持自动分批以避免单次请求过大。"""
        if not texts:
            return []

        client = self._get_client()
        all_embeddings: list[list[float]] = []

        for i in range(0, len(texts), self._batch_size):
            batch = texts[i:i + self._batch_size]
            response = await client.embeddings.create(
                model=self._model,
                input=batch,
            )
            # 按输入顺序排列结果
            batch_embs = sorted(response.data, key=lambda x: x.index)
            all_embeddings.extend([e.embedding for e in batch_embs])

        return all_embeddings

    def close(self) -> None:
        """关闭 HTTP 客户端会话（AsyncOpenAI 内部管理，通常无需手动关闭）。"""
        pass

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def model_name(self) -> str:
        return self._model

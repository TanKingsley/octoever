"""
本地 SentenceTransformer Embedding —— 线程池包装，避免阻塞事件循环。
"""

from __future__ import annotations

import asyncio
import os
import threading
from concurrent.futures import ThreadPoolExecutor

# macOS 失效代理会导致 HuggingFace 下载卡死，强制离线模式
os.environ.setdefault("HF_HUB_OFFLINE", "1")

from sentence_transformers import SentenceTransformer

from .base import EmbeddingProvider


class SentenceTransformerProvider(EmbeddingProvider):
    """使用本地 SentenceTransformer 模型，编码在独立线程池中执行。"""

    def __init__(
        self,
        model_name: str = "all-MiniLM-L6-v2",
        max_workers: int = 2,
    ):
        self._model_name = model_name
        self._model = None
        self._model_lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=max_workers)

    def _get_model(self):
        """线程安全获取模型实例（首次调用时加载）。"""
        if self._model is None:
            with self._model_lock:
                if self._model is None:
                    self._model = SentenceTransformer(self._model_name)
        return self._model

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """异步编码：在独立线程池中执行（含首次模型加载）。"""
        if not texts:
            return []
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._executor,
            lambda: self._get_model().encode(
                texts, normalize_embeddings=True, show_progress_bar=False,
            ).tolist(),
        )

    def close(self) -> None:
        self._executor.shutdown(wait=True)

    @property
    def dimension(self) -> int:
        return self._get_model().get_embedding_dimension()

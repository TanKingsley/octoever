"""
本地 SentenceTransformer Embedding —— 线程池包装，避免阻塞事件循环。
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor

# macOS 失效代理会导致 HuggingFace 下载卡死，强制离线模式
os.environ.setdefault("HF_HUB_OFFLINE", "1")

from sentence_transformers import SentenceTransformer

from .base import EmbeddingProvider

logger = logging.getLogger(__name__)


class SentenceTransformerProvider(EmbeddingProvider):
    """使用本地 SentenceTransformer 模型，编码在独立线程池中执行。"""

    def __init__(
        self,
        model_name: str = "BAAI/bge-small-zh-v1.5",
        max_workers: int = 2,
    ):
        self._model_name = model_name
        self._model = None
        self._model_lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=max_workers)
        logger.info(f"🧠 本地 Embedding 提供者初始化: model={model_name}, workers={max_workers}")

    def _get_model(self):
        """线程安全获取模型实例（首次调用时加载）。"""
        if self._model is None:
            with self._model_lock:
                if self._model is None:
                    import time
                    t0 = time.perf_counter()
                    logger.info(f"🧠 开始加载 SentenceTransformer 模型: {self._model_name}")
                    try:
                        self._model = SentenceTransformer(self._model_name)
                        elapsed = time.perf_counter() - t0
                        logger.info(f"✅ 模型加载完成: {self._model_name}, 耗时 {elapsed:.1f}s")
                    except Exception as e:
                        logger.error(f"❌ 模型加载失败: {self._model_name}, error={e}")
                        raise
        return self._model

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """异步编码：在独立线程池中执行（含首次模型加载）。"""
        if not texts:
            return []
        import time
        t0 = time.perf_counter()
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            self._executor,
            lambda: self._get_model().encode(
                texts, normalize_embeddings=True, show_progress_bar=False,
            ).tolist(),
        )
        elapsed = time.perf_counter() - t0
        logger.debug(f"🧠 向量化完成: {len(texts)} 条文本, 耗时 {elapsed:.3f}s")
        return result

    def close(self) -> None:
        self._executor.shutdown(wait=True)

    @property
    def dimension(self) -> int:
        # sentence-transformers 3.x 移除了 get_embedding_dimension()，改用 get_sentence_embedding_dimension()
        return self._get_model().get_sentence_embedding_dimension()

    @property
    def model_name(self) -> str:
        return self._model_name

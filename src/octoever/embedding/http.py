"""HTTP Embedding 提供者 —— 调独立 embedding 侧车（同 reranker 的 HTTP 形态）。

- 侧车：`src/octoever/embedding_service.py`（默认 :8004）
- 只做文本 → 向量；向量存 Chroma/其它库仍是调用方自己的事。
- 服务不可用时**抛错**（由上层决定回退/报错）；⛔ 不静默返回空向量。
"""

from __future__ import annotations

import asyncio
import logging

import httpx

from .base import EmbeddingProvider
from ..config import settings

logger = logging.getLogger(__name__)

# 常见本地模型维度兜底：/health 不可达时 Chroma 标记仍要有合理值。
_KNOWN_DIMS: dict[str, int] = {
    "BAAI/bge-small-zh-v1.5": 512,
    "BAAI/bge-base-zh-v1.5": 768,
    "BAAI/bge-large-zh-v1.5": 1024,
    "BAAI/bge-m3": 1024,
    "all-MiniLM-L6-v2": 384,
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
}


class HTTPEmbeddingProvider(EmbeddingProvider):
    """通过 HTTP 调用独立 embedding 服务。"""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        *,
        batch_size: int = 32,
        timeout: float = 60.0,
    ):
        self._base_url = (base_url or settings.embedding_service_url).rstrip("/")
        self._model_name = model or settings.embedding_model
        self._batch_size = max(1, int(batch_size or 32))
        self._timeout = float(timeout or 60.0)
        self._dimension = int(_KNOWN_DIMS.get(self._model_name, 512))
        self._client: httpx.AsyncClient | None = None
        self._probe()

    def _probe(self) -> None:
        """启动时探一次 /health 拿真实维度；失败不阻止构造（首次 embed 会报清）。"""
        try:
            # 🔴 侧车在同 compose 内网：⛔ 不要被 HTTP_PROXY 劫持到外网代理。
            r = httpx.get(f"{self._base_url}/health", timeout=3.0,
                          trust_env=False)
            if r.status_code == 200:
                data = r.json() or {}
                dim = int(data.get("dimension") or 0)
                if dim > 0:
                    self._dimension = dim
                actual = str(data.get("model") or "").strip()
                if actual and actual != self._model_name:
                    logger.warning(
                        "Embedding 侧车默认模型 %s 与本地配置 %s 不一致；"
                        "调用时会按配置模型请求", actual, self._model_name)
        except Exception as e:  # noqa: BLE001 —— 服务可能还没起来
            logger.debug("Embedding 侧车探测失败（%s）：%s", self._base_url, e)

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout), trust_env=False)
        return self._client

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        client = self._get_client()
        out: list[list[float]] = []
        for i in range(0, len(texts), self._batch_size):
            batch = texts[i:i + self._batch_size]
            last = None
            r = None
            for attempt in range(3):
                try:
                    r = await client.post(
                        f"{self._base_url}/embed",
                        json={"texts": batch, "model": self._model_name},
                    )
                    if r.status_code == 200:
                        break
                    if r.status_code >= 500 and attempt < 2:
                        last = RuntimeError(
                            f"HTTP {r.status_code}: {r.text[:120]}")
                    else:
                        raise RuntimeError(
                            f"Embedding 服务返回 {r.status_code}: "
                            f"{r.text[:200]}")
                except (httpx.TransportError, RuntimeError) as e:
                    last = e
                if attempt < 2:
                    await asyncio.sleep(2 * (attempt + 1))
            if r is None or r.status_code != 200:
                raise RuntimeError(
                    f"Embedding 服务调用失败（已重试）：{last}")
            data = r.json() or {}
            vectors = data.get("vectors")
            if not isinstance(vectors, list) or len(vectors) != len(batch):
                raise RuntimeError(
                    f"Embedding 服务返回条数不符（期望 {len(batch)}）")
            dim = int(data.get("dimension") or 0)
            if dim > 0:
                if self._dimension and self._dimension != dim:
                    logger.warning(
                        "Embedding 维度变化：%s → %s（旧向量集合可能不兼容）",
                        self._dimension, dim)
                self._dimension = dim
            out.extend(vectors)
        return out

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def model_name(self) -> str:
        return self._model_name

    def close(self) -> None:
        # AsyncClient 关闭需要 await；进程退出时由连接池回收。
        self._client = None

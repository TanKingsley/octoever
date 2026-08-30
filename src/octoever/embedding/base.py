"""
Embedding 提供者抽象接口 —— 统一本地模型和远程 API。
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class EmbeddingProvider(ABC):
    """Embedding 抽象基类。

    所有实现必须提供异步 embed 方法，确保在 FastAPI async 事件循环中不阻塞。
    """

    @abstractmethod
    async def embed(self, texts: list[str]) -> list[list[float]]:
        """将文本列表编码为向量列表。

        Args:
            texts: 待编码的文本列表

        Returns:
            与 texts 等长的向量列表，每个向量为 float 列表
        """
        ...

    async def embed_single(self, text: str) -> list[float]:
        """编码单个文本的便捷方法。"""
        results = await self.embed([text])
        return results[0]

    def close(self) -> None:
        """释放底层资源（线程池、模型等），默认无操作。"""
        pass

    @property
    @abstractmethod
    def dimension(self) -> int:
        """返回 embedding 向量维度。"""
        ...

    @property
    @abstractmethod
    def model_name(self) -> str:
        """返回当前 embedding 模型名。

        用于给 Chroma 集合打 embed_model 标记（换模型后检测不一致自动重建缓存）。
        """

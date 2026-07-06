"""
共享 ChromaDB PersistentClient —— 所有检索器复用同一个客户端实例。
"""

from __future__ import annotations

import logging
import threading

import chromadb
from chromadb.config import Settings as ChromaSettings

from .config import settings

logger = logging.getLogger(__name__)

_client: chromadb.PersistentClient | None = None
_lock = threading.Lock()


def get_chroma_client(persist_dir: str | None = None) -> chromadb.PersistentClient:
    """获取共享的 ChromaDB PersistentClient。

    Args:
        persist_dir: 可选覆盖持久化目录，默认使用 settings.chroma_persist_dir。

    首次调用时创建，后续调用返回同一实例（线程安全）。
    传入不同的 persist_dir 会创建独立 client。
    """
    global _client

    target_dir = persist_dir or settings.chroma_persist_dir

    # 如果未指定自定义目录，返回共享实例
    if persist_dir is None:
        if _client is None:
            with _lock:
                if _client is None:
                    logger.info(f"📦 ChromaDB 客户端初始化: persist_dir={target_dir}")
                    try:
                        _client = chromadb.PersistentClient(
                            path=target_dir,
                            settings=ChromaSettings(anonymized_telemetry=False),
                        )
                        logger.info(f"✅ ChromaDB 客户端初始化成功")
                    except Exception as e:
                        logger.error(f"❌ ChromaDB 客户端初始化失败: {e}")
                        raise
        return _client

    # 自定义目录：每次创建新实例（向后兼容）
    logger.debug(f"📦 ChromaDB 自定义目录客户端: persist_dir={target_dir}")
    return chromadb.PersistentClient(
        path=target_dir,
        settings=ChromaSettings(anonymized_telemetry=False),
    )

"""
共享 ChromaDB 客户端 —— 支持本地 PersistentClient 和远程 Server(HttpClient) 模式。
"""

from __future__ import annotations

import logging
import threading

import chromadb
from chromadb.config import Settings as ChromaSettings

from .config import settings

logger = logging.getLogger(__name__)

_client: chromadb.PersistentClient | chromadb.HttpClient | None = None
_lock = threading.Lock()


def get_chroma_client(persist_dir: str | None = None) -> chromadb.PersistentClient | chromadb.HttpClient:
    """获取共享的 ChromaDB 客户端。

    优先使用 Server 模式（CHROMA_SERVER_HOST），否则使用本地 PersistentClient。

    Args:
        persist_dir: 可选覆盖持久化目录，仅本地模式生效。
    """
    global _client

    target_dir = persist_dir or settings.chroma_persist_dir

    # 未指定自定义目录 → 返回共享实例
    if persist_dir is None:
        if _client is None:
            with _lock:
                if _client is None:
                    if settings.chroma_server_host:
                        # ---- Server 模式 ----
                        host = settings.chroma_server_host
                        port = settings.chroma_server_port
                        logger.info(f"📦 ChromaDB Server 客户端: http://{host}:{port}")
                        try:
                            _client = chromadb.HttpClient(
                                host=host,
                                port=port,
                                settings=ChromaSettings(anonymized_telemetry=False),
                            )
                            _client.heartbeat()
                            logger.info(f"✅ ChromaDB Server 连接成功")
                        except Exception as e:
                            logger.error(f"❌ ChromaDB Server 连接失败: {e}")
                            raise
                    else:
                        # ---- 本地模式 ----
                        logger.info(f"📦 ChromaDB 本地客户端: persist_dir={target_dir}")
                        try:
                            _client = chromadb.PersistentClient(
                                path=target_dir,
                                settings=ChromaSettings(anonymized_telemetry=False),
                            )
                            logger.info(f"✅ ChromaDB 本地客户端初始化成功")
                        except Exception as e:
                            logger.error(f"❌ ChromaDB 本地客户端初始化失败: {e}")
                            raise
        return _client

    # 自定义目录：每次都创建新实例（向后兼容，仅本地模式）
    logger.debug(f"📦 ChromaDB 自定义目录客户端: persist_dir={target_dir}")
    return chromadb.PersistentClient(
        path=target_dir,
        settings=ChromaSettings(anonymized_telemetry=False),
    )

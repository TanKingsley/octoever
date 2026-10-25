"""
共享 ChromaDB 客户端 —— 支持本地 PersistentClient 和远程 Server(HttpClient) 模式。
Server 不可达时自动降级为桩客户端（空返回），不阻塞主查询流程。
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


class _StubCollection:
    """桩集合：ChromaDB 不可达时返回空结果，保证查询不中断。"""
    def query(self, **kwargs):
        return {"ids": [[]], "distances": [[]], "metadatas": [[]], "documents": [[]]}
    def upsert(self, **kwargs): pass
    def count(self): return 0
    def get(self, **kwargs): return {"ids": [], "metadatas": []}
    def update(self, **kwargs): pass
    def delete(self, **kwargs): pass
    @property
    def metadata(self): return {}  # 桩无元数据 → embed_model 标记跳过
    def modify(self, **kwargs): pass


class _StubClient:
    """桩客户端：所有操作返回空，不抛异常。"""
    def get_or_create_collection(self, **kwargs): return _StubCollection()
    def delete_collection(self, name): pass
    def heartbeat(self): return True


def is_stub_client(client) -> bool:
    """这个客户端是不是**降级桩**（ChromaDB 不可达）。

    🔴 存在的理由：桩的写操作是 **no-op**，但它**上游**那些动作（尤其是
    `embedding` 的模型推理）是**真花钱、真耗时**的。调用方需要在动手之前就知道
    "这次白干" —— ⛔ 别用 `collection.count() == 0` 代替：**真集合刚建好时也是 0**，
    那种情况恰恰要回填，两者必须分开（`agent/memory_index._ensure_init` 就是这么用的）。
    """
    return isinstance(client, _StubClient)


def reset_client() -> None:
    """丢弃共享客户端 ⇒ 下一次 `get_chroma_client()` 按**当前配置**重建。

    🔴 **不 close 旧客户端**：在途请求可能还握着它，close 会把一次配置变更变成
    别人的 500；置 `None` 后交 GC 回收。
    ⚠️ 重建是**惰性**的 —— 新地址可不可达要到下一次真正取客户端时才知道，
    所以调用方不该在这里等 heartbeat（不可达时 `get_chroma_client` 会降级成
    `_StubClient`，而桩的写操作是 **no-op**）。
    """
    global _client
    with _lock:
        _client = None


def get_chroma_client(persist_dir: str | None = None) -> chromadb.PersistentClient | chromadb.HttpClient | _StubClient:
    """获取共享的 ChromaDB 客户端。

    优先使用 Server 模式（CHROMA_SERVER_HOST），否则使用本地 PersistentClient。
    Server/本地均不可达时降级为桩客户端，Schema 检索回退全表 DDL，缓存跳过。
    """
    global _client
    target_dir = persist_dir or settings.chroma_persist_dir

    if persist_dir is None:
        if _client is None:
            with _lock:
                if _client is None:
                    if settings.chroma_server_host:
                        host = settings.chroma_server_host
                        port = settings.chroma_server_port
                        logger.info(f"📦 ChromaDB Server 客户端: http://{host}:{port}")
                        try:
                            _client = chromadb.HttpClient(
                                host=host, port=port,
                                settings=ChromaSettings(anonymized_telemetry=False),
                            )
                            _client.heartbeat()
                            logger.info(f"✅ ChromaDB Server 连接成功")
                        except Exception as e:
                            logger.warning(f"⚠️ ChromaDB Server 不可达，降级为空桩: {e}")
                            _client = _StubClient()
                    else:
                        logger.info(f"📦 ChromaDB 本地客户端: persist_dir={target_dir}")
                        try:
                            _client = chromadb.PersistentClient(
                                path=target_dir,
                                settings=ChromaSettings(anonymized_telemetry=False),
                            )
                            logger.info(f"✅ ChromaDB 本地客户端初始化成功")
                        except Exception as e:
                            logger.warning(f"⚠️ ChromaDB 本地客户端初始化失败，降级为空桩: {e}")
                            _client = _StubClient()
        return _client

    # 自定义目录：每次都创建新实例（向后兼容，仅本地模式）
    logger.debug(f"📦 ChromaDB 自定义目录客户端: persist_dir={target_dir}")
    try:
        return chromadb.PersistentClient(
            path=target_dir,
            settings=ChromaSettings(anonymized_telemetry=False),
        )
    except Exception as e:
        logger.warning(f"⚠️ ChromaDB 自定义目录初始化失败，降级为空桩: {e}")
        return _StubClient()

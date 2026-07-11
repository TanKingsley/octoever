"""
业务文档存储 —— Markdown/文本文件分段向量化存入 ChromaDB，查询时检索注入 Prompt。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ..chroma import get_chroma_client
from ..config import settings
from ..embedding import EmbeddingProvider, create_embedding_provider

logger = logging.getLogger(__name__)

_CHUNK_SIZE = 500   # 每段最大字符数
_CHUNK_OVERLAP = 50 # 段间重叠字符数


@dataclass
class DocEntry:
    id: str = ""
    filename: str = ""
    content: str = ""       # 原始全文
    chunk_count: int = 0
    created_at: str = ""


class DocStore:
    """文档存储 + 向量索引。"""

    COLLECTION_NAME = "business_docs"

    def __init__(self, tenant_id: str = "default", provider: EmbeddingProvider | None = None):
        self._path = settings.project_root / "data" / tenant_id / "docs.json"
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._entries: dict[str, DocEntry] = {}
        self._loaded = False
        self._provider = provider  # 外部注入，与 Schema 检索共用
        self._client = get_chroma_client()
        self._collection = self._client.get_or_create_collection(
            name=f"{tenant_id}_{self.COLLECTION_NAME}",
            metadata={"hnsw:space": "cosine"},
        )

    @property
    def provider(self) -> EmbeddingProvider:
        if self._provider is None:
            self._provider = create_embedding_provider()
        return self._provider

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            if self._path.exists():
                try:
                    raw = json.loads(self._path.read_text(encoding="utf-8"))
                    self._entries = {e["id"]: DocEntry(**e) for e in raw}
                except Exception:
                    self._entries = {}
            self._loaded = True

    def _save(self) -> None:
        data = [{"id": e.id, "filename": e.filename, "content": e.content,
                 "chunk_count": e.chunk_count, "created_at": e.created_at}
                for e in self._entries.values()]
        from .atomic_write import atomic_write_json
        atomic_write_json(self._path, data)

    # ── CRUD ──

    def add(self, filename: str, content: str) -> DocEntry:
        """添加/更新文档（按文件名去重）。"""
        import time as _time
        self._ensure_loaded()
        # 查找已有同文件名的
        existing_id = None
        for eid, e in self._entries.items():
            if e.filename == filename:
                existing_id = eid
                break

        chunk_ids = []
        chunks = _split_chunks(content)
        # 删除旧向量
        if existing_id:
            old = self._entries[existing_id]
            old_ids = [f"{existing_id}_{i}" for i in range(old.chunk_count)]
            try:
                self._collection.delete(ids=old_ids)
            except Exception:
                pass

        # 向量化新分段
        if chunks:
            try:
                import asyncio
                embs = asyncio.run(asyncio.wait_for(
                    self.provider.embed(chunks), timeout=60))
                ids = [f"{existing_id or _hash_text(content)}_{i}" for i in range(len(chunks))]
                self._collection.upsert(ids=ids, embeddings=embs, documents=chunks)
                chunk_ids = ids
            except Exception as e:
                logger.warning(f"文档向量化失败: {e}")

        entry_id = existing_id or _hash_text(content)
        entry = DocEntry(
            id=entry_id, filename=filename, content=content,
            chunk_count=len(chunk_ids),
            created_at=_time.strftime("%Y-%m-%d %H:%M"),
        )
        with self._lock:
            self._entries[entry_id] = entry
            self._save()
        logger.info(f"📄 文档已索引: {filename}, {len(chunk_ids)} 个分段")
        return entry

    def remove(self, doc_id: str) -> bool:
        self._ensure_loaded()
        if doc_id not in self._entries:
            return False
        entry = self._entries[doc_id]
        chunk_ids = [f"{doc_id}_{i}" for i in range(entry.chunk_count)]
        try:
            self._collection.delete(ids=chunk_ids)
        except Exception:
            pass
        with self._lock:
            del self._entries[doc_id]
            self._save()
        logger.info(f"📄 文档已删除: {entry.filename}")
        return True

    def list_all(self) -> list[DocEntry]:
        self._ensure_loaded()
        return list(self._entries.values())

    # ── 检索 ──

    async def retrieve(self, question: str, top_k: int = 3) -> str:
        """检索相关文档片段，返回拼好的 prompt 文本。"""
        if self._collection.count() == 0:
            return ""
        try:
            emb = await self.provider.embed_single(question)
            results = self._collection.query(
                query_embeddings=[emb], n_results=top_k,
                include=["documents", "distances"],
            )
            docs = results.get("documents", [[]])[0]
            distances = results.get("distances", [[]])[0]
            threshold = 0.5  # 余弦距离阈值，超过此值认为不相关
            lines = []
            for i, doc in enumerate(docs):
                if doc and (not distances or distances[i] < threshold):
                    lines.append(f"-- 📄 业务文档: {doc[:300]}")
            return "\n".join(lines) if lines else ""
        except Exception as e:
            logger.warning(f"文档检索失败: {e}")
            return ""


def _split_chunks(text: str) -> list[str]:
    """按段落+大小分块。"""
    # 先按空行分段
    paragraphs = re.split(r'\n\s*\n', text.strip())
    chunks: list[str] = []
    current = ""
    for p in paragraphs:
        p = p.strip()
        if not p:
            continue
        if len(current) + len(p) < _CHUNK_SIZE:
            current = (current + "\n\n" + p).strip()
        else:
            if current:
                chunks.append(current)
            current = p
    if current:
        chunks.append(current)
    return chunks


def _hash_text(text: str) -> str:
    return hashlib.md5(text[:200].strip().encode()).hexdigest()[:12]


# 全局单例
_store: DocStore | None = None
_lock = threading.Lock()


def get_doc_store() -> DocStore:
    global _store
    if _store is None:
        with _lock:
            if _store is None:
                _store = DocStore()
    return _store

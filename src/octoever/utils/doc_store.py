"""
业务文档存储 —— 支持 JSON 文件和 MySQL 两种后端（元数据层）。
三层分离：文件系统(原始文件) + JSON/MySQL(元数据) + ChromaDB(向量)。

上传: 保存原始文件 → 解析文本 → 分块 → Embedding → ChromaDB
查询: 问题 → Embedding → ChromaDB top-K → 注入 Prompt
删除: 清理三处
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ..chroma import get_chroma_client
from ..config import settings
from ..embedding import EmbeddingProvider, create_embedding_provider
from .doc_parser import _parse_content
from .doc_chunker import _BM25, _split_chunks

logger = logging.getLogger(__name__)

_DEFAULT_CHUNK_SIZE = 500
_DEFAULT_CHUNK_OVERLAP = 50
_DEFAULT_TOP_K = 3
_MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB


@dataclass
class DocEntry:
    id: str = ""
    kb_id: str = ""          # 归属知识库
    override: dict | None = None  # 单文档覆盖解析参数 {strategy?, chunk_size?, chunk_overlap?, delimiter?}
    filename: str = ""
    file_type: str = ""      # md, csv, xlsx, pdf, docx, txt
    file_size: int = 0       # 字节
    chunk_count: int = 0
    status: str = "pending"  # pending → processing → completed / failed
    error: str = ""          # 失败原因（仅 status=failed 时有值）
    stages: list = field(default_factory=list)  # [{stage, elapsed_ms, at}, ...]
    created_at: str = ""


def _detect_type(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    known = ("md", "csv", "xlsx", "xls", "pdf", "docx", "doc", "txt",
             "jpg", "jpeg", "png", "bmp", "tiff", "tif")
    return ext if ext in known else "txt"


def _hash_text(text: str) -> str:
    return hashlib.md5(text[:500].strip().encode()).hexdigest()[:12]



class DocStore:
    """文档存储：文件系统(原始文件) + MySQL(元数据) + ChromaDB(向量)。"""

    COLLECTION_NAME = "business_docs"

    def __init__(self, tenant_id: str = "default", provider: EmbeddingProvider | None = None):
        self._tenant_id = tenant_id
        self._base = Path(settings.project_root) / "data" / tenant_id
        self._files_dir = self._base / "docs"
        self._files_dir.mkdir(parents=True, exist_ok=True)

        self._bm25_cache = None       # (_BM25, doc_count) 缓存
        self._bm25_docs_snapshot = 0  # 上次建索引时的文档数

        self._provider = provider
        try:
            self._client = get_chroma_client()
            self._collection = self._client.get_or_create_collection(
                name=f"{tenant_id}_{self.COLLECTION_NAME}",
                metadata={"hnsw:space": "cosine"},
            )
        except Exception as e:
            logger.warning(f"ChromaDB 初始化失败（文件存储仍可用）: {e}")
            self._client = None
            self._collection = None

    @property
    def provider(self) -> EmbeddingProvider:
        if self._provider is None:
            self._provider = create_embedding_provider()
        return self._provider

    def _ensure_loaded(self) -> None:
        """MySQL 后端直接查表，无需内存缓存。"""
        return

    def _save_meta(self) -> None:
        """MySQL 后端在各方法内 commit，此方法为空。"""
        return

    def _orm_to_entry(self, row) -> DocEntry:
        return DocEntry(
            id=row.id,
            kb_id=row.kb_id or "",
            override=row.override,
            filename=row.filename or "",
            file_type=row.file_type or "",
            file_size=row.file_size or 0,
            chunk_count=row.chunk_count or 0,
            status=row.status or "pending",
            error=row.error or "",
            stages=row.stages if row.stages else [],
            created_at=row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
        )

    def _kb_context(self, doc_id: str) -> tuple[str, dict | None]:
        """读取文档归属知识库 + 单文档覆盖参数（缺失时回退默认知识库）。"""
        from ..models.base import get_meta_session
        from ..models.utilities import DocEntry as DocModel
        from ..kb.migrate import default_kb_id

        session = get_meta_session()
        try:
            row = session.query(DocModel).filter(
                DocModel.id == doc_id, DocModel.tenant_id == self._tenant_id,
            ).first()
            kb = (row.kb_id if row and row.kb_id else default_kb_id(self._tenant_id))
            override = row.override if row else None
            return kb, override
        finally:
            session.close()

    def get_config(self, kb_id: str | None = None) -> dict:
        """读取知识库配置（kb_id 为空时用该租户默认知识库，兼容旧全局配置）。

        知识库行不存在时回退旧 doc_config 全局配置，再回退默认值。
        """
        from ..models.base import get_meta_session
        from ..models.kb import KnowledgeBase
        from ..models.utilities import DocConfig
        from ..kb.migrate import default_kb_id

        kb = kb_id or default_kb_id(self._tenant_id)
        defaults = {"strategy": "auto", "search_method": "vector",
                    "chunk_size": _DEFAULT_CHUNK_SIZE, "chunk_overlap": _DEFAULT_CHUNK_OVERLAP,
                    "top_k": _DEFAULT_TOP_K, "delimiter": ""}
        session = get_meta_session()
        try:
            row = session.query(KnowledgeBase).filter(
                KnowledgeBase.id == kb, KnowledgeBase.tenant_id == self._tenant_id,
            ).first()
            if row:
                return {
                    "strategy": row.strategy or defaults["strategy"],
                    "search_method": row.search_method or defaults["search_method"],
                    "chunk_size": row.chunk_size or defaults["chunk_size"],
                    "chunk_overlap": row.chunk_overlap or defaults["chunk_overlap"],
                    "top_k": row.top_k or defaults["top_k"],
                    "delimiter": row.delimiter or defaults["delimiter"],
                }
            # 回退旧全局配置（迁移前数据或异常场景）
            cfg_row = session.query(DocConfig).filter(
                DocConfig.tenant_id == self._tenant_id,
            ).first()
            if cfg_row:
                return {
                    "strategy": cfg_row.strategy or defaults["strategy"],
                    "search_method": cfg_row.search_method or defaults["search_method"],
                    "chunk_size": cfg_row.chunk_size or defaults["chunk_size"],
                    "chunk_overlap": cfg_row.chunk_overlap or defaults["chunk_overlap"],
                    "top_k": cfg_row.top_k or defaults["top_k"],
                    "delimiter": cfg_row.delimiter or defaults["delimiter"],
                }
            return defaults
        finally:
            session.close()

    def set_config(self, cfg: dict, kb_id: str | None = None) -> None:
        """写知识库配置（kb_id 为空时写默认知识库）。知识库缺失时自动补齐行。"""
        from ..models.base import get_meta_session
        from ..models.kb import KnowledgeBase
        from ..models.utilities import DocConfig
        from ..kb.migrate import default_kb_id

        kb = kb_id or default_kb_id(self._tenant_id)
        session = get_meta_session()
        try:
            row = session.query(KnowledgeBase).filter(
                KnowledgeBase.id == kb, KnowledgeBase.tenant_id == self._tenant_id,
            ).first()
            if row is None:
                row = KnowledgeBase(id=kb, tenant_id=self._tenant_id, name="默认知识库",
                                    strategy="auto", search_method="vector",
                                    chunk_size=_DEFAULT_CHUNK_SIZE, chunk_overlap=_DEFAULT_CHUNK_OVERLAP,
                                    top_k=_DEFAULT_TOP_K, delimiter="")
                session.add(row)
            row.strategy = cfg.get("strategy", row.strategy)
            row.search_method = cfg.get("search_method", row.search_method)
            row.chunk_size = cfg.get("chunk_size", row.chunk_size)
            row.chunk_overlap = cfg.get("chunk_overlap", row.chunk_overlap)
            row.top_k = cfg.get("top_k", row.top_k)
            row.delimiter = cfg.get("delimiter", row.delimiter)
            # 旧全局配置同步（保持兼容：旧 /docs/config 读接口仍能取到）
            cfg_row = session.query(DocConfig).filter(
                DocConfig.tenant_id == self._tenant_id,
            ).first()
            if cfg_row:
                cfg_row.strategy = row.strategy
                cfg_row.search_method = row.search_method
                cfg_row.chunk_size = row.chunk_size
                cfg_row.chunk_overlap = row.chunk_overlap
                cfg_row.top_k = row.top_k
                cfg_row.delimiter = row.delimiter
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    async def add(self, filename: str, content: str | bytes, preview_only: bool = False,
                  kb_id: str | None = None, override: dict | None = None) -> DocEntry:
        import time as _time
        from ..models.base import get_meta_session
        from ..models.utilities import DocEntry as DocModel
        from ..kb.migrate import default_kb_id

        file_type = _detect_type(filename)
        raw = content if isinstance(content, bytes) else content.encode("utf-8")
        if len(raw) > _MAX_FILE_SIZE:
            raise ValueError(f"文件过大（最大 5MB），当前 {len(raw)//1024//1024}MB")
        kb = kb_id or default_kb_id(self._tenant_id)

        # Check for existing doc with same filename in the SAME kb（跨知识库同名互不干扰）
        session = get_meta_session()
        try:
            existing = session.query(DocModel).filter(
                DocModel.tenant_id == self._tenant_id,
                DocModel.kb_id == kb,
                DocModel.filename == filename,
            ).first()
        finally:
            session.close()

        existing_id = existing.id if existing else None
        doc_id = existing_id or _hash_text(filename + _time.strftime("%Y%m%d%H%M%S"))

        # Save raw file
        ext = filename.rsplit(".", 1)[-1] if "." in filename else "txt"
        file_path = self._files_dir / f"{doc_id}.{ext}"
        file_path.write_bytes(raw)

        now = _time.strftime("%Y-%m-%d %H:%M")
        entry = DocEntry(id=doc_id, kb_id=kb, override=override,
                         filename=filename, file_type=file_type,
                         file_size=len(raw), chunk_count=0, status="pending",
                         created_at=now)

        # Persist to MySQL
        session = get_meta_session()
        try:
            if existing:
                existing.kb_id = kb
                existing.override = override
                existing.file_type = file_type
                existing.file_size = len(raw)
                existing.chunk_count = 0
                existing.status = "pending"
                existing.error = ""
                existing.stages = []
                existing.created_at = now
            else:
                row = DocModel(
                    id=doc_id, tenant_id=self._tenant_id, kb_id=kb, override=override,
                    filename=filename,
                    file_type=file_type, file_size=len(raw), chunk_count=0,
                    status="pending", created_at=now,
                )
                session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        if not preview_only:
            import asyncio
            asyncio.create_task(self._process(doc_id, filename, raw, existing_id))
            logger.info(f"📄 文档已接收: {filename}, 后台处理中")
        else:
            logger.info(f"📄 文档已保存(待确认): {filename}")

        return entry

    async def process(self, doc_id: str) -> DocEntry | None:
        from ..models.base import get_meta_session
        from ..models.utilities import DocEntry as DocModel

        session = get_meta_session()
        try:
            row = session.query(DocModel).filter(
                DocModel.id == doc_id,
                DocModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            entry = self._orm_to_entry(row)
        finally:
            session.close()

        ext = entry.filename.rsplit(".", 1)[-1] if "." in entry.filename else "txt"
        fp = self._files_dir / f"{doc_id}.{ext}"
        if not fp.exists():
            raise ValueError(f"原始文件不存在: {fp.name}")
        raw = fp.read_bytes()

        # Reset status
        session = get_meta_session()
        try:
            row2 = session.query(DocModel).filter(DocModel.id == doc_id).first()
            if row2:
                row2.stages = []
                row2.error = ""
                row2.status = "pending"
                session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        import asyncio
        asyncio.create_task(self._process(doc_id, entry.filename, raw, None))
        logger.info(f"📄 已启动处理: {entry.filename}")
        return entry

    async def _process(self, doc_id: str, filename: str, raw: bytes, existing_id: str | None):
        """后台处理（覆盖父类 — 元数据更新走 MySQL）。"""
        import time as _time
        from ..models.base import get_meta_session
        from ..models.utilities import DocEntry as DocModel

        def _set_status(status: str):
            session = get_meta_session()
            try:
                row = session.query(DocModel).filter(
                    DocModel.id == doc_id, DocModel.tenant_id == self._tenant_id,
                ).first()
                if row:
                    row.status = status
                    session.commit()
            except Exception:
                session.rollback()
            finally:
                session.close()

        def _update_stage(stage: str, elapsed_ms: float):
            session = get_meta_session()
            try:
                row = session.query(DocModel).filter(
                    DocModel.id == doc_id, DocModel.tenant_id == self._tenant_id,
                ).first()
                if row:
                    stages = list(row.stages) if row.stages else []
                    stages.append({"stage": stage, "elapsed_ms": round(elapsed_ms, 1),
                                   "at": _time.strftime("%H:%M:%S")})
                    row.stages = stages
                    session.commit()
            except Exception:
                session.rollback()
            finally:
                session.close()

        def _add_warning(msg: str):
            session = get_meta_session()
            try:
                row = session.query(DocModel).filter(
                    DocModel.id == doc_id, DocModel.tenant_id == self._tenant_id,
                ).first()
                if row:
                    stages = list(row.stages) if row.stages else []
                    stages.append({"stage": "warn", "elapsed_ms": 0,
                                   "at": _time.strftime("%H:%M:%S"), "msg": msg})
                    row.stages = stages
                    session.commit()
            except Exception:
                session.rollback()
            finally:
                session.close()

        _set_status("processing")
        file_size = len(raw)
        try:
            # 读取文档自身归属知识库 + 单文档覆盖参数（process 任务可能晚于上传，
            # 必须在处理时重新读取，不能依赖入参）
            _kb_id, _override = self._kb_context(doc_id)
            t0 = _time.perf_counter()
            text = _parse_content(filename, raw)
            _update_stage("parse", (_time.perf_counter() - t0) * 1000)

            if file_size > 102400 and len(text) < 200:
                _add_warning("文件较大但文字极少，可能是扫描件或图片型 PDF（需 OCR），也可能为加密文件")

            t1 = _time.perf_counter()
            cfg = self.get_config(_kb_id)
            if _override:
                for k in ("strategy", "chunk_size", "chunk_overlap", "delimiter"):
                    if _override.get(k) is not None:
                        cfg[k] = _override[k]
            file_type = _detect_type(filename)
            strategy = cfg.get("strategy", "auto") or "auto"
            chunks = _split_chunks(
                text, chunk_size=cfg.get("chunk_size", _DEFAULT_CHUNK_SIZE),
                overlap=cfg.get("chunk_overlap", _DEFAULT_CHUNK_OVERLAP),
                strategy=strategy, file_type=file_type,
                delimiter=cfg.get("delimiter", ""),
            )
            _update_stage("chunk", (_time.perf_counter() - t1) * 1000)

            if file_size > 102400 and len(chunks) <= 1:
                _add_warning("文件较大但仅产出 " + str(len(chunks)) + " 个分块，检查解析结果或尝试调整分块策略")

            if existing_id:
                try:
                    old_session = get_meta_session()
                    try:
                        old_row = old_session.query(DocModel).filter(
                            DocModel.id == existing_id,
                        ).first()
                        old_n = old_row.chunk_count if old_row and old_row.chunk_count > 0 else 999
                    finally:
                        old_session.close()
                    self._collection.delete(ids=[f"{existing_id}_{i}" for i in range(old_n)])
                except Exception:
                    pass

            if chunks:
                t2 = _time.perf_counter()
                embs = await self.provider.embed(chunks)
                ids = [f"{doc_id}_{i}" for i in range(len(chunks))]
                # metadata 带 kb_id + doc_id：检索时可溯源到具体文档
                self._collection.upsert(ids=ids, embeddings=embs, documents=chunks,
                                        metadatas=[{"kb_id": _kb_id, "doc_id": doc_id}] * len(chunks))
                _update_stage("embed", (_time.perf_counter() - t2) * 1000)

            session = get_meta_session()
            try:
                row = session.query(DocModel).filter(
                    DocModel.id == doc_id, DocModel.tenant_id == self._tenant_id,
                ).first()
                if row:
                    row.chunk_count = len(chunks)
                    row.status = "completed"
                    stages = list(row.stages) if row.stages else []
                    stages.append({"stage": "done", "elapsed_ms": round((_time.perf_counter() - t0) * 1000, 1),
                                   "at": _time.strftime("%H:%M:%S")})
                    row.stages = stages
                    session.commit()
            except Exception:
                session.rollback()
            finally:
                session.close()
            logger.info(f"📄 文档处理完成: {filename}, {len(chunks)} 块")
        except Exception as ex:
            error_msg = str(ex)[:300]
            logger.error(f"📄 文档处理失败: {filename}, {error_msg}")
            session = get_meta_session()
            try:
                row = session.query(DocModel).filter(
                    DocModel.id == doc_id, DocModel.tenant_id == self._tenant_id,
                ).first()
                if row:
                    row.status = "failed"
                    row.error = error_msg
                    stages = list(row.stages) if row.stages else []
                    stages.append({"stage": "error", "elapsed_ms": 0, "at": _time.strftime("%H:%M:%S")})
                    row.stages = stages
                    session.commit()
            except Exception:
                session.rollback()
            finally:
                session.close()

    def get(self, doc_id: str) -> DocEntry | None:
        from ..models.base import get_meta_session
        from ..models.utilities import DocEntry as DocModel

        session = get_meta_session()
        try:
            row = session.query(DocModel).filter(
                DocModel.id == doc_id,
                DocModel.tenant_id == self._tenant_id,
            ).first()
            return self._orm_to_entry(row) if row else None
        finally:
            session.close()

    def remove(self, doc_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.utilities import DocEntry as DocModel

        session = get_meta_session()
        try:
            row = session.query(DocModel).filter(
                DocModel.id == doc_id,
                DocModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            entry = self._orm_to_entry(row)
            session.delete(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        # Delete file
        ext = entry.filename.rsplit(".", 1)[-1] if "." in entry.filename else "txt"
        fp = self._files_dir / f"{doc_id}.{ext}"
        if fp.exists():
            fp.unlink()
        # Delete chroma vectors
        try:
            self._collection.delete(ids=[f"{doc_id}_{i}" for i in range(entry.chunk_count + 10)])
        except Exception:
            pass
        logger.info(f"📄 文档已删除: {entry.filename}")
        return True

    def list_all(self, kb_id: str | None = None) -> list[DocEntry]:
        from ..models.base import get_meta_session
        from ..models.utilities import DocEntry as DocModel

        session = get_meta_session()
        try:
            q = session.query(DocModel).filter(
                DocModel.tenant_id == self._tenant_id,
            )
            if kb_id:
                q = q.filter(DocModel.kb_id == kb_id)
            return [self._orm_to_entry(r) for r in q.all()]
        finally:
            session.close()

    async def delete_kb(self, kb_id: str) -> int:
        """级联删除知识库：文档行 + 原始文件 + Chroma 向量 + 知识库行。返回删除文档数。"""
        from ..models.base import get_meta_session
        from ..models.kb import KnowledgeBase

        docs = self.list_all(kb_id=kb_id)
        for e in docs:
            self.remove(e.id)
        session = get_meta_session()
        try:
            row = session.query(KnowledgeBase).filter(
                KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == self._tenant_id,
            ).first()
            if row:
                session.delete(row)
                session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
        logger.info(f"🗑️ 知识库已级联删除: {kb_id}, 文档 {len(docs)} 个")
        return len(docs)

    @staticmethod
    def preview_content(filename: str, raw: bytes) -> dict:
        """解析文件并返回预览数据（不保存，仅用于上传前预览）。"""
        import time as _time
        t0 = _time.perf_counter()
        try:
            text = _parse_content(filename, raw)
        except Exception as e:
            text = ""
            logger.warning(f"预览解析失败: {filename}, {e}")
        elapsed = round((_time.perf_counter() - t0) * 1000, 1)

        file_type = _detect_type(filename)
        is_table = file_type in ("csv", "xlsx", "xls")
        preview_text = text[:2000] if len(text) > 2000 else text
        lines = text.strip().split("\n") if text else []
        table_rows = [l for l in lines if " | " in l or l.startswith("## Sheet:")]

        warnings = []
        error = None

        # 检测1: 空文件/损坏文件
        if len(raw) <= 10:
            error = "文件内容为空或损坏（" + str(len(raw)) + " 字节），无法入库"
        elif len(raw) < 1024 and not text.strip():
            error = "文件过小且无有效文字内容，无法入库"
        elif not text or not text.strip():
            error = "文件解析后无文字内容，可能为图片型 PDF 或加密文件"

        if not error:
            # 检测2: 扫描件/OCR — PDF 文件大但文字密度极低（<5字/KB）
            if file_type == "pdf":
                char_per_kb = len(text) / max(len(raw) / 1024, 1)
                if len(raw) > 30720 and char_per_kb < 5:
                    warnings.append("检测到扫描件或图片型 PDF，文字密度极低（" + str(round(char_per_kb,1)) + "字/KB），建议 OCR 后重新上传")
            elif len(raw) > 102400 and len(text) < 200:
                warnings.append("文件较大但文字极少，可能为扫描件或加密文件")

            # 检测3: 编码异常
            text_sample = text[:500] if len(text) > 500 else text
            garbage_count = sum(1 for c in text_sample if ord(c) > 0xFFFF or (0xDC80 <= ord(c) <= 0xDCFF))
            if garbage_count > len(text_sample) * 0.1:
                warnings.append("文件编码异常，建议重新保存为 UTF-8 后上传")

            # 检测4: 表格结构损坏
            if is_table and len(table_rows) == 0 and len(lines) > 10:
                warnings.append("表格解析异常，未检测到有效行列结构，已按纯文本处理")

        # 构建表格预览（前 10 行）
        table_preview = None
        if is_table and table_rows:
            try:
                tp_lines = []
                for l in table_rows[:11]:  # 表头 + 10 行
                    if l.startswith("## Sheet:"):
                        tp_lines.append({"type": "header", "text": l.replace("## Sheet: ", "")})
                    else:
                        cells = [c.strip() for c in l.split(" | ")]
                        tp_lines.append({"type": "row", "cells": cells})
                table_preview = {"rows": tp_lines}
            except Exception:
                pass

        return {
            "filename": filename, "file_type": file_type,
            "file_size": len(raw), "char_count": len(text),
            "line_count": len(lines), "table_rows": len(table_rows),
            "preview_text": preview_text,
            "preview_type": "table" if is_table else "text",
            "is_table": is_table,
            "table_preview": table_preview,
            "parse_ms": elapsed,
            "warnings": warnings,
            "error": error,
        }

    def get_content(self, doc_id: str) -> str:
        """读取原始文件内容（供预览）。"""
        entry = self.get(doc_id)
        if not entry:
            return ""
        ext = entry.filename.rsplit(".", 1)[-1] if "." in entry.filename else "txt"
        fp = self._files_dir / f"{doc_id}.{ext}"
        if fp.exists():
            raw = fp.read_bytes()
            return _parse_content(entry.filename, raw)
        return ""

    async def update_chunk(self, doc_id: str, chunk_index: int, new_text: str) -> bool:
        """更新单个分块的内容并重新向量化（保留 kb_id metadata）。"""
        chunk_id = f"{doc_id}_{chunk_index}"
        try:
            emb = await self.provider.embed_single(new_text)
            kb, _ = self._kb_context(doc_id)
            self._collection.upsert(ids=[chunk_id], embeddings=[emb], documents=[new_text],
                                    metadatas=[{"kb_id": kb, "doc_id": doc_id}])
            logger.info(f"📄 分块已更新: {chunk_id}, {len(new_text)} 字符")
            return True
        except Exception as e:
            logger.warning(f"📄 分块更新失败: {chunk_id}, {e}")
            return False

    def get_chunks(self, doc_id: str) -> list[dict]:
        """返回文档的分块列表（含元数据：字符数、来源信息）。"""
        entry = self.get(doc_id)
        n = entry.chunk_count if entry and entry.chunk_count > 0 else 999
        try:
            results = self._collection.get(ids=[f"{doc_id}_{i}" for i in range(n)],
                                           include=["documents"])
            docs = results.get("documents") or []
            chunks = []
            for i, d in enumerate(docs):
                if not d:
                    continue
                meta = {}
                # 从文本第一行提取 Sheet/表格元信息
                first_line = d.split("\n")[0] if "\n" in d else d[:50]
                if first_line.startswith("## Sheet: "):
                    parts = first_line.split(" (")
                    meta["source"] = parts[0].replace("## Sheet: ", "")
                    meta["format"] = "table"
                elif first_line.startswith("Q: "):
                    meta["source"] = first_line[:50]
                    meta["format"] = "qa"
                else:
                    meta["source"] = f"chunk_{i}"
                    meta["format"] = "text"
                chunks.append({
                    "index": i, "char_count": len(d),
                    "text": d[:200] + ("..." if len(d) > 200 else ""),
                    "full": d, "meta": meta,
                })
            return chunks
        except Exception:
            return []

    # ── 检索 ──

    @staticmethod
    def _kb_where(kb_id: str | None) -> dict | None:
        """Chroma where 过滤条件（kb_id 为空返回 None = 不过滤全库）。"""
        return {"kb_id": kb_id} if kb_id else None

    def _doc_names(self, doc_ids: set) -> dict:
        """doc_id → 文件名 映射（一次查询，供检索结果溯源）。"""
        if not doc_ids:
            return {}
        from ..models.base import get_meta_session
        from ..models.utilities import DocEntry as DocModel

        session = get_meta_session()
        try:
            rows = session.query(DocModel.id, DocModel.filename).filter(
                DocModel.id.in_(list(doc_ids)), DocModel.tenant_id == self._tenant_id,
            ).all()
            return {r[0]: r[1] for r in rows}
        finally:
            session.close()

    @staticmethod
    def _chunk_attr(chunk_id: str) -> tuple[str, str | None]:
        """由 chunk id `{doc_id}_{i}` 解析出 (doc_id, chunk_index)。"""
        cid = str(chunk_id)
        doc_id, _, idx = cid.rpartition("_")
        return doc_id, (int(idx) if idx.isdigit() else None)

    def _get_bm25(self, all_docs: list[str]) -> _BM25:
        """获取 BM25 索引（缓存，文档数变化时自动重建）。"""
        n = len(all_docs)
        if self._bm25_cache is None or self._bm25_docs_snapshot != n:
            bm25 = _BM25()
            bm25.index(all_docs)
            self._bm25_cache = bm25
            self._bm25_docs_snapshot = n
        return self._bm25_cache

    async def retrieve(self, question: str, kb_id: str | None = None) -> str:
        """管线注入：精确匹配 + 向量 + BM25 + 邻块上下文（kb_id 为空 = 全库注入，保持现状）。

        注入文本带来源文件名（`-- 📄 业务文档 [文件名]: ...`），便于 LLM 引用来源。
        """
        if self._collection is None or self._collection.count() == 0:
            return ""
        try:
            cfg = self.get_config(kb_id)
            top_k = cfg.get("top_k", _DEFAULT_TOP_K)
            method = cfg.get("search_method", "vector")
            where = self._kb_where(kb_id)
            got = self._collection.get(include=["documents", "metadatas"], limit=9999, where=where)
            all_docs = got.get("documents") or []
            all_metas = got.get("metadatas") or []
            all_ids = got.get("ids") or []

            doc_ids = {str(cid).rsplit("_", 1)[0] for cid in all_ids if cid}
            names = self._doc_names(doc_ids)

            merged = []        # 命中的分块文本（按合并顺序）
            merged_ids = []    # 与 merged 平行：对应 chunk id

            def _push(doc: str, cid: str):
                if doc and doc not in merged:
                    merged.append(doc); merged_ids.append(cid)

            # 1. 精确子串匹配
            q = question.strip()
            if len(q) >= 3:
                q_flat = re.sub(r'\s+', '', q)
                for i, doc in enumerate(all_docs):
                    if q_flat in re.sub(r'\s+', '', doc):
                        _push(doc, all_ids[i] if i < len(all_ids) else "")

            # 2. 向量检索
            emb = await self.provider.embed_single(question)
            results = self._collection.query(query_embeddings=[emb],
                                             n_results=top_k * (3 if method == "hybrid" else 2),
                                             include=["documents"], where=where)
            vec_docs = results.get("documents", [[]])[0]
            vec_ids = results.get("ids", [[]])[0] or []
            for i, d in enumerate(vec_docs):
                _push(d, vec_ids[i] if i < len(vec_ids) else "")

            # 3. BM25 关键词（混合模式，缓存索引）
            if method == "hybrid":
                bm25 = self._get_bm25(all_docs)
                for idx, _ in bm25.search(question, top_k):
                    _push(all_docs[idx], all_ids[idx] if idx < len(all_ids) else "")

            # 拼 prompt + 邻块上下文
            lines = []
            ctx_seen = set()
            for doc, cid in zip(merged[:top_k], merged_ids[:top_k]):
                if not doc: continue
                ctx_seen.add(doc)
                doc_id, _ = self._chunk_attr(cid)
                name = names.get(doc_id, doc_id) or "?"
                lines.append(f"-- 📄 业务文档 [{name}]: {doc[:300]}")
                try:
                    idx = all_docs.index(doc) if doc in all_docs else -1
                    if idx > 0 and all_docs[idx-1] not in ctx_seen:
                        lines.append(f"-- 📄 (上文): {all_docs[idx-1][:150]}")
                        ctx_seen.add(all_docs[idx-1])
                    if idx >= 0 and idx + 1 < len(all_docs) and all_docs[idx+1] not in ctx_seen:
                        lines.append(f"-- 📄 (下文): {all_docs[idx+1][:150]}")
                        ctx_seen.add(all_docs[idx+1])
                except ValueError:
                    pass
            return "\n".join(lines) if lines else ""
        except Exception as e:
            logger.warning(f"文档检索失败: {e}")
            return ""

    async def test_retrieve(self, question: str, rerank: bool = False,
                            kb_id: str | None = None, top_k: int | None = None) -> list[dict]:
        """检索测试：向量 + BM25 混合 + 精确子串匹配（按 kb 过滤，top_k 可临时覆盖调试）。

        每条结果带 doc_id / doc_name（来源文档）/ chunk_index（分块序号），供前端溯源。
        """
        try:
            cfg = self.get_config(kb_id)
            tpk = top_k or cfg.get("top_k", _DEFAULT_TOP_K)
            method = cfg.get("search_method", "vector")
            where = self._kb_where(kb_id)
            got = self._collection.get(include=["documents", "metadatas"], limit=9999, where=where)
            all_docs = got.get("documents") or []
            all_metas = got.get("metadatas") or []
            all_ids = got.get("ids") or []

            doc_ids = {str(cid).rsplit("_", 1)[0] for cid in all_ids if cid}
            names = self._doc_names(doc_ids)

            def _item(doc: str, score: float, source: str, cid: str) -> dict:
                doc_id, chunk_index = self._chunk_attr(cid)
                return {
                    "text": doc[:300], "score": score, "source": source,
                    "doc_id": doc_id, "doc_name": names.get(doc_id, doc_id),
                    "chunk_index": chunk_index,
                }

            items = []

            # 1. 精确子串匹配：忽略空白和换行，原文片段直接命中
            q = question.strip()
            if len(q) >= 3:
                q_flat = re.sub(r'\s+', '', q)
                for i, doc in enumerate(all_docs):
                    doc_flat = re.sub(r'\s+', '', doc)
                    if q_flat in doc_flat:
                        # 命中位置越靠前分数越高
                        pos = doc.index(q)
                        score = round(0.95 - pos / max(len(doc), 1) * 0.3, 3)
                        items.append(_item(doc, score, "exact", all_ids[i] if i < len(all_ids) else ""))

            # 2. 向量检索
            if method in ("vector", "hybrid"):
                emb = await self.provider.embed_single(question)
                results = self._collection.query(query_embeddings=[emb], n_results=tpk * (3 if method == "hybrid" else 2),
                                                 include=["documents", "distances"], where=where)
                vec_docs = results.get("documents", [[]])[0]
                vec_ids = results.get("ids", [[]])[0] or []
                vec_scores = results.get("distances", [[]])[0] or [1] * len(vec_docs)
                seen = {it["text"] for it in items}
                for i, doc in enumerate(vec_docs):
                    if doc and doc not in seen:
                        s = round(1 - vec_scores[i], 3) if i < len(vec_scores) else 0
                        items.append(_item(doc, s, "vector", vec_ids[i] if i < len(vec_ids) else ""))
                        seen.add(doc)

            # 3. 关键词检索（BM25，缓存索引）
            if method == "hybrid":
                bm25 = self._get_bm25(all_docs)
                bm_results = bm25.search(question, tpk)
                seen = {it["text"] for it in items}
                for idx, score in bm_results:
                    doc = all_docs[idx]
                    if doc and doc not in seen:
                        items.append(_item(doc, round(score * 0.5, 3), "bm25", all_ids[idx] if idx < len(all_ids) else ""))
                        seen.add(doc)

            items.sort(key=lambda x: -x["score"])
            result = items[:tpk]

            if rerank:
                result.insert(0, {"text": f"检索模式: {method} | 共 {len(all_docs)} 块 | 命中 {len(items)} 条", "score": 1.0, "source": "info"})
            return result
        except Exception as e:
            logger.warning(f"检索测试失败: {e}")
            return [{"error": str(e)}]


# ── 全局单例（用于 API 路由，不带 provider） ──

_stores: dict[str, DocStore] = {}
_lock = threading.Lock()


def get_doc_store(tenant_id: str = "default") -> DocStore:
    with _lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = DocStore(tenant_id=tenant_id)
        return _stores[tenant_id]

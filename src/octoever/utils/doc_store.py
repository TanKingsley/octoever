"""
业务文档存储 —— 三层分离：文件系统(原始文件) + JSON(元数据) + ChromaDB(向量)。

上传: 保存原始文件 → 解析文本 → 分块 → Embedding → ChromaDB
查询: 问题 → Embedding → ChromaDB top-K → 注入 Prompt
删除: 清理三处
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ..chroma import get_chroma_client
from ..config import settings
from ..embedding import EmbeddingProvider, create_embedding_provider

logger = logging.getLogger(__name__)

# ── RapidOCR 单例 ──

_ocr_engine = None
_ocr_failed = False
_ocr_lock = threading.Lock()


def _get_ocr():
    """懒加载 RapidOCR 引擎（线程安全单例）。"""
    global _ocr_engine, _ocr_failed
    if _ocr_engine is not None:
        return _ocr_engine
    if _ocr_failed:
        return None
    with _ocr_lock:
        if _ocr_engine is not None:
            return _ocr_engine
        if _ocr_failed:
            return None
        try:
            from rapidocr_onnxruntime import RapidOCR
            _ocr_engine = RapidOCR()
            logger.info("✅ RapidOCR 引擎初始化成功")
        except Exception as e:
            logger.warning(f"⚠️ RapidOCR 不可用: {e}")
            _ocr_failed = True
    return _ocr_engine

# ── BM25 关键词检索 ──

def _tokenize(text: str) -> list[str]:
    """简单中文+英文分词。"""
    import re
    # 中文按字符拆分，英文按空格
    tokens = []
    for part in re.split(r'[^一-鿿\w]+', text.lower()):
        if not part:
            continue
        if re.search(r'[一-鿿]', part):
            # 中文：逐字符
            tokens.extend(list(part))
        else:
            # 英文：按单词
            tokens.extend(part.split())
    return tokens


class _BM25:
    """BM25 关键词检索器（零依赖）。"""

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self._docs: list[list[str]] = []
        self._avgdl: float = 0
        self._df: dict[str, int] = {}  # document frequency
        self._idf: dict[str, float] = {}

    def index(self, documents: list[str]) -> None:
        """构建索引。"""
        self._docs = [_tokenize(d) for d in documents]
        if not self._docs:
            return
        self._avgdl = sum(len(d) for d in self._docs) / len(self._docs)
        self._df = {}
        for doc in self._docs:
            for token in set(doc):
                self._df[token] = self._df.get(token, 0) + 1
        N = len(self._docs)
        self._idf = {t: max(0, (N - df + 0.5) / (df + 0.5)) for t, df in self._df.items()}

    def search(self, query: str, top_k: int = 3) -> list[tuple[int, float]]:
        """检索，返回 (doc_index, score) 列表。"""
        if not self._docs:
            return []
        q_tokens = _tokenize(query)
        scores: list[tuple[int, float]] = []
        for i, doc in enumerate(self._docs):
            doc_len = len(doc)
            score = 0.0
            for token in q_tokens:
                if token not in self._df:
                    continue
                tf = doc.count(token)
                idf = self._idf.get(token, 0)
                score += idf * (tf * (self.k1 + 1)) / (tf + self.k1 * (1 - self.b + self.b * doc_len / self._avgdl))
            if score > 0:
                scores.append((i, score))
        scores.sort(key=lambda x: -x[1])
        return scores[:top_k]


_DEFAULT_CHUNK_SIZE = 500
_DEFAULT_CHUNK_OVERLAP = 50
_DEFAULT_TOP_K = 3
_MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB

# 文件类型 → 默认分块策略
_FILE_TYPE_STRATEGY = {
    "csv": "row", "xlsx": "row", "xls": "row",
    "pdf": "recursive", "docx": "recursive", "doc": "recursive",
    "md": "recursive", "txt": "recursive",
    "jpg": "ocr", "jpeg": "ocr", "png": "ocr", "bmp": "ocr", "tiff": "ocr", "tif": "ocr",
}


@dataclass
class DocEntry:
    id: str = ""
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


class DocStore:
    """文档存储：文件系统 + JSON + ChromaDB。"""

    COLLECTION_NAME = "business_docs"

    def __init__(self, tenant_id: str = "default", provider: EmbeddingProvider | None = None):
        self._tenant_id = tenant_id
        self._base = Path(settings.project_root) / "data" / tenant_id
        self._meta_path = self._base / "docs.json"
        self._files_dir = self._base / "docs"
        self._files_dir.mkdir(parents=True, exist_ok=True)
        self._config_path = self._base / "doc_config.json"

        self._lock = threading.Lock()
        self._entries: dict[str, DocEntry] = {}
        self._loaded = False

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

    # ── 配置 ──

    def get_config(self) -> dict:
        if self._config_path.exists():
            try:
                return json.loads(self._config_path.read_text())
            except Exception:
                pass
        return {"strategy": "auto", "search_method": "vector", "chunk_size": _DEFAULT_CHUNK_SIZE, "chunk_overlap": _DEFAULT_CHUNK_OVERLAP, "top_k": _DEFAULT_TOP_K, "delimiter": ""}

    def set_config(self, cfg: dict) -> None:
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        self._config_path.write_text(json.dumps(cfg, ensure_ascii=False))

    # ── 元数据 ──

    def _ensure_loaded(self) -> None:
        if self._loaded: return
        with self._lock:
            if self._loaded: return
            if self._meta_path.exists():
                try:
                    self._entries = {e["id"]: DocEntry(**e) for e in json.loads(self._meta_path.read_text())}
                except Exception:
                    self._entries = {}
            self._loaded = True

    def _save_meta(self) -> None:
        data = [{"id": e.id, "filename": e.filename, "file_type": e.file_type,
                 "file_size": e.file_size, "chunk_count": e.chunk_count,
                 "status": e.status, "error": e.error, "stages": e.stages,
                 "created_at": e.created_at}
                for e in self._entries.values()]
        from .atomic_write import atomic_write_json
        atomic_write_json(self._meta_path, data)

    # ── CRUD ──

    async def add(self, filename: str, content: str | bytes, preview_only: bool = False) -> DocEntry:
        """上传文档：保存 → 返回 → 可选后台异步处理。

        preview_only=True 时仅保存不处理，需后续调用 process() 触发处理。
        """
        import time as _time
        self._ensure_loaded()

        file_type = _detect_type(filename)
        raw = content if isinstance(content, bytes) else content.encode("utf-8")
        if len(raw) > _MAX_FILE_SIZE:
            raise ValueError(f"文件过大（最大 5MB），当前 {len(raw)//1024//1024}MB")

        # 去重：同名覆盖
        existing_id = None
        for eid, e in self._entries.items():
            if e.filename == filename:
                existing_id = eid
                break
        doc_id = existing_id or _hash_text(filename + _time.strftime("%Y%m%d%H%M%S"))

        # 保存原始文件
        ext = filename.rsplit(".", 1)[-1] if "." in filename else "txt"
        file_path = self._files_dir / f"{doc_id}.{ext}"
        file_path.write_bytes(raw)

        # 创建条目
        entry = DocEntry(id=doc_id, filename=filename, file_type=file_type,
                         file_size=len(raw), chunk_count=0, status="pending",
                         created_at=_time.strftime("%Y-%m-%d %H:%M"))
        with self._lock:
            self._entries[doc_id] = entry
            self._save_meta()

        if not preview_only:
            # 后台异步处理
            import asyncio
            asyncio.create_task(self._process(doc_id, filename, raw, existing_id))
            logger.info(f"📄 文档已接收: {filename}, 后台处理中")
        else:
            logger.info(f"📄 文档已保存(待确认): {filename}")

        return entry

    async def process(self, doc_id: str) -> DocEntry | None:
        """对已保存的待处理文档启动后台处理。"""
        self._ensure_loaded()
        entry = self._entries.get(doc_id)
        if not entry:
            return None
        ext = entry.filename.rsplit(".", 1)[-1] if "." in entry.filename else "txt"
        fp = self._files_dir / f"{doc_id}.{ext}"
        if not fp.exists():
            raise ValueError(f"原始文件不存在: {fp.name}")
        raw = fp.read_bytes()
        # 清除旧状态
        with self._lock:
            entry.stages = []
            entry.error = ""
            entry.status = "pending"
            self._save_meta()
        import asyncio
        asyncio.create_task(self._process(doc_id, entry.filename, raw, None))
        logger.info(f"📄 已启动处理: {entry.filename}")
        return entry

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

    async def _process(self, doc_id: str, filename: str, raw: bytes, existing_id: str | None):
        """后台处理：解析 → 分块 → 向量化，每阶段记录耗时。"""
        import time as _time

        # 标记处理开始
        try:
            self._ensure_loaded()
            with self._lock:
                e = self._entries.get(doc_id)
                if e:
                    e.status = "processing"
                    self._save_meta()
        except Exception:
            pass

        def _update_stage(stage: str, elapsed_ms: float):
            """更新当前处理阶段到元数据（前端实时轮询可见）。"""
            try:
                self._ensure_loaded()
                with self._lock:
                    e = self._entries.get(doc_id)
                    if e:
                        e.stages.append({"stage": stage, "elapsed_ms": round(elapsed_ms, 1), "at": _time.strftime("%H:%M:%S")})
                        self._save_meta()
            except Exception:
                pass

        def _add_warning(msg: str):
            try:
                self._ensure_loaded()
                with self._lock:
                    e = self._entries.get(doc_id)
                    if e:
                        e.stages.append({"stage": "warn", "elapsed_ms": 0, "at": _time.strftime("%H:%M:%S"), "msg": msg})
                        self._save_meta()
            except Exception:
                pass

        file_size = len(raw)
        stages = []
        try:
            # 解析
            t0 = _time.perf_counter()
            text = _parse_content(filename, raw)
            _update_stage("parse", (_time.perf_counter() - t0) * 1000)

            # 解析异常检测：文件>100KB 但提取文字<200字符 → 可能是扫描件
            if file_size > 102400 and len(text) < 200:
                _add_warning("文件较大但文字极少，可能是扫描件或图片型 PDF（需 OCR），也可能为加密文件")

            # 分块
            t1 = _time.perf_counter()
            cfg = self.get_config()
            file_type = _detect_type(filename)
            strategy = cfg.get("strategy", "auto") or "auto"
            chunks = _split_chunks(
                text, chunk_size=cfg.get("chunk_size", _DEFAULT_CHUNK_SIZE),
                overlap=cfg.get("chunk_overlap", _DEFAULT_CHUNK_OVERLAP),
                strategy=strategy, file_type=file_type,
                delimiter=cfg.get("delimiter", ""),
            )
            _update_stage("chunk", (_time.perf_counter() - t1) * 1000)

            # 分块异常：文件>100KB 但只产生 1 块 → 可能解析/分块配置有问题
            if file_size > 102400 and len(chunks) <= 1:
                _add_warning("文件较大但仅产出 " + str(len(chunks)) + " 个分块，检查解析结果或尝试调整分块策略（如减小块大小、切换分隔符）")

            # 清理旧向量
            if existing_id:
                try:
                    old = self._entries.get(existing_id)
                    old_n = old.chunk_count if old and old.chunk_count > 0 else 999
                    self._collection.delete(ids=[f"{existing_id}_{i}" for i in range(old_n)])
                except Exception:
                    pass

            # 向量化
            if chunks:
                t2 = _time.perf_counter()
                embs = await self.provider.embed(chunks)
                ids = [f"{doc_id}_{i}" for i in range(len(chunks))]
                self._collection.upsert(ids=ids, embeddings=embs, documents=chunks)
                _update_stage("embed", (_time.perf_counter() - t2) * 1000)

            # 完成
            self._ensure_loaded()
            with self._lock:
                e = self._entries.get(doc_id)
                if e:
                    e.chunk_count = len(chunks)
                    e.status = "completed"
                    e.stages.append({"stage": "done", "elapsed_ms": round((_time.perf_counter() - t0) * 1000, 1), "at": _time.strftime("%H:%M:%S")})
                    self._save_meta()
            logger.info(f"📄 文档处理完成: {filename}, {len(chunks)} 块")
        except Exception as ex:
            error_msg = str(ex)[:300]
            logger.error(f"📄 文档处理失败: {filename}, {error_msg}")
            self._ensure_loaded()
            with self._lock:
                e = self._entries.get(doc_id)
                if e:
                    e.status = "failed"
                    e.error = error_msg
                    e.stages.append({"stage": "error", "elapsed_ms": 0, "at": _time.strftime("%H:%M:%S")})
                    self._save_meta()

    def get(self, doc_id: str) -> DocEntry | None:
        self._ensure_loaded()
        return self._entries.get(doc_id)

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
        """更新单个分块的内容并重新向量化。"""
        chunk_id = f"{doc_id}_{chunk_index}"
        try:
            emb = await self.provider.embed_single(new_text)
            self._collection.upsert(ids=[chunk_id], embeddings=[emb], documents=[new_text])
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

    def remove(self, doc_id: str) -> bool:
        self._ensure_loaded()
        if doc_id not in self._entries:
            return False
        entry = self._entries[doc_id]
        # 删文件
        ext = entry.filename.rsplit(".", 1)[-1] if "." in entry.filename else "txt"
        fp = self._files_dir / f"{doc_id}.{ext}"
        if fp.exists():
            fp.unlink()
        # 删向量
        try:
            self._collection.delete(ids=[f"{doc_id}_{i}" for i in range(entry.chunk_count + 10)])
        except Exception:
            pass
        # 删元数据
        with self._lock:
            del self._entries[doc_id]
            self._save_meta()
        logger.info(f"📄 文档已删除: {entry.filename}")
        return True

    def list_all(self) -> list[DocEntry]:
        self._ensure_loaded()
        return list(self._entries.values())

    # ── 检索 ──

    def _get_bm25(self, all_docs: list[str]) -> _BM25:
        """获取 BM25 索引（缓存，文档数变化时自动重建）。"""
        n = len(all_docs)
        if self._bm25_cache is None or self._bm25_docs_snapshot != n:
            bm25 = _BM25()
            bm25.index(all_docs)
            self._bm25_cache = bm25
            self._bm25_docs_snapshot = n
        return self._bm25_cache

    async def retrieve(self, question: str) -> str:
        """管线注入：精确匹配 + 向量 + BM25 + 邻块上下文。"""
        if self._collection.count() == 0:
            return ""
        try:
            cfg = self.get_config()
            top_k = cfg.get("top_k", _DEFAULT_TOP_K)
            method = cfg.get("search_method", "vector")
            all_docs = self._collection.get(include=["documents"], limit=9999).get("documents") or []

            merged = []

            # 1. 精确子串匹配
            q = question.strip()
            if len(q) >= 3:
                q_flat = re.sub(r'\s+', '', q)
                for doc in all_docs:
                    if q_flat in re.sub(r'\s+', '', doc):
                        merged.append(doc)

            # 2. 向量检索
            emb = await self.provider.embed_single(question)
            results = self._collection.query(query_embeddings=[emb],
                                             n_results=top_k * (3 if method == "hybrid" else 2),
                                             include=["documents"])
            vec_docs = results.get("documents", [[]])[0]
            seen = set(merged)
            for d in vec_docs:
                if d and d not in seen:
                    merged.append(d); seen.add(d)

            # 3. BM25 关键词（混合模式，缓存索引）
            if method == "hybrid":
                bm25 = self._get_bm25(all_docs)
                for idx, _ in bm25.search(question, top_k):
                    d = all_docs[idx]
                    if d and d not in seen:
                        merged.append(d); seen.add(d)

            # 拼 prompt + 邻块上下文
            lines = []
            ctx_seen = set()
            for doc in merged[:top_k]:
                if not doc: continue
                ctx_seen.add(doc)
                lines.append(f"-- 📄 业务文档: {doc[:300]}")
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

    async def test_retrieve(self, question: str, rerank: bool = False) -> list[dict]:
        """检索测试：向量 + BM25 混合 + 精确子串匹配。"""
        try:
            cfg = self.get_config()
            top_k = cfg.get("top_k", _DEFAULT_TOP_K)
            method = cfg.get("search_method", "vector")
            all_docs = self._collection.get(include=["documents"], limit=9999).get("documents") or []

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
                        items.append({"text": doc[:300], "score": score, "source": "exact"})

            # 2. 向量检索
            if method in ("vector", "hybrid"):
                emb = await self.provider.embed_single(question)
                results = self._collection.query(query_embeddings=[emb], n_results=top_k * (3 if method == "hybrid" else 2),
                                                 include=["documents", "distances"])
                vec_docs = results.get("documents", [[]])[0]
                vec_scores = results.get("distances", [[]])[0] or [1] * len(vec_docs)
                seen = {it["text"] for it in items}
                for i, doc in enumerate(vec_docs):
                    if doc and doc not in seen:
                        s = round(1 - vec_scores[i], 3) if i < len(vec_scores) else 0
                        items.append({"text": doc[:300], "score": s, "source": "vector"})
                        seen.add(doc)

            # 3. 关键词检索（BM25，缓存索引）
            if method == "hybrid":
                bm25 = self._get_bm25(all_docs)
                bm_results = bm25.search(question, top_k)
                seen = {it["text"] for it in items}
                for idx, score in bm_results:
                    doc = all_docs[idx]
                    if doc and doc not in seen:
                        items.append({"text": doc[:300], "score": round(score * 0.5, 3), "source": "bm25"})
                        seen.add(doc)

            items.sort(key=lambda x: -x["score"])
            result = items[:top_k]

            if rerank:
                result.insert(0, {"text": f"检索模式: {method} | 共 {len(all_docs)} 块 | 命中 {len(items)} 条", "score": 1.0, "source": "info"})
            return result
        except Exception as e:
            logger.warning(f"检索测试失败: {e}")
            return [{"error": str(e)}]


# ── 全局单例（用于 API 路由，不带 provider） ──

_store: DocStore | None = None
_lock = threading.Lock()


def get_doc_store() -> DocStore:
    global _store
    if _store is None:
        with _lock:
            if _store is None:
                _store = DocStore()
    return _store


# ── 解析器 ──

def _parse_content(filename: str, raw: bytes) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in ("md", "txt", ""):
        return raw.decode("utf-8", errors="replace")
    elif ext == "csv":
        return _parse_csv(raw.decode("utf-8", errors="replace"))
    elif ext in ("xlsx", "xls"):
        return _parse_xlsx(raw)
    elif ext == "pdf":
        return _parse_pdf(raw)
    elif ext == "docx":
        return _parse_docx(raw)
    elif ext in ("jpg", "jpeg", "png", "bmp", "tiff", "tif"):
        return _parse_image(raw)
    return raw.decode("utf-8", errors="replace")


def _split_chunks(text: str, chunk_size: int = _DEFAULT_CHUNK_SIZE,
                  overlap: int = _DEFAULT_CHUNK_OVERLAP, strategy: str = "auto",
                  file_type: str = "", delimiter: str = "") -> list[str]:
    # 自动选择：根据文件类型选最佳策略
    if strategy == "auto":
        strategy = _FILE_TYPE_STRATEGY.get(file_type, "recursive")

    # 表格类：每行一个 chunk，带表头上下文
    if strategy == "row":
        lines = text.strip().split("\n")
        chunks = []
        headers = ""
        for line in lines:
            line = line.strip()
            if not line: continue
            if line.startswith("Q: "):
                chunks.append(line)
            elif line.startswith("A: "):
                if chunks:
                    chunks[-1] = chunks[-1] + "\n" + line
            elif line.startswith("## Sheet:"):
                headers = line
            elif " | " in line:
                if headers and not chunks:
                    chunks.append(headers + "\n" + line)
                else:
                    chunks.append(line)
            else:
                chunks.append(line)
        return chunks or [text[:chunk_size]]

    # 自定义分隔符：对用户输入的符号做智能处理
    if strategy == "delimiter" and delimiter:
        # 预设快捷名 → 实际正则
        pat = _resolve_delimiter(delimiter)
        parts = re.split(pat, text)
        chunks = [p.strip() for p in parts if p.strip() and len(p.strip()) >= 2]
        if chunks:
            logger.info(f"分隔符分块: pattern={delimiter}, 产生 {len(chunks)} 块")
            return chunks
        # 分隔符切不出有效块 → 降级为 recursive
        logger.info(f"分隔符分块无结果，降级为 recursive")

    # Recursive / Fixed / delimiter-fallback → 统一走语义分块
    return _smart_split(text, chunk_size, overlap)


def _smart_split(text: str, chunk_size: int, overlap: int = 0,min_ratio: float = 0.25) -> list[str]:

    min_chunk_size = int(chunk_size * min_ratio)
    """先分句再拼块，保证语义完整。"""
    # 参数校验
    if chunk_size <= 0 or overlap < 0:
        raise ValueError("chunk_size必须大于0，overlap不能为负数")
    if overlap >= chunk_size:
        raise ValueError("overlap 不能大于等于 chunk_size")
    if min_chunk_size >= chunk_size:
        raise ValueError("min_chunk_size 必须小于 chunk_size")

    text = text.strip()
    if not text:
        return []

    # 1. 基础分句：仅句末标点，通用文本，不包含笔录特殊标记
    sep_sentence = r"([。！？；.!?;])"
    raw_segments = re.split(sep_sentence, text)

    # 组装完整句子（文字+标点成对）
    sentence_list = []
    buf = ""
    for seg in raw_segments:
        buf += seg
        if re.fullmatch(sep_sentence, seg):
            sentence_list.append(buf)
            buf = ""
    # 末尾剩余无标点片段
    if buf.strip():
        sentence_list.append(buf)

    # 2. 处理超长句子：单句超过chunk_size，按逗号、顿号细分，杜绝超长块
    fine_sentences = []
    sub_split_pattern = r"([，、,])"
    for sent in sentence_list:
        if len(sent) <= chunk_size:
            fine_sentences.append(sent)
            continue
        # 超长句子二次切分
        sub_parts = re.split(sub_split_pattern, sent)
        sub_buf = ""
        for part in sub_parts:
            sub_buf += part
            if re.fullmatch(sub_split_pattern, part):
                fine_sentences.append(sub_buf)
                sub_buf = ""
        if sub_buf:
            fine_sentences.append(sub_buf)
    sentence_list = fine_sentences
    total_sents = len(sentence_list)

    chunks = []
    curr_start = 0

    while curr_start < total_sents:
        accumulate_len = 0
        end_idx = curr_start

        # 累加句子，不超过chunk_size
        while end_idx < total_sents and accumulate_len + len(sentence_list[end_idx]) <= chunk_size:
            accumulate_len += len(sentence_list[end_idx])
            end_idx += 1

        # 兜底：单个细分片段仍超限（极端长无标点短句）
        if end_idx == curr_start:
            end_idx += 1

        # 拼接当前候选块
        block_text = "".join(sentence_list[curr_start:end_idx])

        # 3. 碎片合并：长度不足最小阈值，继续向后拼接消除小块
        while len(block_text) < min_chunk_size and end_idx < total_sents:
            block_text += sentence_list[end_idx]
            end_idx += 1

        chunks.append(block_text)

        # 计算重叠区域，得到下一块起始位置
        block_total_len = len(block_text)
        cut_pos = max(0, block_total_len - overlap)
        walk_len = 0
        next_start = curr_start

        for i in range(curr_start, end_idx):
            sent_len = len(sentence_list[i])
            if walk_len >= cut_pos:
                break
            walk_len += sent_len
            next_start = i + 1

        # 防死循环：至少前进1句
        if next_start == curr_start:
            next_start += 1
        curr_start = next_start

    return chunks


def _resolve_delimiter(delimiter: str) -> str:
    """将用户输入的快捷名或符号转为正则表达式。"""
    import re as _re
    # 预设快捷名
    presets = {
        "\\n": r'\n', "\\n\\n": r'\n\s*\n', "\\t": r'\t',
    }
    if delimiter in presets:
        return presets[delimiter]
    # 如果看起来是正则（含反斜杠或括号等），直接使用
    if _re.search(r'[\\\[\](){}.*+?^$|]', delimiter):
        return delimiter
    # 普通字面符号：转义后作为分隔符（如 + → \+）
    escaped = _re.escape(delimiter)
    # 中文标点常见场景：分隔符前后可能有空格
    if _re.search(r'[；;，,。、]', delimiter):
        return _re.escape(delimiter) + r'\s*'
    return escaped


def _hash_text(text: str) -> str:
    return hashlib.md5(text[:500].strip().encode()).hexdigest()[:12]


def _parse_image(data: bytes) -> str:
    """用 RapidOCR 识别图片文字。"""
    ocr = _get_ocr()
    if ocr is None:
        raise RuntimeError("图片 OCR 不可用：pip install rapidocr-onnxruntime")

    from pathlib import Path as _Path
    import tempfile

    # RapidOCR 支持传 bytes 和文件路径
    try:
        result, _ = ocr(data)
    except Exception:
        # 部分图片格式可能需要写文件
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp.write(data)
            tmp.flush()
            result, _ = ocr(tmp.name)
        _Path(tmp.name).unlink(missing_ok=True)

    if not result:
        raise RuntimeError("图片未识别到文字")
    texts = [item[1] for item in result if item[1]]
    if not texts:
        raise RuntimeError("图片未识别到文字")
    logger.info(f"图片 OCR 完成: {len(texts)} 行文字, {sum(len(t) for t in texts)} 字符")
    return "\n".join(texts)


def _parse_csv(text: str) -> str:
    lines = text.strip().split("\n")
    return "\n".join(lines[:51]) if len(lines) > 1 else text


def _parse_xlsx(data: bytes) -> str:
    try:
        from io import BytesIO
        import openpyxl
        wb = openpyxl.load_workbook(BytesIO(data), read_only=True)
        parts = []
        for name in wb.sheetnames:
            ws = wb[name]
            rows = list(ws.iter_rows(values_only=True))
            if not rows:
                parts.append(f"## Sheet: {name} (空 — 已跳过)")
                continue
            headers = [str(h).strip().lower() if h else "" for h in rows[0]]
            q_col = next((i for i, h in enumerate(headers) if h in ("q", "question", "问题")), None)
            a_col = next((i for i, h in enumerate(headers) if h in ("a", "answer", "sql", "答案")), None)
            if q_col is not None and a_col is not None:
                parts.append(f"## Sheet: {name} (Q&A 格式, {len(rows)-1} 对)")
                for row in rows[1:301]:
                    q = str(row[q_col] or "").strip()
                    a = str(row[a_col] or "").strip()
                    if q and a:
                        parts.append(f"Q: {q}\nA: {a}")
            else:
                parts.append(f"## Sheet: {name} ({len(rows)} 行)")
                for row in rows[:51]:
                    parts.append(" | ".join(str(v or "") for v in row))
        return "\n".join(parts) if parts else "[XLSX 为空]"
    except Exception as e:
        return f"[XLSX 解析失败: {e}]"


def _parse_pdf(data: bytes) -> str:
    from io import BytesIO

    # 策略：PyMuPDF → pypdf → 报错，每层失败自动降级
    def _try_pymupdf(buf: bytes) -> str:
        import pymupdf
        doc = pymupdf.open(stream=buf, filetype="pdf")
        # 如果文档已加密，尝试空密码认证
        if doc.is_encrypted:
            try:
                doc.authenticate("")
                logger.info("PDF 已用空密码解密")
            except Exception:
                pass  # 密码不对也无妨，试试能否提取文字
        texts = []
        page_count = doc.page_count
        limit = min(page_count, 50)
        for page in doc[:limit]:
            t = page.get_text()
            if t and t.strip():
                texts.append(t.strip())
        doc.close()
        if not texts:
            raise RuntimeError("PDF 无文字内容，可能是扫描件或纯图片 PDF")
        logger.info(f"PDF 解析完成(PyMuPDF): {page_count} 页, {len(texts)} 页有文字, {sum(len(t) for t in texts)} 字符")
        return "\n\n".join(texts)

    def _try_pypdf(buf: bytes) -> str:
        import pypdf
        reader = pypdf.PdfReader(BytesIO(buf))
        limit = min(len(reader.pages), 500)
        texts = [p.extract_text() for p in reader.pages[:limit] if p.extract_text()]
        if not texts:
            raise RuntimeError("PDF 无文字内容，可能是扫描件或纯图片 PDF")
        logger.info(f"PDF 解析完成(pypdf): {len(texts)} 页, {sum(len(t) for t in texts)} 字符")
        return "\n\n".join(texts)

    # 逐一尝试
    for name, fn in [("PyMuPDF", _try_pymupdf), ("pypdf", _try_pypdf)]:
        try:
            return fn(data)
        except ImportError:
            continue
        except Exception as e:
            logger.warning(f"PDF 解析 {name} 失败: {e}，尝试降级...")

    # 文本提取失败 → 尝试 OCR（扫描件）
    ocr = _get_ocr()
    if ocr is not None:
        logger.info("PDF 无文字内容，尝试 OCR（扫描件识别）...")
        try:
            # PyMuPDF 逐页渲染为图片 → RapidOCR 识别
            import pymupdf
            from io import BytesIO

            doc = pymupdf.open(stream=data, filetype="pdf")
            all_texts: list[str] = []
            limit = min(doc.page_count, 50)
            for page in doc[:limit]:
                # 渲染页面为 PNG 图片（150 DPI，兼顾速度与精度）
                pix = page.get_pixmap(dpi=150)
                img_bytes = pix.tobytes("png")
                result, _ = ocr(img_bytes)
                if result:
                    page_texts = [item[1] for item in result if item[1]]
                    if page_texts:
                        all_texts.append("\n".join(page_texts))
            doc.close()

            if all_texts:
                text = "\n\n".join(all_texts)
                logger.info(f"PDF OCR 完成: {len(all_texts)}/{limit} 页有文字, {len(text)} 字符")
                return text
            raise RuntimeError("OCR 未识别到文字")
        except Exception as ocr_e:
            raise RuntimeError(f"PDF OCR 失败: {ocr_e}") from ocr_e

    raise RuntimeError("PDF 解析失败：无文字内容且 OCR 不可用（pip install rapidocr-onnxruntime）")


def _parse_docx(data: bytes) -> str:
    from io import BytesIO
    try:
        import docx
    except ImportError:
        raise RuntimeError(
            "Word 文档解析需要 python-docx：\n"
            "  pip install python-docx"
        )
    try:
        doc = docx.Document(BytesIO(data))
        texts = [p.text for p in doc.paragraphs if p.text.strip()]
        if not texts:
            raise RuntimeError("Word 文档解析为空（文档可能无文字内容）")
        return "\n\n".join(texts)
    except Exception as e:
        # python-docx 无法处理旧版 .doc 格式，尝试 LibreOffice 命令行转换
        if shutil.which("soffice") or shutil.which("libreoffice"):
            return _parse_doc_via_libreoffice(data)
        raise RuntimeError(
            "此文件为旧版 .doc 格式，python-docx 无法解析。请安装 LibreOffice：\n"
            "  macOS: brew install --cask libreoffice\n"
            "  Linux: sudo apt install libreoffice-writer\n"
            "  或将文件用 Word/WPS 另存为 .docx 格式后重新上传"
        ) from e


def _parse_doc_via_libreoffice(data: bytes) -> str:
    """通过 LibreOffice 命令行将 .doc 转为纯文本。"""
    import tempfile, subprocess
    with tempfile.NamedTemporaryFile(suffix=".doc", delete=False) as tmp_in:
        tmp_in.write(data)
        tmp_in.flush()
        tmp_dir = tempfile.mkdtemp()
        try:
            exe = "soffice" if shutil.which("soffice") else "libreoffice"
            subprocess.run(
                [exe, "--headless", "--convert-to", "txt:Text", "--outdir", tmp_dir, tmp_in.name],
                timeout=30, capture_output=True,
            )
            txt_files = list(Path(tmp_dir).glob("*.txt"))
            if txt_files:
                text = txt_files[0].read_text(encoding="utf-8", errors="replace")
                if text.strip():
                    logger.info(f"LibreOffice 转换成功: {len(text)} 字符")
                    return text
            raise RuntimeError("LibreOffice 转换后无文字内容")
        finally:
            try:
                Path(tmp_in.name).unlink()
            except Exception:
                pass
            try:
                shutil.rmtree(tmp_dir)
            except Exception:
                pass

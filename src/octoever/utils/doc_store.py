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
from dataclasses import dataclass
from pathlib import Path

from ..chroma import get_chroma_client
from ..config import settings
from ..embedding import EmbeddingProvider, create_embedding_provider

logger = logging.getLogger(__name__)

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
_MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB


@dataclass
class DocEntry:
    id: str = ""
    filename: str = ""
    file_type: str = ""      # md, csv, xlsx, pdf, docx, txt
    file_size: int = 0       # 字节
    chunk_count: int = 0
    status: str = "pending"  # pending → processing → completed / failed
    created_at: str = ""


def _detect_type(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return ext if ext in ("md", "csv", "xlsx", "pdf", "docx", "txt") else "txt"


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

        self._provider = provider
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

    # ── 配置 ──

    def get_config(self) -> dict:
        if self._config_path.exists():
            try:
                return json.loads(self._config_path.read_text())
            except Exception:
                pass
        return {"strategy": "recursive", "search_method": "vector", "chunk_size": _DEFAULT_CHUNK_SIZE, "chunk_overlap": _DEFAULT_CHUNK_OVERLAP, "top_k": _DEFAULT_TOP_K}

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
                 "status": e.status, "created_at": e.created_at} for e in self._entries.values()]
        from .atomic_write import atomic_write_json
        atomic_write_json(self._meta_path, data)

    # ── CRUD ──

    async def add(self, filename: str, content: str | bytes) -> DocEntry:
        """上传文档：保存 → 返回 → 后台异步处理。"""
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

        # 创建立即返回（状态 pending）
        entry = DocEntry(id=doc_id, filename=filename, file_type=file_type,
                         file_size=len(raw), chunk_count=0, status="processing",
                         created_at=_time.strftime("%Y-%m-%d %H:%M"))
        with self._lock:
            self._entries[doc_id] = entry
            self._save_meta()

        # 后台异步处理
        import asyncio
        asyncio.create_task(self._process(doc_id, filename, raw, existing_id))

        logger.info(f"📄 文档已接收: {filename}, 后台处理中")
        return entry

    async def _process(self, doc_id: str, filename: str, raw: bytes, existing_id: str | None):
        """后台处理：解析 → 分块 → 向量化。"""
        try:
            # 解析
            text = _parse_content(filename, raw)
            # 分块
            cfg = self.get_config()
            file_type = _detect_type(filename)
            chunks = _split_chunks(text, cfg["chunk_size"], cfg.get("chunk_overlap", _DEFAULT_CHUNK_OVERLAP), cfg.get("strategy", "recursive"), file_type=file_type, delimiter=cfg.get("delimiter", ""))
            # 清理旧向量
            if existing_id:
                try:
                    self._collection.delete(ids=[f"{existing_id}_{i}" for i in range(999)])
                except Exception:
                    pass
            # 向量化
            if chunks:
                embs = await self.provider.embed(chunks)
                ids = [f"{doc_id}_{i}" for i in range(len(chunks))]
                self._collection.upsert(ids=ids, embeddings=embs, documents=chunks)
            # 更新状态
            self._ensure_loaded()
            with self._lock:
                e = self._entries.get(doc_id)
                if e:
                    e.chunk_count = len(chunks)
                    e.status = "completed"
                    self._save_meta()
            logger.info(f"📄 文档处理完成: {filename}, {len(chunks)} 块")
        except Exception as ex:
            logger.error(f"📄 文档处理失败: {filename}, {ex}")
            self._ensure_loaded()
            with self._lock:
                e = self._entries.get(doc_id)
                if e:
                    e.status = "failed"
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

    def get_chunks(self, doc_id: str) -> list[dict]:
        """返回文档的分块列表（含元数据：字符数、来源信息）。"""
        try:
            results = self._collection.get(ids=[f"{doc_id}_{i}" for i in range(999)],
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

    async def retrieve(self, question: str) -> str:
        """检索相关文档片段（支持向量/混合模式）。"""
        if self._collection.count() == 0:
            return ""
        try:
            cfg = self.get_config()
            top_k = cfg.get("top_k", _DEFAULT_TOP_K)
            # 向量检索
            emb = await self.provider.embed_single(question)
            results = self._collection.query(query_embeddings=[emb], n_results=top_k * 2,
                                             include=["documents", "distances"])
            vec_docs = results.get("documents", [[]])[0]
            # 混合模式：BM25 关键词检索
            if cfg.get("search_method") == "hybrid":
                bm25 = _BM25()
                all_docs = self._collection.get(include=["documents"]).get("documents") or []
                bm25.index(all_docs)
                bm_results = bm25.search(question, top_k)
                bm_docs = [all_docs[i] for i, _ in bm_results]
                # 合并去重
                seen = set()
                merged = []
                for d in vec_docs + bm_docs:
                    if d and d not in seen:
                        seen.add(d)
                        merged.append(d)
                vec_docs = merged
            # 拼 prompt + 邻块上下文
            lines = []
            seen = set()
            all_docs = self._collection.get(include=["documents"]).get("documents") or []
            for doc in vec_docs[:top_k]:
                if not doc: continue
                seen.add(doc)
                lines.append(f"-- 📄 业务文档: {doc[:300]}")
                # 查找邻块（前后各1块）
                try:
                    idx = all_docs.index(doc) if doc in all_docs else -1
                    if idx > 0 and all_docs[idx-1] not in seen:
                        lines.append(f"-- 📄 (上文): {all_docs[idx-1][:150]}")
                        seen.add(all_docs[idx-1])
                    if idx >= 0 and idx + 1 < len(all_docs) and all_docs[idx+1] not in seen:
                        lines.append(f"-- 📄 (下文): {all_docs[idx+1][:150]}")
                        seen.add(all_docs[idx+1])
                except ValueError:
                    pass
            return "\n".join(lines) if lines else ""
        except Exception as e:
            logger.warning(f"文档检索失败: {e}")
            return ""

    async def test_retrieve(self, question: str, rerank: bool = False) -> list[dict]:
        """检索测试：返回 top-K 块 + 分数（支持向量/混合模式）。"""
        try:
            cfg = self.get_config()
            top_k = cfg.get("top_k", _DEFAULT_TOP_K)
            # 向量检索
            emb = await self.provider.embed_single(question)
            results = self._collection.query(query_embeddings=[emb], n_results=top_k * 2,
                                             include=["documents", "distances"])
            vec_docs = results.get("documents", [[]])[0]
            vec_scores = results.get("distances", [[]])[0] or [1] * len(vec_docs)
            items = []
            for i, doc in enumerate(vec_docs):
                if doc:
                    items.append({"text": doc[:300], "score": round(1 - vec_scores[i], 3) if i < len(vec_scores) else 0, "source": "vector"})
            # 混合模式：关键词检索
            if cfg.get("search_method") == "hybrid":
                bm25 = _BM25()
                all_docs = self._collection.get(include=["documents"]).get("documents") or []
                bm25.index(all_docs)
                bm_results = bm25.search(question, top_k)
                seen = {it["text"] for it in items}
                for idx, score in bm_results:
                    doc = all_docs[idx]
                    if doc and doc not in seen:
                        items.append({"text": doc[:300], "score": round(score / max(1, max(s[1] for s in bm_results)), 3), "source": "bm25"})
                        seen.add(doc)
            items.sort(key=lambda x: -x["score"])
            result = items[:top_k]
            # Rerank 对比模式：额外标注 vector vs bm25 vs rerank
            if rerank:
                for it in result:
                    it["source"] = it.get("source", "vector")
                if cfg.get("search_method") == "hybrid":
                    result.insert(0, {"text": "🔍 混合检索模式（向量+BM25）", "score": 1.0, "source": "info"})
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
    return raw.decode("utf-8", errors="replace")


def _split_chunks(text: str, chunk_size: int = _DEFAULT_CHUNK_SIZE,
                  overlap: int = _DEFAULT_CHUNK_OVERLAP, strategy: str = "recursive",
                  file_type: str = "", delimiter: str = "") -> list[str]:
    # 表格类：每行一个 chunk，带表头上下文
    if strategy == "row":
        lines = text.strip().split("\n")
        chunks = []
        headers = ""
        for line in lines:
            line = line.strip()
            if not line: continue
            # Q&A 格式
            if line.startswith("Q: "):
                chunks.append(line)
            elif line.startswith("A: "):
                if chunks:
                    chunks[-1] = chunks[-1] + "\n" + line
            elif line.startswith("## Sheet:"):
                headers = line
            elif " | " in line:
                if headers and chunks:
                    chunks.append(headers + "\n" + line)
                else:
                    chunks.append(line)
            else:
                # 非结构化表格行，按字符分块
                chunks.append(line)
        return chunks or [text[:chunk_size]]
    # 自定义分隔符
    if strategy == "delimiter" and delimiter:
        parts = re.split(delimiter, text)
        chunks = [p.strip() for p in parts if p.strip() and len(p.strip()) > 10]
        if chunks:
            return chunks
    # Recursive: 按段落递归拆分
    if strategy != "fixed":
        paragraphs = re.split(r'\n\s*\n', text.strip())
        chunks = []
        current = ""
        for p in paragraphs:
            p = p.strip()
            if not p: continue
            if len(current) + len(p) < chunk_size:
                current = (current + "\n\n" + p).strip()
            else:
                if current:
                    chunks.append(current[:chunk_size])
                current = current[-overlap:] + "\n\n" + p if overlap and current else p
        if current:
            chunks.append(current[:chunk_size])
        return chunks or [text[:chunk_size]]
    # Fixed: 按固定字符数切割
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        chunks.append(text[start:end])
        start = end - overlap if end < len(text) else end
    return chunks or [text[:chunk_size]]


def _hash_text(text: str) -> str:
    return hashlib.md5(text[:500].strip().encode()).hexdigest()[:12]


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
    try:
        from io import BytesIO
        import pymupdf  # PyMuPDF，解析质量优于 pypdf
        doc = pymupdf.open(stream=data, filetype="pdf")
        texts = []
        for page in doc[:20]:
            t = page.get_text()
            if t and t.strip():
                texts.append(t.strip())
        doc.close()
        return "\n\n".join(texts) if texts else "[PDF 解析为空]"
    except ImportError:
        # fallback to pypdf
        try:
            from io import BytesIO
            import pypdf
            reader = pypdf.PdfReader(BytesIO(data))
            texts = [p.extract_text() for p in reader.pages[:20] if p.extract_text()]
            return "\n\n".join(texts) if texts else "[PDF 解析为空]"
        except ImportError:
            return "[需安装 PyMuPDF 或 pypdf: pip install pymupdf]"
        except Exception as e:
            return f"[PDF 解析失败: {e}]"
    except Exception as e:
        return f"[PDF 解析失败: {e}]"


def _parse_docx(data: bytes) -> str:
    try:
        from io import BytesIO
        import docx
        doc = docx.Document(BytesIO(data))
        texts = [p.text for p in doc.paragraphs if p.text.strip()]
        return "\n\n".join(texts) if texts else "[DOCX 解析为空]"
    except ImportError:
        return "[需安装 python-docx: pip install python-docx]"
    except Exception as e:
        return f"[DOCX 解析失败: {e}]"

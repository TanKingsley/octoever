"""
业务文档存储 —— 支持 JSON 文件和 MySQL 两种后端（元数据层）。
三层分离：文件系统(原始文件) + JSON/MySQL(元数据) + ChromaDB(向量)。

上传: 保存原始文件 → 解析文本 → 分块 → Embedding → ChromaDB
查询: 问题 → Embedding → ChromaDB top-K → 注入 Prompt
删除: 清理三处
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ..chroma import get_chroma_client
from ..config import settings
from ..embedding import EmbeddingProvider, create_embedding_provider
from ..schema.retriever import RerankerClient
from .doc_parser import _normalize_parse_method, _parse_content
from .doc_chunker import _BM25, _split_chunks

logger = logging.getLogger(__name__)

# 模块级：处理中任务句柄 (tenant_id, doc_id) → asyncio.Task。
# get_doc_store 按租户缓存 DocStore 实例，但同一 doc 的重复处理可能来自不同请求/不同实例，
# 故登记在模块级跨实例共享；done 回调自动清理。既防并发重复处理（执行中守卫），
# 也让停机时可以排干（drain_doc_processes）等待在跑任务结束。
_PROCESS_TASKS: dict[tuple[str, str], asyncio.Task] = {}

_DEFAULT_CHUNK_SIZE = 500
_DEFAULT_CHUNK_OVERLAP = 50
_DEFAULT_TOP_K = 50        # 检索召回 Top-K（向量一次取前 N 候选，作为精确/BM25 过滤集）
_DEFAULT_RERANK_MIN = 10   # 精排返回 Top-K（重排后最终返回的分片数，也是保底数）
_DEFAULT_RERANK_THRESHOLD = 0.7  # 重排阈值默认
_DEFAULT_MIN_SCORE = 0.5         # 检索相似度阈值默认
_DEFAULT_HYBRID_WEIGHT = 0.5     # 混合检索向量权重默认（0~1，关键词权重 = 1-此值）
_RERANK_MAX = 50           # 重排候选上限（控延迟，只精排前 50 条）
_FLAT_RE = re.compile(r"\s+")  # 精确子串匹配：去掉空白/换行后比较，避免空差异步
_MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB


def _diversify(items: list[dict], final_n: int) -> list[dict]:
    """跨文档分散：每个文档最多出 max(1, min(3, ceil(final_n/3))) 条，
    避免单个大文件（如数百块的按行拆分表格）在 top-k 里霸榜、挤掉其他文档。
    items 需已按相关度降序（含重排），结果仍保持该顺序。
    """
    max_per_doc = max(1, min(3, (final_n + 2) // 3))
    count: dict[str, int] = {}
    out: list[dict] = []
    for it in items:
        d = it.get("doc_id") or str(it.get("chunk_id", "")).rsplit("_", 1)[0]
        if count.get(d, 0) >= max_per_doc:
            continue
        out.append(it)
        count[d] = count.get(d, 0) + 1
        if len(out) >= final_n:
            break
    return out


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
    text_chars: int = 0  # 解析出的文本字符数（None/未处理时 0）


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

        self._reranker = None  # 懒加载重排 HTTP 客户端（服务不可用时保持 None）
        self._provider = provider
        self._providers: dict = {}      # 模型 → embedding provider（懒加载多模型缓存）
        self._provider_lock = threading.Lock()
        self._collections: dict = {}    # 模型 → collection（base + 各显式模型后缀库）
        try:
            self._client = get_chroma_client()
            self._collection = self._client.get_or_create_collection(
                name=f"{tenant_id}_{self.COLLECTION_NAME}",
                # embed_model 标记当前向量对应的 embedding 模型 —— 迁移 _migrate_embedding_model
                # 依赖它判断是否需重置；新建集合必须写，否则下次启动会被误判为模型不符而重置
                metadata={"hnsw:space": "cosine", "embed_model": settings.embedding_model},
            )
        except Exception as e:
            logger.warning(f"ChromaDB 初始化失败（文件存储仍可用）: {e}")
            self._client = None
            self._collection = None
        if self._collection is not None:
            # base 集合 = 系统默认模型的库（存量 ~970 chunks 零迁移）
            self._collections[settings.embedding_model] = self._collection

    @property
    def provider(self) -> EmbeddingProvider:
        return self.provider_for(None)

    def provider_for(self, model: str | None = None) -> EmbeddingProvider:
        """按模型解析 embedding provider（懒加载缓存）。空/None → 系统默认模型。

        默认模型优先走外部注入的 _provider（pipeline 的 SchemaRetriever.provider，保持管线行为），
        显式非默认模型用 create_embedding_provider(model=model) 懒建并缓存。
        """
        model = (model or "").strip() or settings.embedding_model
        if model == settings.embedding_model and self._provider is not None:
            return self._provider
        with self._provider_lock:
            prov = self._providers.get(model)
            if prov is None:
                self._providers[model] = create_embedding_provider(model=model)
            return self._providers[model]

    def _ensure_loaded(self) -> None:
        """MySQL 后端直接查表，无需内存缓存。"""
        return

    def _get_reranker(self) -> RerankerClient | None:
        """懒加载重排 HTTP 客户端；服务不可用时返回 None，不阻塞检索。"""
        if self._reranker is None:
            try:
                self._reranker = RerankerClient()
            except Exception as e:
                logger.warning(f"重排客户端初始化失败，重排关闭: {e}")
        return self._reranker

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
            text_chars=row.text_chars if row.text_chars is not None else 0,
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

    def get_config(self, kb_id: str | list[str] | None = None) -> dict:
        """读取知识库配置（kb_id 为空时用该租户默认知识库，兼容旧全局配置）。

        知识库行不存在时回退旧 doc_config 全局配置，再回退默认值。
        kb_id 为列表（文件夹多库检索）时返回默认配置——多库场景配置由调用方
        显式传 top_k / search_method，不依赖任何单个库。
        """
        from ..models.base import get_meta_session
        from ..models.kb import KnowledgeBase
        from ..models.utilities import DocConfig
        from ..kb.migrate import default_kb_id

        defaults = {"strategy": "auto", "search_method": "vector",
                    "chunk_size": _DEFAULT_CHUNK_SIZE, "chunk_overlap": _DEFAULT_CHUNK_OVERLAP,
                    "top_k": _DEFAULT_TOP_K, "delimiter": "", "parse_method": "auto",
                    "parse_model": "", "rerank_enabled": False, "rerank_model": "",
                    "rerank_threshold": _DEFAULT_RERANK_THRESHOLD, "rerank_min": _DEFAULT_RERANK_MIN,
                    "min_score": _DEFAULT_MIN_SCORE, "hybrid_weight": _DEFAULT_HYBRID_WEIGHT,
                    "embed_model": ""}  # 空 = 跟随系统默认 settings.embedding_model
        if isinstance(kb_id, list):
            return dict(defaults)

        kb = kb_id or default_kb_id(self._tenant_id)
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
                    "parse_method": row.parse_method or defaults["parse_method"],
                    "parse_model": row.parse_model or defaults["parse_model"],
                    "rerank_enabled": bool(getattr(row, "rerank_enabled", False)),
                    "rerank_model": getattr(row, "rerank_model", "") or "",
                    "rerank_threshold": float(getattr(row, "rerank_threshold", _DEFAULT_RERANK_THRESHOLD)),
                    "rerank_min": int(getattr(row, "rerank_min", _DEFAULT_RERANK_MIN) or _DEFAULT_RERANK_MIN),
                    "min_score": float(getattr(row, "min_score", _DEFAULT_MIN_SCORE)),
                    "hybrid_weight": float(getattr(row, "hybrid_weight", _DEFAULT_HYBRID_WEIGHT)),
                    "embed_model": getattr(row, "embed_model", "") or "",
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
                    "parse_method": defaults["parse_method"],  # 旧全局配置无此列
                    "parse_model": defaults["parse_model"],
                    "min_score": _DEFAULT_MIN_SCORE,
                    "hybrid_weight": _DEFAULT_HYBRID_WEIGHT,
                    "embed_model": "",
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
            row.parse_method = cfg.get("parse_method", row.parse_method)
            row.parse_model = cfg.get("parse_model", row.parse_model)
            row.rerank_enabled = str(cfg.get("rerank_enabled", row.rerank_enabled)).lower() in ("1", "true", "yes", "on")
            row.rerank_model = str(cfg.get("rerank_model", row.rerank_model))[:64]
            row.rerank_threshold = float(cfg.get("rerank_threshold", row.rerank_threshold))  # 0 是合法值
            row.rerank_min = min(max(int(cfg.get("rerank_min", row.rerank_min) or _DEFAULT_RERANK_MIN), 1), 100)
            row.min_score = min(max(float(cfg.get("min_score", row.min_score)), 0.0), 1.0)      # 0 是合法值（不过滤），不能 or 默认
            row.hybrid_weight = min(max(float(cfg.get("hybrid_weight", row.hybrid_weight)), 0.0), 1.0)  # 0 是合法值（纯关键词）
            row.embed_model = str(cfg.get("embed_model", getattr(row, "embed_model", ""))) or ""  # 空 = 跟随系统默认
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

    # ── 处理任务状态机（执行中守卫 + 句柄 + 恢复） ──

    def _is_processing(self, doc_id: str) -> bool:
        """该文档是否已有未完成的处理任务在跑。"""
        key = (self._tenant_id, doc_id)
        task = _PROCESS_TASKS.get(key)
        return task is not None and not task.done()

    def _launch_process(self, doc_id: str, filename: str, raw: bytes,
                        existing_id: str | None) -> bool:
        """登记并持有 _process 后台任务句柄；同 (tenant, doc) 已在处理 → False 跳过。

        登记表模块级共享 + done 回调自动清理，防止同一文档被并发重复处理
        （重复任务会竞态覆盖 chunk_count/status）。
        """
        if self._is_processing(doc_id):
            logger.warning(f"⏳ 文档已在处理中，跳过重复处理: {filename} (doc_id={doc_id})")
            return False
        key = (self._tenant_id, doc_id)
        task = asyncio.create_task(self._process(doc_id, filename, raw, existing_id))
        _PROCESS_TASKS[key] = task
        task.add_done_callback(lambda t: _PROCESS_TASKS.pop(key, None))
        return True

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

        # 执行中守卫：同名文档正在后台处理 → 拒绝覆盖（覆盖会让行变 pending 而任务仍在跑，
        # 处理结束后回写 old 内容的结果，文档卡在错乱状态）
        if self._is_processing(doc_id):
            raise ValueError("文档正在处理中，请稍后再操作")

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
                # existing 来自上一个已关闭的 session（detached），直接改属性不会持久化——
                # 必须在当前 session 重新加载再更新，否则 created_at/override/status 全部丢失。
                row = session.get(DocModel, existing.id)
                if row:
                    row.kb_id = kb
                    row.override = override
                    row.file_type = file_type
                    row.file_size = len(raw)
                    row.chunk_count = 0
                    row.status = "pending"
                    row.error = ""
                    row.stages = []
                    row.created_at = now
                    row.text_chars = 0  # 重传后待重新处理，字符数清零
                else:
                    # 行已被并发删除：按新行插入（沿用原 doc_id，避免孤儿文件）
                    row = DocModel(
                        id=doc_id, tenant_id=self._tenant_id, kb_id=kb, override=override,
                        filename=filename,
                        file_type=file_type, file_size=len(raw), chunk_count=0,
                        status="pending", created_at=now, text_chars=0,
                    )
                    session.add(row)
            else:
                row = DocModel(
                    id=doc_id, tenant_id=self._tenant_id, kb_id=kb, override=override,
                    filename=filename,
                    file_type=file_type, file_size=len(raw), chunk_count=0,
                    status="pending", created_at=now, text_chars=0,
                )
                session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            # 清理孤儿文件：文件已落盘但 DB 提交失败，行不存在、文件留着只会占磁盘；
            # missing_ok=True 幂等（若文件同时被删/已被并发处理过也不炸）
            try:
                file_path.unlink(missing_ok=True)
            except Exception:
                pass  # 文件清理失败不掩盖原始 DB 异常
            raise
        finally:
            session.close()

        if not preview_only:
            self._launch_process(doc_id, filename, raw, existing_id)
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

        # 执行中守卫：已在处理则不重复启动，也不重置 status（避免打断进行中的任务）
        if self._is_processing(doc_id):
            logger.warning(f"⏳ 文档已在处理中，跳过重复确认: {entry.filename} (doc_id={doc_id})")
            return entry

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

        self._launch_process(doc_id, entry.filename, raw, None)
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
            # 必须在处理时重新读取，不能依赖入参）。配置必须先于解析拿到，
            # 因为解析方式决定走文本提取还是 OCR。
            # 分块/解析参数取「知识库上传模板」为默认，再被本次上传的 override 覆盖：
            # 模板由参数配置页维护，override 仅记录用户手动改动的项，未改则跟随模板。
            _kb_id, _override = self._kb_context(doc_id)
            cfg = self.get_config(_kb_id)
            if _override:
                for k in ("strategy", "chunk_size", "chunk_overlap", "delimiter", "parse_method", "parse_model"):
                    if _override.get(k) is not None:
                        cfg[k] = _override[k]
            file_type = _detect_type(filename)
            parse_method = _normalize_parse_method(cfg.get("parse_method", "auto"))
            # 解析模型（预留：现仅 RapidOCR，后续多引擎时据此路由；VL 未接入前一律回退 auto）
            parse_model = (cfg.get("parse_model") or "").strip()

            t0 = _time.perf_counter()
            text = _parse_content(filename, raw, parse_method=parse_method)
            _update_stage("parse", (_time.perf_counter() - t0) * 1000)

            if parse_method == "vl":
                _add_warning("VL 视觉解析尚未接入，本次已回退自动解析")
            if file_size > 102400 and len(text) < 200:
                _add_warning("文件较大但文字极少，可能是扫描件或图片型 PDF（需 OCR），也可能为加密文件")

            t1 = _time.perf_counter()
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
                # 模型无关删除：旧 chunk 可能在切换向量模型前的旧集合里，按 doc_id 扫全部模型集合
                self._delete_doc_chunks(existing_id)

            if chunks:
                t2 = _time.perf_counter()
                model = self._model_from_cfg(cfg)  # cfg 已含该库 embed_model（模板 + override）
                prov = self.provider_for(model)
                col = self._collection_for(model)
                embs = await prov.embed(chunks)
                ids = [f"{doc_id}_{i}" for i in range(len(chunks))]
                # metadata 带 kb_id + doc_id：检索时可溯源到具体文档
                col.upsert(ids=ids, embeddings=embs, documents=chunks,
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
                    row.text_chars = len(text)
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
        # Delete chroma vectors（模型无关：扫全部模型集合，清切模型后的旧集合残留）
        self._delete_doc_chunks(doc_id)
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
    def preview_content(filename: str, raw: bytes, parse_method: str = "auto") -> dict:
        """解析文件并返回预览数据（不保存，仅用于上传前预览）。"""
        import time as _time
        pm = _normalize_parse_method(parse_method)
        t0 = _time.perf_counter()
        try:
            text = _parse_content(filename, raw, parse_method=pm)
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
        if pm == "vl":
            warnings.append("VL 视觉解析尚未接入，预览已按自动解析处理")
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
        """读取解析后文本（供预览）。

        优先从 Chroma 分块拼接（入库时已持久化，避免每次预览重新解析原始文件——
        PDF 文本提取 / 图片 OCR 在低配服务器上可能耗时数百 ms~数秒）。
        文本类 chunks 带 overlap，拼接后开头与原文一致，预览取前 1 万字符足够。

        注意：表格类（xlsx/xls/csv）不走分块拼接 —— row 策略只把首个 sheet 的
        "## Sheet:" 头拼进 chunk，后续 sheet 头在拼接时丢失，会把所有行合并到
        第一个 sheet（表格预览变"汇总"）。表格类必须按原始文件重新解析以保留
        完整 sheet 结构（openpyxl 遍历比 OCR/PDF 快，性能可接受）。
        """
        entry = self.get(doc_id)
        if not entry:
            return ""
        if entry.file_type in ("xlsx", "xls", "csv"):
            ext = entry.filename.rsplit(".", 1)[-1] if "." in entry.filename else "txt"
            fp = self._files_dir / f"{doc_id}.{ext}"
            if fp.exists():
                raw = fp.read_bytes()
                pm = (entry.override or {}).get("parse_method") if isinstance(entry.override, dict) else None
                return _parse_content(entry.filename, raw, parse_method=pm or "auto")
            return ""
        try:
            chunks = self.get_chunks(doc_id)
            parts = [c.get("full") or c.get("text") for c in chunks]
            parts = [p for p in parts if p]
            if parts:
                return "\n".join(parts)
        except Exception:
            logger.warning(f"预览从分块拼接失败，回退重新解析: doc_id={doc_id}", exc_info=True)
        # 兜底：无分块/拼接失败时重新解析原始文件（兼容旧文档）
        ext = entry.filename.rsplit(".", 1)[-1] if "." in entry.filename else "txt"
        fp = self._files_dir / f"{doc_id}.{ext}"
        if fp.exists():
            raw = fp.read_bytes()
            # 按文档存储时的解析方式解析，保证预览与入库一致（如 text 存的不二次 OCR）
            pm = (entry.override or {}).get("parse_method") if isinstance(entry.override, dict) else None
            return _parse_content(entry.filename, raw, parse_method=pm or "auto")
        return ""

    async def update_chunk(self, doc_id: str, chunk_index: int, new_text: str) -> bool:
        """更新单个分块的内容并重新向量化（保留 kb_id metadata）。按该库向量模型落正确集合。"""
        chunk_id = f"{doc_id}_{chunk_index}"
        try:
            kb, _ = self._kb_context(doc_id)
            model = self._model_from_cfg(self.get_config(kb))
            prov = self.provider_for(model)
            col = self._collection_for(model)
            emb = await prov.embed_single(new_text)
            col.upsert(ids=[chunk_id], embeddings=[emb], documents=[new_text],
                       metadatas=[{"kb_id": kb, "doc_id": doc_id}])
            logger.info(f"📄 分块已更新: {chunk_id}, {len(new_text)} 字符")
            return True
        except Exception as e:
            logger.warning(f"📄 分块更新失败: {chunk_id}, {e}")
            return False

    def get_chunks(self, doc_id: str) -> list[dict]:
        """返回文档的分块列表（含元数据：字符数、来源信息）。按该库向量模型读正确集合。"""
        entry = self.get(doc_id)
        n = entry.chunk_count if entry and entry.chunk_count > 0 else 999
        try:
            kb, _ = self._kb_context(doc_id)
            col = self._collection_for(self._model_from_cfg(self.get_config(kb)))
            if col is None:
                return []
            results = col.get(ids=[f"{doc_id}_{i}" for i in range(n)],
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

    # ── 多向量模型：provider + collection 解析 ──

    @staticmethod
    def _model_slug(model: str) -> str:
        """模型名 → 集合名后缀：`BAAI/all-MiniLM-L6-v2` → `all_MiniLM_L6_v2`（合规：字母数字下划线）。"""
        return model.split("/")[-1].replace(".", "_").replace("-", "_")

    @staticmethod
    def _model_from_cfg(cfg: dict) -> str:
        """知识库配置 → 生效向量模型（空 = 跟随系统默认 settings.embedding_model）。"""
        return (cfg.get("embed_model") or "").strip() or settings.embedding_model

    def _model_for(self, kb_id: str | list[str] | None) -> str:
        """知识库 id → 生效向量模型（列表=文件夹多库检索 → 默认模型，见 get_config）。"""
        return self._model_from_cfg(self.get_config(kb_id))

    def _collection_name_for(self, model: str) -> str:
        """模型 → collection 名：默认模型用 base 集合，显式非默认模型加 slug 后缀。"""
        if model == settings.embedding_model:
            return f"{self._tenant_id}_{self.COLLECTION_NAME}"
        return f"{self._tenant_id}_{self.COLLECTION_NAME}_{self._model_slug(model)}"

    def _collection_for(self, model: str | None = None):
        """按模型取 collection（缓存）。默认模型 → base；显式非默认 → 后缀集合。失败返回 None。"""
        model = (model or "").strip() or settings.embedding_model
        if model in self._collections:
            return self._collections[model]
        if self._client is None:
            return None
        name = self._collection_name_for(model)
        try:
            col = self._client.get_or_create_collection(
                name=name, metadata={"hnsw:space": "cosine", "embed_model": model})
        except Exception as e:
            logger.warning(f"获取向量集合失败 {name}: {e}")
            col = None
        self._collections[model] = col
        return col

    def _collection_names(self) -> list[str]:
        """本租户所有业务文档 collection：base + 各显式模型后缀库（切模型清残留用）。"""
        prefix = f"{self._tenant_id}_{self.COLLECTION_NAME}"
        names = [prefix]
        client = self._client
        if client is None or not hasattr(client, "list_collections"):
            return names
        try:
            for c in client.list_collections():
                # 0.6.x 返回 CollectionName（str 子类，str(c)=裸名，.name 抛 NotImplementedError）；
                # 1.5+ 返回 Collection 对象（.name 才是裸名，str(c) 是 repr）。用 isinstance 分流。
                if isinstance(c, str):
                    name = c
                else:
                    name = getattr(c, "name", None) or str(c)
                if name and name.startswith(prefix + "_"):
                    names.append(name)
        except Exception:
            pass
        return names

    def _delete_doc_chunks(self, doc_id: str) -> None:
        """模型无关地删除某文档在全部模型 collection 中的 chunk（含切模型后的旧集合残留）。"""
        if self._client is None:
            return
        for name in self._collection_names():
            try:
                col = self._client.get_or_create_collection(name)
                got = col.get(where={"doc_id": doc_id}, include=[])
                ids = got.get("ids") or []
                if ids:
                    col.delete(ids=ids)
            except Exception:
                pass

    def delete_kb_vectors(self, kb_id: str) -> None:
        """模型无关地删除某知识库在全部模型 collection 中的 chunk（切换模型清旧向量用）。"""
        if self._client is None:
            return
        for name in self._collection_names():
            try:
                col = self._client.get_or_create_collection(name)
                got = col.get(where={"kb_id": kb_id}, include=[])
                ids = got.get("ids") or []
                if ids:
                    col.delete(ids=ids)
            except Exception:
                pass

    # ── 检索 ──

    @staticmethod
    def _kb_where(kb_id: str | list[str] | None) -> dict | None:
        """Chroma where 过滤条件。
        - 单个 kb_id → {"kb_id": kb_id}
        - kb_id 列表 → {"kb_id": {"$in": [...]}}（文件夹多库检索）
        - None → 不过滤（全租户）
        """
        if isinstance(kb_id, list):
            return {"kb_id": {"$in": kb_id}} if kb_id else None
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

    async def _candidates(self, question: str, kb_id: str | None, n: int) -> list[dict]:
        """向量召回候选块（向量优先）：一次 query 取 top-N，作为精确/BM25 的过滤集。

        候选集规模 = 检索 Top-K（top_k），检索耗时与知识库总量解耦。
        按该知识库的向量模型解析 collection（默认模型 → base；显式非默认 → 后缀集合）。
        kb_id 为空时收敛到租户默认知识库 id——配置（get_config）与检索范围必须一致，
        否则默认路径会在共享 collection 里误检到其他知识库的文档。
        """
        model = self._model_for(kb_id)
        col = self._collection_for(model)
        if col is None or col.count() == 0:
            return []
        if not kb_id:
            from ..kb.migrate import default_kb_id
            kb_id = default_kb_id(self._tenant_id)
        where = self._kb_where(kb_id)
        emb = await self.provider_for(model).embed_single(question)
        results = col.query(
            query_embeddings=[emb], n_results=n,
            include=["documents", "distances"], where=where,
        )
        docs = results.get("documents", [[]])[0]
        ids = results.get("ids", [[]])[0] or []
        dists = results.get("distances", [[]])[0] or [1] * len(docs)
        out = []
        for i, d in enumerate(docs):
            if d:
                out.append({"text": d,
                            "chunk_id": ids[i] if i < len(ids) else "",
                            "score": round(1 - dists[i], 3) if i < len(dists) else 0})
        return out

    def _neighbors(self, doc_id: str, chunk_index: int | None) -> tuple[str, str]:
        """由 chunk id 精确算出上下邻块 id（替代全量 index() 查找）。"""
        if chunk_index is None:
            return "", ""
        return f"{doc_id}_{chunk_index - 1}", f"{doc_id}_{chunk_index + 1}"

    async def _retrieve_items(
        self, question: str, kb_id: str | list[str] | None, top_k: int,
        method: str, cfg: dict, rerank_on: bool, exact_pos_score: bool = False,
    ) -> tuple[list[dict], dict, dict]:
        """共享检索核心：向量召回 → 精确子串 → BM25 混合 → 阈值 → 重排 → 跨文档分散。

        - 供 retrieve / test_retrieve 共用，杜绝两条路径各自实现导致的逻辑漂移。
        - 返回 (items, names, meta)：
            items: 最终条目（按相关度降序），键含 text / chunk_id / score / source
                   （source ∈ vector | exact | hybrid | rerank）；
            names: doc_id → 文件名 映射（溯源用）；
            meta:  {cands, rerank_on, rerank_active, rerank_model} —— 重排是否真正执行
                   及其模型，供 test_retrieve 生成说明行、retrieve 记日志。
        - rerank_on=True 但重排服务不可用/报错时静默回退召回排序（rerank_active=False），
          不阻塞检索。
        """
        min_score = float(cfg.get("min_score") or _DEFAULT_MIN_SCORE)
        hw = float(cfg.get("hybrid_weight") or _DEFAULT_HYBRID_WEIGHT)  # 混合检索向量权重

        cands = await self._candidates(question, kb_id, max(top_k, 5))
        logger.info(f"检索 召回候选 {len(cands)} 块（method={method} top_k={top_k} min_score={min_score}）")
        empty_meta = {"cands": len(cands), "rerank_on": rerank_on,
                      "rerank_active": False, "rerank_model": None, "rerank_reason": None}
        if not cands:
            return [], {}, empty_meta
        names = self._doc_names({str(c["chunk_id"]).rsplit("_", 1)[0] for c in cands if c["chunk_id"]})

        items: list[dict] = []   # 命中的分块（向量 → 精确 → BM25 合并去重）
        seen: set[str] = set()

        def _push(c: dict, score: float, source: str) -> None:
            if c["text"] not in seen:
                items.append({"text": c["text"], "chunk_id": c["chunk_id"],
                              "score": round(score, 3), "source": source})
                seen.add(c["text"])

        # 1. 向量候选（主信号，携带相似度）
        for c in cands:
            _push(c, c["score"], "vector")

        # 2. 精确子串：只在候选集内匹配，忽略空白和换行。
        #    位置分按 flat 文本（去空白）索引算，避免对原 q 用 index() 因空格错位抛 ValueError。
        q = question.strip()
        if len(q) >= 3:
            q_flat = _FLAT_RE.sub("", q)
            for c in cands:
                if c["text"] in seen:
                    continue
                text_flat = _FLAT_RE.sub("", c["text"])
                if q_flat in text_flat:
                    if exact_pos_score:  # 命中位置越靠前分数越高
                        pos = text_flat.index(q_flat)
                        score = 0.95 - pos / max(len(text_flat), 1) * 0.3
                    else:
                        score = c["score"]  # 管线注入路径保持向量分，不干预排序
                    _push(c, score, "exact")

        # 3. 混合检索：向量分 × 权重 + BM25 归一化分 × (1-权重)，融合分并入 score 排序
        if method == "hybrid":
            bm25 = _BM25()
            bm25.index([c["text"] for c in cands])
            hits = bm25.search(question, len(cands))
            max_b = max((s for _, s in hits), default=0) or 1  # BM25 分归一化到 0~1
            bm_norm = {cands[i]["chunk_id"]: s / max_b for i, s in hits}
            for it in items:
                b = bm_norm.get(it["chunk_id"], 0)
                it["score"] = round(hw * it["score"] + (1 - hw) * b, 3)
                if b > 0:
                    it["source"] = "hybrid"

        # 检索相似度阈值：按最终排序分过滤（向量模式=向量分，混合模式=融合分）；0 = 不过滤
        if min_score > 0:
            items = [it for it in items if it["score"] >= min_score]
        if not items:
            logger.info(f"检索 阈值过滤后为空（min_score={min_score}），无命中")
            return [], {}, empty_meta

        items.sort(key=lambda x: -x["score"])
        _src: dict[str, int] = {}
        for _it in items:
            _src[_it["source"]] = _src.get(_it["source"], 0) + 1
        logger.info(f"检索 阈值过滤后 {len(items)} 条"
                    + (f"（{' / '.join(f'{k} {v}' for k, v in _src.items())}）" if _src else ""))

        meta = dict(empty_meta, rerank_active=False)
        final_n = top_k  # 最终返回条数：默认 = 检索 Top-K

        # 4. 重排（知识库配置实时生效）：精排候选 → 阈值过滤 → 返回精排 Top-K 条（保底，防空结果）
        #    rerank_reason 记录未真正重排的原因（候选不足/服务不可用），供 test_retrieve 如实标注
        if rerank_on:
            if len(items) <= 1:
                meta["rerank_reason"] = f"候选不足（{len(items)} 条），跳过重排"
            else:
                rr = self._get_reranker()
                if rr is None:
                    meta["rerank_reason"] = "重排服务不可用"
                else:
                    try:
                        docs = [it["text"] for it in items[:_RERANK_MAX]]
                        # 异步精排：同步 httpx 版本曾阻塞事件循环（30s 超时窗口内所有查询排队）
                        scores = await rr.aretank(question, docs, model=cfg.get("rerank_model") or None)
                        for it, s in zip(items[:_RERANK_MAX], scores):
                            it["score"] = round(float(s), 3)
                            it["source"] = "rerank"
                        items.sort(key=lambda x: -x["score"])
                        rn = int(cfg.get("rerank_min") or 0)
                        rn = min(rn if rn > 0 else top_k, top_k)
                        threshold = float(cfg.get("rerank_threshold") or _DEFAULT_RERANK_THRESHOLD)
                        kept = [it for it in items if it["score"] >= threshold]
                        if len(kept) < rn:  # 阈值再高也别空手，至少给 rn 条
                            kept = items[:rn]
                        items = kept[:rn]
                        final_n = len(items)
                        meta["rerank_active"] = True
                        meta["rerank_model"] = cfg.get("rerank_model") or "默认模型"
                        logger.info(f"重排: 候选 {len(scores)} → 返回 {len(items)}（阈值 {threshold}，精排 Top-K {rn}）")
                    except Exception as e:
                        meta["rerank_reason"] = f"重排调用失败: {e}"
                        logger.warning(f"重排失败，回退原排序: {e}")

        # 跨文档分散：避免单个大文件（如数百块的行拆分表格）在 top-k 里霸榜
        items = _diversify(items, final_n)
        logger.info(f"检索 跨文档分散后返回 {len(items)} 条")
        return items, names, meta

    async def retrieve(self, question: str, kb_id: str | list[str] | None = None,
                       top_k: int | None = None, search_method: str | None = None) -> str:
        """管线注入：向量优先召回 top_k 候选 → 候选集内精确/BM25 过滤 → 重排精排 → 邻块上下文。

        两段式：检索召回 Top-K（默认 50）→ 开启重排时精排返回「精排 Top-K」条（默认 10）。
        邻块按 chunk id 精确取（`{doc_id}_{i±1}`，一次性批量取），检索耗时与知识库总量解耦。
        注入文本带来源文件名（`-- 📄 业务文档 [文件名]: ...`）。
        kb_id 可为列表（文件夹多库检索）；top_k / search_method 可显式覆盖（多库场景建议传入）。
        """
        try:
            cfg = self.get_config(kb_id)
            top_k = top_k or cfg.get("top_k", _DEFAULT_TOP_K)
            method = search_method or cfg.get("search_method", "vector")
            rerank_on = bool(cfg.get("rerank_enabled"))
            # 邻块上下文须与召回落在同一模型集合（与 _candidates 解析一致）
            col = self._collection_for(self._model_from_cfg(cfg))

            items, names, _ = await self._retrieve_items(
                question, kb_id, top_k, method, cfg, rerank_on)
            if not items:
                return ""

            # 批量取全部上下邻块：一次 col.get 替代逐条 N+1 往返
            want_ids: set[str] = set()
            for c in items:
                doc_id, chunk_index = self._chunk_attr(c["chunk_id"])
                prev_id, next_id = self._neighbors(doc_id, chunk_index)
                if prev_id:
                    want_ids.add(prev_id)
                if next_id:
                    want_ids.add(next_id)
            neigh_by_id: dict[str, str] = {}
            if want_ids and col is not None:
                try:
                    got_n = col.get(ids=list(want_ids), include=["documents"])
                    for nid, nd in zip(got_n.get("ids") or [], got_n.get("documents") or []):
                        if nd:
                            neigh_by_id[str(nid)] = nd
                except Exception:
                    neigh_by_id = {}

            # 拼 prompt + 邻块上下文
            lines = []
            ctx_seen = set()
            for c in items:
                doc_id, chunk_index = self._chunk_attr(c["chunk_id"])
                name = names.get(doc_id, doc_id) or "?"
                text = c["text"]
                ctx_seen.add(text)
                lines.append(f"-- 📄 业务文档 [{name}]: {text[:300]}")
                prev_id, next_id = self._neighbors(doc_id, chunk_index)
                if prev_id and prev_id in neigh_by_id and neigh_by_id[prev_id] not in ctx_seen:
                    lines.append(f"-- 📄 (上文): {neigh_by_id[prev_id][:150]}")
                    ctx_seen.add(neigh_by_id[prev_id])
                if next_id and next_id in neigh_by_id and neigh_by_id[next_id] not in ctx_seen:
                    lines.append(f"-- 📄 (下文): {neigh_by_id[next_id][:150]}")
                    ctx_seen.add(neigh_by_id[next_id])
            return "\n".join(lines) if lines else ""
        except Exception as e:
            logger.warning(f"文档检索失败: {e}")
            return ""

    async def test_retrieve(self, question: str, rerank: bool = False,
                            kb_id: str | list[str] | None = None,
                            top_k: int | None = None, search_method: str | None = None) -> list[dict]:
        """检索测试：向量优先召回 top_k 候选 → 精确/BM25 过滤 → 重排精排返回精排 Top-K 条。

        两条路径：开重排时按「精排 Top-K」返回（阈值过滤 + 保底），否则按检索 Top-K 返回。
        每条结果带 doc_id / doc_name（来源文档）/ chunk_index（分块序号），供前端溯源。
        顶部 info 说明行仅在真正执行重排时标注「精排: 模型」，否则如实标注重排未生效。
        kb_id 可为列表（文件夹多库检索）；top_k / search_method 可显式覆盖。
        """
        try:
            cfg = self.get_config(kb_id)
            tpk = top_k or cfg.get("top_k", _DEFAULT_TOP_K)
            method = search_method or cfg.get("search_method", "vector")
            rerank_on = rerank or bool(cfg.get("rerank_enabled"))

            items, names, meta = await self._retrieve_items(
                question, kb_id, tpk, method, cfg, rerank_on, exact_pos_score=True)
            result = []
            for it in items:
                doc_id, chunk_index = self._chunk_attr(it["chunk_id"])
                result.append({
                    "text": it["text"][:300], "score": it["score"], "source": it["source"],
                    "doc_id": doc_id, "doc_name": names.get(doc_id, doc_id),
                    "chunk_index": chunk_index,
                })

            if rerank_on and result:
                head = f"检索模式: {method} | 召回 {meta['cands']} 块 | 返回 {len(result)} 条"
                if meta["rerank_active"]:
                    head += f" | 精排: {meta['rerank_model']}"
                elif meta.get("rerank_reason"):
                    head += f" | {meta['rerank_reason']}"
                else:
                    head += " | 重排未生效，按召回排序返回"
                result.insert(0, {"text": head, "score": 1.0, "source": "info"})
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


def recover_interrupted_docs() -> int:
    """重启恢复：把 status='processing' 的存量文档标记为 failed（处理被中断，可重新处理）。

    进程在文档处理中途被杀（部署/崩溃）时，该行会永久停在 processing。启动时调用，
    置为 failed + 明确错误信息，让用户看到可重新处理，而不是卡在「处理中」死态。
    """
    import time as _time

    from ..models.base import get_meta_session
    from ..models.utilities import DocEntry as DocModel

    session = get_meta_session()
    try:
        rows = session.query(DocModel).filter(DocModel.status == "processing").all()
        if not rows:
            return 0
        for row in rows:
            row.status = "failed"
            row.error = "服务重启中断处理，请重新处理"
            stages = list(row.stages) if row.stages else []
            stages.append({"stage": "interrupt", "elapsed_ms": 0,
                           "at": _time.strftime("%H:%M:%S")})
            row.stages = stages
        session.commit()
        return len(rows)
    except Exception as e:  # noqa: BLE001  恢复失败不影响启动，非致命
        logger.warning(f"文档处理状态恢复失败: {e}")
        return 0
    finally:
        session.close()


async def drain_doc_processes(timeout: float = 30) -> int:
    """停机排干：等待全部在跑文档处理任务结束（最长 timeout 秒），超时取消。返回被取消数。

    处理任务持有各自 task 句柄（_PROCESS_TASKS），此处等待它们自然完成（正确落库
    completed/failed）；超时取消的由下次启动 recover_interrupted_docs 兜底。
    """
    pending = [t for t in _PROCESS_TASKS.values() if not t.done()]
    if not pending:
        return 0
    _, _ = await asyncio.wait(pending, timeout=timeout)
    cancelled = [t for t in pending if not t.done()]
    for t in cancelled:
        t.cancel()
    return len(cancelled)


def owned_kb_ids(tenant_id: str, kb_ids: list[str] | None) -> list[str]:
    """从一批候选 kb_id 里挑出**确实属于这个租户**的那些（**保序**）。

    与 `resolve_folder_kb_ids` 同形、同租户过滤，差别只在「按 `folder_id` 查」还是
    「按 id 白名单查」。

    ## 🔴 为什么必须有这个函数（而不是"查不到就返回空"）

    `get_config(外来 id)` **不报错** —— 它在 `KnowledgeBase` 里查不到那一行，
    就静默回落旧全局配置、再回落默认值（见本文件 `get_config` 的三段回退）。
    对**配置读取**那是合理的（少个库不该让检索整体失败），但对**归属**是致命的：
    「这个 id 不属于我」与「这个 id 不存在」在返回值上**长得一模一样**，
    调用方**没有任何办法**从结果里发现越权。

    所以归属校验必须**显式**做一次，用**真实租户**去查，结论只有「在 / 不在」。

    ## 两个调用点，两种失效形态（都必须是这一个实现）

    - **写侧**（`PUT /api/v1/agent/config`）：`set(候选) - set(owned)` 非空 ⇒ **400**
      并指名哪几个不属于本空间。用户当场知道要改什么。
    - **读侧**（`api/routes_agent.py::_build_ctx`）：取**交集**。配置里的库被删了、
      或被移到了别的空间 ⇒ **静默收窄**，绝不把外空间的 id 传进检索路径，
      也绝不让一次陈旧的配置把整轮问答打成 500。

    ⚠️ **不校验"这些库有没有内容 / 能不能检索"** —— 那是检索侧的事。
    本函数只回答一个问题：**在不在这个租户名下**。
    """
    ids = [k for k in (kb_ids or []) if isinstance(k, str) and k]
    if not ids:
        return []
    from ..models.base import get_meta_session
    from ..models.kb import KnowledgeBase
    session = get_meta_session()
    try:
        rows = session.query(KnowledgeBase.id).filter(
            KnowledgeBase.tenant_id == tenant_id,
            KnowledgeBase.id.in_(ids),
        ).all()
        owned = {r[0] for r in rows}
        # 🔴 保序 + 去重：调用方拿到的顺序就是它传进来的顺序（勾选顺序对用户有意义），
        # 而 `.in_()` 的返回顺序由数据库决定、不可依赖。去重是因为 in_ 天然去重，
        # 而输入可能带重复 ⇒ 不判的话「传了 3 个回来 2 个」会看起来像丢了一个库。
        seen: set[str] = set()
        out: list[str] = []
        for k in ids:
            if k in owned and k not in seen:
                seen.add(k)
                out.append(k)
        return out
    finally:
        session.close()


def resolve_folder_kb_ids(tenant_id: str, folder_id: str) -> list[str]:
    """文件夹 → 其下全部知识库 id 列表（跨库检索用）。

    NL2SQL 管线（pipeline Step 1.5）与 RAG 问答（routes_query）共用；
    解析失败返回空列表，调用方按「未命中/跳过检索」处理。
    """
    from ..models.base import get_meta_session
    from ..models.kb import KnowledgeBase
    session = get_meta_session()
    try:
        rows = session.query(KnowledgeBase.id).filter(
            KnowledgeBase.tenant_id == tenant_id,
            KnowledgeBase.folder_id == folder_id,
        ).all()
        return [r[0] for r in rows]
    finally:
        session.close()

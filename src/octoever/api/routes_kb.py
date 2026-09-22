"""知识库 API —— 分组文件夹 + 知识库二级层级管理。

根目录视图（GET /kb/tree）：
    分组文件夹卡片（名称/描述/子 KB 数）+ 根级知识库卡片（名称/描述/文档数/就绪·失败）。
文档一律绑定知识库上传（POST /kb/{kb_id}/upload），可选携带本次覆盖解析参数。
删除分组仅把其下知识库回归根目录；删除知识库级联清理文档 + 向量。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time as _time
from datetime import datetime

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from sqlalchemy import func

from ..config import settings

from ..kb.migrate import default_kb_id
from ..models.base import get_meta_session
from ..models.kb import DocFolder, KnowledgeBase
from ..models.utilities import DocEntry as DocModel
from ..utils.doc_parser import _normalize_parse_method
from ..utils.doc_store import DocStore, get_doc_store
from .deps import get_tenant
from .routes_docs import _doc_meta

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/kb", tags=["kb"])

_DEFAULT_CHUNK_SIZE = 500
_DEFAULT_CHUNK_OVERLAP = 50
_DEFAULT_TOP_K = 50        # 检索召回 Top-K
_DEFAULT_RERANK_MIN = 10   # 精排返回 Top-K
_DEFAULT_RERANK_THRESHOLD = 0.7
_DEFAULT_MIN_SCORE = 0.5  # 检索相似度阈值默认
_MAX_NAME = 128
_MAX_DESC = 2000

# 知识库可显式选择的向量模型（空 = 跟随系统默认 settings.embedding_model）。
# 白名单防止拼错模型名建出坏的 collection；新增模型需在此登记并部署。
_ALLOWED_EMBED_MODELS = {"", "BAAI/bge-small-zh-v1.5", "all-MiniLM-L6-v2"}
_EMBED_MODEL_OPTIONS = [
    {"value": "BAAI/bge-small-zh-v1.5", "label": "BGE Small ZH v1.5", "badge": "中文优先 · 512 维"},
    {"value": "all-MiniLM-L6-v2",       "label": "MiniLM L6 v2",      "badge": "英文优先 · 384 维"},
]


def _new_id(prefix: str) -> str:
    return hashlib.md5(f"{prefix}:{_time.time_ns()}".encode()).hexdigest()[:12]


def _require_write(request: Request) -> None:
    """建/改/删分组与知识库、上传文档均需管理/分析师权限。"""
    role = request.scope.get("role", "")
    if role not in ("admin", "super_admin", "analyst"):
        raise HTTPException(status_code=403, detail="需 admin 或 analyst 权限")


def _config_dict(k) -> dict:
    return {
        "strategy": k.strategy or "auto",
        "search_method": k.search_method or "vector",
        "chunk_size": k.chunk_size or _DEFAULT_CHUNK_SIZE,
        "chunk_overlap": k.chunk_overlap or _DEFAULT_CHUNK_OVERLAP,
        "top_k": k.top_k or _DEFAULT_TOP_K,
        "delimiter": k.delimiter or "",
        "parse_method": k.parse_method or "auto",
        "parse_model": k.parse_model or "",
        "rerank_enabled": bool(getattr(k, "rerank_enabled", False)),
        "rerank_model": getattr(k, "rerank_model", "") or "",
        "rerank_threshold": float(getattr(k, "rerank_threshold", _DEFAULT_RERANK_THRESHOLD)),  # 0 是合法值
        "rerank_min": int(getattr(k, "rerank_min", _DEFAULT_RERANK_MIN) or _DEFAULT_RERANK_MIN),
        "min_score": float(getattr(k, "min_score", _DEFAULT_MIN_SCORE)),   # 0 是合法值（不过滤）
        "hybrid_weight": float(getattr(k, "hybrid_weight", 0.5)),          # 0 是合法值（纯关键词）
        "embed_model": getattr(k, "embed_model", "") or "",                # 向量模型：空 = 跟随系统默认
    }


def _kb_stats(session, tenant_id: str) -> dict:
    """返回 {kb_id: (total, ready, failed)} 文档统计。"""
    rows = (
        session.query(DocModel.kb_id, DocModel.status, func.count(DocModel.id))
        .filter(DocModel.tenant_id == tenant_id)
        .group_by(DocModel.kb_id, DocModel.status)
        .all()
    )
    stats: dict[str, list[int]] = {}
    for kb, status, c in rows:
        s = stats.setdefault(kb or "", [0, 0, 0])
        s[0] += c
        if status == "completed":
            s[1] += c
        elif status == "failed":
            s[2] += c
    return stats


def _kb_dict(k, stats: list[int] | None = None) -> dict:
    return {
        "id": k.id,
        "name": k.name or "",
        "description": k.description or "",
        "folder_id": k.folder_id,
        "config": _config_dict(k),
        "doc_total": stats[0] if stats else 0,
        "doc_ready": stats[1] if stats else 0,
        "doc_failed": stats[2] if stats else 0,
        "created_at": k.created_at.strftime("%Y-%m-%d %H:%M") if k.created_at else "",
    }


def _get_kb(tenant_id: str, kb_id: str) -> KnowledgeBase:
    session = get_meta_session()
    try:
        row = session.query(KnowledgeBase).filter(
            KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == tenant_id,
        ).first()
        if not row:
            raise HTTPException(status_code=404, detail="知识库不存在")
        return row
    finally:
        session.close()


def _kb_doc_list(store: DocStore, kb_id: str) -> list[dict]:
    return [{
        "id": e.id, "filename": e.filename, "file_type": e.file_type,
        "file_size": e.file_size, "chunk_count": e.chunk_count,
        "status": e.status, "error": e.error, "stages": e.stages,
        "override": e.override,
        "created_at": e.created_at, "text_chars": e.text_chars,
        "meta": _doc_meta(e, store),
    } for e in store.list_all(kb_id=kb_id)]


# ── 结构查询 ──

@router.get("/list")
async def kb_list(request: Request):
    """全量知识库平铺列表（含文件夹名，检索测试页 KB 下拉等使用）。"""
    tenant = get_tenant(request)
    session = get_meta_session()
    try:
        folders = {f.id: f.name for f in session.query(DocFolder).filter(DocFolder.tenant_id == tenant).all()}
        kbs = session.query(KnowledgeBase).filter(
            KnowledgeBase.tenant_id == tenant,
        ).order_by(KnowledgeBase.created_at).all()
        stats = _kb_stats(session, tenant)
        out = []
        for k in kbs:
            d = _kb_dict(k, stats.get(k.id))
            d["folder_name"] = folders.get(k.folder_id, "")
            out.append(d)
        return out
    finally:
        session.close()


@router.get("/tree")
async def kb_tree(request: Request):
    """根目录视图：分组文件夹 + 根级知识库 + 默认知识库 id。"""
    tenant = get_tenant(request)
    session = get_meta_session()
    try:
        folders = session.query(DocFolder).filter(DocFolder.tenant_id == tenant).all()
        root_kbs = session.query(KnowledgeBase).filter(
            KnowledgeBase.tenant_id == tenant, KnowledgeBase.folder_id.is_(None),
        ).all()
        # 文件夹内 KB 数
        cnt_rows = (
            session.query(KnowledgeBase.folder_id, func.count(KnowledgeBase.id))
            .filter(KnowledgeBase.tenant_id == tenant, KnowledgeBase.folder_id.isnot(None))
            .group_by(KnowledgeBase.folder_id).all()
        )
        cnt = {fid: c for fid, c in cnt_rows}
        stats = _kb_stats(session, tenant)
        return {
            "default_kb_id": default_kb_id(tenant),
            "folders": [{
                "id": f.id, "name": f.name, "description": f.description or "",
                "kb_count": cnt.get(f.id, 0),
            } for f in folders],
            "root_kbs": [_kb_dict(k, stats.get(k.id)) for k in root_kbs],
        }
    finally:
        session.close()


@router.get("/embed-models")
async def kb_embed_models(request: Request):
    """可用向量模型列表（配置页下拉用）：default = 系统默认模型。

    注意：单段路径，必须在 /{kb_id} 之前注册，否则被其吞掉返回 404。
    """
    get_tenant(request)
    return {
        "default": settings.embedding_model,
        "models": [dict(m) for m in _EMBED_MODEL_OPTIONS],
    }


@router.get("/folder/{folder_id}/kbs")
async def folder_kbs(folder_id: str, request: Request):
    """文件夹视图：文件夹信息 + 其下知识库列表。"""
    tenant = get_tenant(request)
    session = get_meta_session()
    try:
        f = session.query(DocFolder).filter(
            DocFolder.id == folder_id, DocFolder.tenant_id == tenant,
        ).first()
        if not f:
            raise HTTPException(status_code=404, detail="分组文件夹不存在")
        kbs = session.query(KnowledgeBase).filter(
            KnowledgeBase.tenant_id == tenant, KnowledgeBase.folder_id == folder_id,
        ).all()
        stats = _kb_stats(session, tenant)
        return {
            "folder": {"id": f.id, "name": f.name, "description": f.description or ""},
            "kbs": [_kb_dict(k, stats.get(k.id)) for k in kbs],
        }
    finally:
        session.close()


# ── 分组文件夹 CRUD ──

@router.post("/folder")
async def create_folder(request: Request):
    _require_write(request)
    tenant = get_tenant(request)
    body = await request.json()
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="文件夹名称不能为空")
    session = get_meta_session()
    try:
        f = DocFolder(id=_new_id("folder"), tenant_id=tenant, name=name[:_MAX_NAME],
                      description=(body.get("description") or "")[:_MAX_DESC],
                      created_at=datetime.now())
        session.add(f)
        session.commit()
        return {"id": f.id, "name": f.name}
    finally:
        session.close()


@router.put("/folder/{folder_id}")
async def update_folder(folder_id: str, request: Request):
    _require_write(request)
    tenant = get_tenant(request)
    body = await request.json()
    session = get_meta_session()
    try:
        f = session.query(DocFolder).filter(
            DocFolder.id == folder_id, DocFolder.tenant_id == tenant,
        ).first()
        if not f:
            raise HTTPException(status_code=404, detail="分组文件夹不存在")
        if body.get("name"):
            f.name = str(body["name"]).strip()[:_MAX_NAME]
        if body.get("description") is not None:
            f.description = str(body["description"])[:_MAX_DESC]
        session.commit()
        return {"id": f.id, "name": f.name}
    finally:
        session.close()


@router.delete("/folder/{folder_id}")
async def delete_folder(folder_id: str, request: Request):
    """删除分组：其下知识库回归根目录（folder_id 置空），不删数据。"""
    _require_write(request)
    tenant = get_tenant(request)
    session = get_meta_session()
    try:
        f = session.query(DocFolder).filter(
            DocFolder.id == folder_id, DocFolder.tenant_id == tenant,
        ).first()
        if not f:
            raise HTTPException(status_code=404, detail="分组文件夹不存在")
        session.query(KnowledgeBase).filter(
            KnowledgeBase.folder_id == folder_id, KnowledgeBase.tenant_id == tenant,
        ).update({KnowledgeBase.folder_id: None})
        session.delete(f)
        session.commit()
        logger.info(f"🗑️ 分组文件夹已删除（其下 KB 回归根目录）: {folder_id}")
        return {"status": "deleted"}
    finally:
        session.close()


# ── 知识库 CRUD ──

@router.post("")
async def create_kb(request: Request):
    _require_write(request)
    tenant = get_tenant(request)
    body = await request.json()
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="知识库名称不能为空")
    folder_id = body.get("folder_id") or None
    session = get_meta_session()
    try:
        if folder_id:
            f = session.query(DocFolder).filter(
                DocFolder.id == folder_id, DocFolder.tenant_id == tenant,
            ).first()
            if not f:
                raise HTTPException(status_code=400, detail="分组文件夹不存在")
        kb = KnowledgeBase(
            id=_new_id("kb"), tenant_id=tenant, name=name[:_MAX_NAME],
            description=(body.get("description") or "")[:_MAX_DESC],
            folder_id=folder_id,
            strategy="auto", search_method="vector",
            chunk_size=_DEFAULT_CHUNK_SIZE, chunk_overlap=_DEFAULT_CHUNK_OVERLAP,
            top_k=_DEFAULT_TOP_K, delimiter="", parse_method="auto", parse_model="",
            embed_model="",  # 向量模型：空 = 跟随系统默认
            rerank_enabled=False, rerank_model="", rerank_threshold=_DEFAULT_RERANK_THRESHOLD,
            rerank_min=_DEFAULT_RERANK_MIN, min_score=_DEFAULT_MIN_SCORE, hybrid_weight=0.5,
            created_at=datetime.now(),
        )
        session.add(kb)
        session.commit()
        return _kb_dict(kb)
    finally:
        session.close()


@router.get("/{kb_id}")
async def get_kb(kb_id: str, request: Request):
    tenant = get_tenant(request)
    session = get_meta_session()
    try:
        k = _get_kb(tenant, kb_id)
        stats = _kb_stats(session, tenant)
        return _kb_dict(k, stats.get(k.id))
    finally:
        session.close()


@router.put("/{kb_id}")
async def update_kb(kb_id: str, request: Request):
    _require_write(request)
    tenant = get_tenant(request)
    body = await request.json()
    session = get_meta_session()
    try:
        k = session.query(KnowledgeBase).filter(
            KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == tenant,
        ).first()
        if not k:
            raise HTTPException(status_code=404, detail="知识库不存在")
        if body.get("name"):
            k.name = str(body["name"]).strip()[:_MAX_NAME]
        if body.get("description") is not None:
            k.description = str(body["description"])[:_MAX_DESC]
        if "folder_id" in body:
            folder_id = body["folder_id"] or None
            if folder_id:
                f = session.query(DocFolder).filter(
                    DocFolder.id == folder_id, DocFolder.tenant_id == tenant,
                ).first()
                if not f:
                    raise HTTPException(status_code=400, detail="分组文件夹不存在")
            k.folder_id = folder_id
        session.commit()
        return {"id": k.id, "name": k.name, "folder_id": k.folder_id}
    finally:
        session.close()


@router.put("/{kb_id}/config")
async def update_kb_config(kb_id: str, request: Request):
    _require_write(request)
    tenant = get_tenant(request)
    body = await request.json()
    session = get_meta_session()
    try:
        k = session.query(KnowledgeBase).filter(
            KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == tenant,
        ).first()
        if not k:
            raise HTTPException(status_code=404, detail="知识库不存在")
        # 记录切换前的生效向量模型（切换后清旧向量，避免检索命中旧模型残留）
        old_model = (getattr(k, "embed_model", "") or "").strip() or settings.embedding_model
        # 分块/解析参数为知识库上传模板（参数配置页可编辑，上传抽屉预填、本次可覆盖）
        if body.get("strategy") is not None:
            k.strategy = body["strategy"]
        if body.get("search_method") is not None:
            k.search_method = body["search_method"]
        if body.get("chunk_size") is not None:
            k.chunk_size = int(body["chunk_size"])
        if body.get("chunk_overlap") is not None:
            k.chunk_overlap = int(body["chunk_overlap"])
        if body.get("top_k") is not None:
            k.top_k = int(body["top_k"])
        if body.get("delimiter") is not None:
            k.delimiter = str(body["delimiter"])
        if body.get("parse_method") is not None:
            k.parse_method = _normalize_parse_method(str(body["parse_method"]))
        if body.get("parse_model") is not None:
            k.parse_model = str(body["parse_model"])[:32]
        # 重排配置（检索运行时实时生效）
        if body.get("rerank_enabled") is not None:
            k.rerank_enabled = str(body["rerank_enabled"]).lower() in ("1", "true", "yes", "on")
        if body.get("rerank_model") is not None:
            k.rerank_model = str(body["rerank_model"])[:64]
        if body.get("rerank_threshold") is not None:
            try:
                k.rerank_threshold = min(max(float(body["rerank_threshold"]), 0.0), 1.0)
            except (TypeError, ValueError):
                pass
        if body.get("rerank_min") is not None:
            try:
                k.rerank_min = min(max(int(body["rerank_min"]), 1), 100)  # 精排返回 Top-K（运行时再 cap 到 top_k）
            except (TypeError, ValueError):
                pass
        # 检索相似度阈值 / 混合权重（实时生效）
        if body.get("min_score") is not None:
            try:
                k.min_score = min(max(float(body["min_score"]), 0.0), 1.0)
            except (TypeError, ValueError):
                pass
        if body.get("hybrid_weight") is not None:
            try:
                k.hybrid_weight = min(max(float(body["hybrid_weight"]), 0.0), 1.0)
            except (TypeError, ValueError):
                pass
        # 向量模型（需重处理）：白名单校验，防拼错模型名建出坏的 collection
        if body.get("embed_model") is not None:
            em = str(body["embed_model"])[:64]
            if em not in _ALLOWED_EMBED_MODELS:
                raise HTTPException(
                    status_code=400,
                    detail="embed_model 仅支持系统默认（空）、BAAI/bge-small-zh-v1.5、all-MiniLM-L6-v2",
                )
            k.embed_model = em
        session.commit()
        logger.info(f"更新知识库配置: kb_id={kb_id}")
        # 切换向量模型 → 清该库全部模型集合的旧向量（检索命中旧模型残留前强制重处理）。
        # 此操作会让该库向量暂空：前端提示「保存并全部重处理」重建。
        new_model = (k.embed_model or "").strip() or settings.embedding_model
        if old_model != new_model:
            try:
                get_doc_store(tenant_id=tenant).delete_kb_vectors(kb_id)
                logger.info(f"知识库切换向量模型 {old_model} → {new_model}：已清理该库旧向量，需重处理")
            except Exception as e:
                logger.warning(f"清理知识库旧向量失败（kb={kb_id}）: {e}")
        return {"status": "ok", "config": _config_dict(k)}
    finally:
        session.close()


@router.delete("/{kb_id}")
async def delete_kb(kb_id: str, request: Request):
    """删除知识库：级联删文档行 + 原始文件 + Chroma 向量 + KB 行。前端二次强确认。"""
    _require_write(request)
    tenant = get_tenant(request)
    store = get_doc_store(tenant_id=tenant)
    n = await store.delete_kb(kb_id)
    logger.info(f"🗑️ 知识库已删除: kb_id={kb_id}, docs={n}")
    return {"status": "deleted", "docs_deleted": n}


# ── 知识库内文档操作 ──

@router.get("/{kb_id}/docs")
async def kb_docs(kb_id: str, request: Request):
    tenant = get_tenant(request)
    _get_kb(tenant, kb_id)  # 校验存在
    store = get_doc_store(tenant_id=tenant)
    return _kb_doc_list(store, kb_id)


@router.post("/{kb_id}/upload")
async def kb_upload(kb_id: str, request: Request, files: list[UploadFile] = File(...)):
    """上传文档到指定知识库（body 表单可选 override: 本次覆盖解析参数的 JSON 字符串）。"""
    _require_write(request)
    tenant = get_tenant(request)
    _get_kb(tenant, kb_id)
    if len(files) > settings.upload_max_batch:
        raise HTTPException(status_code=400, detail=f"单次最多 {settings.upload_max_batch} 个文件")
    override = None
    try:
        form = await request.form()
        ov = form.get("override")
        if ov:
            override = json.loads(str(ov))
            if not isinstance(override, dict):
                override = None
    except Exception:
        override = None

    results = []
    store = get_doc_store(tenant_id=tenant)
    for file in files:
        filename = file.filename or "untitled"
        raw = await file.read()
        if len(raw) > 20 * 1024 * 1024:
            results.append({"filename": filename, "status": "rejected", "error": "超过 20MB 限制"})
            continue
        try:
            # 只入库不解析：同步跑 preview（图片/扫描件会当场 OCR）会阻塞上传且前端并不使用该预览，
            # 解析统一留给 process 的后台任务（只跑一次）
            entry = await store.add(filename, raw, preview_only=True, kb_id=kb_id, override=override)
            results.append({"filename": filename, "id": entry.id, "status": "pending"})
        except Exception as e:
            results.append({"filename": filename, "status": "error", "error": str(e)[:200]})
    logger.info(f"📤 知识库上传: kb_id={kb_id}, count={len(files)}")
    return {"kb_id": kb_id, "results": results}


def _retrieve_params(body: dict) -> tuple[bool, int | None, str | None]:
    """解析检索测试请求体 → (rerank, top_k, search_method)。"""
    rerank = bool(body.get("rerank", False))
    top_k = body.get("top_k")
    try:
        top_k = int(top_k) if top_k not in (None, "") else None
    except Exception:
        top_k = None
    method = body.get("search_method") or ""
    method = method if method in ("vector", "hybrid") else None
    return rerank, top_k, method


@router.post("/{kb_id}/test-retrieve")
async def kb_test_retrieve(kb_id: str, request: Request):
    """按知识库检索测试：自动用该 KB 配置，top_k / search_method 可临时覆盖。"""
    tenant = get_tenant(request)
    _get_kb(tenant, kb_id)
    body = await request.json()
    q = (body.get("question") or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="请输入测试问题")
    rerank, top_k, method = _retrieve_params(body)
    store = get_doc_store(tenant_id=tenant)
    return await store.test_retrieve(q, rerank=rerank, kb_id=kb_id,
                                     top_k=top_k, search_method=method)


@router.post("/{kb_id}/retrieve")
async def kb_retrieve(kb_id: str, request: Request):
    """按知识库检索（**正式产品端点**）。

    与紧邻的 `/{kb_id}/test-retrieve` **行为完全一致，区别只在语义承诺**：
    那个是给「试检索」调试面板做的、名字里带 `test-`，**不承诺语义稳定**；
    本端点是 MCP 工具 `octoever_kb_search` 的对外落点 —— 一旦有外部调用方，
    参数与返回结构就按兼容处理。

    🔴 **不要为了「去重」把两者合并。** `test-retrieve` 有三处既有调用方
    （本文件按库/按文件夹两处 + `routes_docs.py` 的全局那处），改它等于替调试
    面板改契约。这一对「同实现、两承诺」是有意的，不是重复代码。
    """
    tenant = get_tenant(request)
    _get_kb(tenant, kb_id)
    body = await request.json()
    q = (body.get("question") or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="请输入检索问题")
    rerank, top_k, method = _retrieve_params(body)
    store = get_doc_store(tenant_id=tenant)
    return await store.test_retrieve(q, rerank=rerank, kb_id=kb_id,
                                     top_k=top_k, search_method=method)


@router.post("/folder/{folder_id}/test-retrieve")
async def folder_test_retrieve(folder_id: str, request: Request):
    """按文件夹检索测试：跨其下全部知识库召回（kb_id 列表 $in 过滤）。

    多库场景配置不依赖任何单个库，top_k / search_method 由调用方显式传入。
    """
    tenant = get_tenant(request)
    session = get_meta_session()
    try:
        f = session.query(DocFolder).filter(
            DocFolder.id == folder_id, DocFolder.tenant_id == tenant,
        ).first()
        if not f:
            raise HTTPException(status_code=404, detail="分组文件夹不存在")
        kb_ids = [k.id for k in session.query(KnowledgeBase).filter(
            KnowledgeBase.tenant_id == tenant, KnowledgeBase.folder_id == folder_id,
        ).all()]
    finally:
        session.close()
    if not kb_ids:
        raise HTTPException(status_code=400, detail="该文件夹下暂无知识库")

    body = await request.json()
    q = (body.get("question") or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="请输入测试问题")
    rerank, top_k, method = _retrieve_params(body)
    store = get_doc_store(tenant_id=tenant)
    return await store.test_retrieve(q, rerank=rerank, kb_id=kb_ids,
                                     top_k=top_k, search_method=method)


@router.get("/rerank/models")
async def kb_rerank_models(request: Request):
    """查询 reranker 服务已部署的重排模型（供前端下拉标注可用性）。

    路由顺序在 /{kb_id} 之后，路径 /rerank/models 有两段不会误匹配单段 /{kb_id}。
    reranker 服务不可用时降级为仅默认模型，不阻塞配置页。
    """
    get_tenant(request)
    try:
        from ..schema.retriever import RerankerClient
        return await asyncio.to_thread(RerankerClient().models)
    except Exception as e:
        logger.warning(f"查询重排模型列表失败: {e}")
        return {"deployed": [], "default": "bge-reranker-base"}

"""业务文档 API —— 上传/列表/预览/检索测试/配置/删除。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

from ..utils.doc_store import DocStore, get_doc_store
from .deps import get_tenant

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/docs", tags=["docs"])


def _doc_meta(e, store) -> dict:
    """提取文档元信息（Excel 的 Sheet 数/行数等）。"""
    meta = {}
    if e.file_type in ("xlsx", "xls", "csv"):
        try:
            # 从分块内容推断元信息
            chunks = store.get_chunks(e.id)
            if chunks:
                first = chunks[0].get("full", "") or chunks[0].get("text", "")
                import re
                sheets = re.findall(r"## Sheet: (.+) \((\d+) 行", first)
                if not sheets:
                    sheets = re.findall(r"## Sheet: (.+) \(Q&A 格式, (\d+) 对", first)
                if sheets:
                    meta["sheets"] = len(sheets)
                    meta["total_rows"] = sum(int(s[1]) for s in sheets)
        except Exception:
            pass
    return meta


def _require_upload(request: Request) -> None:
    role = request.scope.get("role", "")
    if role not in ("admin", "super_admin", "analyst"):
        raise HTTPException(status_code=403, detail="需 admin 或 analyst 权限")


# ── 配置（已废弃，兼容默认知识库：读/写均落到默认 KB，前端已改走 /kb/{id}/config） ──

@router.get("/config")
async def get_config(request: Request):
    return get_doc_store(tenant_id=get_tenant(request)).get_config()


@router.put("/config")
async def update_config(request: Request):
    _require_upload(request)
    body = await request.json()
    get_doc_store(tenant_id=get_tenant(request)).set_config(body)
    logger.info(f"更新文档配置（旧接口 → 默认知识库）")
    return {"status": "ok"}


# ── 文档操作 ──

@router.get("")
async def list_docs(request: Request):
    """文档列表。"""
    store = get_doc_store(tenant_id=get_tenant(request))
    return [{"id": e.id, "filename": e.filename, "file_type": e.file_type,
             "file_size": e.file_size, "chunk_count": e.chunk_count,
             "status": e.status, "error": e.error, "stages": e.stages,
             "created_at": e.created_at, "text_chars": e.text_chars,
             "meta": _doc_meta(e, store)} for e in store.list_all()]


@router.post("/upload")
async def upload_docs(request: Request, files: list[UploadFile] = File(...)):
    """上传文档（已废弃，兼容默认知识库：落默认 KB，前端已改走 /kb/{kb_id}/upload）。
    支持批量，最多 200 个。返回预览数据，需调用 process 确认入库。"""
    _require_upload(request)
    if len(files) > 200:
        raise HTTPException(status_code=400, detail="单次最多 200 个文件")
    results = []
    store = get_doc_store(tenant_id=get_tenant(request))
    for file in files:
        filename = file.filename or "untitled"
        raw = await file.read()
        if len(raw) > 20 * 1024 * 1024:
            results.append({"filename": filename, "status": "rejected", "error": "超过 20MB 限制"})
            continue
        try:
            entry = await store.add(filename, raw, preview_only=True)
            preview = DocStore.preview_content(filename, raw)
            results.append({"filename": filename, "id": entry.id, "status": "pending",
                            "preview": preview})
        except Exception as e:
            results.append({"filename": filename, "status": "error", "error": str(e)[:200]})
    logger.info(f"上传文档: count={len(files)}")
    return {"results": results}


@router.post("/{doc_id}/process")
async def process_doc(doc_id: str, request: Request):
    """确认入库：对已上传的待处理文档启动后台处理。"""
    _require_upload(request)
    store = get_doc_store(tenant_id=get_tenant(request))
    entry = await store.process(doc_id)
    if not entry:
        raise HTTPException(status_code=404, detail="文档不存在")
    logger.info(f"确认入库文档: doc_id={doc_id} filename={entry.filename}")
    return {"status": "ok", "id": entry.id, "filename": entry.filename}


@router.get("/{doc_id}")
async def get_doc(doc_id: str, request: Request):
    """文档详情。"""
    entry = get_doc_store(tenant_id=get_tenant(request)).get(doc_id)
    if not entry:
        raise HTTPException(status_code=404, detail="文档不存在")
    return {"id": entry.id, "filename": entry.filename, "file_type": entry.file_type,
            "file_size": entry.file_size, "chunk_count": entry.chunk_count,
            "created_at": entry.created_at}


@router.get("/{doc_id}/content")
async def get_doc_content(doc_id: str, request: Request):
    """原始文本预览。"""
    text = get_doc_store(tenant_id=get_tenant(request)).get_content(doc_id)
    if not text:
        raise HTTPException(status_code=404, detail="文档不存在或为空")
    return {"content": text[:10000]}  # 截断到 1 万字符


@router.get("/{doc_id}/chunks")
async def get_doc_chunks(doc_id: str, request: Request):
    """分块列表。"""
    return get_doc_store(tenant_id=get_tenant(request)).get_chunks(doc_id)


@router.post("/test-retrieve")
async def test_retrieve(request: Request):
    """检索测试（支持 ?rerank=true 启用 Rerank 对比）。"""
    body = await request.json()
    q = body.get("question", "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="请输入测试问题")
    rerank = body.get("rerank", False)
    return await get_doc_store(tenant_id=get_tenant(request)).test_retrieve(q, rerank=rerank)


@router.delete("/{doc_id}")
async def delete_doc(doc_id: str, request: Request):
    """删除文档及索引。"""
    _require_upload(request)
    ok = get_doc_store(tenant_id=get_tenant(request)).remove(doc_id)
    if not ok:
        raise HTTPException(status_code=404, detail="文档不存在")
    logger.info(f"删除文档: doc_id={doc_id}")
    return {"status": "deleted"}


@router.post("/batch-delete")
async def batch_delete(request: Request):
    """批量删除。"""
    _require_upload(request)
    body = await request.json()
    ids = body.get("ids", [])
    store = get_doc_store(tenant_id=get_tenant(request))
    deleted = 0
    for doc_id in ids:
        if store.remove(doc_id):
            deleted += 1
    logger.info(f"批量删除文档: total={len(ids)} deleted={deleted}")
    return {"deleted": deleted, "total": len(ids)}


@router.get("/{doc_id}/table")
async def get_doc_table(doc_id: str, request: Request):
    """Excel/CSV 文件返回结构化表格数据供前端渲染。"""
    store = get_doc_store(tenant_id=get_tenant(request))
    entry = store.get(doc_id)
    if not entry:
        raise HTTPException(status_code=404, detail="文档不存在")
    if entry.file_type not in ("xlsx", "xls", "csv"):
        raise HTTPException(status_code=400, detail="仅 Excel/CSV 支持表格预览")
    content = store.get_content(doc_id)
    # 解析成表格结构
    lines = content.strip().split("\n")
    sheets = []
    current_sheet = {"name": "", "headers": [], "rows": [], "row_count": 0}
    import re
    for line in lines:
        m = re.match(r"## Sheet: (.+) \((\d+) 行", line)
        if m:
            if current_sheet["name"]:
                sheets.append(current_sheet)
            current_sheet = {"name": m.group(1), "headers": [], "rows": [], "row_count": int(m.group(2))}
        elif line.startswith("Q: "):
            # Q&A 格式跳过
            continue
        elif line.startswith("A: "):
            continue
        elif " | " in line:
            row = [v.strip() for v in line.split(" | ")]
            if not current_sheet["headers"]:
                current_sheet["headers"] = row
            else:
                current_sheet["rows"].append(row)
    if current_sheet["name"]:
        sheets.append(current_sheet)
    return {"file_type": entry.file_type, "sheets": sheets}


@router.put("/{doc_id}/chunks/{chunk_index}")
async def update_chunk(doc_id: str, chunk_index: int, request: Request):
    """更新单个分块的内容（重新向量化）。"""
    _require_upload(request)
    body = await request.json()
    new_text = body.get("text", "")
    if not new_text.strip():
        raise HTTPException(status_code=400, detail="分块内容不能为空")
    store = get_doc_store(tenant_id=get_tenant(request))
    ok = await store.update_chunk(doc_id, chunk_index, new_text)
    if not ok:
        raise HTTPException(status_code=500, detail="分块更新失败")
    logger.info(f"更新分块: doc_id={doc_id} chunk_index={chunk_index}")
    return {"status": "ok"}


@router.post("/{doc_id}/reprocess")
async def reprocess_doc(doc_id: str, request: Request):
    """重新处理文档（保留原始文件，重走全流程）。"""
    _require_upload(request)
    store = get_doc_store(tenant_id=get_tenant(request))
    entry = store.get(doc_id)
    if not entry:
        raise HTTPException(status_code=404, detail="文档不存在")
    # 重新读取原始二进制文件（不能走 get_content，它返回的是解析后的文本）
    ext = entry.filename.rsplit(".", 1)[-1] if "." in entry.filename else "txt"
    fp = store._files_dir / f"{doc_id}.{ext}"
    if not fp.exists():
        raise HTTPException(status_code=400, detail=f"原始文件不存在: {fp.name}")
    raw = fp.read_bytes()
    if not raw:
        raise HTTPException(status_code=400, detail="原始文件为空")
    # 透传 kb_id + override：重处理不丢覆盖/解析方式，且不把文档改绑默认知识库
    new_entry = await store.add(entry.filename, raw, kb_id=entry.kb_id, override=entry.override)
    logger.info(f"重新处理文档: doc_id={doc_id} new_id={new_entry.id}")
    return {"status": "ok", "id": new_entry.id, "chunk_count": new_entry.chunk_count}

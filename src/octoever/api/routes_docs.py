"""业务文档 API —— 上传/列表/预览/检索测试/配置/删除。"""

from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

from ..utils.doc_store import DocStore, get_doc_store

router = APIRouter(prefix="/docs", tags=["docs"])


def _doc_meta(e) -> dict:
    """提取文档元信息（Excel 的 Sheet 数/行数等）。"""
    meta = {}
    if e.file_type in ("xlsx", "xls", "csv"):
        try:
            # 从分块内容推断元信息
            store = get_doc_store()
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
    if role not in ("admin", "analyst"):
        raise HTTPException(status_code=403, detail="需 admin 或 analyst 权限")


# ── 配置 ──

@router.get("/config")
async def get_config():
    return get_doc_store().get_config()


@router.put("/config")
async def update_config(request: Request):
    _require_upload(request)
    body = await request.json()
    get_doc_store().set_config(body)
    return {"status": "ok"}


# ── 文档操作 ──

@router.get("")
async def list_docs():
    """文档列表。"""
    store = get_doc_store()
    return [{"id": e.id, "filename": e.filename, "file_type": e.file_type,
             "file_size": e.file_size, "chunk_count": e.chunk_count,
             "status": e.status, "created_at": e.created_at,
             "meta": _doc_meta(e)} for e in store.list_all()]


@router.post("/upload")
async def upload_docs(request: Request, files: list[UploadFile] = File(...)):
    """上传文档（支持批量，最多 10 个）。"""
    _require_upload(request)
    if len(files) > 10:
        raise HTTPException(status_code=400, detail="单次最多 10 个文件")
    results = []
    store = get_doc_store()
    for file in files:
        filename = file.filename or "untitled"
        raw = await file.read()
        if len(raw) > 50 * 1024 * 1024:
            results.append({"filename": filename, "status": "rejected", "error": "超过 50MB 限制"})
            continue
        try:
            entry = await store.add(filename, raw)
            results.append({"filename": filename, "id": entry.id, "status": "ok",
                            "chunk_count": entry.chunk_count})
        except Exception as e:
            results.append({"filename": filename, "status": "error", "error": str(e)[:200]})
    return {"results": results}


@router.get("/{doc_id}")
async def get_doc(doc_id: str):
    """文档详情。"""
    entry = get_doc_store().get(doc_id)
    if not entry:
        raise HTTPException(status_code=404, detail="文档不存在")
    return {"id": entry.id, "filename": entry.filename, "file_type": entry.file_type,
            "file_size": entry.file_size, "chunk_count": entry.chunk_count,
            "created_at": entry.created_at}


@router.get("/{doc_id}/content")
async def get_doc_content(doc_id: str):
    """原始文本预览。"""
    text = get_doc_store().get_content(doc_id)
    if not text:
        raise HTTPException(status_code=404, detail="文档不存在或为空")
    return {"content": text[:10000]}  # 截断到 1 万字符


@router.get("/{doc_id}/chunks")
async def get_doc_chunks(doc_id: str):
    """分块列表。"""
    return get_doc_store().get_chunks(doc_id)


@router.post("/test-retrieve")
async def test_retrieve(request: Request):
    """检索测试（支持 ?rerank=true 启用 Rerank 对比）。"""
    body = await request.json()
    q = body.get("question", "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="请输入测试问题")
    rerank = body.get("rerank", False)
    return await get_doc_store().test_retrieve(q, rerank=rerank)


@router.delete("/{doc_id}")
async def delete_doc(doc_id: str, request: Request):
    """删除文档及索引。"""
    _require_upload(request)
    ok = get_doc_store().remove(doc_id)
    if not ok:
        raise HTTPException(status_code=404, detail="文档不存在")
    return {"status": "deleted"}


@router.post("/batch-delete")
async def batch_delete(request: Request):
    """批量删除。"""
    _require_upload(request)
    body = await request.json()
    ids = body.get("ids", [])
    store = get_doc_store()
    deleted = 0
    for doc_id in ids:
        if store.remove(doc_id):
            deleted += 1
    return {"deleted": deleted, "total": len(ids)}


@router.get("/{doc_id}/table")
async def get_doc_table(doc_id: str):
    """Excel/CSV 文件返回结构化表格数据供前端渲染。"""
    store = get_doc_store()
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


@router.post("/{doc_id}/reprocess")
async def reprocess_doc(doc_id: str, request: Request):
    """重新处理文档（保留原始文件，重走全流程）。"""
    _require_upload(request)
    store = get_doc_store()
    entry = store.get(doc_id)
    if not entry:
        raise HTTPException(status_code=404, detail="文档不存在")
    raw = store.get_content(doc_id)
    if not raw:
        raise HTTPException(status_code=400, detail="原始文件读取失败")
    new_entry = await store.add(entry.filename, raw)
    return {"status": "ok", "id": new_entry.id, "chunk_count": new_entry.chunk_count}

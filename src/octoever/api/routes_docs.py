"""业务文档 API —— 上传/列表/删除。"""

from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

from ..utils.doc_store import get_doc_store

router = APIRouter(prefix="/docs", tags=["docs"])


def _require_analyst(request: Request) -> None:
    role = request.scope.get("role", "")
    if role not in ("admin", "analyst"):
        raise HTTPException(status_code=403, detail="需 admin 或 analyst 权限")


@router.get("")
async def list_docs():
    """已上传文档列表。"""
    return [{"id": e.id, "filename": e.filename, "chunk_count": e.chunk_count,
             "created_at": e.created_at, "size": len(e.content)}
            for e in get_doc_store().list_all()]


@router.post("/upload")
async def upload_doc(request: Request, file: UploadFile = File(...)):
    """上传业务文档。支持 .md .txt .xlsx .csv .pdf .docx。"""
    _require_analyst(request)
    filename = file.filename or "untitled"
    content = (await file.read()).decode("utf-8", errors="replace")

    # 尝试解析非文本格式
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext == "csv":
        content = _parse_csv(content)
    elif ext in ("xlsx", "xls"):
        content = _parse_xlsx(await file.read())
    elif ext == "pdf":
        content = _parse_pdf(await file.read())
    elif ext == "docx":
        content = _parse_docx(await file.read())

    if not content.strip():
        raise HTTPException(status_code=400, detail="文件内容为空")

    entry = get_doc_store().add(filename, content)
    return {"status": "ok", "id": entry.id, "filename": entry.filename,
            "chunk_count": entry.chunk_count}


@router.delete("/{doc_id}")
async def delete_doc(doc_id: str, request: Request):
    """删除文档及其索引。"""
    _require_analyst(request)
    ok = get_doc_store().remove(doc_id)
    if not ok:
        raise HTTPException(status_code=404, detail="文档不存在")
    return {"status": "deleted"}


def _parse_csv(text: str) -> str:
    lines = text.strip().split("\n")
    if len(lines) < 2:
        return text
    result = [f"CSV 文件 ({len(lines)-1} 行数据):"]
    for line in lines[:51]:
        result.append(line)
    return "\n".join(result)


def _parse_xlsx(data: bytes) -> str:
    try:
        import openpyxl
        wb = openpyxl.load_workbook(openpyxl.io.BytesIO(data), read_only=True)
        result = []
        for name in wb.sheetnames:
            ws = wb[name]
            rows = list(ws.iter_rows(values_only=True))
            if rows:
                result.append(f"Sheet: {name} ({len(rows)} 行)")
                for row in rows[:51]:
                    result.append(" | ".join(str(v) if v is not None else "" for v in row))
        return "\n".join(result)
    except Exception as e:
        return f"[XLSX 解析失败: {e}]"


def _parse_pdf(data: bytes) -> str:
    try:
        import pypdf
        reader = pypdf.PdfReader(open("", "rb"))  # placeholder
        # 用内存流
        from io import BytesIO
        reader = pypdf.PdfReader(BytesIO(data))
        text = []
        for page in reader.pages[:10]:
            t = page.extract_text()
            if t:
                text.append(t)
        return "\n\n".join(text) if text else "[PDF 解析为空]"
    except ImportError:
        return "[需安装 pypdf: pip install pypdf]"
    except Exception as e:
        return f"[PDF 解析失败: {e}]"


def _parse_docx(data: bytes) -> str:
    try:
        import docx
        from io import BytesIO
        doc = docx.Document(BytesIO(data))
        text = [p.text for p in doc.paragraphs if p.text.strip()]
        return "\n\n".join(text) if text else "[DOCX 解析为空]"
    except ImportError:
        return "[需安装 python-docx: pip install python-docx]"
    except Exception as e:
        return f"[DOCX 解析失败: {e}]"

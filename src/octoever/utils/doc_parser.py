"""文档格式解析器 —— PDF / DOCX / XLSX / CSV / 图片 OCR。"""

from __future__ import annotations

import logging
import re
import shutil
import threading
from pathlib import Path
from io import BytesIO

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


# ── HTML 提取（网页 / Word「另存为 .doc」的 HTML 格式）──

_HTML_RE_SCRIPT = re.compile(r"(?is)<(script|style)[^>]*>.*?</\1\s*>")
_HTML_RE_HEAD = re.compile(r"(?is)<head[^>]*>.*?</head\s*>")
_HTML_RE_TAG = re.compile(r"(?is)<[^>]+>")


def _strip_html(data: bytes) -> str:
    """HTML → 纯文本：去 script/style/head、剥标签、还原实体、折叠空白。"""
    import html as _html

    text = data.decode("utf-8", errors="replace")
    text = _HTML_RE_SCRIPT.sub(" ", text)
    text = _HTML_RE_HEAD.sub(" ", text)
    text = _HTML_RE_TAG.sub(" ", text)
    text = _html.unescape(text)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines)


# ── 解析方式 ──

PARSE_METHODS = ("auto", "ocr", "vl")   # vl = VL 视觉模型（预留，接入前回退 auto）；text 模式已废弃，传值归一化回 auto


def _normalize_parse_method(v: str | None) -> str:
    """归一化解析方式，非法值回退 auto。"""
    return v if v in PARSE_METHODS else "auto"


# ── 格式分发 ──

def _parse_content(filename: str, raw: bytes, parse_method: str = "auto") -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    pm = _normalize_parse_method(parse_method)
    # VL 视觉解析为预留能力：接入前统一回退自动解析（告警由调用方在 stages 记录）
    if pm == "vl":
        pm = "auto"
    # 内容嗅探：HTML 文件（含 Word/WPS「另存为」的 HTML 格式 .doc）统一去标签提取正文
    _head = raw[:512].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if _head.startswith((b"<html", b"<!doctype")):
        return _strip_html(raw)
    if ext in ("md", "txt", ""):
        return raw.decode("utf-8", errors="replace")
    elif ext == "csv":
        return _parse_csv(raw.decode("utf-8", errors="replace"))
    elif ext in ("xlsx", "xls"):
        return _parse_xlsx(raw)
    elif ext == "pdf":
        if pm == "ocr":
            return _parse_pdf_ocr(raw)
        return _parse_pdf(raw)  # auto：文本优先，无文字层自动 OCR
    elif ext in ("docx", "doc"):
        # docx 直接解析；旧版二进制 .doc 走 python-docx 失败后的 LibreOffice 降级
        # （服务器未装 LibreOffice 时给出清晰报错，而非落进 utf-8 兜底变乱码）
        return _parse_docx(raw)
    elif ext == "pptx":
        # 🔴 **必须有这条**：没有它 `.pptx` 会掉进本函数末尾那条 utf-8 兜底，
        # 把 zip 二进制硬解成乱码 —— 而 `status` 照样是 `ready`（**静默**的假内容）。
        # 下游正好是导出工具 `file_export` 产出的 `.pptx`（2026-10-06 补）。
        return _parse_pptx(raw)
    elif ext in ("jpg", "jpeg", "png", "bmp", "tiff", "tif"):
        return _parse_image(raw)
    return raw.decode("utf-8", errors="replace")


# ── 图片 OCR ──

def _parse_image(data: bytes) -> str:
    """用 RapidOCR 识别图片文字。"""
    ocr = _get_ocr()
    if ocr is None:
        raise RuntimeError("图片 OCR 不可用：pip install rapidocr-onnxruntime")

    import tempfile

    try:
        result, _ = ocr(data)
    except Exception:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp.write(data)
            tmp.flush()
            result, _ = ocr(tmp.name)
        Path(tmp.name).unlink(missing_ok=True)

    if not result:
        raise RuntimeError("图片未识别到文字")
    texts = [item[1] for item in result if item[1]]
    if not texts:
        raise RuntimeError("图片未识别到文字")
    logger.info(f"图片 OCR 完成: {len(texts)} 行文字, {sum(len(t) for t in texts)} 字符")
    return "\n".join(texts)


# ── CSV ──

def _parse_csv(text: str) -> str:
    lines = text.strip().split("\n")
    return "\n".join(lines[:51]) if len(lines) > 1 else text


# ── XLSX ──

def _parse_xlsx(data: bytes) -> str:
    try:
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


# ── PDF ──

def _parse_pdf_text(data: bytes) -> str:
    """仅提取 PDF 内嵌文本层（PyMuPDF → pypdf）；无文字层返回空串，不做 OCR。"""
    def _try_pymupdf(buf: bytes) -> str:
        import pymupdf
        doc = pymupdf.open(stream=buf, filetype="pdf")
        if doc.is_encrypted:
            try:
                doc.authenticate("")
                logger.info("PDF 已用空密码解密")
            except Exception:
                pass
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
        logger.info(f"PDF 文本提取完成(PyMuPDF): {page_count} 页, {len(texts)} 页有文字, {sum(len(t) for t in texts)} 字符")
        return "\n\n".join(texts)

    def _try_pypdf(buf: bytes) -> str:
        import pypdf
        reader = pypdf.PdfReader(BytesIO(buf))
        limit = min(len(reader.pages), 500)
        texts = [p.extract_text() for p in reader.pages[:limit] if p.extract_text()]
        if not texts:
            raise RuntimeError("PDF 无文字内容，可能是扫描件或纯图片 PDF")
        logger.info(f"PDF 文本提取完成(pypdf): {len(texts)} 页, {sum(len(t) for t in texts)} 字符")
        return "\n\n".join(texts)

    for name, fn in [("PyMuPDF", _try_pymupdf), ("pypdf", _try_pypdf)]:
        try:
            return fn(data)
        except ImportError:
            continue
        except Exception as e:
            logger.warning(f"PDF 文本提取 {name} 失败: {e}，尝试降级...")
    logger.warning("PDF 无文字层（可能是扫描件或纯图片 PDF），文本模式不进行 OCR")
    return ""


def _parse_pdf_ocr(data: bytes) -> str:
    """渲染整页 PNG + RapidOCR（扫描件识别）。OCR 不可用或无文字时 raise。"""
    ocr = _get_ocr()
    if ocr is None:
        raise RuntimeError("PDF OCR 不可用：pip install rapidocr-onnxruntime")
    try:
        import pymupdf

        doc = pymupdf.open(stream=data, filetype="pdf")
        all_texts: list[str] = []
        limit = min(doc.page_count, 50)
        # dpi=100（原 150）：像素量约为 44%，降低扫描件 OCR 的内存峰值，
        # 避免 512M 容器处理扫描件时被 OOM kill。清晰度略降，常规识别足够。
        for page in doc[:limit]:
            pix = page.get_pixmap(dpi=100)
            img_bytes = pix.tobytes("png")
            result, _ = ocr(img_bytes)
            if result:
                page_texts = [item[1] for item in result if item[1]]
                if page_texts:
                    all_texts.append("\n".join(page_texts))
        doc.close()

        if not all_texts:
            raise RuntimeError("OCR 未识别到文字")
        text = "\n\n".join(all_texts)
        logger.info(f"PDF OCR 完成: {len(all_texts)}/{limit} 页有文字, {len(text)} 字符")
        return text
    except Exception as ocr_e:
        raise RuntimeError(f"PDF OCR 失败: {ocr_e}") from ocr_e


def _parse_pdf(data: bytes) -> str:
    """自动解析：文本层优先，无文字层自动降级 OCR（扫描件）。"""
    text = _parse_pdf_text(data)
    if text:
        return text
    return _parse_pdf_ocr(data)


# ── DOCX ──

def _parse_docx(data: bytes) -> str:
    try:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError:
        raise RuntimeError(
            "Word 文档解析需要 python-docx：\n"
            "  pip install python-docx"
        )
    try:
        doc = docx.Document(BytesIO(data))
        # 🔴 **按正文顺序**遍历（段落 + 表格），⛔ 不能只取 `doc.paragraphs`：
        # 那个属性**只含 body 级段落**，表格里的文字一个都读不到，而它照样返回
        # 非空文本 ⇒ `status` 是 `ready`（**静默的内容损失**，用户问"表里那行是多少"
        # 时模型会说"文件里没有提"）。
        # ⚠️ 本仓自己的导出工具（`utils/doc_export.py`）会把 Markdown 表格写成
        # **真 Word 表格** ⇒ 这条回路的完整性直接取决于这里读不读表格（2026-10-06 补）。
        from docx.oxml.ns import qn

        texts: list[str] = []
        for child in doc.element.body.iterchildren():
            if child.tag == qn("w:p"):
                t = Paragraph(child, doc).text.strip()
                if t:
                    texts.append(t)
            elif child.tag == qn("w:tbl"):
                for row in Table(child, doc).rows:
                    texts.append(" | ".join(c.text.strip() for c in row.cells))
        texts = [t for t in texts if t]
        if not texts:
            raise RuntimeError("Word 文档解析为空（文档可能无文字内容）")
        return "\n\n".join(texts)
    except Exception as e:
        if shutil.which("soffice") or shutil.which("libreoffice"):
            return _parse_doc_via_libreoffice(data)
        raise RuntimeError(
            "此文件为旧版 .doc 格式，python-docx 无法解析。请安装 LibreOffice：\n"
            "  macOS: brew install --cask libreoffice\n"
            "  Linux: sudo apt install libreoffice-writer\n"
            "  或将文件用 Word/WPS 另存为 .docx 格式后重新上传"
        ) from e


def _parse_pptx(data: bytes) -> str:
    """PPTX → 纯文本：**逐页**取所有形状里的文字，表格按行拼成 `a | b`。

    🔴 分页标记 `【第 N 页】` 是刻意的：演示稿的语义单位是**页**，丢掉页边界的文本
    在检索/注入时会把两页的内容连成一句（"这页在讲什么"这类问题就答不对）。
    ⚠️ 形状里的**图片不解析**（同 §2：图片是第三类，既不解析也不检索）。
    """
    try:
        from pptx import Presentation
    except ImportError:
        raise RuntimeError("PPTX 解析需要 python-pptx：\n  pip install python-pptx")
    try:
        prs = Presentation(BytesIO(data))
    except Exception as e:
        raise RuntimeError(f"PPTX 解析失败（文件可能已损坏）：{e}") from e

    pages: list[str] = []
    for i, slide in enumerate(prs.slides, 1):
        texts: list[str] = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
                texts.append(shape.text_frame.text.strip())
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    texts.append(" | ".join(c.text.strip() for c in row.cells))
        if texts:
            pages.append(f"【第 {i} 页】\n" + "\n".join(texts))
    if not pages:
        raise RuntimeError("PPTX 解析为空（各页都没有文字）")
    logger.info(f"PPTX 解析完成: {len(pages)} 页有文字, {sum(len(p) for p in pages)} 字符")
    return "\n\n".join(pages)


def _parse_doc_via_libreoffice(data: bytes) -> str:
    """通过 LibreOffice 命令行将 .doc 转为纯文本。"""
    import tempfile
    import subprocess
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

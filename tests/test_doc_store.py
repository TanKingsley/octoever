"""测试 doc_store 核心解析函数。"""

from __future__ import annotations

import io
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# _detect_type
# ---------------------------------------------------------------------------

def test_detect_type_known():
    from octoever.utils.doc_store import _detect_type

    assert _detect_type("file.pdf") == "pdf"
    assert _detect_type("file.PDF") == "pdf"
    assert _detect_type("file.docx") == "docx"
    assert _detect_type("file.csv") == "csv"
    assert _detect_type("file.xlsx") == "xlsx"
    assert _detect_type("file.md") == "md"
    assert _detect_type("file.txt") == "txt"
    assert _detect_type("scan.jpg") == "jpg"
    assert _detect_type("photo.png") == "png"
    assert _detect_type("IMAGE.JPEG") == "jpeg"


def test_detect_type_unknown_falls_back_to_txt():
    from octoever.utils.doc_store import _detect_type

    assert _detect_type("file.xyz") == "txt"
    assert _detect_type("noextension") == "txt"


# ---------------------------------------------------------------------------
# _hash_text
# ---------------------------------------------------------------------------

def test_hash_text_stable():
    from octoever.utils.doc_store import _hash_text

    h1 = _hash_text("hello world test")
    h2 = _hash_text("hello world test")
    assert h1 == h2
    assert len(h1) == 12


def test_hash_text_truncates():
    from octoever.utils.doc_store import _hash_text

    # _hash_text 取前 500 字符
    text_template = "hello" * 100
    h = _hash_text(text_template)
    assert len(h) == 12
    # 加后缀不影响（500 字符后截断）
    longer = text_template + "extra"
    assert _hash_text(text_template) == _hash_text(longer)


# ---------------------------------------------------------------------------
# _tokenize
# ---------------------------------------------------------------------------

def test_tokenize_chinese():
    from octoever.utils.doc_chunker import _tokenize

    tokens = _tokenize("统计昨日的订单总量")
    assert "统计" in tokens or "昨" in tokens or "日" in tokens
    assert len(tokens) > 2


def test_tokenize_english():
    from octoever.utils.doc_chunker import _tokenize

    tokens = _tokenize("hello world test")
    assert "hello" in tokens
    assert "world" in tokens
    assert "test" in tokens


def test_tokenize_mixed():
    from octoever.utils.doc_chunker import _tokenize

    tokens = _tokenize("用户 user123 登录 time")
    assert len(tokens) >= 5


# ---------------------------------------------------------------------------
# _parse_csv
# ---------------------------------------------------------------------------

def test_parse_csv_basic():
    from octoever.utils.doc_parser import _parse_csv

    result = _parse_csv("a,b,c\n1,2,3\n4,5,6")
    assert "a,b,c" in result
    assert "1,2,3" in result


def test_parse_csv_truncates_large():
    from octoever.utils.doc_parser import _parse_csv

    lines = [f"col{i}" + ",x" * 5 for i in range(100)]
    text = "\n".join(lines)
    result = _parse_csv(text)
    assert result.count("\n") <= 51  # 含也最多 51 行


def test_parse_csv_single_line():
    from octoever.utils.doc_parser import _parse_csv

    result = _parse_csv("single,line")
    assert "single,line" in result


# ---------------------------------------------------------------------------
# _parse_content (txt / md / csv routing)
# ---------------------------------------------------------------------------

def test_parse_content_txt():
    from octoever.utils.doc_parser import _parse_content

    text = _parse_content("file.txt", b"hello world\nline two")
    assert "hello world" in text
    assert "line two" in text


def test_parse_content_md():
    from octoever.utils.doc_parser import _parse_content

    text = _parse_content("readme.md", b"# Title\n\nSome **bold** text")
    assert "# Title" in text
    assert "**bold**" in text


def test_parse_content_csv():
    from octoever.utils.doc_parser import _parse_content

    text = _parse_content("data.csv", b"name,age\nAlice,30\nBob,25")
    assert "Alice,30" in text


def test_parse_content_unknown_ext():
    from octoever.utils.doc_parser import _parse_content

    text = _parse_content("file.xyz", "纯文本".encode("utf-8"))
    assert "纯文本" in text


# ---------------------------------------------------------------------------
# _parse_xlsx
# ---------------------------------------------------------------------------

def test_parse_xlsx_empty():
    from octoever.utils.doc_parser import _parse_xlsx

    # 空 xlsx 文件（最小有效 xlsx）
    empty_xlsx = (
        b"PK\x03\x04\x14\x00\x00\x00\x00\x00"
    )
    result = _parse_xlsx(empty_xlsx)
    assert "XLSX" in result or "失败" in result or "为空" in result


@pytest.mark.skipif("openpyxl" not in sys.modules, reason="openpyxl not imported yet")
def test_parse_xlsx_basic():
    """创建有效的 xlsx 并测试解析。"""
    from octoever.utils.doc_parser import _parse_xlsx

    try:
        import openpyxl
    except ImportError:
        pytest.skip("openpyxl not installed")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws["A1"] = "名称"
    ws["B1"] = "金额"
    ws["A2"] = "张三"
    ws["B2"] = 1000

    buf = io.BytesIO()
    wb.save(buf)
    data = buf.getvalue()

    result = _parse_xlsx(data)
    assert "Sheet: Sheet1" in result
    assert "名称" in result
    assert "张三" in result


# ---------------------------------------------------------------------------
# _parse_pdf
# ---------------------------------------------------------------------------

def test_parse_pdf_text_based():
    """测试有文本层的 PDF。"""
    from octoever.utils.doc_parser import _parse_pdf

    try:
        import pymupdf
    except ImportError:
        pytest.skip("pymupdf not installed")

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 50), "Hello World PDF Test", fontsize=12)
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    data = buf.getvalue()

    result = _parse_pdf(data)
    assert "Hello World" in result


def test_parse_pdf_invalid_data():
    """损坏的 PDF 应该报错。"""
    from octoever.utils.doc_parser import _parse_pdf

    with pytest.raises(RuntimeError, match="PDF 解析失败|PDF OCR 失败"):
        _parse_pdf(b"not a pdf file content")


# ---------------------------------------------------------------------------
# _parse_image (OCR)
# ---------------------------------------------------------------------------

@pytest.mark.slow
def test_parse_image_ocr():
    """用 RapidOCR 识别图片文字。"""
    from octoever.utils.doc_parser import _parse_image, _get_ocr

    ocr = _get_ocr()
    if ocr is None:
        pytest.skip("RapidOCR not available")

    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        pytest.skip("PIL not installed")

    # 尝试用系统字体生成图片（OCR 需要大字体才准）
    font = None
    for fp in ("/System/Library/Fonts/PingFang.ttc",
               "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            font = ImageFont.truetype(fp, 36)
            break
        except Exception:
            continue

    img = Image.new("RGB", (800, 100), "white")
    draw = ImageDraw.Draw(img)
    draw.text((10, 20), "OCR测试", font=font, fill="black") if font else \
        draw.text((10, 20), "OCR test", fill="black")

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    data = buf.getvalue()

    result = _parse_image(data)
    assert len(result) > 0  # 只要不报错且有内容就算通过


# ---------------------------------------------------------------------------
# _get_ocr singleton
# ---------------------------------------------------------------------------

def test_get_ocr_singleton():
    """OCR 单例测试 —— 多次调用返回同一实例。"""
    from octoever.utils.doc_parser import _get_ocr, _ocr_engine, _ocr_failed

    # 如果 OCR 可用就测试，否则验证不会崩溃
    ocr1 = _get_ocr()
    ocr2 = _get_ocr()
    assert ocr1 is ocr2  # 两次调用应该返回同一个实例

    if ocr1 is None:
        assert _ocr_failed is True
    else:
        assert _ocr_engine is not None


# ---------------------------------------------------------------------------
# DocEntry / _detect_type 边界
# ---------------------------------------------------------------------------

def test_detect_type_edge_cases():
    from octoever.utils.doc_store import _detect_type

    assert _detect_type("a.b.c.pdf") == "pdf"
    assert _detect_type("") == "txt"
    assert _detect_type(".hidden") == "txt"


# ---------------------------------------------------------------------------
# _split_chunks
# ---------------------------------------------------------------------------

def test_split_chunks_basic():
    from octoever.utils.doc_chunker import _split_chunks

    text = "这是测试文本。" * 500
    chunks = _split_chunks(text, chunk_size=50, overlap=5)
    assert len(chunks) > 1
    for chunk in chunks:
        assert len(chunk) <= 50

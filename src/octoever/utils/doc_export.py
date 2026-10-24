"""文档生成器 —— Markdown 子集 → docx / xlsx / pdf / pptx / md / txt / csv。

与 `utils/doc_parser.py` **成对**：那个读，这个写。写侧**不预设报告长什么样** ——
输入只有一段文本（模型写的 Markdown），输出一个文件字节流。用户诉求是
「项目里有很多数据报告/文件生成能力」，而**通用的那个不预设你的报告形状**
（`docs/archive/agent-attachment-design.md` §9）。

🔴 **为什么落 `utils/` 而不是 `agent/`**：`agent/` 的 AST 进口白名单
（`tests/test_agent_tools.py::_violations`，用 `ast.walk` **连函数内的惰性 import 也扫**）
只放行 `fastapi/pydantic/langchain_*/httpx/sqlalchemy` 这几个第三方库 ⇒
在 `agent/*.py` 里 `import docx` 会**当场变红**。而 `utils/` 是整个放行的。

## 支持四类"版式容器" + 三种纯文本

| 格式 | 谁写 | 实测要点 |
|---|---|---|
| `docx` | python-docx | 🔴 必须给样式挂 `w:eastAsia`，否则中文走西文字体 |
| `xlsx` | openpyxl | **每个表格一个 sheet**；表头样式照 `api/routes_query.py:1274-1280` |
| `pdf` | pymupdf (`Story`) | 🔴 **只认文件路径**（`DocumentWriter` 不吃 BytesIO）⇒ 走临时文件 |
| `pptx` | python-pptx | `slide_layouts[1]` = 标题+内容 |
| `md` / `txt` | 直接落原文 | —— |
| `csv` | 手写 | 🔴 带 BOM（`utf-8-sig`），照 `routes_query.py:1252` 那条 Excel 兼容先例 |

## 三个量出来的事实（⛔ 别凭印象改）

1. **PDF 单份约 3.5MB**：`Story` 会把 PyMuPDF **自带**的 CJK 回退字体整份嵌进去。
   实测 `doc.subset_fonts()` **反而变大**（3532KB → 3937KB，+11%）⇒ ⛔ 别加它。
   这 3.5MB 是**可移植性的代价**：容器里通常没有中文字体，靠的就是它自带的这份
   ⇒ ⛔ 别为了省体积换成系统字体（服务器上不存在，换完就是"中文全是豆腐块"）。
2. `xlsx`/`docx`/`pptx` 都在 **30KB 量级**（同一个 8 段内容实测）。
3. **中文一切正常**：四条路都回读过文本，中文保真（`pdf` 连表格里的 `列A` 都在）。

## 输入格式（Markdown 子集，逐条都是"模型写得出、我们认得出"）

- `#` / `##` / `###` → 标题（`####` 及更深按三级处理）
- `- ` / `* ` / `+ ` → 无序列表；`1. ` / `1) ` → 有序列表（连续项并成一个列表块）
- `| a | b |` 且**下一行是 `|---|` 分隔行** → 表格（首行是表头）
- 空行分隔段落；其余非空行 → 段落
- `**粗体**`：`docx` 走真 run 级加粗、`pdf` 走 `<b>`；其余格式**剥掉标记**（⛔ 不原样留着 `**`）
- ``` ```lang ``` 围栏 → 代码块（等宽排版）；其中 ``` ```mermaid ``` **有渲染器时转成图片**，
  没有就**原样保留成代码块**（⛔ 不丢、也不报错）
- ``` ```chart ``` 围栏 → **数据图表**。源码只是一份"列名映射"（见 `chart_spec.py`），
  图片由 `chart_render` 按**当次的结果集**画好放进 `images`；画不出来就同 Mermaid 一样
  原样保留成代码块（`code` 语言标记 `chart`）
- `![说明](地址)` **独占一行** → 图片。地址只认两种：`data:image/...;base64,` 内联，
  或 `images` 入参里给的键。🔴 **http(s) 一律不取** —— 导出侧不做网络请求（SSRF 红线）

⚠️ `xlsx` / `csv` **没有图**（表格软件里插图没有意义，且会撑爆 sheet）⇒ 图片块被跳过；
`md` / `txt` 落**原文**，Mermaid 源码原样留着，在 GitHub / Typora 里照样能渲染。

⚠️ **不认识的东西不丢**：没有表格时 `xlsx` 也不报错，全部内容进「正文」表；
`csv` 是**唯一**会对形状报错的（一段散文存成 csv 没有意义）⇒ 报错文案由调用方回给模型，
让它补一张表 —— 这正是"工具永不抛、把原因写成句子"的那条约定。
"""

from __future__ import annotations

import io
import logging
import re
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

#: 支持的导出格式 —— 与磁盘后缀**逐字相同**（`export(c, "docx")` ⇒ `.docx`）。
#: 🔴 `pptx` 不在 `agent/attachments.ALLOWED_EXTS` 里（那是**上传**的白名单），
#: 导出侧不受它管；但落库后 B/C 期会按 ext 决定要不要解析/检索 ⇒ 见 `doc_parser`
#: 里补的那条 pptx 分支（2026-10-06：补上，否则导出的 pptx 会被当文本硬解成乱码）。
EXPORT_FORMATS: tuple[str, ...] = ("docx", "xlsx", "pdf", "pptx", "md", "txt", "csv")

#: 纯文本三兄弟：直接落原文，不做版式转换。
TEXT_FORMATS: frozenset[str] = frozenset({"md", "txt"})

#: docx 的中文字体提示。⚠️ 只是**提示**：字库缺失时 Word/WPS 会自己替代，
#: 而正文本身是 Unicode ⇒ 换掉这个名字不影响内容，只影响观感。
CJK_FONT = "微软雅黑"

#: 页边距（PDF，pt）与 A4。
PDF_MARGIN = 50

#: PDF 里图片的最大宽度（pt）。A4 595 − 左右边距 100 = 495，留 15pt 余量。
PDF_IMG_WIDTH = 480


class ExportError(Exception):
    """导出失败（格式不支持 / 内容形状不合 / 缺库）。

    🔴 **不是给 HTTP 层直接冒泡的**：调用方（agent 工具）按"永不抛"的约定
    把它转成一句给模型看的**中文句子**（`str(e)` 就是那句话）。
    """


# ═══════════════════════════════════════════════════════════
#  Markdown 子集 → 块序列（**只解析一次，四种版式各自渲染**）
# ═══════════════════════════════════════════════════════════

_H_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_UL_RE = re.compile(r"^\s*[-*+]\s+(.*)$")
_OL_RE = re.compile(r"^\s*\d+[.)]\s+(.*)$")
_ROW_RE = re.compile(r"^\s*\|(.+)\|\s*$")
_SEP_RE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
#: 围栏代码块：```` ``` ```` 或 `~~~`，允许带语言标记（`mermaid` 有特殊待遇）。
_FENCE_RE = re.compile(r"^\s*(```+|~~~+)\s*([A-Za-z0-9_+.\-]*)\s*$")
#: 独占一行的图片。**行内混排不认**（"文字 ![图](x) 文字" 仍是段落）。
_IMG_RE = re.compile(r"^!\[([^\]]*)\]\(\s*([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\s*\)$")
#: 只认这四种位图 MIME；其余（svg 等）不认 —— 嵌入端不一定支持矢量。
_DATA_URI_RE = re.compile(r"^data:image/(png|jpe?g|gif|webp);base64,([A-Za-z0-9+/=\s]+)$", re.I)

#: 单张图上限。🔴 不是防爆炸，是防"一张 30MB 的截图把整份 PDF 顶到 40MB"，
#: 那种文件在邮件和门户里都传不过去，而模型不会意识到这一点。
MAX_IMAGE_BYTES = 8 * 1024 * 1024

#: 块 = `("h", 级别, 文本)` / `("p", 文本)` / `("list", 有序?, [项])` / `("table", [[单元格]])`
#:    / `("code", 语言, 源码)` / `("image", 说明, 图片字节)`
Block = tuple


def _cells(line: str) -> list[str]:
    m = _ROW_RE.match(line)
    return [c.strip() for c in (m.group(1) if m else "").split("|")]


def mermaid_key(source: str) -> str:
    """Mermaid 源码 → `images` 字典的键。

    🔴 **由源码算出来，不是模型编的**：模型先写围栏块，渲染器按同一函数算出键，
    两边不需要约定命名 —— 也就不会出现"键对不上、图静默丢失"。
    `mermaid_render.py` 用的就是这个函数（唯一一份）。
    """
    import hashlib

    return "mermaid:" + hashlib.sha1((source or "").strip().encode("utf-8")).hexdigest()[:16]


def chart_key(source: str) -> str:
    """```` ```chart ```` 围栏源码 → `images` 字典的键。

    与 `mermaid_key` 同形、同一套理由（由源码算，两边不约定命名）。
    ⚠️ **渲染结果依赖数据**（同一份 spec、换一次查询就是另一张图），但键只由
    **源码**算 —— 这是对的：一次导出里同一份源码只可能对应"当次"的那一份结果集，
    而键的作用域就是这一次导出。⛔ 别把数据掺进键里（那会让"同 spec 复用"失效，
    且数据可能几百行，哈希也挡不住这种浪费）。
    """
    import hashlib

    return "chart:" + hashlib.sha1((source or "").strip().encode("utf-8")).hexdigest()[:16]


def _img_mime(data: bytes) -> str:
    """按魔术字节认图片类型。⛔ 不引入 Pillow —— 只为加一个 `<img>` 的 mime 不值当。"""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/png"          # 认不出就当 PNG：渲染器产出的就是 PNG


def image_bytes(url: str, images: dict[str, bytes] | None = None) -> bytes | None:
    """图片地址 → 字节。**只认两种来源**，其余一律 `None`：

    1. `images` 入参里**按地址原样**给的键（渲染器 / 调用方塞进来的）；
    2. `data:image/...;base64,` 内联。

    🔴 **http(s) 永不取**：导出侧不做任何网络请求。理由不是性能，是 SSRF ——
    Markdown 正文是**模型写的**，让它决定平台去 GET 哪个地址，等于把内网探测的
    入口开在了"导出一份文件"这个看起来无害的动作上。
    """
    if images and url in images:
        blob = images[url]
        return blob if blob and len(blob) <= MAX_IMAGE_BYTES else None
    m = _DATA_URI_RE.match(url or "")
    if not m:
        return None
    import base64

    try:
        blob = base64.b64decode(m.group(2), validate=True)
    except (ValueError, TypeError):
        return None
    return blob if blob and len(blob) <= MAX_IMAGE_BYTES else None


def _blocks(content: str, images: dict[str, bytes] | None = None) -> list[Block]:
    """Markdown 子集 → 块序列。**不做嵌套**（列表里的列表、表格里的列表都不认）。

    `images`：Mermaid 源码键（`mermaid_key`）或图片地址 → 图片字节。**只在这里查一次**，
    下游四个 writer 拿到的都是最终块（要么是 `("image", ...)`，要么已降级成代码块）。
    """
    images = images or {}
    lines = (content or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[Block] = []
    i = 0
    while i < len(lines):
        raw = lines[i]
        line = raw.strip()

        if not line:
            i += 1
            continue

        # 围栏代码块 —— **必须在表格/列表之前判**：`|` 开头的代码行不该被吃成表格
        m = _FENCE_RE.match(line)
        if m:
            i += 1
            body: list[str] = []
            while i < len(lines) and not _FENCE_RE.match(lines[i].strip()):
                body.append(lines[i].rstrip())
                i += 1
            i += 1                                  # 收尾围栏；没有也照样收，⛔ 不吞后文
            source = "\n".join(body)
            if not source.strip():
                continue
            if m.group(2).lower() == "mermaid":
                blob = images.get(mermaid_key(source))
                if blob:
                    out.append(("image", "流程图", blob))
                else:
                    # 没开渲染（或渲染失败）⇒ 降级成代码块。模型写的源码一字不丢。
                    out.append(("code", "mermaid", source))
                continue
            if m.group(2).lower() == "chart":
                # 数据图表：平台按「最近一次查询结果 + 这份映射」画出来。
                # 拿不到图（没查过数 / 列名对不上 / 没开渲染）⇒ 源码一字不丢地保留，
                # 由 `file_export` 把原因告诉模型 —— 这里只负责"有就用、没有就留"。
                blob = images.get(chart_key(source))
                if blob:
                    out.append(("image", "数据图表", blob))
                else:
                    out.append(("code", "chart", source))
                continue
            out.append(("code", m.group(2).lower(), source))
            continue

        # 独占一行的图片
        m = _IMG_RE.match(line)
        if m:
            alt, url = m.group(1).strip(), m.group(2)
            blob = image_bytes(url, images)
            if blob:
                out.append(("image", alt, blob))
            else:
                logger.warning("📄 导出时跳过一张图片（不认识的地址或未随文提供）：%s", url[:80])
                out.append(("p", alt or url))
            i += 1
            continue

        m = _H_RE.match(line)
        if m:
            # `####` 及更深没有对应的版式档位 ⇒ 一律压到三级
            out.append(("h", min(len(m.group(1)), 3), m.group(2).strip()))
            i += 1
            continue

        # 表格：**必须**有 `|---|` 分隔行才算（否则一段以 `|` 开头的普通文本会被吃掉）
        if _ROW_RE.match(line) and i + 1 < len(lines) and _SEP_RE.match(lines[i + 1]):
            rows = [_cells(line)]
            i += 2
            while i < len(lines) and _ROW_RE.match(lines[i].strip()):
                rows.append(_cells(lines[i]))
                i += 1
            out.append(("table", rows))
            continue

        m = _UL_RE.match(line) or _OL_RE.match(line)
        if m:
            ordered = bool(_OL_RE.match(line))
            items = []
            while i < len(lines):
                cur = lines[i].strip()
                mm = (_OL_RE if ordered else _UL_RE).match(cur)
                if not mm:
                    break
                items.append(mm.group(1).strip())
                i += 1
            out.append(("list", ordered, items))
            continue

        out.append(("p", line))
        i += 1
    return out


def _plain(text: str) -> str:
    """剥掉行内标记（粗体星号）。⛔ 别让 `**` 原样出现在 pptx/xlsx/csv 里。"""
    return _BOLD_RE.sub(r"\1", text or "")


def _runs(text: str) -> list[tuple[str, bool]]:
    """按 `**粗体**` 切成 `[(片段, 是否加粗)]` —— 只有 docx 用得上真 run。"""
    out, pos = [], 0
    for m in _BOLD_RE.finditer(text or ""):
        if m.start() > pos:
            out.append((text[pos:m.start()], False))
        out.append((m.group(1), True))
        pos = m.end()
    if pos < len(text or ""):
        out.append((text[pos:], False))
    return out or [(text or "", False)]


# ═══════════════════════════════════════════════════════════
#  可用性（按**装了什么**决定，⛔ 不是按代码里写了什么）
# ═══════════════════════════════════════════════════════════

def _missing(fmt: str) -> str:
    """这一路要的那个库能不能导进来？不能 ⇒ 返回缺的包名（`""` = 能用）。

    🔴 存在的理由不是"优雅降级"，而是**别让模型收到一个它无法理解的 500**：
    本机/容器可能没装 `docs` extras，那时该说的话是"这个格式在当前部署不可用"，
    ⛔ 不是"内部错误"。工具的 description 里那份清单也由此函数现算。
    """
    need = {"docx": "python-docx", "xlsx": "openpyxl", "pdf": "pymupdf", "pptx": "python-pptx"}
    if fmt in TEXT_FORMATS:
        return ""
    if fmt == "csv":
        return ""
    pkg = need.get(fmt)
    if not pkg:
        return ""
    mod = {"docx": "docx", "xlsx": "openpyxl", "pdf": "pymupdf", "pptx": "pptx"}[fmt]
    try:
        __import__(mod)
        return ""
    except Exception:  # noqa: BLE001 —— 装不上/坏安装都算"没有"
        return pkg


def available_formats() -> list[str]:
    """当前部署**真的**能导出的格式（按 `EXPORT_FORMATS` 的稳定顺序，⛔ 不排序）。"""
    return [f for f in EXPORT_FORMATS if not _missing(f)]


# ═══════════════════════════════════════════════════════════
#  各版式
# ═══════════════════════════════════════════════════════════

def _write_docx(blocks: list[Block], title: str) -> bytes:
    import docx
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt

    d = docx.Document()

    # 🔴 中文的**唯一**必做一步：`w:eastAsia` 不挂上，中文会走西文字体那条线
    # （`font.name` 只管西文）。样式名按默认模板取，取不到就跳过那一条。
    for sn in ("Normal", "Heading 1", "Heading 2", "Heading 3",
               "List Bullet", "List Number", "Title"):
        try:
            st = d.styles[sn]
        except KeyError:      # 模板变了/样式被删 —— 不值得让整份导出失败
            continue
        st.font.name = CJK_FONT
        st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), CJK_FONT)

    if title:
        d.add_heading(title, level=0)

    first = True
    for b in blocks:
        if b[0] == "h":
            if first and title and b[1] == 1 and _plain(b[2]) == title:
                first = False     # 正标题与文档标题同一句 ⇒ 不重复渲染
                continue
            d.add_heading(_plain(b[2]), level=b[1])
        elif b[0] == "p":
            p = d.add_paragraph()
            for seg, bold in _runs(b[1]):
                p.add_run(seg).bold = bold
        elif b[0] == "list":
            style = "List Number" if b[1] else "List Bullet"
            for item in b[2]:
                p = d.add_paragraph(style=style)
                for seg, bold in _runs(item):
                    p.add_run(seg).bold = bold
        elif b[0] == "table":
            rows = b[1]
            if not rows:
                continue
            t = d.add_table(rows=len(rows), cols=max(len(r) for r in rows),
                            style="Table Grid")
            for ri, row in enumerate(rows):
                for ci, cell in enumerate(row):
                    t.cell(ri, ci).text = _plain(cell)
                    if ri == 0:                      # 表头加粗
                        for para in t.cell(ri, ci).paragraphs:
                            for run in para.runs:
                                run.bold = True
        elif b[0] == "image" and b[2]:
            # 🔴 只缩不放：宽 6 英寸是 A4 正文宽；**竖长的图**（流程图常见）
            # 若按 6 英寸定宽会算出十几英寸的高，一页放不下 —— 改由高度定宽。
            width = 6.0
            size = _png_size(b[2])
            if size and size[1] > 0 and 6.0 * size[1] / size[0] > 8.5:
                width = 8.5 * size[0] / size[1]      # A4 可打印高约 9.7 英寸，留余量
            d.add_picture(io.BytesIO(b[2]), width=Inches(width))
        elif b[0] == "code":
            p = d.add_paragraph()
            run = p.add_run(b[2])
            run.font.name = "Consolas"
            run.font.size = Pt(9)
            run.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), CJK_FONT)
        first = False

    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _sheet_name(blocks: list[Block], idx: int, fallback: str) -> str:
    """表格的 sheet 名：**最近一个上文标题**，否则 `表格N`。

    Excel 的硬限制：≤31 字符，且不允许 `[]:*?/\\`（写进去 openpyxl 会直接抛）。
    """
    for b in reversed(blocks[:idx]):
        if b[0] == "h":
            name = re.sub(r"[]\[:*?/\\]", " ", _plain(b[2])).strip()
            return (name or fallback)[:31]
    return fallback[:31]


def _write_xlsx(blocks: list[Block], title: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    wb.remove(wb.active)

    prose = _text_lines(blocks)
    if prose:
        ws = wb.create_sheet("正文")
        for r, line in enumerate([p for p in [title] if p] + prose, 1):
            ws.cell(row=r, column=1, value=line)
        ws.column_dimensions["A"].width = 80

    n = 0
    seen: set[str] = set()
    for i, b in enumerate(blocks):
        if b[0] != "table" or not b[1]:
            continue
        n += 1
        name = _sheet_name(blocks, i, f"表格{n}")
        while name in seen:                      # sheet 名不能重名
            name = f"{name[:28]}_{n}"
        seen.add(name)
        ws = wb.create_sheet(name)
        rows = b[1]
        # 表头样式照 `api/routes_query.py:1274-1280` 那条导出先例（同一套品牌色）
        hf = Font(bold=True, color="FFFFFF")
        fill = PatternFill(start_color="4F46E5", end_color="4F46E5", fill_type="solid")
        for ci, cell in enumerate(rows[0], 1):
            c = ws.cell(row=1, column=ci, value=_plain(cell))
            c.font, c.fill, c.alignment = hf, fill, Alignment(horizontal="center")
        for ri, row in enumerate(rows[1:], 2):
            for ci, cell in enumerate(row, 1):
                ws.cell(row=ri, column=ci, value=_plain(cell))
        for ci in range(1, max(len(r) for r in rows) + 1):
            width = max([len(str(rows[0][ci - 1])) if ci <= len(rows[0]) else 0]
                        + [min(len(str(r[ci - 1])), 50) for r in rows[1:] if ci <= len(r)]
                        or [8])
            ws.column_dimensions[ws.cell(row=1, column=ci).column_letter].width = width + 2

    if not wb.sheetnames:                        # 空内容：也要给一个能打开的文件
        wb.create_sheet("正文").cell(row=1, column=1, value=title or "（空）")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _csv_cell(v: str) -> str:
    return '"' + _plain(v).replace('"', '""') + '"'


def _write_csv(blocks: list[Block], title: str) -> bytes:
    """取**第一张表**。没有表格 ⇒ `ExportError`（散文存成 csv 没有意义，
    而报错文案会回到模型手里，让它补一张表 —— 静默写一个单列表更糟）。"""
    table = next((b[1] for b in blocks if b[0] == "table" and b[1]), None)
    if not table:
        raise ExportError("csv 需要一段 Markdown 表格（`| 列A | 列B |` 加一行 `|---|---|`），"
                          "当前内容里没有表格")
    lines = [",".join(_csv_cell(c) for c in row) for row in table]
    # 🔴 BOM 不是可选项：没有它 Excel 打开中文是乱码（`routes_query.py:1252` 同款）
    return ("﻿" + "\n".join(lines)).encode("utf-8")


def _text_lines(blocks: list[Block]) -> list[str]:
    """块序列 → 纯文本行（`h`/`p`/`list`/`code` 都算行；表格与图片**不算**，各有各的版式）。"""
    out: list[str] = []
    for b in blocks:
        if b[0] == "h":
            out.append(_plain(b[2]))
        elif b[0] == "p":
            out.append(_plain(b[1]))
        elif b[0] == "list":
            out.extend(_plain(i) for i in b[2])
        elif b[0] == "code":
            out.extend(b[2].split("\n"))
    return out


def _png_size(data: bytes) -> tuple[int, int] | None:
    """PNG 的宽高（IHDR 固定在第 16~24 字节）。认不出就 `None`，由调用方决定怎么排。"""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    return None


def _html(blocks: list[Block], title: str) -> str:
    import base64
    import html as _h

    parts = []
    if title:
        parts.append(f"<h1>{_h.escape(title)}</h1>")
    first = True
    for b in blocks:
        if b[0] == "h":
            # 与 docx 同一条：正标题与文档标题同一句 ⇒ 不重复渲染
            if first and title and b[1] == 1 and _plain(b[2]) == title:
                first = False
                continue
            lv = min(b[1], 3)
            parts.append(f"<h{lv}>{_h.escape(b[2])}</h{lv}>")
        elif b[0] == "p":
            parts.append("<p>" + "".join(
                f"<b>{_h.escape(s)}</b>" if bold else _h.escape(s) for s, bold in _runs(b[1])
            ) + "</p>")
        elif b[0] == "list":
            tag = "ol" if b[1] else "ul"
            parts.append(f"<{tag}>" + "".join(
                f"<li>{_h.escape(_plain(i))}</li>" for i in b[2]) + f"</{tag}>")
        elif b[0] == "table" and b[1]:
            head, *body = b[1]
            parts.append("<table><tr>" + "".join(
                f"<th>{_h.escape(_plain(c))}</th>" for c in head) + "</tr>"
                + "".join("<tr>" + "".join(f"<td>{_h.escape(_plain(c))}</td>" for c in row)
                          + "</tr>" for row in body) + "</table>")
        elif b[0] == "image" and b[2]:
            src = f"data:{_img_mime(b[2])};base64,{base64.b64encode(b[2]).decode()}"
            # 只缩不放：小图强行拉宽会糊。`Story` 对 CSS `max-width` 不生效，只认 width 属性。
            size = _png_size(b[2])
            width = f" width='{min(size[0], PDF_IMG_WIDTH)}'" if size else ""
            parts.append(f"<img src='{src}'{width}/>")
        elif b[0] == "code":
            parts.append(f"<pre>{_h.escape(b[2])}</pre>")
        first = False
    return "".join(parts) or "<p>（空）</p>"


_PDF_CSS = (
    f"* {{ font-family: sans-serif; font-size: 11px; line-height: 1.55; }}"
    f"h1 {{ font-size: 20px; }} h2 {{ font-size: 15px; }} h3 {{ font-size: 12px; }}"
    "table { border-collapse: collapse; margin: 6px 0; }"
    "th, td { border: 1px solid #999; padding: 3px 7px; }"
    "th { background-color: #eef; }"
    "pre { font-family: monospace; font-size: 9px; background-color: #f1f5f9;"
    " padding: 6px; line-height: 1.4; }"
    "img { margin: 6px 0; }"
)


def _write_pdf(blocks: list[Block], title: str) -> bytes:
    import pymupdf

    html = _html(blocks, title)
    # 🔴 `DocumentWriter` **只吃文件路径**（实测：喂 `io.BytesIO()` 不报错、但拿不到字节）
    # ⇒ 走系统临时文件；PDF 字节在 `close()` 之后才完整（在它之前读会截断）。
    fd, path = tempfile.mkstemp(prefix="octoever_export_", suffix=".pdf")
    Path(path).unlink()
    try:
        writer = pymupdf.DocumentWriter(path)
        box = pymupdf.paper_rect("a4")
        where = box + (PDF_MARGIN, PDF_MARGIN, -PDF_MARGIN, -PDF_MARGIN)
        story = pymupdf.Story(html=html, user_css=_PDF_CSS)
        more, guard = 1, 0
        while more:
            dev = writer.begin_page(box)
            more, _filled = story.place(where)   # ⚠️ 返回 **二元组**（(还有吗, 占用高度)）
            story.draw(dev)
            writer.end_page()
            guard += 1
            if guard > 2000:                     # 防"版式吃掉一个字符"造成的死循环
                raise ExportError("PDF 分页未能收敛（内容可能含有无法排版的形状）")
        writer.close()
        return Path(path).read_bytes()
    finally:
        Path(path).unlink(missing_ok=True)


def _drop_first_line(blocks: list[Block], line: str) -> list[Block]:
    """去掉**产出这一行**的第一个块（只去一个，重复的其余行照旧留着）。"""
    for i, b in enumerate(blocks):
        if b[0] in ("h", "p") and _plain(b[2] if b[0] == "h" else b[1]) == line:
            return blocks[:i] + blocks[i + 1:]
        if b[0] == "list" and b[2] and _plain(b[2][0]) == line:
            rest = ("list", b[1], b[2][1:])
            return blocks[:i] + ([rest] if rest[2] else []) + blocks[i + 1:]
    return blocks


def _pptx_sections(
    blocks: list[Block], title: str,
) -> list[tuple[str, list[Block], list[list[str]], list[bytes]]]:
    """块序列 → 页序列 `[(标题, 文字块, 表格们, 图片们)]`。

    🔴 **一级标题就是分页符**（`#` = 新的一页），这是"模型写得出、我们认得出"的唯一分页约定。
    - 第一个 `#` **之前**的内容 → 封面页（标题取 `title`，没有就取首行）；
    - 每张表格 / 每张图**独占一页**：与文字同页会重叠（占位符自动撑高，而表格与图片是
      **绝对定位**的）。
    """
    first = next((i for i, b in enumerate(blocks) if b[0] == "h" and b[1] == 1), None)
    pages: list[tuple[str, list[Block], list[list[str]], list[bytes]]] = []

    def _is_abs(b: Block) -> bool:
        """绝对定位的块：不能和文字同页。"""
        return b[0] == "table" or b[0] == "image"

    if first is None:
        text = [b for b in blocks if not _is_abs(b)]
        tables = [b[1] for b in blocks if b[0] == "table" and b[1]]
        images = [b[2] for b in blocks if b[0] == "image" and b[2]]
        lines = _text_lines(text)
        pages.append((title or (lines[0] if lines else "导出内容"), text, tables, images))
    else:
        cover = [b for b in blocks[:first] if not _is_abs(b)]
        # 封面页：标题与第一个 `#` 是同一句时不重复加（与 docx / pdf 同一条去重）
        same_head = bool(title) and _plain(blocks[first][2]) == title
        if cover or (title and not same_head):
            clines = _text_lines(cover)
            pages.append((title or (clines[0] if clines else "导出内容"), cover, [], []))
        head, text, tables, images = "", [], [], []
        for b in blocks[first:]:
            if b[0] == "h" and b[1] == 1:
                if head:
                    pages.append((head, text, tables, images))
                head, text, tables, images = b[2], [], [], []
            elif b[0] == "table":
                if b[1]:
                    tables.append(b[1])
            elif b[0] == "image":
                if b[2]:
                    images.append(b[2])
            else:
                text.append(b)
        if head:
            pages.append((head, text, tables, images))

    out: list[tuple[str, list[Block], list[list[str]], list[bytes]]] = []
    for h, txt, tbls, imgs in pages:
        # 正文里若重复了页标题，去掉那一行（标题取自 `#` 时它已被消费，取自正文/入参时不然）
        if txt and _text_lines(txt)[:1] == [_plain(h)]:
            txt = _drop_first_line(txt, _plain(h))
        out.append((h, txt, [], []))
        # 表格 / 图片拆成独立页，排在它所属那一页之后（顺序不乱）
        out.extend((h, [], [t], []) for t in tbls)
        out.extend((h, [], [], [i]) for i in imgs)
    return out


def _write_pptx(blocks: list[Block], title: str) -> bytes:
    from pptx import Presentation

    prs = Presentation()
    for head, text, tables, images in _pptx_sections(blocks, title):
        if tables:
            slide = prs.slides.add_slide(prs.slide_layouts[5])   # 只有标题
            slide.shapes.title.text = _plain(head)
            _pptx_table(slide, tables[0])
            continue
        if images:
            slide = prs.slides.add_slide(prs.slide_layouts[5])
            slide.shapes.title.text = _plain(head)
            _pptx_picture(slide, images[0])
            continue
        slide = prs.slides.add_slide(prs.slide_layouts[1])       # 标题 + 内容
        slide.shapes.title.text = _plain(head)
        lines = _text_lines(text)
        if lines:
            frame = slide.placeholders[1].text_frame
            frame.text = lines[0]
            for line in lines[1:]:
                frame.add_paragraph().text = line
    if not prs.slides:                                          # 空内容也给一个能打开的 deck
        prs.slides.add_slide(prs.slide_layouts[1]).shapes.title.text = title or "导出内容"
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _pptx_picture(slide, data: bytes) -> None:
    """把一张图按比例塞进内容区（8.6 × 5.5 英寸，标题下方）。"""
    from pptx.util import Inches

    width = 8.6
    size = _png_size(data)
    if size and size[0]:
        ratio = size[1] / size[0]
        if ratio and width * ratio > 5.5:
            width = 5.5 / ratio
    slide.shapes.add_picture(io.BytesIO(data), Inches(0.6), Inches(1.5), width=Inches(width))


def _pptx_table(slide, rows: list[list[str]]) -> None:
    from pptx.util import Inches

    n_rows, n_cols = len(rows), max(len(r) for r in rows)
    shape = slide.shapes.add_table(n_rows, n_cols, Inches(0.6), Inches(1.6),
                                   Inches(8.6), Inches(0.4 * n_rows + 0.2))
    t = shape.table
    for ri, row in enumerate(rows):
        for ci, cell in enumerate(row):
            t.cell(ri, ci).text = _plain(cell)


# ═══════════════════════════════════════════════════════════
#  出口
# ═══════════════════════════════════════════════════════════

def export(content: str, fmt: str, *, title: str = "",
           images: dict[str, bytes] | None = None) -> bytes:
    """把一段 Markdown 子集渲染成 `fmt` 格式的字节流。

    Args:
        content: 模型写的正文（见模块 docstring 的子集说明）。
        fmt: `EXPORT_FORMATS` 之一（也**就是**磁盘后缀）。
        title: 文档标题（可选）；`docx`/`pdf` 会渲染成正标题，`pptx` 无一级标题时当封面标题。
        images: 预先渲染好的图片 —— 键是 `mermaid_key(源码)` 或正文里图片地址的原串。
            **渲染不在这个函数里做**：它保持同步、无 IO、无网络，调用方（agent 工具）
            负责把 Mermaid 渲染成 PNG 再传进来。传空 = 所有 Mermaid 降级成代码块。

    Raises:
        ExportError: 格式不认识 / 缺库 / 内容形状不合（`str(e)` 是可以直接给用户看的中文）。
    """
    fmt = (fmt or "").strip().lower().lstrip(".")
    if fmt not in EXPORT_FORMATS:
        raise ExportError(f"不支持的导出格式：{fmt or '（空）'}；"
                          f"可用：{'、'.join(available_formats())}")
    if not (content or "").strip():
        raise ExportError("内容为空，没有可导出的东西")
    miss = _missing(fmt)
    if miss:
        raise ExportError(f"当前部署不支持导出 {fmt}（缺 {miss}，请安装 docs extras）")
    if fmt in TEXT_FORMATS:
        return (content.rstrip("\n") + "\n").encode("utf-8")

    blocks = _blocks(content, images)
    try:
        if fmt == "docx":
            data = _write_docx(blocks, title)
        elif fmt == "xlsx":
            data = _write_xlsx(blocks, title)
        elif fmt == "pdf":
            data = _write_pdf(blocks, title)
        elif fmt == "pptx":
            data = _write_pptx(blocks, title)
        else:                                    # csv
            data = _write_csv(blocks, title)
    except ExportError:
        raise
    except Exception as e:  # noqa: BLE001 —— 统一转成一句人话，⛔ 不让原始栈冒到模型面前
        logger.warning("📄 导出 %s 失败：%s", fmt, e, exc_info=True)
        raise ExportError(f"{fmt} 导出失败：{type(e).__name__}: {e}") from e
    if not data:
        raise ExportError(f"{fmt} 导出结果为空（内容可能不含任何可渲染的块）")
    return data


def suggested_name(title: str, fmt: str) -> str:
    """给导出文件起个安全的名字：`{标题}.{格式}`，标题里的路径分隔符与换行一律压掉。

    ⚠️ 这里**不判重名**（附件 id 才是唯一键，磁盘名也用 id）—— 名字只出现在下载头与界面上。
    """
    stem = re.sub(r'[\\/\r\n\t:*?"<>|]', "_", (title or "").strip()).strip("._ ") or "导出文件"
    return f"{stem[:80]}.{fmt}"

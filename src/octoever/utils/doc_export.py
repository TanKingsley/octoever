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
| `xlsx` | openpyxl | **每个表格一个 sheet**；无主题时表头照 `api/routes_query.py:1274-1280`（靛蓝），有主题改读 `Theme.table`（🆕 2026-11-08） |
| `pdf` | pymupdf (`Story`) | 🔴 **只认文件路径**（`DocumentWriter` 不吃 BytesIO）⇒ 走临时文件；装帧（封面/页眉页脚）在**出完之后**由 `_stamp_pdf` 盖 |
| `pptx` | python-pptx | 16:9 自绘版式（见 `_write_pptx`）：主题配色 / 指标条 / 按量选字号 |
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
import math
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .doc_theme import (DEFAULT_THEME, LEGACY_XLSX_HEAD_BG, LEGACY_XLSX_HEAD_FG,
                        NEUTRAL_CARD_FILL, NEUTRAL_INK, NEUTRAL_MUTED, NEUTRAL_RULE,
                        PAPER, Theme, theme_css, tint)

logger = logging.getLogger(__name__)

#: 支持的导出格式 —— 与磁盘后缀**逐字相同**（`export(c, "docx")` ⇒ `.docx`）。
#: 🔴 `pptx` 不在 `agent/attachments.ALLOWED_EXTS` 里（那是**上传**的白名单），
#: 导出侧不受它管；但落库后 B/C 期会按 ext 决定要不要解析/检索 ⇒ 见 `doc_parser`
#: 里补的那条 pptx 分支（2026-10-06：补上，否则导出的 pptx 会被当文本硬解成乱码）。
EXPORT_FORMATS: tuple[str, ...] = ("docx", "xlsx", "pdf", "pptx", "html",
                                   "md", "txt", "csv", "png")

#: 纯文本三兄弟：直接落原文，不做版式转换。
TEXT_FORMATS: frozenset[str] = frozenset({"md", "txt"})

#: docx 的中文字体提示。⚠️ 只是**提示**：字库缺失时 Word/WPS 会自己替代，
#: 而正文本身是 Unicode ⇒ 换掉这个名字不影响内容，只影响观感。
CJK_FONT = "微软雅黑"

#: 文档版式档（`export(..., layout=...)` / `_write_docx(..., layout=...)`）。
#: - `plain`：**历史行为，逐字节不变**（⛔ 不传/传空 = 这一档）；
#: - `brief`：只换字体/字号/首行缩进/行距（公文正文那套），页边距、层级序号、
#:   表题图题、落款一律不动；目录/章节分页/KPI 色块两档共有（见 `_write_docx_styled`）；
#: - `official`：GB/T 9704 近似 —— 版式由**代码保证**，模型只写段落文字。
#:
#: 🔴 `official` **只在 docx 上成立**：pdf 走 `_html`、pptx 走 python-pptx，是另外两套
#: 渲染，公文那套参数搬不过去 ⇒ `export()` 对非 docx 直接报错，⛔ 不许"存成 pdf
#: 却照样宣称公文版式"（`docs/report-wizard-design.md` §3.6）。
LAYOUTS: tuple[str, ...] = ("plain", "brief", "official")

#: `official` 档的字体与字号。⚠️ 字体名只是**提示**（同 `CJK_FONT`）：字库缺失时
#: Word/WPS 自行替代，观感会变，但正文是 Unicode ⇒ 内容与层级不受影响。
OFFICIAL_BODY_FONT = "仿宋"     # 三号（16pt）
OFFICIAL_TITLE_FONT = "宋体"    # 二号（22pt）加粗、居中（小标宋通常没装）
OFFICIAL_H1_FONT = "黑体"
OFFICIAL_H2_FONT = "楷体"
#: 页边距（cm）：上 / 下 / 左 / 右（GB/T 9704）。
OFFICIAL_MARGINS_CM = (3.7, 3.5, 2.8, 2.6)


@dataclass(frozen=True)
class TextStyle:
    """一种文字角色的排版参数（字体 / 字号 / 字重 / 段前 / 段后）。

    🔴 **为什么是一张表而不是几条 `if`**：用户的原话是"文字没有结构、混乱"。
    混乱的根因不是缺颜色，是**所有段落段前后间距都是 0、所有标题同一个字号**
    （2026-11-07 实测：brief/official 两档里 H1/H2/H3 全是 16pt，`space_before`
    与 `space_after` 全是 `None` ⇒ Word 按 0 处理）。改字号要连着改间距，
    写在分支里必然漏一处 —— 而漏掉的表现是"某一级标题贴着正文"，看不出来。
    """

    font: str
    size: float
    bold: bool
    before: float = 0
    after: float = 0


#: 版式量表：`layout → 角色 → 样式`。
#:
#: 🔴 **公文（official）一级/二级标题仍是三号（16pt）**：GB/T 9704 规定标题层级靠
#: **字体**（黑体 / 楷体 / 仿宋加粗）区分，⛔ 别凭"好看"把一级标题放大成二号 ——
#: 那就不像公文了，而是像 PPT。层级感靠**段前段后 + 字重**补，这两样今天都是 0。
#:
#: `brief` 不是公文 ⇒ 明确给一套**真正的字号层级**（20 / 16 / 14），因为它的全部
#: 卖点就是"把默认排版收紧"，三级标题一样大等于没做。
_TYPO: dict[str, dict[str, TextStyle]] = {
    "official": {
        "title": TextStyle(OFFICIAL_TITLE_FONT, 22, True, 0, 12),
        "h1": TextStyle(OFFICIAL_H1_FONT, 16, True, 24, 12),
        "h2": TextStyle(OFFICIAL_H2_FONT, 16, True, 12, 6),
        "h3": TextStyle(OFFICIAL_BODY_FONT, 16, True, 12, 6),
        "body": TextStyle(OFFICIAL_BODY_FONT, 16, False, 0, 0),
        "caption": TextStyle(OFFICIAL_BODY_FONT, 12, True, 6, 3),
    },
    "brief": {
        "title": TextStyle(OFFICIAL_TITLE_FONT, 22, True, 0, 12),
        "h1": TextStyle(OFFICIAL_H1_FONT, 20, True, 18, 10),
        "h2": TextStyle(OFFICIAL_H1_FONT, 16, True, 12, 6),
        "h3": TextStyle(OFFICIAL_BODY_FONT, 14, True, 8, 4),
        "body": TextStyle(OFFICIAL_BODY_FONT, 16, False, 0, 0),
        "caption": TextStyle(OFFICIAL_BODY_FONT, 12, True, 6, 3),
    },
}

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
#: 行首引用符（`> 报告模板：…`）。只给 `_plain` 用：docx/pdf 的段落走 `_runs` /
#: `_html`，不受它影响 ⇒ 那两套的历史字节不变。
_QUOTE_RE = re.compile(r"^\s*(?:>\s*)+")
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
    """按魔术字节认图片类型。⛔ 不引入 Pillow —— 只为加一个 `<img>` 的 mime 不值当。

    🆕 2026-11-11：认 **SVG**。pdf / html 两个出口现在拿的是矢量图
    （`mermaid_render.render_all(vector=True)`）—— 标成 `image/png` 的话浏览器
    一个像素都不画（data URI 的 mime 不对就直接失败，且不报错）。
    """
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    # SVG 是文本（可能带 `<?xml …?>` 或注释前缀）⇒ 看开头一小段里有没有 `<svg`
    head = data[:512].lstrip().lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in head):
        return "image/svg+xml"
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
    """剥掉行内标记（粗体星号）与行首引用符 `>`。⛔ 别让 `**` / `>` 原样出现在
    pptx/xlsx/csv 里 —— 报告正文第一行是 `> 报告模板：…`（`report/builder.py`），
    原样印到幻灯片上就是一个孤零零的 `>`。"""
    return _QUOTE_RE.sub("", _BOLD_RE.sub(r"\1", text or ""))


def _runs(text: str) -> list[tuple[str, bool]]:
    """按 `**粗体**` 切成 `[(片段, 是否加粗)]` —— docx 与 pptx 用它写**真 run**。"""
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

def _browser_ok() -> bool:
    """这个部署里能不能起真浏览器（playwright + chromium）。

    🔴 只判 `import`：chromium 真没装时是 `launch()` 才炸，那时已经在异步深处、
    用户拿到的是 500。`export_async` 在**进来之前**用 `_missing` 先拦一道，
    这里只是给 `_missing` 用的一小块可测试的判断。
    """
    try:
        import playwright.async_api  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


def _missing(fmt: str) -> str:
    """这一路要的那个库能不能导进来？不能 ⇒ 返回缺的包名（`""` = 能用）。

    🔴 存在的理由不是"优雅降级"，而是**别让模型收到一个它无法理解的 500**：
    本机/容器可能没装 `docs` extras，那时该说的话是"这个格式在当前部署不可用"，
    ⛔ 不是"内部错误"。工具的 description 里那份清单也由此函数现算。
    """
    need = {"docx": "python-docx", "xlsx": "openpyxl", "pdf": "pymupdf",
            "pptx": "python-pptx", "png": "playwright"}
    if fmt in TEXT_FORMATS:
        return ""
    if fmt == "csv":
        return ""
    if fmt == "png":
        # 🔴 长图**只能**走真浏览器（整页截屏），没有第二条路。
        return "" if _browser_ok() else "playwright"
    if fmt == "pdf" and _browser_ok():
        # 🆕 PDF 两条路：有浏览器用浏览器（排版与长图同一套 HTML/CSS，
        # 字体、表格、图片位置都一致），没有就回落到下面的 PyMuPDF Story。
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

#: 数字单元格：千分位 / 小数 / 百分比。数字列**右对齐**是商务表格的基本要求
#: （左对齐时小数点参差，一列数看着像一列字）。
_NUM_CELL_RE = re.compile(r"^-?[\d,]+(\.\d+)?%?$")


def _rgb(hex_color: str, *, pptx: bool = False):
    """`#RRGGBB` → `RGBColor`。🔴 **全文件只在这里**构造 RGBColor（AST 判据钉住）——
    颜色一律来自 `doc_theme.Theme`，⛔ 不许在 writer 里写死一个 hex。

    ⚠️ `docx.shared.RGBColor` 与 `pptx.dml.color.RGBColor` 是两个**互不兼容**的类
    （各自只认自己的 `isinstance`，实测 python-docx 1.2 / python-pptx 1.0）⇒
    按出口分派。⛔ 别拿 docx 那个去喂 pptx：会抛 "assigned value must be type RGBColor"。
    """
    value = str(hex_color or "").lstrip("#").upper() or "000000"
    if pptx:
        from pptx.dml.color import RGBColor
        return RGBColor.from_string(value)
    from docx.shared import RGBColor
    return RGBColor.from_string(value)


def _shade(cell, fill: str) -> None:
    """单元格底纹（`w:shd`）。⛔ 不用段落底纹：那在跨页断行时会断成一截。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tcPr = cell._tc.get_or_add_tcPr()
    shd = tcPr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tcPr.append(shd)
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), str(fill or "").lstrip("#").upper())


def _table_borders(table, color: str) -> None:
    """把 `Table Grid` 的黑色细线换成主题色（表格级 `w:tblBorders`）。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tblPr = table._tbl.tblPr
    old = tblPr.find(qn("w:tblBorders"))
    if old is not None:
        tblPr.remove(old)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), str(color or "").lstrip("#").upper())
        borders.append(el)
    # 🔴 `w:tblPr` 的子元素**有顺序**（schema）：`tblBorders` 必须在 `tblLook` 之前，
    # 直接 append 到末尾会让 Word 认为文档损坏（WPS 更严格）。
    look = tblPr.find(qn("w:tblLook"))
    if look is not None:
        look.addprevious(borders)
    else:
        tblPr.append(borders)


def _table_keep_together(table) -> None:
    """长表翻页的两件事：**表头行在每页重复** + **单行不被页面切断**。

    这两条不做，跨页的表格从第二页起就没有表头，读者看到的是几列没有名字的数字
    —— 这是"乱"最具体的形状。⛔ 与主题无关（无主题也要做），所以放在
    `_style_table`（只在有 `Theme` 时才调）之外单独调。
    """
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    for ri, row in enumerate(table.rows):
        trPr = row._tr.get_or_add_trPr()
        # ⚠️ `w:trPr` 的子元素有次序：`cantSplit` 必须在 `tblHeader` 之前。
        if trPr.find(qn("w:cantSplit")) is None:
            trPr.append(OxmlElement("w:cantSplit"))
        if ri == 0 and trPr.find(qn("w:tblHeader")) is None:
            trPr.append(OxmlElement("w:tblHeader"))


def _style_table(table, rows: list[list[str]], theme: Theme) -> None:
    """主题的表格三件套：表头底纹+白字、斑马纹、主题色边框、数字列右对齐。

    ⚠️ 在**写完单元格文本之后**调：`cell.text = …` 会重建段落，之前设的 run 颜色会被抹掉。
    """
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    _table_borders(table, theme.table.border)

    # 数字列：整列（除表头）都是数字才右对齐 —— 混着文字的列右对齐会更难看。
    ncols = max((len(r) for r in rows), default=0)
    numeric_cols = set()
    for ci in range(1, ncols):
        vals = [str(r[ci]).strip() for r in rows[1:] if ci < len(r)]
        vals = [v for v in vals if v]
        if vals and all(_NUM_CELL_RE.match(v) for v in vals):
            numeric_cols.add(ci)

    for ri, row in enumerate(rows):
        for ci in range(ncols):
            cell = table.cell(ri, ci)
            if ri == 0:
                _shade(cell, theme.table.head_bg)
                for para in cell.paragraphs:
                    for run in para.runs:
                        run.font.color.rgb = _rgb(theme.table.head_fg)
                        run.bold = True
            elif ri % 2 == 0:
                _shade(cell, theme.table.zebra)
            if ci in numeric_cols:
                for para in cell.paragraphs:
                    para.alignment = WD_ALIGN_PARAGRAPH.RIGHT


# ═══════════════════════════════════════════════════════════
#  装帧：封面 + 页眉页脚（🆕 批 C）
# ═══════════════════════════════════════════════════════════
#
# 🔴 三条纪律（与主题层同源）：
#   1. `cover=None` ⇒ **一个字节都不变**（不建页眉页脚、不加分节符）；
#   2. 颜色一律来自 `Theme`（无主题 ⇒ 不设颜色，交给 Word 默认黑）；
#   3. 页码用**域代码**（`PAGE` / `NUMPAGES`），⛔ 不写死数字 —— 写死的页码
#      在用户加了内容之后就是错的，而且错得看不出来。


def _cjk_run(run, font: str, size: float, bold: bool = False,
             color: str | None = None) -> None:
    """给一个 run 挂中文字体 + 字号 +（可选）主题色。"""
    from docx.oxml.ns import qn
    from docx.shared import Pt

    run.font.name = font
    run.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), font)
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = _rgb(color)


def _para_bottom_border(p, color: str | None) -> None:
    """段落下边框（封面那条细线 / 页眉下沿）。

    ⛔ 不用下划线冒充：下划线只跟着文字走，文字一短线就断。
    ⚠️ `w:pBdr` 在 `w:pPr` 里有**固定次序**（在 `w:shd` 之前、`w:spacing` 之前），
    乱插会让 Word 报"无法读取的内容"——用 `insert_element_before` 按后继集插。
    """
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    pPr = p._p.get_or_add_pPr()
    old = pPr.find(qn("w:pBdr"))
    if old is not None:
        pPr.remove(old)
    bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "8")
    bottom.set(qn("w:space"), "1")
    if color:
        bottom.set(qn("w:color"), str(color).lstrip("#").upper())
    bdr.append(bottom)
    pPr.insert_element_before(
        bdr, "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
        "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN",
        "w:bidi", "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind",
        "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
        "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl",
        "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange")


def _field_code(p, instr: str, *, font: str, size: float,
                color: str | None = None, placeholder: str = "1") -> None:
    """插一个 Word **域**（`PAGE` / `NUMPAGES`）。

    `placeholder` 是域计算前显示的占位；打开文档时 Word 会自己更新。
    """
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    text = OxmlElement("w:instrText")
    text.set(qn("xml:space"), "preserve")
    text.text = f" {instr} "
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    shown = OxmlElement("w:t")
    shown.text = placeholder
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")

    run = p.add_run()
    _cjk_run(run, font, size, False, color)
    for el in (begin, text, sep, shown, end):
        run._r.append(el)


def _add_cover(d, cover: dict, theme: Theme | None, body_font: str) -> None:
    """封面页：标题 / 主题色细线 / 副标题 / 单位 + 日期，末尾分页。

    🔴 **只写调用方给了的字段**：取不到单位名就只写日期，⛔ 不编一个单位
    （与 `_sign_off` 同一条纪律）。所有文字都来自入参，这一层不造任何内容。
    """
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    heading = theme.heading if theme else None
    muted = theme.muted if theme else None
    accent = theme.accent if theme else None

    for _ in range(8):                 # 标题大约落在页面三分之一处
        d.add_paragraph()

    title = str(cover.get("title") or "").strip()
    if title:
        p = d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _cjk_run(p.add_run(title), body_font, 30, True, heading)

    rule = d.add_paragraph()
    rule.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _cjk_run(rule.add_run(" "), body_font, 6)
    _para_bottom_border(rule, accent)

    sub = str(cover.get("subtitle") or "").strip()
    if sub:
        p = d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _cjk_run(p.add_run(sub), body_font, 16, False, muted)

    for _ in range(10):                # 把单位/日期压到页面下部
        d.add_paragraph()

    for key in ("unit", "date"):
        line = str(cover.get(key) or "").strip()
        if not line:
            continue
        p = d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _cjk_run(p.add_run(line), body_font, 14, False, muted)

    d.add_page_break()


def _add_header_footer(d, title: str, theme: Theme | None, body_font: str) -> None:
    """页眉 = 报告标题 + 主题色下沿；页脚 = 「第 X 页 / 共 Y 页」。

    🔴 `different_first_page_header_footer = True`：封面不盖页眉页脚
    （否则封面正中会压一条页眉和一个「第 1 页」）。
    """
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    sec = d.sections[0]
    sec.different_first_page_header_footer = True
    muted = theme.muted if theme else None
    accent = theme.accent if theme else None

    hp = sec.header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.LEFT
    if title:
        _cjk_run(hp.add_run(title), body_font, 9, False, muted)
    _para_bottom_border(hp, accent)

    fp = sec.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _cjk_run(fp.add_run("第 "), body_font, 9, False, muted)
    _field_code(fp, "PAGE", font=body_font, size=9, color=muted)
    _cjk_run(fp.add_run(" 页 / 共 "), body_font, 9, False, muted)
    _field_code(fp, "NUMPAGES", font=body_font, size=9, color=muted)
    _cjk_run(fp.add_run(" 页"), body_font, 9, False, muted)


def _outline_level(p, level: int) -> None:
    """给段落挂 `w:outlineLvl`（0 起）—— 🔴 目录域靠它认出**哪些段是标题**。

    我们的标题是**直排格式**（不套 Word 的 `Heading 1/2` 内置样式，那套会带
    蓝色 Calibri 与自己的段距）。不挂大纲级别，`TOC \\u` 就一条都收不到 ⇒
    更新域之后目录**空白**，而且 Word 不报错。
    """
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    pPr = p._p.get_or_add_pPr()
    old = pPr.find(qn("w:outlineLvl"))
    if old is not None:
        pPr.remove(old)
    el = OxmlElement("w:outlineLvl")
    el.set(qn("w:val"), str(max(0, min(9, level))))
    # `w:pPr` 的子元素有次序：`outlineLvl` 紧跟在 `w:textboxTightWrap` 之后、
    # `w:divId` 之前。乱插 WPS 会报"无法读取的内容"。
    pPr.insert_element_before(el, "w:divId", "w:cnfStyle", "w:rPr",
                              "w:sectPr", "w:pPrChange")


#: 目录域。`\\o "1-3"` = 收 1~3 级；`\\h` = 条目可点；`\\z` = 网页视图隐藏页码；
#: `\\u` = **按大纲级别**收（我们挂的 `w:outlineLvl`）。
_TOC_INSTR = 'TOC \\o "1-3" \\h \\z \\u'


def _enable_field_update(d) -> None:
    """让 Word / WPS 打开文档时**自动更新域** —— 否则目录页只有一行占位文字。

    🔴 不做这一步，"要不要手动右键更新域"这件事用户不会知道，他只会看到一份
    没有目录的报告。位置按 schema 插在 `w:hdrShapeDefaults` 之前。
    """
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    settings = d.settings.element
    if settings.find(qn("w:updateFields")) is not None:
        return
    el = OxmlElement("w:updateFields")
    el.set(qn("w:val"), "true")
    settings.insert_element_before(
        el, "w:hdrShapeDefaults", "w:footnotePr", "w:endnotePr", "w:compat",
        "w:docVars", "w:rsids", "m:mathPr", "w:attachedSchema",
        "w:themeFontLang", "w:clrSchemeMapping", "w:doNotIncludeSubdocsInStats",
        "w:doNotAutoCompressPictures", "w:forceUpgrade", "w:captions",
        "w:readModeInkLockDown", "w:smartTagType", "w:schemaLibrary",
        "w:shapeDefaults", "w:doNotEmbedSmartTags", "w:decimalSymbol",
        "w:listSeparator")


class _HeadingNumber:
    """层级序号（一、/（一）/ 1.）的**唯一**实现 —— 目录与正文各跑一遍，用同一个类。

    🔴 两处各写一份的话，目录上的「二、」迟早和正文里的「三、」对不上，
    而且对不上没人看得出来（目录只是几行字，读者会以为是自己记错）。
    """

    def __init__(self, official: bool) -> None:
        self.official = official
        self.counters = {1: 0, 2: 0, 3: 0}

    def render(self, level: int, text: str) -> str:
        if not self.official:
            return text
        if level == 1:
            self.counters[1] += 1
            self.counters[2] = self.counters[3] = 0
            return f"{_cn_number(self.counters[1])}、{text}"
        if level == 2:
            self.counters[2] += 1
            self.counters[3] = 0
            return f"（{_cn_number(self.counters[2])}）{text}"
        self.counters[3] += 1
        return f"{self.counters[3]}.{text}"


def _toc_entries(blocks: list[Block], title: str, top_level: int,
                 official: bool) -> list[tuple[int, str]]:
    """目录条目 `(层级 1..3, 带序号的标题文字)`。**只看标题块**。

    ⚠️ 与正文循环同一条"吃掉正标题"的规则：`# 标题` 被渲染成文档正标题时不再进目录。
    """
    numbering = _HeadingNumber(official)
    out: list[tuple[int, str]] = []
    for idx, b in enumerate(blocks):
        if b[0] != "h":
            continue
        level, text = b[1], _plain(b[2])
        if idx == 0 and title and level == 1 and text == title:
            continue
        level = max(1, min(3, level - top_level + 1))
        out.append((level, numbering.render(level, text)))
    return out


def _add_toc(d, entries: list[tuple[int, str]], typo: dict[str, TextStyle],
             body_font: str, heading_color: str | None) -> None:
    """目录页：一行标题 + 一个 `TOC` 域 + 分页。

    🔴 域**不预生成条目**（Word 一打开就会按我们的 `w:outlineLvl` 重算）：
    预生成一份假条目比空白更坏 —— 页码是编的，改一个字就对不上。
    """
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    st = typo["h1"]
    head = d.add_paragraph()
    head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    head.paragraph_format.space_before = Pt(st.before)
    head.paragraph_format.space_after = Pt(st.after)
    head.paragraph_format.keep_with_next = True
    # 全角空格分开两个字：目录标题不缩进、不编号，居中
    _cjk_run(head.add_run("目　录"), st.font, st.size, True, heading_color)

    body = d.add_paragraph()
    _field_code(body, _TOC_INSTR, font=body_font, size=12,
                placeholder="（目录尚未生成：在 Word 里右键此处，选择「更新域」）")
    d.add_page_break()
    logger.debug("📄 目录：%d 条", len(entries))


#: 单值指标行：`- **案件总数**：128 起`（`report.builder._render_slot` 的原样输出）。
_KPI_RE = re.compile(r"^\*\*\s*(.+?)\s*\*\*\s*[：:]\s*(.+)$")

#: 一组 KPI 最多几张卡。超过就不是"指标条"，该按清单排（2 行 × 4 也放不下 12 个数）。
KPI_MAX = 8


def _kpi_pairs(items: list[str]) -> list[tuple[str, str]] | None:
    """列表项全是 `**名**：值` ⇒ 返回 `(名, 值)`；沾一条不是就**整块放弃**。"""
    pairs: list[tuple[str, str]] = []
    for it in items or ():
        m = _KPI_RE.match((it or "").strip())
        if not m:
            return None
        label, value = m.group(1).strip(), m.group(2).strip()
        # 长句不是指标（那是段落被写成了列表）⇒ 不卡片化
        if not label or not value or len(label) > 16 or len(value) > 32:
            return None
        # 🔴 「（该口径下没有数据）」是 `_render_slot` 的空结果行 —— 卡片上印这句话
        # 等于把"没有数"摆成一颗 KPI（缺口就该看起来像缺口）。
        if value[0] in "（(":
            return None
        pairs.append((label, value))
    return pairs


def _kpi_group(blocks: list[Block]) -> list[Block]:
    """把**连续**的「`- **名**：值`」列表块并成一张 `("kpi", pairs)`。

    🔴 为什么要合并：`report.builder` 每个单值指标写一个列表块，中间还空一行
    ⇒ 三个指标在文档里是**三个各自独立的一行列表**，不合并的话它们永远单独出现，
    永远达不到"成排的卡片"。
    ⚠️ 少于 2 张不合并（一张卡比一行缩进段落更怪）；多于 `KPI_MAX` 也不合并。
    """
    out: list[Block] = []
    i = 0
    while i < len(blocks):
        b = blocks[i]
        if b[0] != "list" or b[1]:
            out.append(b)
            i += 1
            continue
        pairs = _kpi_pairs(b[2])
        j = i
        while pairs is not None and j + 1 < len(blocks):
            nxt = blocks[j + 1]
            if nxt[0] != "list" or nxt[1]:
                break
            more = _kpi_pairs(nxt[2])
            if more is None:
                break
            pairs = pairs + more
            j += 1
        if pairs is not None and 2 <= len(pairs) <= KPI_MAX:
            out.append(("kpi", pairs))
            i = j + 1
            continue
        out.append(b)
        i += 1
    return out


def _kpi_cards(d, pairs: list[tuple[str, str]], theme: Theme | None,
               body_font: str) -> None:
    """一排指标卡：浅色底块 + 小字标签 + 大字值。

    ⚠️ 用**一张表**装 N 张卡（每行最多 4 张），不是 N 个表：Word 里相邻表格会被
    自己的段落间距撑开，看着像散落的方块而不是一条指标带。
    最后一行不足 4 张时补空单元格（不填底纹 ⇒ 看不出来）。
    """
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    fill = tint(theme.accent, 0.12) if theme else NEUTRAL_CARD_FILL
    label_color = theme.muted if theme else None
    value_color = theme.heading if theme else None

    per_row = min(4, len(pairs))
    chunks = [pairs[i:i + per_row] for i in range(0, len(pairs), per_row)]
    table = d.add_table(rows=len(chunks), cols=per_row)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for ri, chunk in enumerate(chunks):
        for ci in range(per_row):
            cell = table.cell(ri, ci)
            if ci >= len(chunk):
                # 补齐的空单元格：不填底纹、不写文字 ⇒ 看不出来（⚠️ ⛔ 别 `cell.text=""`，
                # 那会建一个空 run，标签/值就会多出一个没有字号的 run）。
                continue
            label, value = chunk[ci]
            _shade(cell, fill)
            lp = cell.paragraphs[0]
            lp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            lp.paragraph_format.space_before = Pt(6)
            lp.paragraph_format.space_after = Pt(0)
            _cjk_run(lp.add_run(label), body_font, 9, False, label_color)
            vp = cell.add_paragraph()
            vp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            vp.paragraph_format.space_before = Pt(2)
            vp.paragraph_format.space_after = Pt(6)
            _cjk_run(vp.add_run(value), body_font, 16, True, value_color)
    d.add_paragraph()                      # 卡片与后文之间留一行


def _write_docx(blocks: list[Block], title: str, *, layout: str | None = None,
                sign_off: dict | None = None, theme: Theme | None = None,
                cover: dict | None = None) -> bytes:
    """docx 的**唯一**入口：`plain` 走历史实现，`brief`/`official` 走版式档。

    ⚠️ 默认 `layout=None` ⇒ `plain`、`theme=None` ⇒ 无视觉层，输出与加版式/视觉
    之前**逐字节一致**（同 O-12 纪律）。
    """
    way = (layout or "plain").strip().lower()
    if way == "plain":
        return _write_docx_plain(blocks, title, theme=theme, cover=cover)
    if way not in LAYOUTS:
        raise ExportError(f"不认识的版式：{way}；可用：{'/'.join(LAYOUTS)}")
    return _write_docx_styled(blocks, title, way, sign_off, theme=theme, cover=cover)


def _write_docx_plain(blocks: list[Block], title: str, *,
                      theme: Theme | None = None,
                      cover: dict | None = None) -> bytes:
    import docx
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt

    d = docx.Document()
    body_font = theme.cjk_font if theme else CJK_FONT

    # 🔴 中文的**唯一**必做一步：`w:eastAsia` 不挂上，中文会走西文字体那条线
    # （`font.name` 只管西文）。样式名按默认模板取，取不到就跳过那一条。
    for sn in ("Normal", "Heading 1", "Heading 2", "Heading 3",
               "List Bullet", "List Number", "Title"):
        try:
            st = d.styles[sn]
        except KeyError:      # 模板变了/样式被删 —— 不值得让整份导出失败
            continue
        st.font.name = body_font
        st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), body_font)

    def _head(text: str, level: int):
        p = d.add_heading(text, level=level)
        if theme:
            for run in p.runs:
                run.font.color.rgb = _rgb(theme.heading)
        return p

    # 🆕 批 C：装帧。封面在前，页眉页脚由 `TitlePg` 排除封面那一页。
    if cover:
        _add_cover(d, cover, theme, body_font)
        # 页眉取文档标题；调方没给标题时退用封面上的标题（⛔ 别留一条空页眉）
        _add_header_footer(d, title or str(cover.get("title") or ""),
                           theme, body_font)

    if title:
        _head(title, 0)

    first = True
    for b in blocks:
        if b[0] == "h":
            if first and title and b[1] == 1 and _plain(b[2]) == title:
                first = False     # 正标题与文档标题同一句 ⇒ 不重复渲染
                continue
            _head(_plain(b[2]), b[1])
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
            if theme:
                # ⚠️ 必须在**填完文本之后**：`cell.text = …` 重建段落，先设的颜色会被抹掉。
                _style_table(t, rows, theme)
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


_CN_DIGITS = "一二三四五六七八九"


def _cn_number(n: int) -> str:
    """1..99 → 汉字序号（一 / 十 / 十一 / 二十一）。公文层级序号用。"""
    if n < 1:
        return str(n)
    if n <= 9:
        return _CN_DIGITS[n - 1]
    tens, ones = divmod(n, 10)
    head = "" if tens == 1 else _CN_DIGITS[tens - 1]
    return head + "十" + (_CN_DIGITS[ones - 1] if ones else "")


def _write_docx_styled(blocks: list[Block], title: str, layout: str,
                       sign_off: dict | None = None, *,
                       theme: Theme | None = None,
                       cover: dict | None = None) -> bytes:
    """`brief` / `official` 两档版式（见 `LAYOUTS` 的说明）。

    ## 三个只在**渲染层**成立的决定

    1. 🔴 **层级序号（一、/（一）/ 1.）在这里加，`spec.sections[].heading` 保持裸标题**。
       叙述的 JSON 是**按章节标题逐字对键**的（`report/narrative.py`）⇒ 模板里写成
       「一、总体情况」，模型只要有一次回「总体情况」，整份叙述就**静默丢失**，
       而报告照常出（`docs/report-wizard-design.md` §3.6 坑 1）。
    2. 🔴 **表题/图题编号按出现顺序在这里发**，⛔ 不让模型写「见图1」—— 它不知道
       前面有几张图，编号一定会错，而且错得看不出来（坑 2）。表题在上、图题在下；
       题名取**最近一个标题**（槽位名在 `image` 块的 alt 里，表格块没有题名）。
    3. 🔴 **落款日期由调用方传入**（= 运行时刻），⛔ 模型不写 —— 模型会编一个日期，
       报告上的日期就是假的（坑 3）。单位名取不到时**只写日期**，⛔ 不编单位。

    ## `brief` 与 `official` 的差别

    `brief` 只上「字体 / 字号 / 首行缩进 / 行距」这一层；页边距、层级序号、表题图题、
    落款**都不动**。⇒ 它不会让人误以为拿到了公文，只是把默认版式的中文排版收紧。

    ## 两档共有（2026-11-07 补）

    * **目录页**：标题 ≥ 3 条时插一个 `TOC` 域（⛔ 不预生成假页码）+ `w:updateFields`，
      Word/WPS 打开即重算；标题段挂 `w:outlineLvl` 供域识别。
    * **章节分页**：一级标题 `page_break_before`（第一个除外，免得首章前空一页）。
    * **KPI 色块**：连续的「`- **名**：值`」列表块并成一排浅色卡片（`_kpi_group`）。
      ⚠️ 这三样都只在 `brief`/`official` 里发生，`plain` 一个字节不动。
    """
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.oxml.ns import qn
    from docx.shared import Cm, Inches, Pt

    official = layout == "official"
    body_pt, line_pt = 16, 28          # 三号正文 / 固定行距 28pt
    typo = _TYPO["official" if official else "brief"]
    # 视觉层的标题色（⛔ 正文仍是黑色：公文正文着色是错的，只有标题可以带主题色）
    heading_color = theme.heading if theme else None
    d = docx.Document()

    # 🔴 层级序号按**正文实际用到的最浅一级**当「一、」。报告正文的章节是 `##`
    # （`#` 已被吃成文档标题）⇒ 不归一的话，每一章会从「（一）」开始，而公文的
    # 最高一级永远是「一、」。⛔ 只影响渲染，`blocks` 里的原始层级一个字不动。
    levels = [b[1] for b in blocks if b[0] == "h"]
    if (title and blocks and blocks[0][0] == "h" and blocks[0][1] == 1
            and _plain(blocks[0][2]) == title):
        levels = levels[1:]
    top_level = min(levels) if levels else 1
    # 🆕 目录：标题少于 3 条**不做**（两行字的目录比没有更像排版错误）。
    toc_entries = _toc_entries(blocks, title, top_level, official)
    # 🆕 KPI 色块：把「`- **名**：值`」的连续列表块并成指标条（见 `_kpi_group`）。
    blocks = _kpi_group(blocks)

    if official:
        sec = d.sections[0]
        sec.top_margin, sec.bottom_margin, sec.left_margin, sec.right_margin = (
            (Cm(v) for v in OFFICIAL_MARGINS_CM))

    # 🆕 批 C：装帧（封面 + 页眉页脚）。⛔ 放在设完页边距之后 —— 封面用的是同一套页面。
    if cover:
        _add_cover(d, cover, theme, OFFICIAL_BODY_FONT)
        _add_header_footer(d, title or str(cover.get("title") or ""),
                           theme, OFFICIAL_BODY_FONT)

    # 🆕 目录页：封面之后、正文之前（封面自己以分页结尾 ⇒ 目录独占一页）。
    if len(toc_entries) >= 3:
        _add_toc(d, toc_entries, typo, OFFICIAL_BODY_FONT, heading_color)
        _enable_field_update(d)

    def _cjk(run, name: str, size: float | None = None,
             bold: bool | None = None) -> None:
        # 🔴 与 `_write_docx_plain` 同一条纪律：`w:eastAsia` 不挂上，中文走西文字体。
        run.font.name = name
        run.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), name)
        if size:
            run.font.size = Pt(size)
        if bold is not None:
            run.bold = bold

    def _para(*, align=None, indent: bool = False, spacing: float = line_pt,
              st: TextStyle | None = None, keep: bool = False):
        p = d.add_paragraph()
        pf = p.paragraph_format
        pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        pf.line_spacing = Pt(spacing)
        pf.first_line_indent = Pt(body_pt * 2) if indent else Pt(0)
        if st is not None:
            pf.space_before = Pt(st.before)
            pf.space_after = Pt(st.after)
        if keep:
            # 🔴 标题/表题不跟下一页走：一页的最后一行是标题、正文全在下一页，
            # 是"没结构"最典型的观感。`keep_with_next` 是 Word 自己的约束，不靠留白撑。
            pf.keep_with_next = True
        if align is not None:
            p.alignment = align
        return p

    def _text(p, text: str, *, font: str = OFFICIAL_BODY_FONT,
              size: float = body_pt, bold: bool | None = None,
              color: str | None = None) -> None:
        for seg, is_bold in _runs(text):
            run = p.add_run(seg)
            _cjk(run, font, size, is_bold if bold is None else bold)
            if color:
                run.font.color.rgb = _rgb(color)

    def _heading(level: int, text: str, color: str | None,
                 new_page: bool = False) -> None:
        """一级/二级/三级标题 —— 字号、字重、段前段后全部来自 `_TYPO`。

        ⚠️ 序号由**调用方**拼进 `text`（公文那套「一、/（一）/ 1.」），这里只管排版。
        🔴 每个标题都挂 `w:outlineLvl`：目录域只认大纲级别（我们不套内置 Heading 样式）。
        🔴 `new_page`：一级标题另起一页（章节分页）。**第一个**章节不传 ——
        封面/目录已经分过页，再分一次就是一页空白。
        """
        st = typo[f"h{level}"]
        p = _para(st=st, keep=True)
        if new_page:
            p.paragraph_format.page_break_before = True
        _outline_level(p, level - 1)
        _text(p, text, font=st.font, size=st.size, bold=st.bold, color=color)

    def _caption(text: str, *, keep: bool) -> None:
        """表题（在表**上方** ⇒ `keep=True`，不许和表格分到两页）/ 图题（在图下方
        ⇒ `keep=False`；图与图题之间由图片段落自己的 `keep` 管）。"""
        st = typo["caption"]
        _text(_para(align=WD_ALIGN_PARAGRAPH.CENTER, st=st, keep=keep),
              text, font=st.font, size=st.size, bold=st.bold)

    if title:
        _tst = typo["title"]
        _text(_para(align=WD_ALIGN_PARAGRAPH.CENTER, st=_tst, keep=True), title,
              font=_tst.font, size=_tst.size, bold=_tst.bold, color=heading_color)
        _para()                        # 标题段后空一行

    numbering = _HeadingNumber(official)
    last_heading = ""
    table_no = image_no = 0
    first = True
    chapter_seen = False               # 第一个一级标题不另起页（前面已分页）

    for b in blocks:
        if b[0] == "h":
            level = b[1]
            text = _plain(b[2])
            if first and title and level == 1 and text == title:
                first = False       # 正标题与文档标题同一句 ⇒ 不重复渲染
                continue
            last_heading = text
            # 归一后的层级只用于**序号**（1..3），下面三个分支读的都是它。
            level = max(1, min(3, level - top_level + 1))
            new_page = False
            if level == 1:
                new_page = chapter_seen
                chapter_seen = True
            _heading(level, numbering.render(level, text), heading_color,
                     new_page=new_page)
        elif b[0] == "p":
            # `> ` 是 Markdown 的引用标记：docx 没有引用块，原样留着会**印出一个 ">"**
            # （报告正文首行那条「报告模板：…」就是这么来的）。
            _text(_para(indent=True, st=typo["body"]),
                  b[1][2:] if b[1].startswith("> ") else b[1])
        elif b[0] == "list":
            # 🔴 公文里不写 bullet ⇒ 列表项一律落成**缩进的正文段落**（序号也由
            # 渲染层管，`1. ` 这种是模型写的，这里照样当普通段落）。
            for item in b[2]:
                _text(_para(indent=True, st=typo["body"]), item)
        elif b[0] == "kpi":
            # 🆕 单值指标排成一排浅色卡片（`_kpi_group` 已经把连续的列表块并好）。
            _kpi_cards(d, b[1], theme, OFFICIAL_BODY_FONT)
        elif b[0] == "table":
            rows = b[1]
            if not rows:
                continue
            if official:
                table_no += 1
                cap = f"表{table_no}" + (f" {last_heading}" if last_heading else "")
                _caption(cap, keep=True)
            t = d.add_table(rows=len(rows), cols=max(len(r) for r in rows),
                            style="Table Grid")
            # 🔴 与主题无关：跨页表格从第二页起要有表头、单行不许被切成两半。
            _table_keep_together(t)
            for ri, row in enumerate(rows):
                for ci, cell in enumerate(row):
                    t.cell(ri, ci).text = _plain(cell)
                    for para in t.cell(ri, ci).paragraphs:
                        for run in para.runs:
                            # 表格用 12pt（小四）：16pt 的表在 A4 正文宽下放不下几列。
                            _cjk(run, OFFICIAL_BODY_FONT, 12,
                                 True if ri == 0 else None)
            if theme:
                # ⚠️ 在填完文本之后（`cell.text=` 重建段落会把先设的颜色抹掉）。
                _style_table(t, rows, theme)
        elif b[0] == "image" and b[2]:
            width = 6.0
            size = _png_size(b[2])
            if size and size[1] > 0 and 6.0 * size[1] / size[0] > 8.5:
                width = 8.5 * size[0] / size[1]      # 同 `_write_docx_plain`
            # ⚠️ 图片段 `keep=True`：图与它的图题必须同页（图题在下方，没人看得出来
            # 那行字属于上一页那张图）。
            _para(align=WD_ALIGN_PARAGRAPH.CENTER, keep=True).add_run().add_picture(
                io.BytesIO(b[2]), width=Inches(width))
            if official:
                image_no += 1
                cap = (b[1] or "").strip() or last_heading
                _caption(f"图{image_no}" + (f" {cap}" if cap else ""), keep=False)
        elif b[0] == "code":
            p = _para(indent=False)
            run = p.add_run(b[2])
            run.font.name = "Consolas"
            run.font.size = Pt(9)
            run.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"),
                                                                 OFFICIAL_BODY_FONT)
        first = False

    if official and sign_off:
        unit = str(sign_off.get("unit") or "").strip()
        date = str(sign_off.get("date") or "").strip()
        if unit or date:
            _para()                            # 落款与正文之间空一行
            for line in (unit, date):
                if line:
                    _text(_para(align=WD_ALIGN_PARAGRAPH.RIGHT), line)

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


def _write_xlsx(blocks: list[Block], title: str,
                *, theme: Theme | None = None) -> bytes:
    """每张表一个 sheet；主题给表头底/字、斑马纹、细边框与正文字体。

    🔴 `theme=None` ⇒ **与历史逐字节一致**（表头靛蓝、无斑马纹、无边框）。
    ⚠️ 不做数字右对齐：单元格存的是**文本**（`_plain()` 的结果），自动转数值
    会把 `007`、`1,204` 这类原样字符串变成 Excel 的另一种类型 —— 那是内容变化，
    不是换肤。docx 那条能右对齐是因为它本来就有数字列的判定。
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = Workbook()
    wb.remove(wb.active)

    head_bg = theme.table.head_bg if theme else LEGACY_XLSX_HEAD_BG
    head_fg = theme.table.head_fg if theme else LEGACY_XLSX_HEAD_FG
    head_font = Font(bold=True, color=head_fg.lstrip("#"),
                     name=(theme.cjk_font if theme else None))
    head_fill = PatternFill(start_color=head_bg.lstrip("#"),
                            end_color=head_bg.lstrip("#"), fill_type="solid")
    side = (Side(style="thin", color=theme.table.border.lstrip("#")) if theme else None)
    border = Border(left=side, right=side, top=side, bottom=side) if side else None

    prose = _text_lines(blocks)
    if prose:
        ws = wb.create_sheet("正文")
        lines = [p for p in [title] if p] + prose
        for r, line in enumerate(lines, 1):
            c = ws.cell(row=r, column=1, value=line)
            if theme:
                c.font = Font(
                    name=theme.cjk_font,
                    size=14 if (r == 1 and title) else None,
                    bold=bool(r == 1 and title),
                    color=(theme.heading if (r == 1 and title) else theme.text).lstrip("#"),
                )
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
        for ci, cell in enumerate(rows[0], 1):
            c = ws.cell(row=1, column=ci, value=_plain(cell))
            c.font, c.fill, c.alignment = head_font, head_fill, Alignment(horizontal="center")
            if border:
                c.border = border
        for ri, row in enumerate(rows[1:], 2):
            for ci, cell in enumerate(row, 1):
                c = ws.cell(row=ri, column=ci, value=_plain(cell))
                if theme:
                    c.font = Font(name=theme.cjk_font, color=theme.text.lstrip("#"))
                    # 斑马纹从**第二个数据行**开始（与 docx `_style_table` 同一条）
                    if (ri - 2) % 2 == 1:
                        c.fill = PatternFill(start_color=theme.table.zebra.lstrip("#"),
                                             end_color=theme.table.zebra.lstrip("#"),
                                             fill_type="solid")
                    if border:
                        c.border = border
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


def _html(blocks: list[Block], title: str,
          img_width: int | None = PDF_IMG_WIDTH) -> str:
    """块 → HTML。`img_width=None` ⇒ 图片不写 width 属性（长图那条，交给 CSS 缩放）。"""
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
            mime = _img_mime(b[2])
            src = f"data:{mime};base64,{base64.b64encode(b[2]).decode()}"
            # 只缩不放：小图强行拉宽会糊。`Story` 对 CSS `max-width` 不生效，只认 width 属性。
            # 🔴 SVG **没有这个顾虑**（矢量，放大不糊）⇒ 统一按 `img_width` 摆，与原先
            # PNG 的观感尺寸一致（PNG 是 2 倍图，`min(png_px, 480)` 实际也是 480）。
            size = _png_size(b[2])
            width = ""
            if img_width:
                if size:
                    width = f" width='{min(size[0], img_width)}'"
                elif mime == "image/svg+xml":
                    width = f" width='{img_width}'"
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


def _pdf_rgb(color: str) -> tuple[float, float, float]:
    """`#RRGGBB` → PyMuPDF 要的 0~1 三元组。非法值给黑色（⛔ 不抛：颜色不该挡出件）。"""
    v = str(color or "").lstrip("#")
    if len(v) == 3:
        v = "".join(ch * 2 for ch in v)
    if len(v) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in v):
        v = "000000"
    return tuple(int(v[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


def _pdf_fit_text(text: str, size: float, maxw: float) -> str:
    """按实际字宽裁到一行（页眉标题不能换行，也不能压到版心）。"""
    import pymupdf

    if pymupdf.get_text_length(text, fontname="china-s", fontsize=size) <= maxw:
        return text
    t = text
    while t and pymupdf.get_text_length(t + "..", fontname="china-s",
                                        fontsize=size) > maxw:
        t = t[:-1]
    return (t + "..") if t else ""


def _stamp_pdf(data: bytes, *, title: str, cover: dict,
               theme: Theme | None = None) -> bytes:
    """给**已经出好的 PDF** 盖装帧层：首页插封面、其余页逐页写页眉与页脚。

    🔴 为什么是"出完再盖"而不是"让每条渲染路径自己画"：
      pdf 有**两条**渲染路径（PyMuPDF Story / chromium 打印），装帧只写一份，
      两条路才对得上；也让 `cover=None` 时两条路**逐字节不变**。
    🔴 页码把封面算第 1 页（正文从「第 2 页」起），封面自己不盖页眉页脚 ——
      与 docx 的 `different_first_page_header_footer` 同一条口径。
    """
    import html as _h

    import pymupdf

    ink = theme.heading if theme else NEUTRAL_INK
    muted = theme.muted if theme else NEUTRAL_MUTED
    rule = theme.accent if theme else NEUTRAL_RULE

    doc = pymupdf.open("pdf", data)
    if not doc.page_count:
        return data
    box = doc[0].rect
    w, h, m = box.width, box.height, PDF_MARGIN

    # ---- 封面页 ----
    fams = ["'Noto Sans CJK SC'", "'PingFang SC'", "'Microsoft YaHei'",
            "'Heiti SC'", "sans-serif"]
    if theme and theme.cjk_font:            # 主题字体优先；服务器上没有就落回下一档
        fams.insert(0, f"'{theme.cjk_font}'")
    css = "*{font-family:" + ",".join(fams) + "}"

    parts: list[str] = []
    t = str(cover.get("title") or "").strip()
    if t:
        parts.append(f"<div style='font-size:28pt;font-weight:bold;line-height:1.3;"
                     f"color:{ink}'>{_h.escape(t)}</div>")
    # 🔴 细线必须**手算左边距**：`insert_htmlbox` 的 CSS 子集既不认 `margin:auto`，
    # 也不把 `inline-block` 交给父级 `text-align:center`（实测两种都贴左缘）。
    _rule_w = 120.0
    _rule_left = max(0.0, (w - 2 * m - _rule_w) / 2)
    parts.append(f"<div style='margin:22px 0 0 {_rule_left:.1f}px;"
                 f"width:{_rule_w:.0f}px;border-top:1.5px solid {rule}'></div>")
    sub = str(cover.get("subtitle") or "").strip()
    if sub:
        parts.append(f"<div style='margin-top:18px;font-size:15pt;color:{muted}'>"
                     f"{_h.escape(sub)}</div>")
    meta = [str(cover.get(k) or "").strip() for k in ("unit", "date")]
    meta = [x for x in meta if x]
    if meta:
        parts.append(f"<div style='margin-top:44px;font-size:12pt;color:{muted}'>"
                     + "　".join(_h.escape(x) for x in meta) + "</div>")

    cover_page = doc.new_page(pno=0, width=w, height=h)   # pno=0 ⇒ 插在正文之前
    # `insert_htmlbox` 用系统字体（主题的「仿宋_GB2312」在服务器上多半没有，
    # CSS 的 font-family 列表会自动落到 Noto/PingFang）。
    cover_page.insert_htmlbox(
        pymupdf.Rect(m, h * 0.26, w - m, h * 0.82),
        "<div style='text-align:center'>" + "".join(parts) + "</div>", css=css)

    # ---- 正文页的页眉 / 页脚（封面跳过）----
    total = doc.page_count                       # 含封面：与 Word 的「共 N 页」一致
    head = _pdf_fit_text(str(title or "").strip(), 9, w - 2 * m)
    for pno in range(1, total):
        page = doc[pno]
        if head:
            page.insert_text(pymupdf.Point(m, 34), head, fontname="china-s",
                             fontsize=9, color=_pdf_rgb(muted))
        page.draw_line(pymupdf.Point(m, 42), pymupdf.Point(w - m, 42),
                       color=_pdf_rgb(rule), width=0.7)
        foot = f"第 {pno + 1} 页 / 共 {total} 页"
        fw = pymupdf.get_text_length(foot, fontname="china-s", fontsize=9)
        page.insert_text(pymupdf.Point((w - fw) / 2, h - 26), foot,
                         fontname="china-s", fontsize=9, color=_pdf_rgb(muted))

    return doc.tobytes(garbage=3, deflate=True)


def _write_pdf(blocks: list[Block], title: str, *,
               theme: Theme | None = None,
               cover: dict | None = None) -> bytes:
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
        # 视觉层只**追加**一段颜色；`_PDF_CSS` 是基础排版，⛔ 主题不碰字号/边距。
        story = pymupdf.Story(html=html,
                              user_css=_PDF_CSS + (theme_css(theme) if theme else ""))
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
        data = Path(path).read_bytes()
        # 装帧在**出完之后**盖（见 `_stamp_pdf` 的理由）。`cover=None` 原样返回。
        return _stamp_pdf(data, title=title, cover=cover, theme=theme) if cover else data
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
) -> list[tuple[str, list[Block], list[list[str]], list[bytes], bool]]:
    """块序列 → 页序列 `[(标题, 文字块, 表格们, 图片们, 是否封面)]`。

    🔴 **哪一级标题分页，看整篇的标题结构**（这是"模型写得出、我们认得出"的约定）：
    - 有**两个以上** `#` ⇒ 一级标题是章节 ⇒ **`#` 分页**（`##` 留在页内当小节）；
    - `#` 只有**一个**（或没有）⇒ 它是**整份的标题**，章节只能看 `##` ⇒ **`##` 也分页**。
      ⚠️ 报告模板产出的是「`# 标题` + `## 章节`」—— 只按 `#` 分页时**整份报告会挤成
      一页**（2026-11-07 用户说的"太丑"里，这一条比配色更致命）。
    - 第一个可作页标题的标题**之前**的内容 → 封面页（标题取 `title`，没有就取首行）；
    - 每张表格 / 每张图**独占一页**：与文字同页会重叠（占位符自动撑高，而表格与图片是
      **绝对定位**的）。
    - 第 5 项 `cover`：只有**封面那一页**排成封面版式（大标题 + 副标题 + 色条）。
      ⛔ 别按"第一页就叫封面"判 —— 正文直接以 `# 章名` 开头的稿子，那一页是**章标题页**，
      排成封面会把一章的正文挤成副标题。
    """
    breaks = {1}
    if sum(1 for b in blocks if b[0] == "h" and b[1] == 1) <= 1:
        breaks.add(2)
    starts = [i for i, b in enumerate(blocks) if b[0] == "h" and b[1] in breaks]
    pages: list[tuple[str, list[Block], list[list[str]], list[bytes], bool]] = []

    def _is_abs(b: Block) -> bool:
        """绝对定位的块：不能和文字同页。"""
        return b[0] == "table" or b[0] == "image"

    if not starts:
        text = [b for b in blocks if not _is_abs(b)]
        tables = [b[1] for b in blocks if b[0] == "table" and b[1]]
        images = [b[2] for b in blocks if b[0] == "image" and b[2]]
        lines = _text_lines(text)
        # 整篇只有一句标题（没有正文块）⇒ 那一页就是封面
        pages.append((title or (lines[0] if lines else "导出内容"), text, tables, images,
                      not text and not tables and not images))
    else:
        first = starts[0]
        cover = [b for b in blocks[:first] if not _is_abs(b)]
        # 封面页：标题与页首标题是同一句时不重复加（与 docx / pdf 同一条去重）
        same_head = bool(title) and _plain(blocks[first][2]) == title
        if cover or (title and not same_head):
            clines = _text_lines(cover)
            pages.append((title or (clines[0] if clines else "导出内容"), cover, [], [], True))
        # 🆕 入参标题与页首标题是同一句（报告模板 `# 标题` 就是这个形状）⇒ 那一页
        # 直接排成**封面**（大标题 + 色条），⛔ 不再另加一页重复的封面。
        pending = bool(title) and same_head and not cover
        head, text, tables, images = "", [], [], []
        for b in blocks[first:]:
            if b[0] == "h" and b[1] in breaks:
                if head:
                    pages.append((head, text, tables, images,
                                  pending and not tables and not images))
                    pending = False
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
            pages.append((head, text, tables, images,
                          pending and not tables and not images))

    out: list[tuple[str, list[Block], list[list[str]], list[bytes], bool]] = []
    for h, txt, tbls, imgs, cover in pages:
        # 正文里若重复了页标题，去掉那一行（标题取自 `#` 时它已被消费，取自正文/入参时不然）
        if txt and _text_lines(txt)[:1] == [_plain(h)]:
            txt = _drop_first_line(txt, _plain(h))
        # ⚠️ 整节只有表格/图片时**不留一页空标题页**：那会变成一张只有页眉的白纸
        # （"这一节没有正文"和"多一张白纸"在翻页时是两回事）。没有表格/图片时照旧
        # 留一页 —— 那是**章节分隔页**，是故意的一页。
        if txt or not (tbls or imgs):
            out.append((h, txt, [], [], cover))
        # 表格 / 图片拆成独立页，排在它所属那一页之后（顺序不乱）
        out.extend((h, [], [t], [], False) for t in tbls)
        out.extend((h, [], [], [i], False) for i in imgs)
    return out


# ── pptx 版面常量（英寸）────────────────────────────────────
#
# 🔴 这里是 **16:9**。python-pptx 的默认模板是 4:3（10×7.5）—— 那是 2003 年的
# 投影比例，而母版里每个占位符的位置都是照 4:3 摆的 ⇒ 换比例后**每一页都得自己摆**，
# 布局漂了就会看到"内容全挤在左边 10 英寸里、右边空一大条"（2026-11-07 之前的
# 那份 ppt 正是这样：默认模板 + 默认配色 + `Table Grid` 裸表）。
_PPT_W = 13.333
_PPT_H = 7.5
_PPT_MX = 0.72                    # 左右留白
_PPT_CW = _PPT_W - 2 * _PPT_MX    # 内容区宽（11.89）
_PPT_TITLE_TOP = 0.42
_PPT_RULE_Y = 1.40                # 标题下的细线
_PPT_BODY_TOP = 1.62
_PPT_FOOT_TOP = 6.96
_PPT_BODY_H = _PPT_FOOT_TOP - 0.12 - _PPT_BODY_TOP


def _pptx_disp_len(text: str) -> float:
    """文字宽度，单位 = 当前字号的 em 数（中日韩全角 1.0，拉丁字母 0.55）。

    ⚠️ 只服务"这页放不放得下"：估**偏保守**（多算行）比偏乐观好 —— 少算的后果是
    字压出纸边，而那一刻没有任何地方会报错。
    """
    from unicodedata import east_asian_width

    return sum(1.0 if east_asian_width(ch) in ("W", "F") else 0.55
               for ch in str(text or ""))


def _pptx_set_font(run, theme: Theme, size: float, *, bold: bool = False,
                   color: str | None = None, mono: bool = False) -> None:
    """给一个 run 上字体。🔴 必须同时写 `a:latin` 与 `a:ea` —— 只写 latin 的话，
    `微软雅黑` 只对数字和字母生效，中文会掉回母版的东亚字体（宋体）。"""
    from lxml import etree
    from pptx.oxml.ns import qn
    from pptx.util import Pt

    font = run.font
    font.size = Pt(size)
    font.bold = bold
    font.name = "Consolas" if mono else theme.latin_font
    if color:
        font.color.rgb = _rgb(color, pptx=True)
    rPr = run._r.get_or_add_rPr()
    ea = rPr.find(qn("a:ea"))
    if ea is None:
        ea = etree.SubElement(rPr, qn("a:ea"))
    ea.set("typeface", theme.cjk_font)


def _pptx_bullet(para, char: str | None) -> None:
    """段落前缀：`None` ⇒ 去符号并顶格（段、小标题）；给字符 ⇒ 悬挂缩进的项目符号。"""
    from lxml import etree
    from pptx.oxml.ns import qn

    pPr = para._p.get_or_add_pPr()
    for tag in ("a:buNone", "a:buChar", "a:buAutoNum"):
        for el in pPr.findall(qn(tag)):
            pPr.remove(el)
    if char is None:
        pPr.set("marL", "0")
        pPr.set("indent", "0")
        etree.SubElement(pPr, qn("a:buNone"))
    else:
        pPr.set("marL", "285750")          # 0.3125 英寸
        pPr.set("indent", "-285750")
        el = etree.SubElement(pPr, qn("a:buChar"))
        el.set("char", char)


def _pptx_textbox(slide, left: float, top: float, width: float, height: float,
                  *, anchor=None):
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
    from pptx.util import Inches

    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = box.text_frame
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE      # 字号我们自己算；自动缩放会和纸面打架
    tf.margin_left = tf.margin_right = Inches(0)
    tf.margin_top = tf.margin_bottom = Inches(0)
    tf.vertical_anchor = anchor if anchor is not None else MSO_ANCHOR.TOP
    return box


def _pptx_rect(slide, left: float, top: float, width: float, height: float,
               color: str, *, rounded: bool = False):
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches

    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE,
        Inches(left), Inches(top), Inches(width), Inches(height))
    if rounded:
        shape.adjustments[0] = 0.08
    shape.fill.solid()
    shape.fill.fore_color.rgb = _rgb(color, pptx=True)
    shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def _pptx_border(cell, color: str, width_pt: float = 0.75) -> None:
    """单元格四边细线。⚠️ 要在 `cell.fill` **之前**调：`a:ln*` 在 `tcPr` 里排在填充
    之前，先填后插会让 XML 顺序不合 schema（PowerPoint 会自己修，WPS 可能直接报错）。"""
    from lxml import etree
    from pptx.oxml.ns import qn
    from pptx.util import Pt

    tcPr = cell._tc.get_or_add_tcPr()
    for i, tag in enumerate(("a:lnL", "a:lnR", "a:lnT", "a:lnB")):
        old = tcPr.find(qn(tag))
        if old is not None:
            tcPr.remove(old)
        ln = etree.Element(qn(tag))
        ln.set("w", str(int(Pt(width_pt))))
        ln.set("cap", "flat")
        ln.set("cmpd", "sng")
        ln.set("algn", "ctr")
        fill = etree.SubElement(ln, qn("a:solidFill"))
        clr = etree.SubElement(fill, qn("a:srgbClr"))
        clr.set("val", str(color or "").lstrip("#").upper())
        tcPr.insert(i, ln)


def _pptx_drop(shape) -> None:
    """删掉一个不用的占位符（否则编辑态会显示「单击此处添加副标题」）。"""
    shape._element.getparent().remove(shape._element)


def _pptx_head(slide, head: str, theme: Theme) -> None:
    """页眉：左侧色块 + 标题 + 分隔线。标题仍是**真占位符**（`shapes.title`）。"""
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.util import Inches

    _pptx_rect(slide, _PPT_MX, 0.52, 0.10, 0.60, theme.primary)
    ph = slide.shapes.title
    ph.left, ph.top = Inches(_PPT_MX + 0.28), Inches(_PPT_TITLE_TOP)
    ph.width, ph.height = Inches(_PPT_CW - 0.28), Inches(0.86)
    tf = ph.text_frame
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = Inches(0)
    tf.margin_top = tf.margin_bottom = Inches(0)
    tf.text = head or " "
    size = 26.0 if _pptx_disp_len(head) <= 32 else 22.0
    for para in tf.paragraphs:
        para.alignment = PP_ALIGN.LEFT
        for run in para.runs:
            _pptx_set_font(run, theme, size, bold=True, color=theme.heading)
    _pptx_rect(slide, _PPT_MX, _PPT_RULE_Y, _PPT_CW, 0.014, theme.table.border)


def _pptx_footer(slide, deck: str, page: int, theme: Theme) -> None:
    from pptx.enum.text import PP_ALIGN

    if deck:
        box = _pptx_textbox(slide, _PPT_MX, _PPT_FOOT_TOP, _PPT_CW - 1.2, 0.26)
        run = box.text_frame.paragraphs[0].add_run()
        run.text = deck
        _pptx_set_font(run, theme, 9, color=theme.muted)
    box = _pptx_textbox(slide, _PPT_W - _PPT_MX - 1.0, _PPT_FOOT_TOP, 1.0, 0.26)
    para = box.text_frame.paragraphs[0]
    para.alignment = PP_ALIGN.RIGHT
    run = para.add_run()
    run.text = str(page)
    _pptx_set_font(run, theme, 9, color=theme.muted)


def _pptx_cover(prs, head: str, blocks: list[Block], theme: Theme) -> None:
    """封面：左侧主色条 + 大标题 + 短横线 + 副标题（第一个 `#` 之前的正文）。"""
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.util import Inches

    slide = prs.slides.add_slide(prs.slide_layouts[0])     # 标题 + 副标题
    _pptx_rect(slide, 0, 0, 0.22, _PPT_H, theme.primary)
    _pptx_rect(slide, 0, _PPT_H - 0.09, _PPT_W, 0.09, theme.accent)

    title = slide.shapes.title
    title.left, title.top = Inches(1.0), Inches(1.85)
    title.width, title.height = Inches(_PPT_W - 2.0), Inches(1.95)
    tf = title.text_frame
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.vertical_anchor = MSO_ANCHOR.BOTTOM
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Inches(0)
    tf.text = head or " "
    disp = _pptx_disp_len(head)
    size = 40.0 if disp <= 30 else (32.0 if disp <= 46 else 26.0)
    for para in tf.paragraphs:
        para.alignment = PP_ALIGN.LEFT
        for run in para.runs:
            _pptx_set_font(run, theme, size, bold=True, color=theme.heading)

    _pptx_rect(slide, 1.0, 4.02, 1.7, 0.09, theme.accent)

    sub = next((ph for ph in slide.placeholders if ph.placeholder_format.idx == 1), None)
    if sub is None:
        return
    lines = _text_lines(blocks)
    if not lines:
        _pptx_drop(sub)
        return
    sub.left, sub.top = Inches(1.0), Inches(4.28)
    sub.width, sub.height = Inches(_PPT_W - 2.0), Inches(1.75)
    stf = sub.text_frame
    stf.word_wrap = True
    stf.auto_size = MSO_AUTO_SIZE.NONE
    stf.vertical_anchor = MSO_ANCHOR.TOP
    stf.margin_left = stf.margin_right = stf.margin_top = stf.margin_bottom = Inches(0)
    stf.text = "\n".join(lines)
    for para in stf.paragraphs:
        para.alignment = PP_ALIGN.LEFT
        para.line_spacing = 1.35
        for run in para.runs:
            _pptx_set_font(run, theme, 16, color=theme.muted)


def _pptx_units(blocks: list[Block]) -> list[dict]:
    """文字块 → 段落单元。保留 `**粗体**`（走真 run）与列表层级，⛔ 不先摊平成行。"""
    units: list[dict] = []
    for b in blocks:
        if b[0] == "h":
            units.append({"kind": "h2" if b[1] <= 2 else "h3", "text": _plain(b[2])})
        elif b[0] == "p":
            units.append({"kind": "p", "runs": _runs(b[1])})
        elif b[0] == "list":
            for i, item in enumerate(b[2] or (), 1):
                units.append({"kind": "num" if b[1] else "bullet",
                              "runs": _runs(item), "no": i})
        elif b[0] == "code":
            for line in str(b[2] or "").rstrip("\n").split("\n"):
                units.append({"kind": "code", "runs": [(line, False)]})
        elif b[0] == "kpi":
            units.append({"kind": "kpi", "pairs": b[1]})
    return units


def _pptx_measure(units: list[dict], size: float, width_in: float) -> float:
    """这组段落排下来有多高（点）。小标题按 `size + 4/1` 参与估算。"""
    total = 0.0
    for u in units:
        kind = u["kind"]
        ps = size + (4 if kind == "h2" else 1 if kind == "h3" else 0)
        text = u["text"] if kind in ("h2", "h3") else "".join(t for t, _ in u["runs"])
        cap = max(4.0, width_in * 72.0 / ps)
        lines = max(1, math.ceil(_pptx_disp_len(text) / cap))
        lh = ps * (1.24 if kind in ("p", "bullet", "num", "code") else 1.2)
        total += lines * lh + {"h2": 21.0, "h3": 15.0}.get(kind, 5.0)
    return total


def _pptx_fit(units: list[dict], width_in: float, height_in: float) -> float | None:
    """能放下的最大正文字号（16 → 14）；14 还放不下 ⇒ `None`（交给拆页）。"""
    for size in (16.0, 15.0, 14.0):
        if _pptx_measure(units, size, width_in) <= height_in * 72.0:
            return size
    return None


def _pptx_split(units: list[dict], width_in: float, height_in: float,
                size: float) -> list[list[dict]]:
    """按段落边界拆成多页。🔴 宁可多一页，⛔ 不把字缩到 10 磅 —— 一屏挤满小字
    在投影上等于没有字。"""
    chunks: list[list[dict]] = []
    cur: list[dict] = []
    for u in units:
        trial = cur + [u]
        if cur and _pptx_measure(trial, size, width_in) > height_in * 72.0:
            chunks.append(cur)
            cur = [u]
        else:
            cur = trial
    if cur:
        chunks.append(cur)
    return chunks or [[]]


def _pptx_body(slide, units: list[dict], base: float, theme: Theme,
               top: float, height: float) -> None:
    """正文写进**内容占位符**（不是散落的文本框）：PowerPoint 的大纲视图只显示
    占位符里的字 —— 用文本框的话，用户在"大纲"里看到的是一页空白，改稿只能逐框点。"""
    from pptx.enum.text import MSO_AUTO_SIZE, PP_ALIGN
    from pptx.util import Inches, Pt

    ph = next((p for p in slide.placeholders if p.placeholder_format.idx == 1), None)
    if ph is not None:
        ph.left, ph.top = Inches(_PPT_MX + 0.12), Inches(top)
        ph.width, ph.height = Inches(_PPT_CW - 0.24), Inches(height)
        tf = ph.text_frame
        tf.word_wrap = True
        tf.auto_size = MSO_AUTO_SIZE.NONE
        tf.margin_left = tf.margin_right = Inches(0)
        tf.margin_top = tf.margin_bottom = Inches(0)
    else:                                   # 没有内容占位符（理论上不会走到）
        tf = _pptx_textbox(slide, _PPT_MX + 0.12, top, _PPT_CW - 0.24, height).text_frame
    first = True
    for u in units:
        para = tf.paragraphs[0] if first else tf.add_paragraph()
        is_first, first = first, False
        para.alignment = PP_ALIGN.LEFT
        kind = u["kind"]
        if kind in ("h2", "h3"):
            _pptx_bullet(para, None)
            para.space_before = Pt(0 if is_first else (16 if kind == "h2" else 10))
            para.space_after = Pt(5)
            run = para.add_run()
            run.text = u["text"]
            _pptx_set_font(run, theme, base + (4 if kind == "h2" else 1), bold=True,
                           color=theme.heading if kind == "h2" else theme.accent)
            continue
        _pptx_bullet(para, "•" if kind == "bullet" else None)
        para.line_spacing = 1.24
        para.space_after = Pt(1 if kind == "code" else 4)
        if kind == "num":
            run = para.add_run()
            run.text = f"{u['no']}. "
            _pptx_set_font(run, theme, base, color=theme.primary)
        if kind == "code":
            for text, _bold in u["runs"]:
                run = para.add_run()
                run.text = text
                _pptx_set_font(run, theme, base - 3, color=theme.muted, mono=True)
            continue
        for text, bold in u["runs"]:
            if not text:
                continue
            run = para.add_run()
            run.text = text
            _pptx_set_font(run, theme, base, bold=bold, color=theme.text)


def _pptx_kpi_height(pairs_list: list[list[tuple[str, str]]]) -> float:
    """指标条占的高度（英寸）。与 `_pptx_kpi` 的摆法**同一份算术**，⛔ 别各算各的。"""
    h = 0.0
    for pairs in pairs_list:
        rows = -(-len(pairs) // 4)
        h += rows * (1.02 + 0.18) + 0.06
    return h


def _pptx_kpi(slide, pairs_list: list[list[tuple[str, str]]], theme: Theme,
              top: float) -> float:
    """一排指标卡：浅色底 + 小字标签 + 大字值（每行最多 4 张）。返回占用高度。"""
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Pt

    y = top
    gap, card_h = 0.18, 1.02
    for pairs in pairs_list:
        per_row = min(4, len(pairs))
        card_w = (_PPT_CW - gap * (per_row - 1)) / per_row
        for start in range(0, len(pairs), per_row):
            # 不足一排时左对齐，⛔ 不把三张卡拉宽成四张的样子
            for i, (label, value) in enumerate(pairs[start:start + per_row]):
                x = _PPT_MX + i * (card_w + gap)
                _pptx_rect(slide, x, y, card_w, card_h, tint(theme.accent, 0.10), rounded=True)
                box = _pptx_textbox(slide, x + 0.18, y + 0.10, card_w - 0.36, card_h - 0.20,
                                    anchor=MSO_ANCHOR.MIDDLE)
                tf = box.text_frame
                para = tf.paragraphs[0]
                para.alignment = PP_ALIGN.LEFT
                run = para.add_run()
                run.text = _plain(label)
                _pptx_set_font(run, theme, 11, color=theme.muted)
                para2 = tf.add_paragraph()
                para2.alignment = PP_ALIGN.LEFT
                para2.space_before = Pt(3)
                run2 = para2.add_run()
                run2.text = _plain(value)
                _pptx_set_font(run2, theme, 20, bold=True, color=theme.heading)
            y += card_h + gap
        y += 0.06
    return y - top


def _pptx_table_rows(grid: list[list[str]], widths: list[float],
                     size: float) -> list[int]:
    """每行占几行字（按最挤的那一格算）。"""
    out = []
    for row in grid:
        lines = 1
        for ci, cell in enumerate(row):
            cap = max(2.0, widths[ci] * 72.0 / size - 0.5)
            lines = max(lines, math.ceil(_pptx_disp_len(_plain(cell)) / cap))
        out.append(lines)
    return out


def _pptx_table_measure(grid: list[list[str]], widths: list[float], size: float) -> float:
    return sum(n * size * 1.22 + 9.0 for n in _pptx_table_rows(grid, widths, size))


def _pptx_table(slide, rows: list[list[str]], theme: Theme) -> None:
    """主题表格：表头主色底白字、斑马纹、细边框、数字右对齐、列宽按内容分配。"""
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Inches

    n_cols = max(len(r) for r in rows)
    grid = [list(r) + [""] * (n_cols - len(r)) for r in rows]

    # 列宽按内容分：全是短数字的列给窄一点，长句子给宽一点（下限 0.9 英寸）
    weights = [max(5.0, min(max(_pptx_disp_len(_plain(r[ci])) for r in grid), 60.0))
               for ci in range(n_cols)]
    total = sum(weights)
    widths = [max(0.9, _PPT_CW * w / total) for w in weights]
    k = _PPT_CW / sum(widths)                       # 抬过下限后总宽会变 ⇒ 归一
    widths = [w * k for w in widths]

    size = 9.0
    for cand in (14.0, 13.0, 12.0, 11.0, 10.0):
        if _pptx_table_measure(grid, widths, cand) <= _PPT_BODY_H * 72.0:
            size = cand
            break

    lines = _pptx_table_rows(grid, widths, size)
    height = min(_pptx_table_measure(grid, widths, size) / 72.0, _PPT_BODY_H)
    shape = slide.shapes.add_table(len(grid), n_cols, Inches(_PPT_MX), Inches(_PPT_BODY_TOP),
                                   Inches(_PPT_CW), Inches(height))
    table = shape.table
    table.first_row = False                          # 默认样式的表头/斑马纹全部自己画
    table.horz_banding = False
    for ci, w in enumerate(widths):
        table.columns[ci].width = Inches(w)
    for ri, n in enumerate(lines):
        table.rows[ri].height = Inches((n * size * 1.22 + 9.0) / 72.0)

    for ri, row in enumerate(grid):
        head_row = ri == 0
        for ci, raw in enumerate(row):
            cell = table.cell(ri, ci)
            text = _plain(raw).strip()
            numeric = bool(text) and bool(_NUM_CELL_RE.match(text))
            _pptx_border(cell, theme.table.border)
            fill = (theme.table.head_bg if head_row
                    else theme.table.zebra if ri % 2 == 0 else PAPER)
            cell.fill.solid()
            cell.fill.fore_color.rgb = _rgb(fill, pptx=True)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_left = cell.margin_right = Inches(0.09)
            cell.margin_top = cell.margin_bottom = Inches(0.03)
            cell.text = text
            para = cell.text_frame.paragraphs[0]
            para.alignment = PP_ALIGN.RIGHT if numeric else PP_ALIGN.LEFT
            para.line_spacing = 1.12
            for run in para.runs:
                _pptx_set_font(run, theme, size,
                               bold=head_row or (ci == 0 and n_cols > 2 and not numeric),
                               color=theme.table.head_fg if head_row else theme.text)


def _pptx_picture(slide, data: bytes, theme: Theme) -> None:
    """一张图按比例铺满内容区、居中，加一条浅边框（白底图不描边会浮在纸上）。"""
    from pptx.util import Inches, Pt

    size = _png_size(data)
    if size and size[0] and size[1]:
        ratio = size[1] / size[0]
        width = _PPT_CW
        height = width * ratio
        if height > _PPT_BODY_H:
            height = _PPT_BODY_H
            width = height / ratio
    else:
        width, height = _PPT_CW, _PPT_BODY_H
    left = _PPT_MX + (_PPT_CW - width) / 2
    top = _PPT_BODY_TOP + (_PPT_BODY_H - height) / 2
    pic = slide.shapes.add_picture(io.BytesIO(data), Inches(left), Inches(top),
                                   width=Inches(width), height=Inches(height))
    pic.line.color.rgb = _rgb(theme.table.border, pptx=True)
    pic.line.width = Pt(0.75)
    pic.shadow.inherit = False


def _write_pptx(blocks: list[Block], title: str, *,
                theme: Theme | None = None) -> bytes:
    """Markdown 块 → 演示稿字节流（16:9、主题配色、按内容量选字号/拆页）。

    🔴 `theme=None` **也上色**（用 `doc_theme.DEFAULT_THEME`）：演示稿没有"无色版"——
    python-pptx 的默认母版就是"丑"本身，退回它等于这一批白做。这与 docx/pdf 的
    "`theme=None` ⇒ 与历史逐字节一致"是**两条不同的纪律**，刻意如此。
    """
    from pptx import Presentation
    from pptx.util import Inches

    th = theme or DEFAULT_THEME
    deck = (title or "").strip()
    prs = Presentation()
    prs.slide_width = Inches(_PPT_W)
    prs.slide_height = Inches(_PPT_H)

    page = 0
    for head, text, tables, images, is_cover in _pptx_sections(_kpi_group(blocks), title):
        head_txt = _plain(head) or deck or " "
        if is_cover:
            _pptx_cover(prs, head_txt, text, th)
            continue
        if tables or images:
            page += 1
            slide = prs.slides.add_slide(prs.slide_layouts[5])      # 只有标题
            _pptx_head(slide, head_txt, th)
            if tables:
                _pptx_table(slide, tables[0], th)
            else:
                _pptx_picture(slide, images[0], th)
            _pptx_footer(slide, deck, page, th)
            continue

        units = _pptx_units(text)
        kpis = [u["pairs"] for u in units if u["kind"] == "kpi"]
        rest = [u for u in units if u["kind"] != "kpi"]
        # 指标条占顶部 ⇒ 正文可用高度跟着变（两处用**同一份**算术）
        top0 = _PPT_BODY_TOP + (_pptx_kpi_height(kpis) + 0.10 if kpis else 0.0)
        avail0 = _PPT_FOOT_TOP - 0.12 - top0
        base = _pptx_fit(rest, _PPT_CW - 0.24, avail0) if rest else 16.0
        if base is None:
            base = 14.0
            chunks = _pptx_split(rest, _PPT_CW - 0.24, avail0, base)
        else:
            chunks = [rest]
        for i, chunk in enumerate(chunks):
            page += 1
            slide = prs.slides.add_slide(prs.slide_layouts[1])      # 标题 + 内容
            _pptx_head(slide, head_txt if i == 0 else head_txt + "（续）", th)
            top, height = _PPT_BODY_TOP, _PPT_BODY_H
            if i == 0 and kpis:
                _pptx_kpi(slide, kpis, th, top)
                top, height = top0, avail0
            if chunk:
                _pptx_body(slide, chunk, base, th, top, height)
            _pptx_footer(slide, deck, page, th)

    if not prs.slides:                                              # 空内容也给一个能打开的 deck
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        _pptx_head(slide, deck or "导出内容", th)
        _pptx_footer(slide, deck, 1, th)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ═══════════════════════════════════════════════════════════
#  网页演示稿（.html）—— 浏览器直接放，不依赖 Office / soffice
# ═══════════════════════════════════════════════════════════

#: 键盘/滚轮翻页。⛔ 不引用任何外部资源；预览里以 `sandbox="allow-scripts"`
#: （**不带** allow-same-origin ⇒ 不透明源，脚本摸不到父页）运行这份文件。
_DECK_JS = """(function(){
var s=[].slice.call(document.querySelectorAll('.slide'));if(!s.length)return;
function at(){var y=window.scrollY+8,i=0;for(var k=0;k<s.length;k++){
if(s[k].getBoundingClientRect().top+window.scrollY<=y)i=k;}return i;}
function go(d){var i=Math.max(0,Math.min(s.length-1,at()+d));
s[i].scrollIntoView({behavior:'smooth',block:'start'});}
document.addEventListener('keydown',function(e){
if(e.key==='ArrowRight'||e.key==='ArrowDown'||e.key==='PageDown'||e.key===' '){
e.preventDefault();go(1);}
else if(e.key==='ArrowLeft'||e.key==='ArrowUp'||e.key==='PageUp'){
e.preventDefault();go(-1);}
else if(e.key==='Home'){e.preventDefault();s[0].scrollIntoView();}
else if(e.key==='End'){e.preventDefault();s[s.length-1].scrollIntoView();}
});})();"""


def _deck_css(theme: Theme) -> str:
    """演示稿的**全部**样式（自包含，⛔ 不引外链字体/脚本）。颜色只来自 `Theme`。"""
    import html as _h

    cjk = _h.escape(theme.cjk_font, quote=True)
    latin = _h.escape(theme.latin_font, quote=True)
    return (
        "*{box-sizing:border-box}"
        f"html,body{{margin:0;padding:0;background:{NEUTRAL_CARD_FILL};color:{theme.text};"
        f"font-family:\"{cjk}\",\"{latin}\",system-ui,sans-serif;"
        "-webkit-font-smoothing:antialiased}"
        "body{padding:20px 20px 44px}"
        ".deck{max-width:1240px;margin:0 auto}"
        ".slide{position:relative;display:flex;flex-direction:column;width:100%;"
        f"aspect-ratio:16/9;margin:0 auto 22px;padding:7% 8% 9%;background:{PAPER};"
        f"border:1px solid {theme.table.border};border-radius:4px;overflow:hidden;"
        "font-size:clamp(11px,1.3vw,19px);line-height:1.6}"
        ".slide.cover{justify-content:center;padding-left:9%;"
        f"border-left:14px solid {theme.primary}}}"
        f".cover h1{{margin:0 0 .45em;font-size:clamp(22px,3.4vw,50px);"
        f"line-height:1.2;color:{theme.heading};font-weight:700}}"
        f".cover .rule{{width:110px;height:5px;background:{theme.accent};margin:0 0 1.1em}}"
        f".cover .sub{{color:{theme.muted};font-size:.95em;line-height:1.75}}"
        ".cover .sub p{margin:0 0 .35em}"
        ".slide h2.title{flex:0 0 auto;margin:0 0 12px;padding-left:14px;"
        f"border-left:5px solid {theme.accent};font-size:clamp(17px,2.1vw,29px);"
        f"line-height:1.25;color:{theme.heading};font-weight:700}}"
        f".hairline{{flex:0 0 auto;height:1px;background:{theme.table.border};"
        "margin:0 0 16px}"
        ".body{flex:1 1 auto;min-height:0;overflow:auto;padding-right:2px}"
        ".body h2{font-size:1.22em;margin:.7em 0 .3em}"
        ".body h3{font-size:1.05em;margin:.6em 0 .25em}"
        ".body p{margin:.32em 0}"
        ".body ul,.body ol{margin:.3em 0;padding-left:1.35em}"
        ".body li{margin:.16em 0}"
        f".body b{{color:{theme.heading}}}"
        f".body pre{{background:{theme.table.zebra};padding:.6em .8em;"
        "border-radius:4px;font-size:.78em;overflow:auto;line-height:1.45}"
        ".body code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}"
        ".kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));"
        "gap:.7em;margin:0 0 .9em}"
        f".kpi{{background:{tint(theme.accent, 0.10)};"
        f"border-left:4px solid {theme.accent};border-radius:4px;padding:.62em .8em}}"
        f".kpi .k{{color:{theme.muted};font-size:.72em;line-height:1.3;margin:0 0 .18em}}"
        f".kpi .v{{color:{theme.heading};font-size:1.5em;font-weight:700;line-height:1.15}}"
        ".tbl{flex:1 1 auto;min-height:0;overflow:auto}"
        "table{border-collapse:collapse;width:100%;font-size:.74em;line-height:1.4}"
        f"th{{position:sticky;top:0;background:{theme.table.head_bg};"
        f"color:{theme.table.head_fg};border:1px solid {theme.table.border};"
        "padding:.45em .55em;text-align:left;font-weight:600}"
        f"td{{border:1px solid {theme.table.border};padding:.38em .55em;"
        "vertical-align:top}"
        f"tbody tr:nth-child(even) td{{background:{theme.table.zebra}}}"
        ".num{text-align:right;font-variant-numeric:tabular-nums}"
        ".pic{flex:1 1 auto;min-height:0;display:flex;"
        "align-items:center;justify-content:center}"
        f".pic img{{max-width:100%;max-height:100%;"
        f"border:1px solid {theme.table.border};border-radius:2px}}"
        ".foot{position:absolute;left:8%;right:8%;bottom:3.6%;display:flex;"
        f"justify-content:space-between;align-items:baseline;color:{theme.muted};"
        f"font-size:.62em;border-top:1px solid {theme.table.border};padding-top:.4em}}"
        "@media print{@page{size:A4 landscape;margin:0}"
        "html,body{background:none}body{padding:0}.deck{max-width:none}"
        ".slide{border:0;border-radius:0;margin:0;aspect-ratio:auto;height:100vh;"
        "page-break-after:always}"
        ".slide:last-child{page-break-after:auto}"
        ".body,.tbl{overflow:visible}"
    )


def _deck_footer(deck: str, page: int) -> str:
    import html as _h

    left = f"<span>{_h.escape(deck)}</span>" if deck else "<span></span>"
    return f'<div class="foot">{left}<span>{page}</span></div>'


def _deck_title(head: str) -> str:
    import html as _h

    return f'<h2 class="title">{_h.escape(head)}</h2><div class="hairline"></div>'


def _deck_cover(head: str, blocks: list[Block], theme: Theme) -> str:
    """封面：左侧主色条 + 大标题 + 短横线 + 副标题（第一个 `#` 之前的正文）。"""
    import html as _h

    lines = _text_lines(blocks)
    sub = "".join(f"<p>{_h.escape(x)}</p>" for x in lines)
    return (f'<section class="slide cover" id="cover">'
            f'<h1>{_h.escape(head)}</h1><div class="rule"></div>'
            f'<div class="sub">{sub}</div></section>')


def _deck_text(blocks: list[Block]) -> str:
    """文字页正文：指标条单独成排（`_html` 不认 `kpi` 块），其余交给共用的 `_html`。"""
    import html as _h

    kpis = [b[1] for b in blocks if b[0] == "kpi"]
    rest = [b for b in blocks if b[0] != "kpi"]
    parts: list[str] = []
    if kpis:
        cards = "".join(
            f'<div class="kpi"><div class="k">{_h.escape(k)}</div>'
            f'<div class="v">{_h.escape(v)}</div></div>'
            for pairs in kpis for k, v in pairs)
        parts.append(f'<div class="kpis">{cards}</div>')
    if rest:
        parts.append(f'<div class="body">{_html(rest, "")}</div>')
    return "".join(parts)


def _deck_table(rows: list[list[str]]) -> str:
    """表格页。数字列右对齐（与 pptx 同一条：一列数左对齐，小数点参差得像一列字）。"""
    import html as _h

    if not rows:
        return ""
    head, body = rows[0], rows[1:]
    n_cols = max(len(r) for r in rows)
    numeric = []
    for ci in range(n_cols):
        vals = [str(r[ci]).strip() for r in body
                if ci < len(r) and str(r[ci]).strip()]
        numeric.append(bool(vals) and all(_NUM_CELL_RE.match(v) for v in vals))

    def _cell(tag: str, text: str, ci: int) -> str:
        cls = ' class="num"' if numeric[ci] else ""
        return f"<{tag}{cls}>{_h.escape(_plain(text))}</{tag}>"

    return ('<div class="tbl"><table><thead><tr>'
            + "".join(_cell("th", c, i) for i, c in enumerate(head))
            + "</tr></thead><tbody>"
            + "".join("<tr>"
                      + "".join(_cell("td", c, i) for i, c in enumerate(row))
                      + "</tr>" for row in body)
            + "</tbody></table></div>")


def _deck_picture(data: bytes) -> str:
    return f'<div class="pic">{_html([("image", "", data)], "", img_width=None)}</div>'


_HTML_DOC_RE = re.compile(r"^\s*(?:<!doctype\s+html\b|<html\b)", re.IGNORECASE)


def _is_html_document(content: str) -> bool:
    """`content` 本身就是一份**完整的** HTML 文档（而不是要排成幻灯片的 Markdown）。

    🔴 判据只看两件事：开头就是 `<!doctype html>` / `<html`，且结尾有 `</html>`。
    ⛔ **不能放宽成"文中出现 `<div>` 就算"**：Markdown 正文里嵌一段 HTML 片段是
    正常写法（表格外的 `<br>`、`<details>`），把它当文档原样吐出去，等于把整份
    报告的内容丢掉、只剩那几个标签。

    ⚠️ 没有 `</html>` 的（被截断的稿子）也**不**走这条路：原样存下来只会得到一个
    打不开的半截页面；退回 Markdown 排版至少还能把文字放进幻灯片里。
    """
    t = (content or "").lstrip("﻿")
    return bool(_HTML_DOC_RE.match(t)) and "</html>" in t.lower()


def _write_html_deck(blocks: list[Block], title: str, *,
                     theme: Theme | None = None) -> bytes:
    """Markdown 块 → **自包含的网页演示稿**（`.html`）。

    与 `_write_pptx` 共用分页口径（`_pptx_sections`）与同一份主题：分出来的一页
    = 一张幻灯片。浏览器自己回流排版 ⇒ ⛔ 没有"量字拆页"这一步（放不下时页内滚动）。

    🔴 为什么要有这一档：pptx 的**预览**依赖服务器装 LibreOffice（`office_render`），
    镜像里没有 ⇒ 生产上只能退回文字预览。HTML 演示稿**不需要任何转换引擎**，
    下载下来双击就能放（打印也是每页一张）。
    ⚠️ `theme=None` 与 pptx 同一条纪律：演示稿没有"无色版"，用 `DEFAULT_THEME`。
    """
    import html as _h

    th = theme or DEFAULT_THEME
    deck = (title or "").strip()
    slides: list[str] = []
    page = 0
    for head, text, tables, images, is_cover in _pptx_sections(_kpi_group(blocks), title):
        head_txt = _plain(head) or deck or " "
        if is_cover:
            slides.append(_deck_cover(head_txt, text, th))
            continue
        page += 1
        if tables:
            body = _deck_table(tables[0])
        elif images:
            body = _deck_picture(images[0])
        else:
            body = _deck_text(text)
        slides.append(f'<section class="slide" id="p{page}">{_deck_title(head_txt)}'
                      f'{body}{_deck_footer(deck, page)}</section>')
    if not slides:                                  # 空内容也给一个能打开的页面
        page = 1
        slides.append(f'<section class="slide" id="p1">{_deck_title(deck or "导出内容")}'
                      f'<div class="body"></div>{_deck_footer(deck, 1)}</section>')
    # 🔴 `octoever-deck` 这枚标记是给**预览面**判"能不能承诺翻页"用的：
    #    `.html` 还有另一条路（`export()` 里"整份文档原样保存"），那份文档是模型写的、
    #    **没有**翻页脚本。两个预览面（`FilesView.vue` / `static/fileshare.html`）此前
    #    见到 `.html` 就写「用方向键 / PageDown 翻页」—— 2026-11-08 用户当场指出
    #    「但实际不可用啊」。⇒ 提示文案必须按**稿子自己带的标记**分档，
    #    ⛔ 不能只凭后缀。改这里要同改那两处 `isDeckHtml()`。
    doc = ("<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
           "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
           "<meta name=\"octoever-deck\" content=\"1\">"
           f"<title>{_h.escape(deck or '演示稿')}</title><style>{_deck_css(th)}</style>"
           "</head><body><main class=\"deck\">" + "".join(slides)
           + f"</main><script>{_DECK_JS}</script></body></html>")
    return doc.encode("utf-8")


# ═══════════════════════════════════════════════════════════
#  出口
# ═══════════════════════════════════════════════════════════

def export(content: str, fmt: str, *, title: str = "",
           images: dict[str, bytes] | None = None,
           layout: str | None = None, sign_off: dict | None = None,
           theme: Theme | None = None,
           cover: dict | None = None) -> bytes:
    """把一段 Markdown 子集渲染成 `fmt` 格式的字节流。

    Args:
        content: 模型写的正文（见模块 docstring 的子集说明）。
        fmt: `EXPORT_FORMATS` 之一（也**就是**磁盘后缀）。
        title: 文档标题（可选）；`docx`/`pdf` 会渲染成正标题，`pptx` 无一级标题时当封面标题。
        images: 预先渲染好的图片 —— 键是 `mermaid_key(源码)` 或正文里图片地址的原串。
            **渲染不在这个函数里做**：它保持同步、无 IO、无网络，调用方（agent 工具）
            负责把 Mermaid 渲染成图片再传进来。传空 = 所有 Mermaid 降级成代码块。
            🆕 PNG 与 **SVG** 都收（`_img_mime` 按魔术字节认）：pdf / html 用 SVG 才是
            矢量（放大不糊），docx / pptx / xlsx 只能位图 ⇒ 由调用方按目标格式选。
        layout: `LAYOUTS` 之一（默认 `plain` = 历史行为，逐字节不变）。
            🔴 非 `plain` 档**只支持 docx**：pdf/pptx 是另外两套渲染，公文参数搬不过去
            ⇒ 这里如实报错，⛔ 不"存成 pdf 却照样宣称公文版式"。
        sign_off: 落款 `{"unit": 单位名, "date": "YYYY年M月D日"}`（仅 `official` 用）。
            日期必须由调用方按**运行时刻**给，⛔ 不来自模型（它会给一个编的日期）。
        theme: 视觉主题（`utils/doc_theme.Theme`，`None` = 无视觉层 = 历史逐字节一致）。
            docx / pdf / pptx / xlsx 认（见 `doc_theme` 模块头那张表）。
            ⚠️ pptx 的 `None` **不是**"无色"：演示稿用 `doc_theme.DEFAULT_THEME` 兜底
            （默认母版没有可交付的观感，见 `_write_pptx`）。
        cover: 装帧 `{"title", "subtitle", "unit", "date"}`（🆕 批 C）。给了就在正文前
            加**封面页**，并给除封面外的每一页加**页眉（标题 + 细线）**与**页脚
            （第 X 页 / 共 Y 页）**。`None` = 不加 = 历史逐字节一致。
            🔴 只认 docx 与 pdf（pdf 是出完之后由 `_stamp_pdf` 盖一层，两条渲染路径共用）；
            pptx/xlsx/html/png **没有装帧层**，传了直接报错，⛔ 不静默忽略。
            ⛔ 不要在这里编单位/日期 —— 取不到就不写那一行。

    Raises:
        ExportError: 格式/版式不认识、缺库、内容形状不合（`str(e)` 是可以直接给用户看的中文）。
    """
    fmt = (fmt or "").strip().lower().lstrip(".")
    if fmt not in EXPORT_FORMATS:
        raise ExportError(f"不支持的导出格式：{fmt or '（空）'}；"
                          f"可用：{'、'.join(available_formats())}")
    way = (layout or "plain").strip().lower()
    if way not in LAYOUTS:
        raise ExportError(f"不认识的版式：{way or '（空）'}；可用：{'/'.join(LAYOUTS)}")
    if way != "plain" and fmt != "docx":
        raise ExportError(
            f"「{'公文' if way == 'official' else '简报'}版式」只在 docx 上成立；"
            f"导出 {fmt} 请改用通用版式（pdf/pptx 是另外两套渲染）")
    if cover and fmt not in ("docx", "pdf"):
        raise ExportError(f"{fmt} 没有装帧层（封面 / 页眉页脚）；"
                          "要装帧请导成 docx 或 pdf")
    if not (content or "").strip():
        raise ExportError("内容为空，没有可导出的东西")
    miss = _missing(fmt)
    if miss:
        raise ExportError(f"当前部署不支持导出 {fmt}（缺 {miss}，请安装 docs extras）")
    if fmt in TEXT_FORMATS:
        return (content.rstrip("\n") + "\n").encode("utf-8")
    if fmt == "png":
        # 🔴 长图要浏览器排版再截屏 —— 只能走 `export_async()`。
        # 这个同步入口在 async 调用方里跑，再 `asyncio.run()` 会直接抛。
        raise ExportError("长图（png）要由浏览器排版后截屏，请走 export_async()")

    # 🆕 2026-11-08 用户报障：「刚生成的 html 里面的代码在文件页面渲染不出来」——
    # 模型把**一整份 HTML 文档**写进 `content`（它以为 `html` 就是"HTML 文件"），
    # 而 `_write_html_deck` 把 Markdown 排成幻灯片时会把 `<...>` 转义成文字
    # ⇒ 文件页里看到的是一屏 `&lt;div&gt;`。这一档原样存字节。
    # 🔴 安全检查不变：预览永远是 `srcdoc` + `sandbox="allow-scripts"` 的不透明源
    # （见 FilesView 那条注释），下载下来的也只是一份文件 —— 与导出的演示稿同性质。
    if fmt == "html" and _is_html_document(content):
        return content.lstrip("﻿").encode("utf-8")

    blocks = _blocks(content, images)
    try:
        if fmt == "docx":
            data = _write_docx(blocks, title, layout=way, sign_off=sign_off,
                               theme=theme, cover=cover)
        elif fmt == "xlsx":
            data = _write_xlsx(blocks, title, theme=theme)
        elif fmt == "pdf":
            data = _write_pdf(blocks, title, theme=theme, cover=cover)
        elif fmt == "pptx":
            data = _write_pptx(blocks, title, theme=theme)
        elif fmt == "html":
            data = _write_html_deck(blocks, title, theme=theme)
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


#: 长图版式：视口宽（CSS px）/ 最大高度 / 缩放倍率。
#:
#: 🔴 高度上限是**真限制**：chromium 截图在超长页面上会吃爆内存（900×16000 CSS px
#: × 1.5² ≈ 3600 万像素），且部分版本有 ~32000 设备像素的硬顶。超过就明确报错，
#: ⛔ 不悄悄截半张（半张长图比没有更坏：群里发出去没人看得出下面少了）。
LONG_IMAGE_WIDTH = 900
LONG_IMAGE_MAX_HEIGHT = 16000
LONG_IMAGE_SCALE = 1.5

_LONG_CSS = (
    "html,body{margin:0;padding:0}"
    f"body{{width:{LONG_IMAGE_WIDTH}px;padding:36px 40px 44px;box-sizing:border-box;"
    'font-family:"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",sans-serif;'
    "font-size:15px;line-height:1.75;background:#ffffff}"
    "h1{font-size:26px;line-height:1.35;margin:0 0 18px}"
    "h2{font-size:20px;margin:28px 0 10px;padding-left:10px;border-left:4px solid #999999}"
    "h3{font-size:17px;margin:18px 0 8px}"
    "p{margin:8px 0}ul,ol{margin:8px 0;padding-left:22px}"
    "table{border-collapse:collapse;margin:10px 0;width:100%}"
    "th,td{border:1px solid #999999;padding:6px 9px;font-size:13px}"
    "img{max-width:100%;height:auto;display:block;margin:10px auto}"
    "pre{background:#f1f5f9;padding:10px;border-radius:6px;font-size:12px;overflow:hidden}"
)


async def _write_png(blocks: list[Block], title: str, *,
                     theme: Theme | None = None) -> bytes:
    """长图：整份内容按 900px 宽排成 HTML，再**整页截一张 PNG**。

    🔴 为什么借浏览器而不是自己拼图：长图里同时有标题、正文、表格、彩色标题条和
    图表图片 —— 用 PIL 拼等于重写一套排版，而 chromium 已经在（图表就是它画的）。
    浏览器实例从 `mermaid_render.ensure_browser()` **借**：⛔ 不另起一个 chromium
    （那是第二个进程，见那边的红线）。
    """
    from .mermaid_render import ensure_browser

    # 有主题 ⇒ 二级标题左边那条竖线吃主题色（`theme_css` 只管字色，不碰装饰）
    css_extra = f"h2{{border-left-color:{theme.accent}}}" if theme else ""
    html = ("<!doctype html><html><head><meta charset='utf-8'><style>"
            + _LONG_CSS + (theme_css(theme) if theme else "") + css_extra
            + "</style></head><body>"
            + _html(blocks, title, img_width=None)
            + "</body></html>")
    browser = await ensure_browser()
    page = await browser.new_page(
        viewport={"width": LONG_IMAGE_WIDTH, "height": 1200},
        device_scale_factor=LONG_IMAGE_SCALE)
    try:
        await page.set_content(html, wait_until="load")
        height = int(await page.evaluate(
            "Math.ceil(document.body.getBoundingClientRect().height)"))
        if height > LONG_IMAGE_MAX_HEIGHT:
            raise ExportError(
                f"内容太长（约 {height}px，一张图上限 {LONG_IMAGE_MAX_HEIGHT}px）—— "
                "长图不适合整份长报告，请改用 PDF 或分开导出")
        # 视口高度设成实际高度：`full_page` 截图时才不会因为视口太矮而重复渲染。
        await page.set_viewport_size(
            {"width": LONG_IMAGE_WIDTH, "height": max(600, min(height, LONG_IMAGE_MAX_HEIGHT))})
        return await page.screenshot(full_page=True, type="png")
    finally:
        await page.close()


#: PDF 的打印样式。🔴 与长图**不是同一份**：长图是一张滚动的宽条（900px、无分页），
#: PDF 是 A4 分页纸。共用 `_html()` 产出的结构，样式各写一份 —— 合成一份会让长图
#: 带上 `@page`、或让 PDF 按 900px 宽排版（结果是一份缩小的 A4）。
_PDF_PRINT_CSS = (
    "@page { size: A4; margin: 20mm 18mm 20mm; }"
    "html, body { margin: 0; padding: 0; }"
    "body { font-family: 'Noto Sans CJK SC', 'Noto Sans SC', 'PingFang SC',"
    " 'Microsoft YaHei', sans-serif; font-size: 11pt; line-height: 1.75;"
    " color: #1a1a1a; }"
    "h1 { font-size: 20pt; line-height: 1.35; margin: 0 0 12pt; }"
    "h2 { font-size: 14pt; line-height: 1.4; margin: 16pt 0 8pt; padding-left: 8pt;"
    " border-left: 3pt solid #334155; }"
    "h3 { font-size: 12pt; margin: 12pt 0 6pt; }"
    "h1, h2, h3 { break-after: avoid; page-break-after: avoid; }"
    "p { margin: 0 0 6pt; text-align: justify; }"
    "ul, ol { margin: 0 0 6pt; padding-left: 20pt; }"
    "li { margin: 2pt 0; }"
    "table { width: 100%; border-collapse: collapse; margin: 8pt 0; font-size: 10pt; }"
    "th, td { border: 0.5pt solid #94a3b8; padding: 4pt 6pt; vertical-align: top; }"
    "th { background-color: #f1f5f9; font-weight: 600; text-align: left; }"
    "tr { break-inside: avoid; page-break-inside: avoid; }"
    "pre { font-family: 'SF Mono', Menlo, Consolas, monospace; font-size: 9pt;"
    " line-height: 1.5; background-color: #f8fafc; border: 0.5pt solid #e2e8f0;"
    " padding: 6pt 8pt; white-space: pre-wrap; word-break: break-all; }"
    "img { max-width: 100%; height: auto; break-inside: avoid; page-break-inside: avoid; }"
)

#: 页脚：真页号。🔴 用 Chromium 自己的页号域（`pageNumber`/`totalPages`），
#: ⛔ 不去数 `<div class="page">` —— 那不是分页，只是排版结果里的巧合。
_PDF_FOOTER = (
    '<div style="width:100%;font-size:8pt;color:#94a3b8;'
    "font-family:'Noto Sans CJK SC','PingFang SC',sans-serif;"
    'padding:0 18mm;text-align:center;">'
    '第 <span class="pageNumber"></span> 页 / 共 <span class="totalPages"></span> 页'
    "</div>"
)


async def _write_pdf_browser(blocks: list[Block], title: str, *,
                             theme: Theme | None = None,
                             cover: dict | None = None) -> bytes:
    """PDF：把同一份 HTML 交给 chromium 按 A4 分页打印。

    与 `_write_pdf`（PyMuPDF Story）**不是替代关系**：那条路在没有 chromium 的
    部署里是唯一能出 PDF 的路。两条路的分工写在 `export_async` 里。

    🔴 有装帧时**关掉 chromium 的页脚**（`display_header_footer=False`），
    改由 `_stamp_pdf` 统一盖 —— 否则页脚会叠两份，且页码从 1 起算（漏掉封面）。
    """
    import html as _h

    from .mermaid_render import ensure_browser

    css_extra = f"h2{{border-left-color:{theme.accent}}}" if theme else ""
    html = ("<!doctype html><html><head><meta charset='utf-8'><title>"
            + _h.escape(title or "")
            + "</title><style>" + _PDF_PRINT_CSS
            + (theme_css(theme) if theme else "") + css_extra
            + "</style></head><body>"
            + _html(blocks, title)
            + "</body></html>")
    browser = await ensure_browser()
    page = await browser.new_page()
    try:
        await page.set_content(html, wait_until="load")
        pdf = await page.pdf(
            format="A4", print_background=True, prefer_css_page_size=True,
            display_header_footer=not cover,
            header_template="<span></span>",
            footer_template=_PDF_FOOTER)
        return _stamp_pdf(pdf, title=title, cover=cover, theme=theme) if cover else pdf
    finally:
        await page.close()


async def export_async(content: str, fmt: str, *, title: str = "",
                       images: dict[str, bytes] | None = None,
                       layout: str | None = None, sign_off: dict | None = None,
                       theme: Theme | None = None,
                       cover: dict | None = None) -> bytes:
    """`export()` 的异步入口 —— **需要浏览器的格式**走它（`png`；`pdf` 有浏览器时也走它）。

    🔴 为什么不把 png 塞进 `export()`：chromium 走 `playwright.async_api`，在已经
    运行的事件循环里再 `asyncio.run()` 会**直接抛**；而调用方（报告出件、
    `file_export` 工具、看板导出）全都身处 async 函数内部。

    🆕 PDF 两条路（**同一份调用方，不感知**）：
      · 有 playwright+chromium ⇒ 浏览器排版打印（与长图同一套 HTML，页脚真页号）；
      · 没有 ⇒ 回落 `export()` 的 PyMuPDF Story（历史行为，逐字节不变）。
    回落是**按部署能力**判的，⛔ 不是"失败了再试一次"—— 那会把一次排版错误
    变成两条路都跑一遍，还会把真正的错因埋掉。
    """
    fmt = (fmt or "").strip().lower().lstrip(".")
    if fmt not in ("png", "pdf"):
        return export(content, fmt, title=title, images=images, layout=layout,
                      sign_off=sign_off, theme=theme, cover=cover)
    if cover and fmt == "png":               # png 在下面自己出，绕过了 `export()` 那道闸
        raise ExportError("png 没有装帧层（封面 / 页眉页脚）；要装帧请导成 docx 或 pdf")
    if not (content or "").strip():
        raise ExportError("内容为空，没有可导出的东西")
    miss = _missing(fmt)
    if miss:
        if fmt == "png":
            raise ExportError(
                f"当前部署不支持导出 png（缺 {miss}：需要 playwright 与 chromium）")
        raise ExportError(
            f"当前部署不支持导出 pdf（缺 {miss}：需要 pymupdf，"
            "或装 playwright 与 chromium 走浏览器打印）")
    # PDF 且没有浏览器 ⇒ `_missing("pdf")` 已放行说明 pymupdf 在 ⇒ 回落同步那条
    if fmt == "pdf" and not _browser_ok():
        return export(content, fmt, title=title, images=images, layout=layout,
                      sign_off=sign_off, theme=theme, cover=cover)
    blocks = _blocks(content, images)
    if fmt == "png":
        return await _write_png(blocks, title, theme=theme)
    return await _write_pdf_browser(blocks, title, theme=theme, cover=cover)


def suggested_name(title: str, fmt: str) -> str:
    """给导出文件起个安全的名字：`{标题}.{格式}`，标题里的路径分隔符与换行一律压掉。

    ⚠️ 这里**不判重名**（附件 id 才是唯一键，磁盘名也用 id）—— 名字只出现在下载头与界面上。
    """
    stem = re.sub(r'[\\/\r\n\t:*?"<>|]', "_", (title or "").strip()).strip("._ ") or "导出文件"
    return f"{stem[:80]}.{fmt}"

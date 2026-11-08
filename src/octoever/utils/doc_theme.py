"""报告**视觉主题**：颜色 / 字体 / 表格样式 / 图表色板 —— 一份数据，四个出口共用。

## 为什么单独一个模块

"商务感"不是缺库，是缺颜色与表格样式：`doc_export` 原先**零**颜色、表格是 Word
内置 `Table Grid` 裸表，图表吃 ECharts 默认色板。把这三样写进 writer 的 if 分支，
下一次改配色就要改三处、还必然漏一处（文档深蓝、图表默认绿）。

⇒ 这里只有**数据**：加一套风格 = 加一条 `Theme`，四个出口
（docx 写入 / ECharts option / PDF 的 CSS / pptx）都从这里读。
⛔ 任何 `RGBColor("#…")` 都不许出现在 writer 里（`tests/test_report_theme.py` 有 AST 判据）。

## 与 `layout` 的关系：正交，⛔ 别合并

* `layout`（`plain/brief/official`）= **排版**（页边距、字体、层级序号、落款）；
* `visual`（`business/gov`）= **视觉**（颜色、表格底纹、图表色板）。

两者可以任意组合：公文版式 + 商务配色是合法且常见的一档。
`visual=""` ⇒ `None` ⇒ 与加视觉层之前**逐字节一致**（同 `layout=plain` 的纪律）。

## 覆盖范围（本批如实说）

| 出口 | 是否受主题影响 |
|---|---|
| docx | ✅ 表格底纹/边框/数字右对齐、标题与章标题颜色、正文字体 |
| pdf | ✅ 标题/表头/边框颜色（CSS 由本模块生成）；⛔ 斑马纹不做（Story 的 CSS 子集不保证） |
| pptx | ✅ 标题色条/指标条/表格（表头底白字、斑马纹、细边框）/正文配色 |
| html | ✅ 网页演示稿：封面主色条、指标条、标题/表头/斑马纹（整份 CSS 由主题生成） |
| xlsx | ✅ 表头底/字、斑马纹、细边框、正文字体与字色（🆕 2026-11-08 补；⛔ 不改用户条件格式——导出的是一份新工作簿，本来就没有用户格式） |
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

#: 无主题时的「卡片底」（浅灰）。⛔ 不是品牌色：`visual=""` 时连主题都没有，
#: 凭空造一个蓝底会让"没选主题"这件事看起来像选了。
NEUTRAL_CARD_FILL = "#F2F2F2"

#: 纸白。pptx 要**逐格**上色（默认表格样式自带蓝色填充），偶数行得明确刷成白 ——
#: 这个 hex 放这里而不是 writer 里，是因为 writer 里写死颜色被 AST 判据挡着。
PAPER = "#FFFFFF"

#: xlsx **无主题**时的表头配色（= 加视觉层之前的**历史行为**，逐字节不变）。
#: 🔴 不是主题色：`visual=""` 的纪律是「与加视觉层之前逐字节一致」。
#: 来源是 NL2SQL 导出先例（`api/routes_query.py` 那套品牌色）；有主题时一律改读
#: `Theme.table`，否则政务（深红）报告会导出一个靛蓝表头。
LEGACY_XLSX_HEAD_BG = "#4F46E5"
LEGACY_XLSX_HEAD_FG = "#FFFFFF"

#: PDF 装帧的**无主题**兜底色（封面/页眉/页脚）。没选主题就只是"黑白封面 + 一条灰线"，
#: ⛔ 别在这里另造一套蓝。
NEUTRAL_INK = "#1A1A1A"
NEUTRAL_MUTED = "#666666"
NEUTRAL_RULE = "#999999"


def tint(hex_color: str, ratio: float = 0.12) -> str:
    """`#RRGGBB` 向白色混合 ⇒ 浅底（`ratio` = 原色占比，0~1）。

    🔴 为 KPI 色块而设：卡片底不能是品牌色本体（深蓝上一排字会花），
    要的是**同色系浅底**。⛔ 别在 writer 里现算 RGB —— 颜色出口只有这里与
    `doc_export._rgb` / `_pdf_rgb`（hex → 三元组的两条转换腿）
    （`tests/test_report_theme.py` 的 AST 判据盯着）。
    """
    v = str(hex_color or "").lstrip("#")
    if not _HEX_RE.match("#" + v):
        return NEUTRAL_CARD_FILL
    k = max(0.0, min(1.0, ratio))
    r, g, b = (int(v[i:i + 2], 16) for i in (0, 2, 4))
    blend = [round(c * k + 255 * (1 - k)) for c in (r, g, b)]
    return "#%02X%02X%02X" % tuple(blend)


@dataclass(frozen=True)
class TableStyle:
    """表格的三种颜色。⛔ 表头底/字必须成对给：只给底不给字 ⇒ 深底黑字看不清。"""

    head_bg: str
    head_fg: str
    zebra: str
    border: str


@dataclass(frozen=True)
class ChartStyle:
    """ECharts 的色板与轴。`labels=True` ⇒ 柱/线上标数据值（商务报告习惯）。"""

    colors: tuple[str, ...]
    axis_color: str
    labels: bool = True


@dataclass(frozen=True)
class Theme:
    name: str
    label: str
    primary: str
    accent: str
    heading: str
    text: str
    muted: str
    cjk_font: str
    latin_font: str
    table: TableStyle
    chart: ChartStyle


#: 出厂视觉档。⚠️ 加一条 = 一次发版；`report/spec.py::validate_registry` 会挡拼错的名字。
THEMES: dict[str, Theme] = {
    "business": Theme(
        name="business",
        label="商务（深蓝）",
        primary="#1F4E79",
        accent="#2E75B6",
        heading="#1F4E79",
        text="#333333",
        muted="#7F7F7F",
        cjk_font="微软雅黑",
        latin_font="Calibri",
        table=TableStyle(head_bg="#1F4E79", head_fg="#FFFFFF",
                         zebra="#F2F5F9", border="#B4C0D3"),
        chart=ChartStyle(
            colors=("#1F4E79", "#2E75B6", "#5B9BD5", "#ED7D31",
                    "#70AD47", "#A5A5A5", "#FFC000", "#264478"),
            axis_color="#8C96A5",
        ),
    ),
    "gov": Theme(
        name="gov",
        label="政务（深红）",
        primary="#A61B29",
        accent="#8C1F28",
        heading="#A61B29",
        text="#1A1A1A",
        muted="#7F7F7F",
        cjk_font="仿宋_GB2312",
        latin_font="Times New Roman",
        table=TableStyle(head_bg="#A61B29", head_fg="#FFFFFF",
                         zebra="#FAF6F6", border="#D9C9C9"),
        chart=ChartStyle(
            colors=("#A61B29", "#C0504D", "#1F4E79", "#4F6228",
                    "#7F7F7F", "#BF9000", "#2E75B6", "#953735"),
            axis_color="#8C8C8C",
        ),
    ),
}


#: pptx 的**兜底**视觉档。🔴 演示稿没有"无色版"：python-pptx 的默认母版
#: （4:3 / Calibri 黑字 / 裸表）就是"丑"本身，退回它等于没做这一层。
#: ⚠️ 这只对 pptx 成立 —— docx/pdf 的 `theme=None` 仍是**逐字节一致**的历史行为。
DEFAULT_THEME: Theme = THEMES["business"]


def get_theme(name: str | None) -> Theme | None:
    """`""`/`None`/不认识 ⇒ `None`（= 不加视觉层，与历史逐字节一致）。

    ⚠️ 不认识的**静默降价**只在这里兜底；模板声明期由 `validate_registry` 拦
    （那边才是唯一该报错的地方 —— 运行期报错等于一份报告出不来）。
    """
    return THEMES.get(str(name or "").strip().lower())


def theme_css(theme: Theme) -> str:
    """PDF（pymupdf `Story` 的 user_css）用的颜色段。⛔ 不改字号/边距（那是版式的事）。"""
    return (
        f"h1, h2, h3 {{ color: {theme.heading}; }}"
        f"th {{ background-color: {theme.table.head_bg}; color: {theme.table.head_fg};"
        f" border: 1px solid {theme.table.border}; }}"
        f"td {{ border: 1px solid {theme.table.border}; }}"
        f"table {{ border-collapse: collapse; }}"
    )


def check_theme(theme: Theme) -> list[str]:
    """形状自检（给 `validate_registry` 调）：返回问题列表，空 = 通过。"""
    bad: list[str] = []
    for path, value in (
        ("primary", theme.primary), ("accent", theme.accent),
        ("heading", theme.heading), ("text", theme.text), ("muted", theme.muted),
        ("table.head_bg", theme.table.head_bg), ("table.head_fg", theme.table.head_fg),
        ("table.zebra", theme.table.zebra), ("table.border", theme.table.border),
        ("chart.axis_color", theme.chart.axis_color),
    ):
        if not _HEX_RE.match(str(value or "")):
            bad.append(f"{theme.name}.{path}={value!r} 不是 #RRGGBB")
    if len(theme.chart.colors) < 4:
        bad.append(f"{theme.name}.chart.colors 至少 4 个（单序列也要够分档）")
    for c in theme.chart.colors:
        if not _HEX_RE.match(str(c or "")):
            bad.append(f"{theme.name}.chart.colors 含非 #RRGGBB：{c!r}")
    if not theme.cjk_font.strip():
        bad.append(f"{theme.name}.cjk_font 为空（中文会掉回宋体）")
    return bad

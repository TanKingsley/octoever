"""报告视觉主题（`utils/doc_theme.py`）：**颜色只能来自主题**，默认逐字节不变。

这组判据钉的是四件事：

1. 主题表本身形状对（hex、色板长度、字体）—— 写错的 hex 在 docx 里静默变黑；
2. `doc_export` 的 writer **不许**出现写死的颜色（AST 判据，`RGBColor` 只许在 `_rgb` 里）；
3. `theme=None` ⇒ 与历史一致（没有底纹）；给主题 ⇒ 表头底纹/边框/标题色都出现；
4. 图表色板与文档**同源**：`option["color"]` 就是主题色板，⛔ 不是 ECharts 默认色。
"""

from __future__ import annotations

import ast
import dataclasses
import io
import pathlib
import re
import zipfile

import pytest

from octoever.report.spec import REPORTS, ReportSpec, validate_registry
from octoever.utils import doc_theme
from octoever.utils.chart_spec import build_option
from octoever.utils.doc_export import export

_DOC_EXPORT = pathlib.Path(__file__).resolve().parents[1] / "src" / "octoever" / "utils" / "doc_export.py"

_MD = """# 案件趋势报告

## 总体情况

| 月份 | 立案数 | 破案率 |
|---|---|---|
| 1月 | 1,204 | 82.5% |
| 2月 | 986 | 79.1% |
| 3月 | 1,331 | 84.0% |

正文一段。
"""


def _docx_xml(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read("word/document.xml").decode("utf-8")


# ═══════════════════════════════════════════════════════════
#  ① 主题表
# ═══════════════════════════════════════════════════════════

def test_factory_themes_exist_and_are_valid():
    assert {"business", "gov"} <= set(doc_theme.THEMES)
    for theme in doc_theme.THEMES.values():
        assert doc_theme.check_theme(theme) == [], theme.name


def test_empty_or_unknown_visual_is_none_not_an_error():
    """`""` = 不加视觉层（历史行为）；运行期不认识 ⇒ 静默降价（声明期才报错）。"""
    assert doc_theme.get_theme("") is None
    assert doc_theme.get_theme(None) is None
    assert doc_theme.get_theme("no_such_theme") is None
    assert doc_theme.get_theme(" BUSINESS ") is doc_theme.THEMES["business"]


def test_check_theme_catches_bad_hex_and_short_palette():
    t = doc_theme.THEMES["business"]
    bad = dataclasses.replace(
        t, primary="1F4E79",
        chart=dataclasses.replace(t.chart, colors=("#123456", "#654321")))
    probs = doc_theme.check_theme(bad)
    assert any("primary" in p for p in probs)
    assert any("chart.colors" in p for p in probs)


def test_spec_rejects_unknown_visual_at_declaration_time():
    key = next(iter(REPORTS))
    bad = dataclasses.replace(REPORTS[key], visual="nope")
    with pytest.raises(ValueError, match="不认识"):
        validate_registry({bad.id: bad})


def test_factory_templates_opt_into_a_theme():
    """出厂模板显式选视觉档；⛔ 导出层默认仍是"无色"（默认值不变）。"""
    assert all(spec.visual in doc_theme.THEMES for spec in REPORTS.values())
    assert ReportSpec.__dataclass_fields__["visual"].default == ""


# ═══════════════════════════════════════════════════════════
#  ② 反写死（AST）
# ═══════════════════════════════════════════════════════════

_WRITERS = {"_write_docx_plain", "_write_docx_styled", "_style_table",
            "_shade", "_table_borders",
            # 🆕 批 C：装帧（封面/页眉页脚）与主题同一个纪律 —— 颜色只从 `Theme` 来
            "_add_cover", "_add_header_footer",
            # 🆕 2026-11-07：pptx 版式重画（16:9 + 主题色）—— 同一条纪律
            "_write_pptx", "_pptx_cover", "_pptx_head", "_pptx_footer", "_pptx_body",
            "_pptx_table", "_pptx_picture", "_pptx_kpi", "_pptx_set_font",
            "_pptx_border", "_pptx_rect",
            # 🆕 网页演示稿（.html）—— 同一条纪律：颜色只从 `Theme` 来
            "_write_html_deck", "_deck_css", "_deck_cover", "_deck_title",
            "_deck_text", "_deck_table", "_deck_picture", "_deck_footer",
            # 🆕 2026-11-08：xlsx 换肤 与 PDF 装帧 —— 同一条纪律
            "_write_xlsx", "_stamp_pdf", "_pdf_fit_text", "_pdf_rgb"}


def test_no_hardcoded_colors_in_docx_writers():
    """🔴 颜色一律来自 `Theme`；`RGBColor` 只许出现在 `_rgb`（唯一出口）。"""
    src = _DOC_EXPORT.read_text(encoding="utf-8")
    tree = ast.parse(src)
    hex_lit = re.compile(r"#[0-9A-Fa-f]{6}\b")
    seen = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or node.name not in _WRITERS:
            continue
        seg = ast.get_source_segment(src, node) or ""
        seen.add(node.name)
        assert "RGBColor" not in seg, f"{node.name} 自己构造了 RGBColor（应走 _rgb）"
        assert not hex_lit.search(seg), f"{node.name} 里写死了一个 hex 颜色"
    assert seen == _WRITERS, f"判据没接上：找到的 writer 是 {seen}"


# ═══════════════════════════════════════════════════════════
#  ③ docx：默认不变 / 主题生效
# ═══════════════════════════════════════════════════════════

def test_default_export_has_no_shading():
    xml = _docx_xml(export(_MD, "docx"))
    assert "<w:shd" not in xml, "无主题时不该出现任何单元格底纹（历史逐字节一致）"


def test_theme_paints_table_header_with_theme_color():
    theme = doc_theme.THEMES["business"]
    xml = _docx_xml(export(_MD, "docx", theme=theme))
    fill = theme.table.head_bg.lstrip("#").upper()
    assert f'w:fill="{fill}"' in xml
    # 斑马纹：数据行里的偶数行
    assert f'w:fill="{theme.table.zebra.lstrip("#").upper()}"' in xml
    # 边框换成主题色（Table Grid 的黑色细线不该留下）
    assert f'w:color="{theme.table.border.lstrip("#").upper()}"' in xml
    # 标题色
    assert theme.heading.lstrip("#").upper() in xml


def test_theme_applies_in_official_layout_too():
    theme = doc_theme.THEMES["gov"]
    xml = _docx_xml(export(_MD, "docx", layout="official", theme=theme))
    assert f'w:fill="{theme.table.head_bg.lstrip("#").upper()}"' in xml


def test_numeric_columns_are_right_aligned_only_when_theme():
    """数字列右对齐是主题行为：无主题时不改对齐（历史行为）。"""
    theme = doc_theme.THEMES["business"]
    xml = _docx_xml(export(_MD, "docx", theme=theme))
    assert 'w:jc w:val="right"' in xml or '<w:jc w:val="right"/>' in xml


def test_theme_css_carries_the_same_colors():
    theme = doc_theme.THEMES["business"]
    css = doc_theme.theme_css(theme)
    assert theme.heading in css and theme.table.head_bg in css
    # ⛔ 主题不碰字号/边距（那是版式的事）
    assert "font-size" not in css and "margin" not in css


# ═══════════════════════════════════════════════════════════
#  ③b xlsx：默认色不变 / 主题生效
# ═══════════════════════════════════════════════════════════

def _sheet(data: bytes):
    """第一张**表格** sheet（`正文` 那张 prose sheet 排在它前面）。"""
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data))
    return wb[wb.sheetnames[-1]]


def test_xlsx_default_keeps_the_legacy_indigo_header():
    """🔴 `theme=None` ⇒ 与历史逐字节一致：表头靛蓝 + 白字、无斑马纹、无边框。"""
    ws = _sheet(export(_MD, "xlsx"))
    head = ws.cell(1, 1)
    assert head.fill.start_color.rgb.endswith("4F46E5")
    assert head.font.color.rgb.endswith("FFFFFF")
    assert not ws.cell(3, 1).fill.start_color.rgb.endswith("F2F5F9"), \
        "无主题时⛔ 不能凭空出现斑马纹"
    assert ws.cell(3, 1).border.left.style is None


def test_xlsx_theme_paints_header_zebra_and_border():
    theme = doc_theme.THEMES["gov"]
    ws = _sheet(export(_MD, "xlsx", theme=theme))
    assert ws.cell(1, 1).fill.start_color.rgb.endswith(
        theme.table.head_bg.lstrip("#").upper())
    assert ws.cell(1, 1).font.color.rgb.endswith(
        theme.table.head_fg.lstrip("#").upper())
    # 斑马纹从**第二个数据行**开始（row 3）—— 与 docx `_style_table` 同一条
    assert ws.cell(3, 1).fill.start_color.rgb.endswith(
        theme.table.zebra.lstrip("#").upper())
    assert ws.cell(2, 1).fill.start_color.rgb.endswith("00000000"), \
        "第一个数据行不该有底纹（否则 zebra 变成整列上色）"
    assert ws.cell(3, 1).border.left.color.rgb.endswith(
        theme.table.border.lstrip("#").upper())
    assert ws.cell(3, 1).font.name == theme.cjk_font
    assert ws.cell(3, 1).font.color.rgb.endswith(
        theme.text.lstrip("#").upper())


# ═══════════════════════════════════════════════════════════
#  ④ 图表：色板同源 + 默认不变
# ═══════════════════════════════════════════════════════════

def _bar_spec():
    return {"type": "bar", "title": "立案数", "x": "month", "series": ["v"], "unit": "件"}


def _dataset():
    return {"columns": ["month", "v"],
            "rows": [{"month": "1月", "v": 3}, {"month": "2月", "v": 4}]}


def test_chart_uses_theme_palette_verbatim():
    theme = doc_theme.THEMES["business"]
    option, why = build_option(_bar_spec(), _dataset(),
                               palette=theme.chart.colors,
                               axis_color=theme.chart.axis_color, labels=True)
    assert why == "" and option is not None
    assert option["color"] == list(theme.chart.colors), "图表色板必须与文档同源"
    assert option["yAxis"]["splitLine"]["lineStyle"]["color"] == theme.chart.axis_color
    assert option["series"][0]["label"]["show"] is True


def test_chart_default_is_untouched():
    option, why = build_option(_bar_spec(), _dataset())
    assert why == "" and option is not None
    assert "color" not in option, "不传色板 ⇒ 不写 color 键（历史输出逐字节一致）"
    assert "label" not in option["series"][0]
    assert "splitLine" not in option["yAxis"]


def test_pie_also_takes_the_palette():
    spec = {"type": "pie", "title": "", "x": "month", "series": ["v"], "unit": ""}
    theme = doc_theme.THEMES["gov"]
    option, why = build_option(spec, _dataset(), palette=theme.chart.colors)
    assert why == "" and option["color"] == list(theme.chart.colors)

"""报告装帧（批 C）：封面页 + 页眉页脚页码。**默认逐字节不变**。

这组判据钉四件事：

1. `cover=None` ⇒ docx 里**没有**页眉/页脚部件、没有分页符（历史文件不变）；
2. 给了 `cover` ⇒ 有封面页、有 `TitlePg`（封面不盖页眉页脚）、页脚是**域代码**
   （`PAGE` / `NUMPAGES`），⛔ 不是写死的数字；
3. 取不到的字段（单位/日期）**不写** —— ⛔ 不编一个单位；
4. 模板声明的 `cover` 不会被「改过结构」静默吃掉（`apply_override` 的回归）。
"""

from __future__ import annotations

import dataclasses
import io
import re
import zipfile

import pytest

from octoever.report.spec import REPORTS, ReportSpec, apply_override, validate_registry
from octoever.utils import doc_theme
from octoever.utils.doc_export import export

_MD = """# 案件趋势报告

## 总体情况

| 月份 | 立案数 |
|---|---|
| 1月 | 1,204 |

正文一段。
"""

_COVER = {"title": "案件趋势报告", "subtitle": "重点案件月报",
          "unit": "某某市公安局", "date": "2026年10月29日"}


def _parts(data: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n).decode("utf-8", "ignore")
                for n in z.namelist() if n.endswith(".xml")}


def _doc(data: bytes) -> str:
    return _parts(data)["word/document.xml"]


def _part(data: bytes, prefix: str) -> str:
    for name, text in _parts(data).items():
        if name.startswith(prefix):
            return text
    return ""


# ═══════════════════════════════════════════════════════════
#  ① 默认不变
# ═══════════════════════════════════════════════════════════

def test_default_export_has_no_header_footer_parts():
    data = export(_MD, "docx")
    names = _parts(data)
    assert not [n for n in names if "/header" in n or "/footer" in n], \
        "不传 cover 时⛔ 不许凭空长出一个页眉页脚部件"
    xml = names["word/document.xml"]
    assert "w:type=\"page\"" not in xml, "不传 cover 时⛔ 不该有分页符"
    assert "titlePg" not in xml


def test_cover_off_is_opt_in_on_the_spec():
    assert ReportSpec.__dataclass_fields__["cover"].default is False


# ═══════════════════════════════════════════════════════════
#  ② 封面 + 页眉页脚
# ═══════════════════════════════════════════════════════════

def test_cover_writes_a_title_page_and_page_break():
    xml = _doc(export(_MD, "docx", cover=_COVER))
    for text in ("案件趋势报告", "重点案件月报", "某某市公安局", "2026年10月29日"):
        assert text in xml, f"封面上缺了「{text}」"
    assert "w:type=\"page\"" in xml, "封面后面必须分页，⛔ 否则正文接在封面下方"
    assert "titlePg" in xml, "必须设 TitlePg：封面不该盖页眉页脚"


def test_footer_uses_real_word_fields_not_hardcoded_numbers():
    """🔴 写死「第 1 页」在用户加了内容之后就是错的，而且错得看不出来。"""
    data = export(_MD, "docx", cover=_COVER)
    footer = _part(data, "word/footer")
    assert footer, "给了 cover 就必须有页脚部件"
    assert " PAGE " in footer and " NUMPAGES " in footer
    assert "fldChar" in footer


def test_header_carries_the_document_title():
    header = _part(export(_MD, "docx", cover=_COVER), "word/header")
    assert "案件趋势报告" in header


def test_missing_unit_and_date_are_not_invented():
    xml = _doc(export(_MD, "docx", cover={"title": "只有标题"}))
    assert "只有标题" in xml
    # ⛔ 不该出现"空行凑数"的痕迹，更不该出现任何编出来的单位/日期
    assert not re.search(r"\d{4}年\d{1,2}月\d{1,2}日", xml)


def test_cover_follows_the_theme_colors():
    theme = doc_theme.THEMES["business"]
    data = export(_MD, "docx", cover=_COVER, theme=theme)
    accent = theme.accent.lstrip("#").upper()
    heading = theme.heading.lstrip("#").upper()
    assert accent in _doc(data) or accent in _part(data, "word/header")
    assert heading in _doc(data)


def test_cover_works_in_official_layout_too():
    theme = doc_theme.THEMES["gov"]
    data = export(_MD, "docx", layout="official", cover=_COVER, theme=theme)
    assert _part(data, "word/footer")
    assert "某某市公安局" in _doc(data)


# ═══════════════════════════════════════════════════════════
#  ③ 声明期自检
# ═══════════════════════════════════════════════════════════

def test_cover_is_rejected_for_non_docx_formats():
    key = next(iter(REPORTS))
    bad = dataclasses.replace(REPORTS[key], cover=True, format="pdf")
    with pytest.raises(ValueError, match="cover"):
        validate_registry({bad.id: bad})


def test_factory_official_templates_opt_into_a_cover():
    """四份公文模板开封面；通用概览（plain）不开 —— 它本来就不像报送件。"""
    assert any(s.cover for s in REPORTS.values())
    assert all(s.cover is False for s in REPORTS.values() if s.layout == "plain")


# ═══════════════════════════════════════════════════════════
#  ④ 改过结构不许把模板的装帧/配色吃掉
# ═══════════════════════════════════════════════════════════

def test_apply_override_keeps_template_visual_and_cover():
    """🔴 结构覆写只该改章节；`visual`/`cover` 是模板声明 —— 丢了就是静默降级。"""
    base = next(s for s in REPORTS.values() if s.cover)
    derived = apply_override(base, {"sections": [
        {"heading": "唯一的章节", "slots": ["核心指标"]}]})
    assert derived.cover is base.cover
    assert derived.visual == base.visual

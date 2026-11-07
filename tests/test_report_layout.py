"""报告「像报告」这一批（`docs/report-wizard-design.md` §3.6）：公文版式。

四层判据，每层各自会被一个**具体**的错法打红：

1. `plain`（默认）**没变**：不传 `layout` 时标题仍裸着、字号仍是模板默认
   ⇒ 删掉 `_write_docx` 的分支、让所有调用方都走进 `official` 时必红；
2. `official` 的字体/字号/首行缩进/行距/页边距/层级序号/表题图题/落款
   全部由**渲染层**生成（⛔ 模型不参与）；
3. 兑现范围如实：非 docx 不许宣称公文版式（导出层 400、自检期 ValueError 各一道）
   ⇒ 只存在一道时另一条用例必红；
4. 🔴 序号只在渲染层加：模板的 `sections[].heading` 仍是**裸标题**
   （叙述 JSON 按标题逐字对键，多一个「一、」整份叙述静默丢失）。
"""

from __future__ import annotations

import io

import pytest

pytest.importorskip("docx")

from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402
from docx.shared import Pt  # noqa: E402

MD = """# 公文样本

## 总体情况

本期共受理案件若干，具体情况如下。

- 立案数：109
- 结案数：87

| 单位 | 立案 |
|---|---|
| 甲所 | 12 |
| 乙所 | 9 |

## 结论

下一步加强研判。

| 单位 | 结案 |
|---|---|
| 甲所 | 8 |
"""


#: 三级标题齐全的样本（`MD` 只有两级，判不了 brief 的 h3）。
_MD_LEVELS = """# 层级样本

## 第一章

正文一。

### 第一节

正文二。
"""


def _doc(data: bytes):
    import docx

    return docx.Document(io.BytesIO(data))


def _texts(d) -> list[str]:
    return [p.text for p in d.paragraphs]


def _png() -> bytes:
    """一张 1×1 的真 PNG（`add_picture` 要能解析，⛔ `b"PNG"` 那种假字节过不去）。"""
    import struct
    import zlib

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(b"\x00\x10\x20\x30\xff"))
            + chunk(b"IEND", b""))


# ══════════════════════════════════════════════════════════
#  1. `plain` 是默认，且没变
# ══════════════════════════════════════════════════════════

def test_plain_is_the_default_and_headings_stay_bare():
    from octoever.utils.doc_export import _blocks, _write_docx, export

    blocks = _blocks(MD)
    # 默认路径与显式 `layout="plain"` 走的是**同一个实现**（逐字节一致）。
    assert _write_docx(blocks, "公文样本") == export(MD, "docx", title="公文样本")

    d = _doc(export(MD, "docx", title="公文样本"))
    texts = _texts(d)
    assert "总体情况" in texts                 # ⛔ 没有「一、」
    assert not any(t.startswith(("一、", "（一）")) for t in texts)
    # 没有表题/图题
    assert not any(t.startswith(("表1", "图1")) for t in texts)


def test_plain_does_not_touch_page_margins():
    from octoever.utils.doc_export import export

    d = _doc(export(MD, "docx", title="公文样本"))
    # python-docx 默认模板是 1 英寸边距；`official` 的 3.7cm 不该泄漏到默认档。
    assert round(d.sections[0].top_margin.cm, 2) == round(2.54, 2)


# ══════════════════════════════════════════════════════════
#  2. `official`：版式由渲染层保证
# ══════════════════════════════════════════════════════════

def test_official_numbers_headings_by_level_and_resets_children():
    from octoever.utils.doc_export import export

    content = """# 报告

## 甲

甲正文。

### 甲一

# 第二部分

## 乙

### 乙一
"""
    texts = _texts(_doc(export(content, "docx", title="报告", layout="official")))
    ordered = [t for t in texts if t.startswith(("一、", "二、", "（", "1.", "2."))]
    assert ordered == ["（一）甲", "1.甲一", "一、第二部分", "（一）乙", "1.乙一"]


def test_official_chapters_are_numbered_from_the_shallowest_body_level():
    """🔴 报告正文的章节是 `##`（`#` 是文档标题）⇒ 不归一的话每一章会从「（一）」
    开始，而公文的最高一级永远是「一、」。归一**只影响渲染**，模板标题仍裸着。"""
    from octoever.utils.doc_export import export

    texts = _texts(_doc(export(MD, "docx", title="公文样本", layout="official")))
    ordered = [t for t in texts if t.startswith(("一、", "二、", "（一）"))]
    assert ordered == ["一、总体情况", "二、结论"]


def test_official_title_and_body_typography():
    from octoever.utils.doc_export import export

    d = _doc(export(MD, "docx", title="公文样本", layout="official"))
    paras = {p.text: p for p in d.paragraphs}

    title = paras["公文样本"]
    assert title.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert title.runs[0].font.size == Pt(22)
    assert title.runs[0].font.name == "宋体"

    body = paras["本期共受理案件若干，具体情况如下。"]
    pf = body.paragraph_format
    assert pf.first_line_indent == Pt(32)          # 首行缩进 2 字符（2 × 16pt）
    assert pf.line_spacing_rule == WD_LINE_SPACING.EXACTLY
    assert pf.line_spacing == Pt(28)               # 固定行距 28pt
    run = body.runs[0]
    assert run.font.size == Pt(16)
    assert run.font.name == "仿宋"
    # 🔴 中文的必做一步：`w:eastAsia` 不挂上，正文会走西文字体那条线。
    assert run.element.get_or_add_rPr().get_or_add_rFonts().get(
        qn("w:eastAsia")) == "仿宋"


def test_official_headings_are_hierarchical_and_spaced():
    """🔴 「文字没有结构、混乱」的**根因**（2026-11-07 实测）：

    改动前 brief / official 两档里 H1/H2/H3 **全是 16pt**，且每一段的
    `space_before` / `space_after` 都是 `None`（Word 按 0 处理）⇒ 标题紧贴正文、
    三级标题一样大。那不是"缺颜色"，是把结构信息全丢了。

    公文（official）的字号**必须仍是三号**（GB/T 9704：层级靠字体区分），
    所以这里断言的是**字重 + 段距 + 字体**三者有层级，而不是字号变大。
    """
    from octoever.utils.doc_export import export

    d = _doc(export(_MD_LEVELS, "docx", title="层级样本", layout="official"))
    paras = {p.text: p for p in d.paragraphs}

    h1, h2 = paras["一、第一章"], paras["（一）第一节"]
    assert h1.runs[0].font.size == Pt(16)          # ⛔ 不许放大成二号冒充层级
    assert h1.runs[0].font.name == "黑体"
    assert h1.runs[0].bold is True                  # 改动前是 False（只有字体差）
    assert h1.paragraph_format.space_before == Pt(24)
    assert h1.paragraph_format.space_after == Pt(12)

    assert h2.runs[0].font.name == "楷体"
    assert h2.runs[0].bold is True
    assert h2.paragraph_format.space_before == Pt(12)
    # 两级之间必须**不同**，否则"有段距"了但读者仍分不出层级
    assert h1.paragraph_format.space_before > h2.paragraph_format.space_before

    # 正文自己不加段前段后（中文段距靠首行缩进，不靠空行）
    body = paras["正文一。"]
    assert body.paragraph_format.space_before == Pt(0)
    assert body.paragraph_format.space_after == Pt(0)


def test_headings_are_spaced_and_never_orphaned():
    """横跨两档：标题后必须 `keep_with_next`（一页最后一行是标题、正文全在下一页，
    是"没结构"最典型的观感）。图题在**图下方** ⇒ 它自己不 keep。"""
    from octoever.utils.doc_export import export

    for layout in ("brief", "official"):
        d = _doc(export(_MD_LEVELS, "docx", layout=layout))
        head = next(p for p in d.paragraphs if p.text.endswith("第一章"))
        assert head.paragraph_format.keep_with_next is True, layout
        body = next(p for p in d.paragraphs if p.text == "正文一。")
        assert not body.paragraph_format.keep_with_next, layout


def test_brief_has_a_real_size_hierarchy():
    """`brief` 的全部卖点就是"把默认排版收紧" ⇒ 三级标题一样大等于没做。"""
    from octoever.utils.doc_export import export

    d = _doc(export(_MD_LEVELS, "docx", title="层级样本", layout="brief"))
    paras = {p.text: p for p in d.paragraphs}
    # 改动前三者**全是 16pt**（`brief` 与 `official` 共用一套字号）
    assert paras["第一章"].runs[0].font.size == Pt(20)
    assert paras["第一节"].runs[0].font.size == Pt(16)
    assert paras["正文一。"].runs[0].font.size == Pt(16)


def test_plain_gains_no_typography():
    """🔴 `plain` 是历史行为 ⇒ 一个字节都不许变：没有段距、没有 keep。"""
    from octoever.utils.doc_export import export

    d = _doc(export(_MD_LEVELS, "docx", layout="plain"))
    head = next(p for p in d.paragraphs if p.text.endswith("第一章"))
    assert head.paragraph_format.space_before is None
    assert head.paragraph_format.keep_with_next is None
    # 表格也不许被加上表头重复（`MD` 才有表格）
    t = _doc(export(MD, "docx", layout="plain")).tables[0]
    assert t._tbl.findall(qn("w:tr"))[0].find(qn("w:trPr")) is None


def test_long_table_repeats_header_and_rows_never_split():
    """长表翻页后没有表头 ⇒ 第二页起是一堆没有列名的数字。"""
    from octoever.utils.doc_export import export

    d = _doc(export(MD, "docx", layout="official"))
    trs = d.tables[0]._tbl.findall(qn("w:tr"))
    assert len(trs) >= 3
    for tr in trs:
        trPr = tr.find(qn("w:trPr"))
        assert trPr is not None and trPr.find(qn("w:cantSplit")) is not None
    # 只有第一行是表头行
    assert trs[0].find(qn("w:trPr")).find(qn("w:tblHeader")) is not None
    assert all(tr.find(qn("w:trPr")).find(qn("w:tblHeader")) is None for tr in trs[1:])


def test_official_page_margins_follow_gbt9704():
    from octoever.utils.doc_export import export

    sec = _doc(export(MD, "docx", title="公文样本", layout="official")).sections[0]
    for got, want in ((sec.top_margin, 3.7), (sec.bottom_margin, 3.5),
                      (sec.left_margin, 2.8), (sec.right_margin, 2.6)):
        assert round(got.cm, 2) == want


def test_official_lists_become_plain_indented_paragraphs():
    """公文里不写 bullet（也不让模型写的 `1.` 冒充平台序号）。"""
    from octoever.utils.doc_export import export

    d = _doc(export(MD, "docx", title="公文样本", layout="official"))
    texts = _texts(d)
    assert "立案数：109" in texts
    assert not any(t.lstrip().startswith(("-", "•")) for t in texts)
    item = next(p for p in d.paragraphs if p.text == "立案数：109")
    assert item.paragraph_format.first_line_indent == Pt(32)


def test_official_does_not_print_markdown_quote_markers():
    """报告正文首行是 `> 报告模板：…`（builder 加的）。docx 没有引用块，
    原样留着会在公文里印出一个孤零零的 `>`。"""
    from octoever.utils.doc_export import export

    texts = _texts(_doc(export("> 报告模板：案件趋势报告（v1.0.0）\n\n正文。", "docx",
                               layout="official")))
    assert "报告模板：案件趋势报告（v1.0.0）" in texts
    assert not any(t.startswith(">") for t in texts)


def test_official_table_and_figure_captions_are_numbered_in_order():
    from octoever.utils.doc_export import export

    content = """# 报告

## 案件趋势

| 月份 | 立案 |
|---|---|
| 2026-06 | 59 |

| 月份 | 结案 |
|---|---|
| 2026-06 | 40 |

![逐月立案数](chart:report:0)

## 结论

完毕。
"""
    d = _doc(export(content, "docx", title="报告", layout="official",
                     images={"chart:report:0": _png()}))
    texts = _texts(d)
    # 表题在上、图题在下，编号**按出现顺序**，题名取最近一个标题
    assert "表1 案件趋势" in texts and "表2 案件趋势" in texts
    assert "图1 逐月立案数" in texts
    assert texts.index("表1 案件趋势") < texts.index("表2 案件趋势")
    assert texts.index("图1 逐月立案数") > texts.index("表2 案件趋势")
    # 表题居中且加粗（版面元素由代码给，⛔ 靠模型写不出来）
    cap = next(p for p in d.paragraphs if p.text == "表1 案件趋势")
    assert cap.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert cap.runs[0].bold is True


def test_official_sign_off_is_right_aligned_and_comes_last():
    from octoever.utils.doc_export import export

    d = _doc(export(MD, "docx", title="公文样本", layout="official",
                    sign_off={"unit": "某市公安局", "date": "2026年10月28日"}))
    paras = [p for p in d.paragraphs if p.text.strip()]
    assert paras[-2].text == "某市公安局"
    assert paras[-1].text == "2026年10月28日"
    assert paras[-2].alignment == WD_ALIGN_PARAGRAPH.RIGHT
    assert paras[-1].alignment == WD_ALIGN_PARAGRAPH.RIGHT


def test_official_without_unit_still_dates_but_never_invents_a_unit():
    from octoever.utils.doc_export import export

    d = _doc(export(MD, "docx", title="公文样本", layout="official",
                    sign_off={"unit": "", "date": "2026年10月28日"}))
    texts = [p.text for p in d.paragraphs if p.text.strip()]
    assert texts[-1] == "2026年10月28日"
    assert texts[-2] != ""


def test_custom_sign_off_unit_wins_over_the_tenant_name():
    """🆕 批 5：导出配置里改的出具单位必须**原样**进落款。

    🔴 落款是**对外具名**的：静默换成空间名 ⇒ 一份以别人名义发出的公文，
    而且文档上看不出哪里错了。
    """
    from octoever.report.runner import _sign_off

    got = _sign_off("default", "某某街道办事处")
    assert got["unit"] == "某某街道办事处"


def test_custom_sign_off_unit_is_capped_and_blank_falls_back():
    from octoever.report.runner import MAX_SIGN_UNIT_CHARS, _sign_off

    long_unit = _sign_off("default", "某" * (MAX_SIGN_UNIT_CHARS + 30))
    assert len(long_unit["unit"]) == MAX_SIGN_UNIT_CHARS
    # 空串 = 没改 ⇒ 仍走空间名（不是"给个空落款"）
    assert _sign_off("default", "   ")["unit"] == _sign_off("default")["unit"]


def test_runner_sign_off_uses_the_run_date():
    """🔴 落款日期取**运行时刻**，⛔ 不由模型给（模型会编一个日期）。"""
    from datetime import datetime

    from octoever.report.runner import _sign_off

    got = _sign_off("default")
    now = datetime.now()
    assert got["date"] == f"{now.year}年{now.month}月{now.day}日"
    assert "unit" in got


# ══════════════════════════════════════════════════════════
#  3. `brief`：只上排版那一层
# ══════════════════════════════════════════════════════════

def test_brief_has_official_typography_but_no_numbering_or_captions():
    from octoever.utils.doc_export import export

    d = _doc(export(MD, "docx", title="公文样本", layout="brief"))
    texts = _texts(d)
    assert "总体情况" in texts
    assert not any(t.startswith(("一、", "（一）", "表1")) for t in texts)
    body = next(p for p in d.paragraphs if p.text.startswith("本期共受理"))
    assert body.runs[0].font.size == Pt(16)
    assert body.paragraph_format.first_line_indent == Pt(32)
    # 页边距与落款都不动
    assert round(d.sections[0].top_margin.cm, 2) == round(2.54, 2)


# ══════════════════════════════════════════════════════════
#  4. 兑现范围如实：非 docx 不许宣称公文版式
# ══════════════════════════════════════════════════════════

@pytest.mark.parametrize("fmt", ["pdf", "pptx", "md"])
@pytest.mark.parametrize("layout", ["official", "brief"])
def test_export_refuses_non_docx_layout(fmt, layout):
    from octoever.utils.doc_export import ExportError, export

    with pytest.raises(ExportError) as e:
        export(MD, fmt, layout=layout)
    assert "docx" in str(e.value)


def test_export_rejects_unknown_layout():
    from octoever.utils.doc_export import ExportError, export

    with pytest.raises(ExportError) as e:
        export(MD, "docx", layout="gongwen")
    assert "official" in str(e.value)


def test_registry_refuses_official_on_non_docx():
    from octoever.report.spec import ReportSpec, SectionSpec, validate_registry

    bad = ReportSpec(id="bad", name="坏模板", description="", format="pdf",
                     layout="official",
                     sections=(SectionSpec(heading="一", narrative=True),))
    with pytest.raises(ValueError) as e:
        validate_registry({"bad": bad})
    assert "docx" in str(e.value)


def test_override_can_set_layout_and_refuses_it_on_pdf():
    from octoever.report.spec import REPORTS, SpecOverrideError, apply_override

    base = REPORTS["data_overview"]
    sections = [{"heading": "总览", "slots": [{"label": "核心指标"}]}]
    got = apply_override(base, {"sections": sections, "layout": "official"})
    assert got.layout == "official"
    # 切到 pdf 却不改版式 ⇒ 必须**当 400 拒绝**（`SpecOverrideError`，⛔ 不是 ValueError）
    with pytest.raises(SpecOverrideError):
        apply_override(base, {"sections": sections, "layout": "official",
                              "format": "pdf"})


# ══════════════════════════════════════════════════════════
#  5. 🔴 序号只在渲染层：模板标题保持裸字
# ══════════════════════════════════════════════════════════

def test_case_trend_template_declares_official_but_headings_stay_bare():
    """叙述 JSON 是**按章节标题逐字对键**的 ⇒ 模板里写成「一、总体情况」，
    模型回「总体情况」时整份叙述**静默丢失**，而报告照常出。"""
    from octoever.report.spec import REPORTS

    spec = REPORTS["case_trend"]
    assert spec.layout == "official"
    assert spec.format == "docx"
    for sec in spec.sections:
        assert not sec.heading[0] in "一二三四五（1"
        assert "、" not in sec.heading[:2]


MUTATIONS = [
    ("L1 自定义出具单位被忽略（落款静默换成空间名）", [
        ("src/octoever/report/runner.py", [(
            '    unit = str(unit_override or "").strip()[:MAX_SIGN_UNIT_CHARS]',
            '    unit = ""')]),
    ], ["tests/test_report_layout.py::test_custom_sign_off_unit_wins_over_the_tenant_name"]),

    ("L2 标题不再 `keep_with_next`（一页最后一行是标题、正文全在下一页）", [
        ("src/octoever/utils/doc_export.py", [(
            "        _text(_para(st=st, keep=True), text,",
            "        _text(_para(st=st), text,")]),
    ], ["tests/test_report_layout.py::test_headings_are_spaced_and_never_orphaned"]),

    ("L3 表头不跨页重复（第二页起是没有列名的数字）", [
        ("src/octoever/utils/doc_export.py", [(
            '        if ri == 0 and trPr.find(qn("w:tblHeader")) is None:',
            "        if ri == 0 and False:")]),
    ], ["tests/test_report_layout.py::test_long_table_repeats_header_and_rows_never_split"]),

    ("L4 公文一级标题的段前距归零（层级只剩字体差）", [
        ("src/octoever/utils/doc_export.py", [(
            '        "h1": TextStyle(OFFICIAL_H1_FONT, 16, True, 24, 12),',
            '        "h1": TextStyle(OFFICIAL_H1_FONT, 16, True, 0, 0),')]),
    ], ["tests/test_report_layout.py::test_official_headings_are_hierarchical_and_spaced"]),

    ("L5 brief 一级标题退回 16pt（brief 的全部卖点就是收排版）", [
        ("src/octoever/utils/doc_export.py", [(
            '        "h1": TextStyle(OFFICIAL_H1_FONT, 20, True, 18, 10),',
            '        "h1": TextStyle(OFFICIAL_H1_FONT, 16, True, 0, 0),')]),
    ], ["tests/test_report_layout.py::test_brief_has_a_real_size_hierarchy"]),

    ("L6 plain 档被顺手加上版式（历史输出必须逐字节不变）", [
        ("src/octoever/utils/doc_export.py", [(
            '    if way == "plain":\n'
            "        return _write_docx_plain(blocks, title, theme=theme, cover=cover)",
            "    if False:\n"
            "        return _write_docx_plain(blocks, title, theme=theme, cover=cover)")]),
    ], ["tests/test_report_layout.py::test_plain_gains_no_typography"]),
]

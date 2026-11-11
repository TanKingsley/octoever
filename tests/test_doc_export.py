"""`utils/doc_export.py` 的用例 —— 四种版式**真写出来、真回读**。

判据纪律：每条断言都落在**再解析回来的内容**上，⛔ 不是"调了没抛"。理由是导出这
件事失败起来是**静默**的：写得出一个能打开、里面却是空的或乱码的文件，而调用方
拿到的是**一坨字节**，它看不出区别。

⚠️ 环境：CI 只装 `.[dev]`（`.github/workflows/ci.yml:36`），**不含 `docs` extras**
⇒ 真回读那几条一律 `importorskip`，本地 `.venv` 全绿、CI 里是 skip —— 这是既有的
取舍（同 `rapidocr`），不是本文件偷懒。**不装库的那条路径**由
`test_missing_dependency_is_named_not_raised` 用假 import 覆盖，**不需要卸载任何东西**。

变异指南：
- 把 `_blocks` 的 `_SEP_RE` 判断删掉 ⇒ 表格被吃成段落，xlsx/csv 那几条变红；
- 把 `_write_csv` 的 `"\\ufeff" +` 去掉 ⇒ BOM 那条变红（Excel 中文乱码的复现）；
- 把 `_write_docx` 里 `get_or_add_rFonts().set(qn("w:eastAsia"), ...)` 删掉 ⇒ 中文
  字体那条变红（内容仍对，只是字体退回西文 —— 所以它必须**单独断言字体**）；
- 把 `_pptx_sections` 的"表格独占一页"去掉 ⇒ 页数那条变红。
"""

from __future__ import annotations

import builtins

import pytest

# 一段覆盖四种块的样例（标题 / 段落+粗体 / 两级标题 / 表格 / 有序 / 无序）
MD = """# 季度数据报告

本季度**整体平稳**，三处需要关注。

## 数据总览

| 指标 | 本季 | 上季 |
|---|---|---|
| 营收 | 1200 | 1100 |
| 用户 | 340 | 300 |

## 结论

1. 营收环比上升
2) 用户增长放缓

- 关注华东
- 关注华南
"""


def _hide(monkeypatch, module: str) -> None:
    """让 `import <module>` 失败 —— 模拟"这个部署没装 docs extras"。

    ⛔ 不真卸载、不动 `sys.modules` 之外的环境：导出路径里的探测就是
    `__import__(mod)`，拦这一句就够，且不影响 pytest 自己的 import。
    """
    real = builtins.__import__

    def fake(name, *args, **kwargs):
        if name == module:
            raise ImportError(f"假装没有 {module}")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake)


# ═══════════════════════════════════════════════════════════
#  一、Markdown 子集 → 块序列
# ═══════════════════════════════════════════════════════════

def test_blocks_heading_levels_are_clamped_to_three():
    """`####` 及更深一律压到三级 —— ⛔ 不是"丢掉不认"。"""
    from octoever.utils.doc_export import _blocks

    assert _blocks("#### 四级\n##### 五级") == [("h", 3, "四级"), ("h", 3, "五级")]


def test_blocks_lists_are_grouped_and_tell_ordered_from_bullet():
    """连续的列表项并成**一个**块（每项一个块会让 docx 每项都从 1 重新编号）。"""
    from octoever.utils.doc_export import _blocks

    got = _blocks("1. 甲\n2) 乙\n\n普通段落\n\n- 丙\n* 丁")
    assert got == [
        ("list", True, ["甲", "乙"]),
        ("p", "普通段落"),
        ("list", False, ["丙", "丁"]),
    ]


def test_blocks_table_requires_a_separator_row():
    """🔴 只有 `|...|` **不算**表格 —— 必须紧跟 `|---|` 分隔行。

    否则一段恰好以 `|` 开头的普通文本会被当成表格吃掉（内容静默变形）。
    """
    from octoever.utils.doc_export import _blocks

    assert _blocks("| 只是竖线开的头\n下一行不是分隔行") == [
        ("p", "| 只是竖线开的头"),
        ("p", "下一行不是分隔行"),
    ]
    assert _blocks("| 列A | 列B |\n|---|---|\n| 1 | 2 |") == [
        ("table", [["列A", "列B"], ["1", "2"]]),
    ]


def test_plain_strips_bold_markers_and_runs_splits_them():
    from octoever.utils.doc_export import _plain, _runs

    assert _plain("本季度**整体平稳**了") == "本季度整体平稳了"
    assert _runs("本季度**整体平稳**了") == [
        ("本季度", False), ("整体平稳", True), ("了", False),
    ]
    assert _runs("**全是粗体**") == [("全是粗体", True)]


# ═══════════════════════════════════════════════════════════
#  二、可用性（按**装了什么**现算）
# ═══════════════════════════════════════════════════════════

def test_text_and_csv_never_need_a_library():
    from octoever.utils.doc_export import _missing

    assert _missing("md") == "" and _missing("txt") == "" and _missing("csv") == ""


def test_available_formats_follows_the_declared_order():
    """顺序 = `EXPORT_FORMATS` 的顺序（⛔ 不排序）—— 它会被拼进给模型看的清单里。"""
    from octoever.utils.doc_export import EXPORT_FORMATS, available_formats

    got = available_formats()
    assert got == [f for f in EXPORT_FORMATS if f in set(got)]
    assert {"md", "txt", "csv"} <= set(got)


def test_missing_dependency_is_named_not_raised(monkeypatch):
    """🔴 缺库时给的是**包名那句人话**，⛔ 不是原始 ImportError（模型读不懂、也无从修）。"""
    from octoever.utils import doc_export as X

    _hide(monkeypatch, "pptx")
    assert X._missing("pptx") == "python-pptx"
    assert "pptx" not in X.available_formats()

    with pytest.raises(X.ExportError) as ei:
        X.export(MD, "pptx")
    assert "python-pptx" in str(ei.value)


def test_missing_docx_library_does_not_fall_through_to_the_writer(monkeypatch):
    """探测在 `_write_docx` **之前** —— 否则 ImportError 会被兜底 catch 成
    "docx 导出失败：ImportError: ..."（同样是 Error，但话没说到点上）。"""
    from octoever.utils import doc_export as X

    _hide(monkeypatch, "docx")
    with pytest.raises(X.ExportError) as ei:
        X.export(MD, "docx")
    assert "docs extras" in str(ei.value)


# ═══════════════════════════════════════════════════════════
#  三、格式与形状的拒绝（ExportError，文案要给模型看得懂）
# ═══════════════════════════════════════════════════════════

def test_unknown_format_lists_what_is_available():
    from octoever.utils.doc_export import ExportError, export

    with pytest.raises(ExportError) as ei:
        export(MD, "rtf")
    msg = str(ei.value)
    assert "rtf" in msg and "docx" in msg and "可用" in msg


def test_empty_content_is_rejected():
    from octoever.utils.doc_export import ExportError, export

    with pytest.raises(ExportError) as ei:
        export("   \n\n  ", "md")
    assert "空" in str(ei.value)


def test_csv_without_a_table_tells_the_model_to_add_one():
    """🔴 `csv` 是**唯一**对形状报错的格式，且这句文案会回到模型手里。
    静默写一个单列表更糟 —— 那是一次看不出来的内容损失。"""
    from octoever.utils.doc_export import ExportError, export

    with pytest.raises(ExportError) as ei:
        export("只有一段散文。", "csv")
    assert "表格" in str(ei.value)


def test_format_is_normalized():
    """大小写与前导点都吃掉（模型会把 `markdown` 之外的写法都试一遍）。"""
    from octoever.utils.doc_export import export

    assert export("# 标题\n\n正文", ".MD") == "# 标题\n\n正文\n".encode("utf-8")


def test_md_and_txt_pass_the_original_text_through():
    from octoever.utils.doc_export import export

    out = export(MD, "txt").decode("utf-8")
    assert out.rstrip("\n") == MD.rstrip("\n")
    assert "**整体平稳**" in out          # 纯文本**不**剥标记（它就是原文）


# ═══════════════════════════════════════════════════════════
#  四、真写出来、真回读
# ═══════════════════════════════════════════════════════════

def test_docx_roundtrip_title_heading_table_and_bold():
    docx = pytest.importorskip("docx")
    from octoever.utils.doc_export import export

    data = export(MD, "docx", title="季度数据报告")
    d = docx.Document(__import__("io").BytesIO(data))

    texts = [p.text for p in d.paragraphs]
    # 正标题渲染一次，且与一级标题同名时**不重复**
    assert texts[0] == "季度数据报告"
    assert texts.count("季度数据报告") == 1
    assert "数据总览" in texts and "结论" in texts
    # 列表项两条都在
    assert "营收环比上升" in texts and "用户增长放缓" in texts
    # 表格：表头 + 两行数据
    assert len(d.tables) == 1
    assert [c.text for c in d.tables[0].rows[0].cells] == ["指标", "本季", "上季"]
    assert [c.text for c in d.tables[0].rows[2].cells] == ["用户", "340", "300"]
    # 粗体是**真 run**（不是留着 `**`）
    para = next(p for p in d.paragraphs if "整体平稳" in p.text)
    assert any(r.bold for r in para.runs if r.text == "整体平稳")
    assert "**" not in "".join(texts)


def test_docx_carries_the_east_asia_font():
    """🔴 中文的**唯一**必做一步。⛔ 不能用"正文是中文"代替这条断言：
    没有 `w:eastAsia` 时文字**一个字符都不少**，只有字体悄悄退回西文。"""
    pytest.importorskip("docx")
    from docx.oxml.ns import qn

    from octoever.utils.doc_export import CJK_FONT, export

    d = __import__("docx").Document(__import__("io").BytesIO(export(MD, "docx")))
    rfonts = d.styles["Normal"].element.get_or_add_rPr().get_or_add_rFonts()
    assert rfonts.get(qn("w:eastAsia")) == CJK_FONT


def test_xlsx_puts_each_table_on_its_own_sheet_named_after_its_heading():
    openpyxl = pytest.importorskip("openpyxl")
    from octoever.utils.doc_export import export

    wb = openpyxl.load_workbook(__import__("io").BytesIO(export(MD, "xlsx", title="季度数据报告")))
    # 散文进「正文」且**排在第一个**
    assert wb.sheetnames[0] == "正文"
    assert "数据总览" in wb.sheetnames
    ws = wb["数据总览"]
    assert [c.value for c in ws[1]] == ["指标", "本季", "上季"]
    assert ws["A2"].value == "营收"
    # 表头样式 = 品牌色（照 `api/routes_query.py:1274-1280` 的既有导出）
    assert ws["A1"].fill.start_color.rgb.endswith("4F46E5")
    assert ws["A1"].font.bold is True


def test_xlsx_ragged_table_does_not_crash():
    """模型写的表格**经常缺列**（`| 1 |` 这行只有一格）—— 那是常态，⛔ 不是异常。"""
    openpyxl = pytest.importorskip("openpyxl")
    from octoever.utils.doc_export import export

    wb = openpyxl.load_workbook(__import__("io").BytesIO(
        export("| 列A | 列B |\n|---|---|\n| 1 |\n| 2 | 3 |", "xlsx")))
    ws = wb[wb.sheetnames[0]]
    # ⚠️ 单元格一律是**字符串**（`_plain(cell)` 出来就是 str）—— ⛔ 别断 `== 3`
    assert ws["A1"].value == "列A" and ws["B2"].value is None and ws["B3"].value == "3"


def test_pdf_roundtrip_has_a_text_layer():
    pymupdf = pytest.importorskip("pymupdf")
    from octoever.utils.doc_export import export

    data = export(MD, "pdf", title="季度数据报告")
    assert data[:4] == b"%PDF" and len(data) > 1000
    doc = pymupdf.open(stream=data, filetype="pdf")
    text = "".join(p.get_text() for p in doc)
    doc.close()
    assert "季度数据报告" in text and "营收" in text and "结论" in text


def test_pdf_paginates_long_content():
    """页数 >1 ⇒ 分页循环真的转了（⛔ 不是"只画了第一页就收工"）。"""
    pymupdf = pytest.importorskip("pymupdf")
    from octoever.utils.doc_export import export

    long_md = "\n\n".join(f"## 第 {i} 节\n\n这是第 {i} 节的正文，用来撑出多页。" for i in range(1, 60))
    doc = pymupdf.open(stream=export(long_md, "pdf"), filetype="pdf")
    n = doc.page_count
    doc.close()
    assert n > 1


def test_pptx_each_table_gets_its_own_slide():
    """🔴 表格是**绝对定位**的，与占位符文字同页会重叠 ⇒ 必须独占一页。

    🆕 2026-11-07：只有一个 `#` 时它是**整份的标题**，章节看 `##` ⇒ 这里三页
    （标题页 / 表格页 / 结论页）。只按 `#` 分页的话整份报告会挤成一页。
    """
    pptx = pytest.importorskip("pptx")
    from pptx.util import Emu

    from octoever.utils.doc_export import export

    prs = pptx.Presentation(__import__("io").BytesIO(export(MD, "pptx")))
    assert len(prs.slides) == 3
    titles = [s.shapes.title.text for s in prs.slides]
    assert titles == ["季度数据报告", "数据总览", "结论"]
    tables = [sh for sh in prs.slides[1].shapes if getattr(sh, "has_table", False)]
    assert len(tables) == 1
    assert tables[0].width > Emu(0)
    # 表格页上有字的形状只能是「标题 + 页码」，⛔ 不能漏出正文（绝对定位会叠上去）
    others = [sh.text_frame.text.strip() for sh in prs.slides[1].shapes
              if getattr(sh, "has_text_frame", False)]
    assert [t for t in others if t] == ["数据总览", "2"]
    body = prs.slides[0].placeholders[1].text_frame.text
    assert "整体平稳" in body and "**" not in body


def test_pptx_h1_starts_a_new_page_and_cover_holds_the_preamble():
    pytest.importorskip("pptx")
    from octoever.utils.doc_export import export

    prs = __import__("pptx").Presentation(__import__("io").BytesIO(
        export("开场白。\n\n# 第一章\n\n甲。\n\n# 第二章\n\n乙。", "pptx")))
    titles = [s.shapes.title.text for s in prs.slides]
    assert titles == ["开场白。", "第一章", "第二章"]


def test_pptx_is_widescreen_and_painted_with_the_theme():
    """🔴 16:9（不是 python-pptx 默认的 4:3）＋ 颜色全部来自 `Theme`。"""
    pptx = pytest.importorskip("pptx")
    from pptx.util import Emu

    from octoever.utils import doc_theme
    from octoever.utils.doc_export import export

    theme = doc_theme.THEMES["business"]
    prs = pptx.Presentation(__import__("io").BytesIO(export(MD, "pptx", theme=theme)))
    assert abs(prs.slide_width / prs.slide_height - 16 / 9) < 0.01   # 16:9，不是 4:3
    assert prs.slide_width > Emu(11000000)

    title_run = prs.slides[0].shapes.title.text_frame.paragraphs[0].runs[0]
    assert str(title_run.font.color.rgb) == theme.heading.lstrip("#").upper()
    assert title_run.font.size.pt == 26.0

    slide = next(s for s in prs.slides
                 if any(getattr(sh, "has_table", False) for sh in s.shapes))
    table = next(sh for sh in slide.shapes if getattr(sh, "has_table", False)).table
    assert str(table.cell(0, 0).fill.fore_color.rgb) == theme.table.head_bg.lstrip("#").upper()
    head_run = table.cell(0, 0).text_frame.paragraphs[0].runs[0]
    assert str(head_run.font.color.rgb) == theme.table.head_fg.lstrip("#").upper()
    # 数字右对齐（左对齐时小数点参差，一列数看着像一列字）
    from pptx.enum.text import PP_ALIGN
    assert table.cell(1, 1).text_frame.paragraphs[0].alignment == PP_ALIGN.RIGHT


def test_pptx_without_a_theme_still_uses_the_fallback_palette():
    """🔴 演示稿没有"无色版"：`theme=None` 也必须上色（默认母版就是丑本身）。"""
    pptx = pytest.importorskip("pptx")

    from octoever.utils import doc_theme
    from octoever.utils.doc_export import export

    prs = pptx.Presentation(__import__("io").BytesIO(export(MD, "pptx")))
    run = prs.slides[0].shapes.title.text_frame.paragraphs[0].runs[0]
    assert str(run.font.color.rgb) == doc_theme.DEFAULT_THEME.heading.lstrip("#").upper()


def test_pptx_one_h1_becomes_the_cover_and_h2_is_the_section():
    """🔴 报告模板的形状是「`# 标题` + `## 章节`」。只按 `#` 分页 ⇒ 整份报告挤成一页。

    另外：正文首行 `> 报告模板：…` 里的 `>` 是 Markdown 引用符，⛔ 不能印在封面上。
    """
    pptx = pytest.importorskip("pptx")

    from octoever.utils.doc_export import export

    md = "# 季度报告\n\n> 模板：x\n\n## 一、总览\n\n甲。\n\n## 二、明细\n\n乙。\n"
    prs = pptx.Presentation(__import__("io").BytesIO(export(md, "pptx", title="季度报告")))
    assert [s.shapes.title.text for s in prs.slides] == ["季度报告", "一、总览", "二、明细"]
    sub = prs.slides[0].placeholders[1].text_frame.text
    assert sub.startswith("模板") and ">" not in sub


def test_pptx_long_section_splits_instead_of_shrinking_to_mincemeat():
    """一屏塞满小字在投影上等于没有字 ⇒ 放不下就**拆页**，正文最小 14 磅。"""
    pptx = pytest.importorskip("pptx")

    from octoever.utils.doc_export import export

    body = "\n\n".join("这是一段用来撑满版面的正文，长度足够形成三四行。" * 2
                       for _ in range(30))
    prs = pptx.Presentation(__import__("io").BytesIO(
        export(f"# 甲\n\n{body}\n", "pptx")))
    assert len(prs.slides) > 1
    assert any(s.shapes.title.text.endswith("（续）") for s in prs.slides)
    sizes = {r.font.size.pt for s in prs.slides if s.shapes.title.text == "甲"
             for p in s.placeholders[1].text_frame.paragraphs
             for r in p.runs if r.font.size}
    assert sizes == {14.0}


def test_csv_has_bom_and_quoted_cells():
    """🔴 BOM 不是可选项：没有它 Excel 打开中文是乱码。"""
    from octoever.utils.doc_export import export

    raw = export(MD, "csv")
    assert raw.startswith(b"\xef\xbb\xbf")
    body = raw.decode("utf-8-sig").split("\n")
    assert body[0] == '"指标","本季","上季"'
    assert body[2] == '"用户","340","300"'
    assert '""' in export('| a |\n|---|\n| 说"话" |', "csv").decode("utf-8-sig")


# ═══════════════════════════════════════════════════════════
#  五、导出 → 解析 的回路（这条回路不闭合，附件能力就是半截的）
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("fmt,marker", [
    ("docx", "营收"),
    ("xlsx", "营收"),
    ("pdf", "营收"),
    ("pptx", "营收"),
])
def test_exported_bytes_parse_back_with_doc_parser(fmt, marker):
    """🔴 导出的文件必须能被 `doc_parser` **读回内容** —— 否则"导出再上传问答"
    这条回路断在解析这一端。⚠️ `pptx` 曾经就是断的：`_parse_content` 没有 pptx
    分支，zip 二进制会落进 utf-8 兜底变成乱码，而 `status` 照样是 `ready`。"""
    pytest.importorskip({"docx": "docx", "xlsx": "openpyxl",
                         "pdf": "pymupdf", "pptx": "pptx"}[fmt])
    from octoever.utils.doc_export import export
    from octoever.utils.doc_parser import _parse_content

    text = _parse_content(f"报告.{fmt}", export(MD, fmt, title="季度数据报告"))
    assert marker in text
    assert "季度数据报告" in text


def test_docx_tables_are_not_dropped_by_the_parser():
    """🔴 **专门守"表格没被丢"**：上面那条参数化用例的标记串是 `营收`，
    而 `营收` 在本文件的夹具里**同时出现在正文列表**（`1. 营收环比上升`）⇒
    就算表格整块丢掉，上面那条**照样绿**。

    这正是 2026-10-06 查出来的真缺陷：`_parse_docx` 原来只读 `doc.paragraphs`
    （那个属性**只含 body 级段落**），Word 表格里的文字一个字都读不到，而它照样
    返回非空文本 ⇒ `status` 是 `ready`，**静默的内容损失** —— 用户问"表里那行是
    多少"时模型会说"文件里没提"。

    ⚠️ 守它的必要性来自**本仓自己的导出工具**：`file_export` 把 Markdown 表格写成
    **真 Word 表格**，所以"导出 → 再上传问答"这条回路的完整性直接压在读表格这一步上。

    变异：见本文件末尾 `D1`（把 `w:tbl` 那一支换成 `pass`）—— ⛔ **别拿 `营收` 当标记**。
    """
    pytest.importorskip("docx")
    from octoever.utils.doc_export import export
    from octoever.utils.doc_parser import _parse_content

    text = _parse_content("报告.docx", export(MD, "docx", title="季度数据报告"))
    # 1200 / 340 只出现在表格行里（`| 营收 | 1200 | 1100 |`），正文一个字都没有
    assert "1200" in text and "340" in text
    # 表格与段落**按正文顺序**交错：表头那段在"数据总览"与"结论"之间
    assert text.index("数据总览") < text.index("1200") < text.index("结论")


def test_exported_pptx_is_an_accepted_attachment():
    """导出→上传这条路的**第二半**：后缀白名单。

    ⚠️ 两个白名单是**分开**的（导出侧不受上传白名单管），但两边都得有 pptx，
    否则"导出了 .pptx 却传不回来"。
    """
    pytest.importorskip("pptx")
    from octoever.agent.attachments import ALLOWED_EXTS, DOC_EXTS, classify
    from octoever.utils.doc_export import export

    assert "pptx" in ALLOWED_EXTS and "pptx" in DOC_EXTS
    verdict = classify("报告.pptx", export(MD, "pptx", title="季度数据报告"))
    assert verdict["status"] == "ready"
    assert "营收" in verdict["text"]
    assert "【第 1 页】" in verdict["text"]          # 分页标记在解析结果里


# ═══════════════════════════════════════════════════════════
#  六、文件名
# ═══════════════════════════════════════════════════════════

def test_suggested_name_sanitizes_and_falls_back():
    from octoever.utils.doc_export import suggested_name

    assert suggested_name("季度数据报告", "docx") == "季度数据报告.docx"
    assert suggested_name("a/b\\c:d*e?f", "pdf") == "a_b_c_d_e_f.pdf"
    assert suggested_name("   ", "csv") == "导出文件.csv"
    assert suggested_name("换\n行", "md") == "换_行.md"
    assert len(suggested_name("长" * 500, "docx")) <= 5 + 80


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_doc_export.py`）
# ═══════════════════════════════════════════════════════════
# 两条都打在 `utils/doc_parser.py` 上，且都守**静默**的那一类：
# 解析器返回的是"看起来有内容"的字符串，丢了哪一块**不会抛异常**。

MUTATIONS = [
    ('D1 `_parse_docx` 退回只读 `doc.paragraphs` ⇒ **Word 表格整块丢**，'
     '而 `status` 照样是 `ready`',
     "src/octoever/utils/doc_parser.py",
     '            elif child.tag == qn("w:tbl"):\n'
     '                for row in Table(child, doc).rows:\n'
     '                    texts.append(" | ".join(c.text.strip() for c in row.cells))',
     '            elif child.tag == qn("w:tbl"):\n'
     '                pass  # 变异：表格整块丢掉',
     "tests/test_doc_export.py::test_docx_tables_are_not_dropped_by_the_parser"),

    ('D2 `_parse_content` 拿掉 pptx 那一支 ⇒ `.pptx`（zip 二进制）落进 utf-8 兜底'
     '变成乱码，而 `status` 照样是 `ready`（**静默的假内容**）',
     "src/octoever/utils/doc_parser.py",
     "        return _parse_pptx(raw)",
     '        return "[变异：pptx 不解析]"',
     "tests/test_doc_export.py::test_exported_bytes_parse_back_with_doc_parser[pptx-营收]"),

    ('D3 PDF 永远走 Story（`not _browser_ok()` 的回落条件写成恒真）'
     ' ⇒ 浏览器那条排版一次都不跑，页脚页号消失而导出**照样成功**',
     "src/octoever/utils/doc_export.py",
     '    if fmt == "pdf" and not _browser_ok():',
     '    if fmt == "pdf":',
     "tests/test_doc_export.py::test_pdf_gets_real_page_numbers_from_the_browser"),

    ('D4 同步入口不再拒绝 png（掉进末尾的 csv 那支） ⇒ 用户拿到一个后缀 .png 的表格，'
     '而在调用方看来"导出成功了"',
     "src/octoever/utils/doc_export.py",
     '    if fmt == "png":\n'
     '        # 🔴 长图要浏览器排版再截屏 —— 只能走 `export_async()`。\n'
     '        # 这个同步入口在 async 调用方里跑，再 `asyncio.run()` 会直接抛。\n'
     '        raise ExportError("长图（png）要由浏览器排版后截屏，请走 export_async()")',
     '    # 变异：png 掉进末尾的 else（csv）分支',
     "tests/test_doc_export.py::test_png_is_a_declared_format_and_the_sync_entry_points_at_the_async_one"),

    ('D5 pptx 只按 `#` 分页（`##` 不再分页） ⇒ 报告模板「`# 标题` + `## 章节`」'
     '**整份挤成一页**，而导出照样成功 —— 用户看到的就是"太丑"',
     "src/octoever/utils/doc_export.py",
     "        breaks.add(2)",
     "        pass  # 变异：只按 # 分页",
     "tests/test_doc_export.py::test_pptx_one_h1_becomes_the_cover_and_h2_is_the_section"),

    ('D6 pptx 退回 4:3（`_PPT_W` 改 10.0） ⇒ 现代投影仪上左右两条黑边，'
     '版式全部按 13.33 英寸算的坐标跟着溢出',
     "src/octoever/utils/doc_export.py",
     "_PPT_W = 13.333",
     "_PPT_W = 10.0",
     "tests/test_doc_export.py::test_pptx_is_widescreen_and_painted_with_the_theme"),

    ('D7 表头底色改用斑马纹色（深蓝表头变浅灰） ⇒ 白字落在浅底上，'
     '表头那一行**看不见**而导出照样成功',
     "src/octoever/utils/doc_export.py",
     "            fill = (theme.table.head_bg if head_row\n"
     "                    else theme.table.zebra if ri % 2 == 0 else PAPER)",
     "            fill = (theme.table.zebra if head_row\n"
     "                    else theme.table.zebra if ri % 2 == 0 else PAPER)",
     "tests/test_doc_export.py::test_pptx_is_widescreen_and_painted_with_the_theme"),

    ('D8 报告模板的首屏不排封面（`pending` 恒假） ⇒ 大标题页退化成'
     '「标题 + 一行小字」的普通内容页，副标题还带着 Markdown 的 `>`',
     "src/octoever/utils/doc_export.py",
     "        pending = bool(title) and same_head and not cover",
     "        pending = False  # 变异：不排封面",
     "tests/test_doc_export.py::test_pptx_one_h1_becomes_the_cover_and_h2_is_the_section"),

    ('D9 `_plain` 不再剥引用符 ⇒ 正文首行 `> 报告模板：…` 的 `>` 原样印在封面上',
     "src/octoever/utils/doc_export.py",
     '    return _QUOTE_RE.sub("", _BOLD_RE.sub(r"\\1", text or ""))',
     '    return _BOLD_RE.sub(r"\\1", text or "")',
     "tests/test_doc_export.py::test_pptx_one_h1_becomes_the_cover_and_h2_is_the_section"),

    ('D10 html 演示稿的指标条整块不画（`if kpis:` 恒假） ⇒ 一排关键数字退化成'
     '正文列表，页面上少掉最该被看见的那一排',
     "src/octoever/utils/doc_export.py",
     "    if kpis:",
     "    if False:  # 变异：指标条整块不画",
     "tests/test_doc_export.py::test_html_deck_kpi_band_and_numeric_alignment"),

    ('D11 html 封面退化成普通内容页（丢掉 `cover` 类） ⇒ 大标题页没有左侧主色条与副标题版式',
     "src/octoever/utils/doc_export.py",
     '    return (f\'<section class="slide cover" id="cover">\'',
     '    return (f\'<section class="slide" id="cover">\'',
     "tests/test_doc_export.py::test_html_deck_is_a_self_contained_slideshow"),

    ('D12 html 的图片页不嵌图（`_deck_picture` 只回空壳） ⇒ 页标题还在、图没了，'
     '而导出照样成功',
     "src/octoever/utils/doc_export.py",
     '    return f\'<div class="pic">{_html([("image", "", data)], "", img_width=None)}</div>\'',
     "    return '<div class=pic></div>'  # 变异：图不嵌",
     "tests/test_doc_export.py::test_html_deck_embeds_images_as_data_uris"),

    ('D13 段落文字不再转义（`_html` 的普通 run 直接拼原文） ⇒ 模型写的 `<script>`'
     '在下载后双击时会被**当页面执行**',
     "src/octoever/utils/doc_export.py",
     '                f"<b>{_h.escape(s)}</b>" if bold else _h.escape(s) for s, bold in _runs(b[1])',
     '                f"<b>{_h.escape(s)}</b>" if bold else s for s, bold in _runs(b[1])',
     "tests/test_doc_export.py::test_html_deck_escapes_model_text"),
]


# ═══════════════════════════════════════════════════════════
#  🆕 网页演示稿（.html）—— 2026-11-07
# ═══════════════════════════════════════════════════════════

def test_html_deck_is_a_self_contained_slideshow():
    """🔴 一份文件、零外链：下载到哪儿都能双击放；预览也不依赖任何转换引擎。"""
    from octoever.utils import doc_theme
    from octoever.utils.doc_export import export

    theme = doc_theme.THEMES["business"]
    html = export(MD, "html", title="季度数据报告", theme=theme).decode("utf-8")
    assert html.startswith("<!doctype html>")
    assert html.count('<section class="slide') == 3          # 封面 + 数据总览 + 结论
    assert 'class="slide cover"' in html
    assert "<script>" in html and "<script src" not in html
    assert "<link" not in html and "http://" not in html and "https://" not in html
    # 主题色从 `Theme` 来（不是别的色板）
    assert theme.heading in html and theme.table.head_bg in html
    assert "**" not in html                                  # 粗体标记不能漏到页面上


def test_html_deck_carries_the_marker_the_previews_key_on():
    """🔴 两个预览面（`FilesView.vue` / `static/fileshare.html`）只在**这枚标记**上
    才承诺「用方向键 / PageDown 翻页」。删掉它**不报错**，只是每一份演示稿的提示
    都退化成"这份文件没有自带翻页脚本"——用户照着提示去按，什么都不会发生。

    反面就是 2026-11-08 那次报障的另一半：`.html` 还有一条"整份文档原样保存"的路，
    那份文档（模型写的）**没有**翻页脚本，而预览面此前对**所有** `.html` 都写那句提示
    ⇒ 「但实际不可用啊」。
    """
    from octoever.utils.doc_export import export

    html = export(MD, "html").decode("utf-8")
    assert '<meta name="octoever-deck" content="1">' in html
    # 顺着标记还能认出翻页脚本（判据的第二道：旧稿子没有 meta，认这两个 class）
    assert 'class="deck"' in html and 'class="slide' in html


def test_html_原样保存的整份文档不盖演示稿标记():
    """反过来钉住：**别人的文档**上不能出现我们的标记。

    盖上了就等于在预览面上承诺一份外国文档"能翻页"（它没有我们的脚本），
    而那份文档是逐字节原样保存的 ⇒ 唯一可能的来源就是这里被进了一条"顺手加个 meta"。
    """
    from octoever.utils.doc_export import export

    doc = ("<!doctype html>\n<html><head><meta charset=\"utf-8\"></head>"
           "<body><h1>模型写的整份文档</h1></body></html>")
    out = export(doc, "html").decode("utf-8")
    assert out == doc
    assert "octoever-deck" not in out


def test_html_deck_kpi_band_and_numeric_alignment():
    md = ("## 指标\n\n- **案件总数**：128 起\n- **受害人数**：96\n\n"
          "## 明细\n\n| 区县 | 案件数 |\n|---|---|\n| 西湖 | 12 |\n| 余杭 | 9 |\n")
    from octoever.utils.doc_export import export

    html = export(md, "html").decode("utf-8")
    assert 'class="kpis"' in html and html.count('class="kpi"') == 2
    assert "案件总数" in html and "128 起" in html
    # 数字列右对齐（左对齐时小数点参差，一列数看着像一列字）
    assert 'class="num">12<' in html and 'class="num">9<' in html


def test_html_deck_escapes_model_text():
    """模型写的东西一律转义 —— 这份文件会被浏览器**当页面**执行（下载后双击）。"""
    from octoever.utils.doc_export import export

    html = export("# 甲\n\n<script>alert(1)</script>\n", "html").decode("utf-8")
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script>alert(1)" not in html


def test_html_整份文档原样保存_不当_markdown_转义():
    """用户报障（2026-11-08）：模型把一整份 HTML 写进 `content`，导出后文件页里
    看到的是一屏 `&lt;div&gt;`。判据：**完整文档 ⇒ 逐字节原样**，且原样里那份
    文档自己的 `<style>` / 脚本都在（⛔ 不被套进演示稿模板、⛔ 不被转义）。"""
    from octoever.utils.doc_export import export

    doc = ("<!doctype html>\n<html lang=\"zh-CN\"><head><style>.a{color:red}</style>"
           "</head><body><h1>周报</h1><script>1+1</script></body></html>")
    out = export(doc, "html", title="周报").decode("utf-8")
    assert out == doc
    assert "&lt;h1&gt;" not in out
    assert 'class="slide"' not in out


def test_html_不是完整文档时仍按_markdown_排版():
    """⛔ 别把"文中有一个 `<div>`"当成 HTML 文档：片段照样按 Markdown 排成幻灯片，
    否则整份报告会被替换成那几个标签。"""
    from octoever.utils.doc_export import export

    md = "# 标题\n\n<div>片段</div>\n"
    out = export(md, "html").decode("utf-8")
    assert out.startswith("<!doctype html>")
    assert 'class="slide"' in out
    assert "&lt;div&gt;片段&lt;/div&gt;" in out


def test_html_文档缺结束标签时退回演示稿排版():
    """被截断的稿子（有 `<!doctype html>` 没有 `</html>`）**不走原样**：
    那样只会得到一个打不开的半截页面，退回排版至少文字还在。"""
    from octoever.utils.doc_export import export

    out = export("<!doctype html><html><body><h1>半截</h1>", "html").decode("utf-8")
    assert 'class="slide"' in out
    assert "&lt;h1&gt;半截&lt;/h1&gt;" in out


def test_html_deck_without_a_theme_uses_the_fallback_palette():
    from octoever.utils import doc_theme
    from octoever.utils.doc_export import export

    html = export(MD, "html").decode("utf-8")
    assert doc_theme.DEFAULT_THEME.heading in html


def test_html_deck_embeds_images_as_data_uris():
    import base64

    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
    from octoever.utils.doc_export import export

    html = export("# 甲\n\n![示意图](chart.png)\n", "html",
                  images={"chart.png": png}).decode("utf-8")
    assert "src='data:image/png;base64," in html
    assert html.count('<section class="slide') == 1          # 图片独占一页


# ═══════════════════════════════════════════════════════════
#  🆕 Mermaid 的 SVG（矢量）—— 2026-11-11
#  用户报「PDF 里的 Mermaid 图特别模糊」：PNG 是 2 倍图，但 PDF 把**小图放大**摆
#  （480 CSS px ≈ 127mm）⇒ 实际 ~120 dpi。pdf / html 改走 SVG ⇒ 矢量、放大不糊。
# ═══════════════════════════════════════════════════════════


def _chromium_ready() -> bool:
    """装了 chromium 才算能渲图：`import playwright` 成功 ≠ 有浏览器二进制。

    ⚠️ CI 只装 `.[dev]` 且**不下载** chromium ⇒ 下面那条真渲染的用例会 skip，
    这是既有取舍（同 docx/pdf 那几条）；"没浏览器时说什么话"由另一条用例覆盖。

    🔴 必须定义在**第一条用它做 `skipif` 的用例之前**：装饰器在 import 期就求值，
    放文件后面 ⇒ 整个文件 collection 直接 `NameError`（不是 skip、是 ERROR）。
    """
    import os
    from pathlib import Path

    try:
        import playwright.async_api  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    roots = [os.environ.get("PLAYWRIGHT_BROWSERS_PATH"),
             str(Path.home() / ".cache" / "ms-playwright"),
             str(Path.home() / "Library" / "Caches" / "ms-playwright")]
    for root in roots:
        if root and Path(root).is_dir() and any(
                p.name.startswith("chromium-") for p in Path(root).iterdir()):
            return True
    return False


_SVG_SAMPLE = (b'<svg xmlns="http://www.w3.org/2000/svg" width="600" height="140" '
               b'viewBox="0 0 300 70"><rect width="100" height="40"/>'
               b'<text x="6" y="24">\xe6\x95\xb0\xe6\x8d\xae</text></svg>')


def test_svg_is_recognised_by_magic_bytes_not_assumed_png():
    """🔴 data URI 的 mime 写错，浏览器**一个像素都不画**、且不报错 ——
    只会在 PDF / 演示稿里留下一块空白。"""
    from octoever.utils.doc_export import _img_mime

    assert _img_mime(_SVG_SAMPLE) == "image/svg+xml"
    assert _img_mime(b'<?xml version="1.0"?>\n' + _SVG_SAMPLE) == "image/svg+xml"
    # PNG / JPEG 那几档一个字没动
    assert _img_mime(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32) == "image/png"
    assert _img_mime(b"\xff\xd8\xff\xe0" + b"\x00" * 16) == "image/jpeg"


def test_svg_in_pdf_html_gets_an_explicit_display_width():
    """SVG 是**矢量**：不像 PNG 那样"只缩不放"（放大不糊）。
    ⛔ 少了 `width`，Story 与浏览器都会按 SVG 自己的像素尺寸摆 —— 同一张图忽然变小。"""
    import base64

    from octoever.utils.doc_export import PDF_IMG_WIDTH, export, mermaid_key

    src = "graph LR\nA-->B\n"
    # 🔴 键必须由 `mermaid_key(源码)` 算 —— 手写一个键 ⇒ 图对不上 ⇒ **静默**退回代码块
    # （第一版本条用例就是手写的，结果只看到一段代码块，失败信息却在 data URI 上）。
    html = export(f"# 甲\n\n```mermaid\n{src}```\n", "html",
                  images={mermaid_key(src): _SVG_SAMPLE})
    text = html.decode("utf-8")
    assert "data:image/svg+xml;base64," in text
    assert "image/png;base64," + base64.b64encode(_SVG_SAMPLE).decode() not in text

    from octoever.utils.doc_export import _html
    frag = _html([("image", "流程图", _SVG_SAMPLE)], "", img_width=PDF_IMG_WIDTH)
    assert f"width='{PDF_IMG_WIDTH}'" in frag


@pytest.mark.skipif(not _chromium_ready(), reason="本机没有 chromium（矢量渲染要真浏览器）")
async def test_mermaid_vector_render_is_svg_without_foreign_object():
    """两个关键形状：

    ① 产物是 **SVG**（以 `<svg` 开头），不是 PNG；
    ② **没有 `<foreignObject>`** —— 默认 `htmlLabels:true` 会把节点文字塞进去，
       PNG 那条是截图所以看不出来，但 SVG 当 `<img>` 塞进 PDF 时那部分字**整块消失**。
    """
    from octoever.utils.mermaid_render import close as close_browser
    from octoever.utils.mermaid_render import render_all

    md = "```mermaid\nflowchart LR\n  A[数据接入] --> B[指标计算]\n```\n"
    try:
        out = await render_all(md, vector=True)
    finally:
        await close_browser()
    assert len(out) == 1
    svg = next(iter(out.values())).decode("utf-8")
    assert svg.lstrip().startswith("<svg")
    assert "foreignObject" not in svg
    assert "数据接入" in svg


@pytest.mark.skipif(not _chromium_ready(), reason="本机没有 chromium（倍率要真截图）")
async def test_a_higher_scale_really_means_more_pixels():
    """倍率是 dpi 的分母 ⇒ 4 倍的 PNG 必须**真的**是 2 倍的像素。

    这条用一个字面量 `scale` 验证渲染层；"哪个格式该用 4"由
    `test_agent_file_export.py::test_office_formats_ask_for_four_times_the_raster` 钉。
    """
    from octoever.utils.doc_export import _png_size
    from octoever.utils.mermaid_render import close as close_browser
    from octoever.utils.mermaid_render import render_all

    md = "```mermaid\nflowchart LR\n  A[数据接入] --> B[指标计算]\n```\n"
    try:
        two = await render_all(md, scale=2)
        four = await render_all(md, scale=4)
    finally:
        await close_browser()
    w2, h2 = _png_size(next(iter(two.values())))
    w4, h4 = _png_size(next(iter(four.values())))
    assert abs(w4 - 2 * w2) <= 4 and abs(h4 - 2 * h2) <= 4, (w2, h2, w4, h4)


@pytest.mark.skipif(not _chromium_ready(), reason="本机没有 chromium（矢量打印要真浏览器）")
async def test_pdf_from_a_vector_diagram_has_no_raster_image():
    """🔴 真正的判据是**出件之后**：PDF 里那张图必须是矢量。

    `get_images()==0` + `get_drawings()>0` + 标签可选中 —— 三条缺一不可：
    栅格图进 PDF 也是"能看见"，只是放大就糊（用户报的原话）。
    """
    pymupdf = pytest.importorskip("pymupdf")

    from octoever.utils.doc_export import export_async
    from octoever.utils.mermaid_render import close as close_browser
    from octoever.utils.mermaid_render import render_all

    md = ("# 图\n\n```mermaid\nflowchart LR\n  A[数据接入] --> B[指标计算]\n```\n")
    try:
        images = await render_all(md, vector=True)
        data = await export_async(md, "pdf", title="图", images=images)
    finally:
        await close_browser()
    assert data[:5] == b"%PDF-"
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        page = doc[0]
        assert page.get_images() == []          # 不是位图
        assert len(page.get_drawings()) > 0     # 有矢量路径
        text = page.get_text()
        # 标签是**真文字**（可选中），不是描出来的曲线。
        # ⚠️ 别拿 `数据接入` 当判据：本机 chromium 的 ToUnicode 表把 `入` 映射成
        # `⼊`（U+2F0A 康熙部首），向量里是对的、复制出来是兼容字符 ——
        # 那是字体子集的老毛病，与"有没有字"无关。取一段不带该字的标签来判。
        assert "指标计算" in text
    finally:
        doc.close()


# ═══════════════════════════════════════════════════════════
#  🆕 长图（png）—— 2026-11-07
# ═══════════════════════════════════════════════════════════


def test_png_is_a_declared_format_and_the_sync_entry_points_at_the_async_one():
    """🔴 长图只能走 `export_async()`：同步入口的调用方都在事件循环里，
    它要是"默默做点什么"（比如掉进 csv 那支），用户会拿到一个后缀是 .png
    的表格。⇒ 必须**明确拒绝**并说清去哪儿。"""
    from octoever.utils.doc_export import EXPORT_FORMATS, ExportError, export

    assert "png" in EXPORT_FORMATS
    with pytest.raises(ExportError, match="export_async"):
        export("# 标题\n\n正文。\n", "png")


async def test_long_image_without_a_browser_names_the_missing_package(monkeypatch):
    """没浏览器时要说"缺 playwright"，⛔ 不是 500（同 `_missing` 的理由）。"""
    from octoever.utils import doc_export

    monkeypatch.setattr(doc_export, "_missing", lambda fmt: "playwright")
    with pytest.raises(doc_export.ExportError, match="playwright"):
        await doc_export.export_async("# 标题\n\n正文。\n", "png")


@pytest.mark.skipif(not _chromium_ready(), reason="本机没有 chromium（长图要真浏览器）")
async def test_long_image_is_one_tall_png():
    """一张图 = 一份完整内容（标题 + 标题层级 + 表格 + 图片全在里面）。

    断言只看**形状**：PNG 魔数、宽度 = 视口 × 缩放、高度与字节数像"真有内容"。
    ⛔ 不做逐像素比对（字体、抗锯齿每个平台都不一样）。
    """
    import struct

    from octoever.utils.doc_export import (LONG_IMAGE_SCALE, LONG_IMAGE_WIDTH,
                                           export_async)
    from octoever.utils.mermaid_render import close as close_browser

    md = ("# 长图样本\n\n## 第一章\n\n- **案件总数**：128 起\n- **受害人数**：96\n\n"
          "正文一段。\n\n| 区县 | 案件数 |\n|---|---|\n| 西湖 | 12 |\n| 余杭 | 9 |\n")
    try:
        data = await export_async(md, "png", title="长图样本")
    finally:
        await close_browser()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    assert width == int(LONG_IMAGE_WIDTH * LONG_IMAGE_SCALE)
    assert height > 600                       # 纯白空页不会有这个高度
    assert len(data) > 5000                   # 900×480 的纯白 PNG 约 3~4KB


# ═══════════════════════════════════════════════════════════
#  🆕 PDF 走浏览器（2026-11-07）—— 有 chromium 走浏览器，没有回落 Story
# ═══════════════════════════════════════════════════════════

async def test_pdf_without_a_browser_falls_back_to_story(monkeypatch):
    """🔴 回落必须按**部署能力**判，⛔ 不是"浏览器那条失败了再试一次"。

    这里把 `_browser_ok` 钉成假：PDF 仍然要出得来（Story 那条老路还在），
    而浏览器那条**一次都不许被调用**（真调了就会抛 —— 没浏览器时它是 500）。
    """
    from octoever.utils import doc_export

    def _boom(*_a, **_k):
        raise AssertionError("没有浏览器时不许走 _write_pdf_browser")

    monkeypatch.setattr(doc_export, "_browser_ok", lambda: False)
    monkeypatch.setattr(doc_export, "_write_pdf_browser", _boom)
    data = await doc_export.export_async("# 标题\n\n正文一段。\n", "pdf", title="回落样本")
    assert data[:5] == b"%PDF-"
    assert len(data) > 500


@pytest.mark.skipif(not _chromium_ready(), reason="本机没有 chromium（浏览器打印要真浏览器）")
async def test_pdf_gets_real_page_numbers_from_the_browser():
    """浏览器那条路必须真的出页脚页号（Story 那条**没有**页号）。

    断言只看"页号那句话在不在"+"有几页"，⛔ 不比字体/边距 —— 那每个平台都不同。
    """
    pymupdf = pytest.importorskip("pymupdf")

    from octoever.utils.doc_export import export_async
    from octoever.utils.mermaid_render import close as close_browser

    md = "# 浏览器 PDF 样本\n\n## 第一章\n\n正文一段。\n\n" + ("段落。\n\n" * 60)
    try:
        data = await export_async(md, "pdf", title="浏览器 PDF 样本")
    finally:
        await close_browser()
    assert data[:5] == b"%PDF-"
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        assert doc.page_count >= 2          # 够长的正文 ⇒ 至少两页
        text = "".join(p.get_text() for p in doc)
        assert "第 1 页" in text and "共" in text
    finally:
        doc.close()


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
    """🔴 表格是**绝对定位**的，与占位符文字同页会重叠 ⇒ 必须独占一页。"""
    pptx = pytest.importorskip("pptx")
    from pptx.util import Emu

    from octoever.utils.doc_export import export

    prs = pptx.Presentation(__import__("io").BytesIO(export(MD, "pptx")))
    assert len(prs.slides) == 2                     # 正文一页 + 表格一页
    assert prs.slides[0].shapes.title.text == "季度数据报告"
    titles = [s.shapes.title.text for s in prs.slides]
    assert titles == ["季度数据报告", "季度数据报告"]
    tables = [sh for sh in prs.slides[1].shapes if getattr(sh, "has_table", False)]
    assert len(tables) == 1
    assert tables[0].width > Emu(0)
    body = prs.slides[0].placeholders[1].text_frame.text
    assert "整体平稳" in body and "**" not in body


def test_pptx_h1_starts_a_new_page_and_cover_holds_the_preamble():
    pytest.importorskip("pptx")
    from octoever.utils.doc_export import export

    prs = __import__("pptx").Presentation(__import__("io").BytesIO(
        export("开场白。\n\n# 第一章\n\n甲。\n\n# 第二章\n\n乙。", "pptx")))
    titles = [s.shapes.title.text for s in prs.slides]
    assert titles == ["开场白。", "第一章", "第二章"]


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
]

"""`utils/xlsx_patch.py` —— 单元格级就地写回。

这一层的价值全在"**其余部分一个字节都不动**"上：只要有一处变成整本重存，
图表 / 图片 / 条件格式就没了，而界面上写着"已保存"。
⇒ 除了"写进去的值对不对"，每条用例都尽量带一条"别处没变"的断言。
"""

from __future__ import annotations

import io
import zipfile

import pytest
from openpyxl import Workbook, load_workbook

from octoever.utils.xlsx_patch import XlsxPatchError, patch_cell, read_cell

# ── 夹具 ─────────────────────────────────────────────────────────────────

_CT = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
    "</Types>"
)
_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
    "</Relationships>"
)


def _mini(*, sheets=None, sst=None, extra=None) -> bytes:
    """手搭一个**用共享字符串**的最小工作簿（openpyxl 只会写行内字符串）。

    `sheets` = `[(名字, sheet 文件名, sheetData 内部 XML), …]`；
    `extra`  = 额外条目 `{路径: 文本}`（用来塞 chart / calcChain 这类"别处"）。
    """
    sheets = sheets or [(
        "S1", "worksheets/sheet1.xml",
        '<row r="1"><c r="A1"><v>0</v></c></row>',
    )]
    wb_sheets = "".join(
        f'<sheet name="{n}" sheetId="{i + 1}" r:id="rId{i + 1}"/>'
        for i, (n, _f, _x) in enumerate(sheets))
    wb = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{wb_sheets}</sheets></workbook>"
    )
    rel = "".join(
        f'<Relationship Id="rId{i + 1}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        f'Target="{f}"/>'
        for i, (_n, f, _x) in enumerate(sheets))
    if sst is not None:
        rel += ('<Relationship Id="rIdSst" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" '
                'Target="sharedStrings.xml"/>')
    wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               f"{rel}</Relationships>")

    ct = _CT
    if sst is not None:
        ct = ct.replace("</Types>",
                        '<Override PartName="/xl/sharedStrings.xml" '
                        'ContentType="application/vnd.openxmlformats-officedocument.'
                        'spreadsheetml.sharedStrings+xml"/></Types>')
    parts = {
        "[Content_Types].xml": ct,
        "_rels/.rels": _RELS,
        "xl/workbook.xml": wb,
        "xl/_rels/workbook.xml.rels": wb_rels,
    }
    for _n, f, inner in sheets:
        parts["xl/" + f] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"<sheetData>{inner}</sheetData></worksheet>")
    if sst is not None:
        parts["xl/sharedStrings.xml"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            f'count="1" uniqueCount="1"><si><t>{sst}</t></si></sst>')
    parts.update(extra or {})

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return buf.getvalue()


def _part(raw: bytes, name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return z.read(name)


def _xlsx_with_chart() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "数据"
    ws["A1"], ws["B1"] = "名字", "数量"
    ws["A2"], ws["B2"] = "甲", 10
    ws["A3"], ws["B3"] = "乙", 20
    from openpyxl.chart import BarChart, Reference
    ch = BarChart()
    ch.add_data(Reference(ws, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    ws.add_chart(ch, "D2")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ── 值的编码 ─────────────────────────────────────────────────────────────

def test_number_is_written_as_a_plain_value():
    raw = _mini()
    new = patch_cell(raw, "S1", "B2", "42")
    assert read_cell(new, "S1", "B2") == "42"
    assert load_workbook(io.BytesIO(new))["S1"]["B2"].value == 42


def test_leading_zero_stays_text():
    """`0012` 是**编号**不是十二 —— 存成数字之后前导零永远回不来。"""
    raw = _mini(sst="旧值")
    new = patch_cell(raw, "S1", "B2", "0012")
    assert load_workbook(io.BytesIO(new))["S1"]["B2"].value == "0012"


def test_string_goes_through_shared_strings_when_they_exist():
    raw = _mini(sst="旧值")
    new = patch_cell(raw, "S1", "B2", "新的")
    assert load_workbook(io.BytesIO(new))["S1"]["B2"].value == "新的"
    sst = _part(new, "xl/sharedStrings.xml").decode()
    assert "新的" in sst
    # 🔴 两个计数都要跟着走：`uniqueCount` 少了 Excel 会提示"内容有问题"，
    # 而 openpyxl 读回来照样是对的 ⇒ 只有这条断言抓得住。
    assert 'count="2"' in sst and 'uniqueCount="2"' in sst


def test_string_falls_back_to_inline_when_there_is_no_shared_strings():
    """openpyxl 写出来的工作簿**没有** `sharedStrings.xml`（它用行内字符串）。
    这时候⛔ 不新造一个 part —— 新造要同时改 Content_Types 与关系表，为写一个格子不值。
    """
    raw = _xlsx_with_chart()
    new = patch_cell(raw, "数据", "C3", "行内")
    assert load_workbook(io.BytesIO(new))["数据"]["C3"].value == "行内"
    assert "xl/sharedStrings.xml" not in zipfile.ZipFile(io.BytesIO(new)).namelist()


def test_empty_value_deletes_the_cell():
    raw = _mini()
    new = patch_cell(raw, "S1", "A1", "")
    assert read_cell(new, "S1", "A1") is None
    # 幂等：再清一次不炸、也不多长出一个节点
    assert read_cell(patch_cell(new, "S1", "A1", ""), "S1", "A1") is None


def test_empty_value_never_writes_a_zero():
    """留一个空 `<v>` 有的读法会当成 0 —— 而用户的本意是"这格清空"。"""
    raw = _mini()
    new = patch_cell(raw, "S1", "A1", "")
    assert load_workbook(io.BytesIO(new))["S1"]["A1"].value is None


# ── 节点增删的位置 ───────────────────────────────────────────────────────

def test_new_cell_is_inserted_in_column_order():
    raw = _mini(sheets=[("S1", "worksheets/sheet1.xml",
                         '<row r="1"><c r="A1"><v>1</v></c><c r="C1"><v>3</v></c></row>')])
    new = patch_cell(raw, "S1", "B1", "2")
    xml = _part(new, "xl/worksheets/sheet1.xml").decode()
    assert xml.index('r="A1"') < xml.index('r="B1"') < xml.index('r="C1"')
    assert read_cell(new, "S1", "B1") == "2"


def test_new_row_is_inserted_in_row_order():
    raw = _mini(sheets=[("S1", "worksheets/sheet1.xml",
                         '<row r="1"><c r="A1"><v>1</v></c></row>'
                         '<row r="3"><c r="A3"><v>3</v></c></row>')])
    new = patch_cell(raw, "S1", "A2", "2")
    xml = _part(new, "xl/worksheets/sheet1.xml").decode()
    assert xml.index('r="1"') < xml.index('r="2"') < xml.index('r="3"')


def test_empty_sheet_data_still_accepts_a_cell():
    raw = _mini(sheets=[("S1", "worksheets/sheet1.xml", "")])
    new = patch_cell(raw, "S1", "A1", "第一格")
    assert load_workbook(io.BytesIO(new))["S1"]["A1"].value == "第一格"


def test_style_and_number_format_survive():
    """日期 / 千分位 / 货币都挂在 `s` 上：丢了就是"数还在、变成一串裸数字"。"""
    wb = Workbook()
    ws = wb.active
    ws["A1"] = 1234.5
    ws["A1"].number_format = "#,##0.00"
    buf = io.BytesIO()
    wb.save(buf)
    raw = buf.getvalue()

    new = patch_cell(raw, ws.title, "A1", "6789.5")
    cell = load_workbook(io.BytesIO(new))[ws.title]["A1"]
    assert float(cell.value) == 6789.5
    assert cell.number_format == "#,##0.00"


# ── 公式与 calcChain ─────────────────────────────────────────────────────

def test_formula_cell_becomes_a_plain_value_and_calc_chain_is_dropped():
    raw = _mini(
        sheets=[("S1", "worksheets/sheet1.xml",
                 '<row r="1"><c r="A1" t="s"><v>0</v></c></row>'
                 '<row r="2"><c r="A2"><f>A1</f><v>5</v></c></row>')],
        sst="旧值",
        extra={"xl/calcChain.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<calcChain xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<c r="A2" i="1"/></calcChain>')})
    new = patch_cell(raw, "S1", "A2", "7")
    xml = _part(new, "xl/worksheets/sheet1.xml").decode()
    assert "<f" not in xml, "公式必须一起删 —— 留着 Excel 会按老公式重算回旧值"
    assert load_workbook(io.BytesIO(new))["S1"]["A2"].value == 7
    z = zipfile.ZipFile(io.BytesIO(new))
    assert "xl/calcChain.xml" not in z.namelist()
    # 只删 part 不删关系 ⇒ Excel 打开时提示"需要修复"
    assert "calcChain" not in z.read("xl/_rels/workbook.xml.rels").decode()


def test_calc_chain_survives_when_no_formula_was_touched():
    raw = _mini(
        sheets=[("S1", "worksheets/sheet1.xml",
                 '<row r="1"><c r="A1"><f>1+1</f><v>2</v></c></row>')],
        sst="旧值",
        extra={"xl/calcChain.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<calcChain xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<c r="A1" i="1"/></calcChain>')})
    new = patch_cell(raw, "S1", "B9", "无关的一格")
    assert "xl/calcChain.xml" in zipfile.ZipFile(io.BytesIO(new)).namelist()


# ── 其余部分逐字节不动 ───────────────────────────────────────────────────

def test_other_parts_and_sheets_are_byte_identical():
    raw = _xlsx_with_chart()
    new = patch_cell(raw, "数据", "B2", "99")
    with zipfile.ZipFile(io.BytesIO(raw)) as a, zipfile.ZipFile(io.BytesIO(new)) as b:
        assert set(a.namelist()) == set(b.namelist())
        for name in a.namelist():
            if name == "xl/worksheets/sheet1.xml":
                continue  # 只该有这一个条目变
            assert a.read(name) == b.read(name), f"{name} 被改动了"


def test_chart_survives_an_edit():
    raw = _xlsx_with_chart()
    new = patch_cell(raw, "数据", "B2", "99")
    wb = load_workbook(io.BytesIO(new))
    assert len(wb["数据"]._charts) == 1
    assert wb["数据"]["B2"].value == 99


def test_sheet_is_found_by_name_not_by_file_order():
    """`sheet3.xml` 可能是第一张表 —— 按顺序猜会改到**另一张**上，而用户看到的
    只是"改错了地方"。这里 s1 指向 data.xml、s2 指向 other.xml，且顺序反着写。"""
    raw = _mini(sheets=[
        ("乙", "worksheets/other.xml", '<row r="1"><c r="A1"><v>2</v></c></row>'),
        ("甲", "worksheets/data.xml", '<row r="1"><c r="A1"><v>1</v></c></row>'),
    ])
    new = patch_cell(raw, "甲", "A1", "111")
    assert read_cell(new, "甲", "A1") == "111"
    assert read_cell(new, "乙", "A1") == "2"


# ── 拒绝的形状 ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("ref", ["", "B", "12", "A0", "A1:B2", "ZZZZ1", " a1x"])
def test_bad_ref_is_rejected(ref):
    with pytest.raises(XlsxPatchError):
        patch_cell(_mini(), "S1", ref, "x")


def test_unknown_sheet_is_rejected():
    with pytest.raises(XlsxPatchError):
        patch_cell(_mini(), "没有这张表", "A1", "x")


def test_non_zip_is_rejected():
    with pytest.raises(XlsxPatchError):
        patch_cell(b"not a workbook at all", "S1", "A1", "x")


def test_zip_without_workbook_is_rejected():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(XlsxPatchError):
        patch_cell(buf.getvalue(), "S1", "A1", "x")

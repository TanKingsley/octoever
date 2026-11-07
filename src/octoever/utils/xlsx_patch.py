"""xlsx 的**单元格级就地写回**：只补丁 `xl/worksheets/sheetN.xml`（必要时 + `sharedStrings`）。

## 🔴🔴 为什么不用 openpyxl 读进来再存回去

本仓 `utils/doc_parser._parse_xlsx` 用 openpyxl 只**读**，这是对的；但写是另一回事：
`load_workbook()` → `save()` 会把**整本** XML 重新序列化一遍。图表、图片、切片器的
锚点与绘图关系、条件格式里 openpyxl 没建模的部分、VBA、外部链接……统统按 openpyxl
自己的理解重画一遍 —— 而"没建模"的那部分通常是**丢掉**，不是报错。
用户的原话是"直接改"：改一格，其余一个字节都不该动。

⇒ 这里的做法只碰两处：
1. 目标工作表那一个 `<c>` 节点（必要时补一行 / 补 `<sheetData>`）；
2. 需要写新字符串时，`sharedStrings.xml` 末尾追加一条并更新两个计数。
其余 zip 条目**逐字节照抄**（连 `ZipInfo` 的压缩方式与时间戳都保留）。

## 值的编码

| 入参 | 写进 XML 的形状 | 说明 |
|---|---|---|
| 空串 | **删掉那个 `<c>`** | "清空格子"在 xlsx 里就是"没有这个节点"；留一个空 `<v>` 有时会被当成 0 |
| 纯数字（`-?\d+(\.\d+)?`） | `<c r=".."><v>123</v></c>` | ⚠️ 前导零（`0012`）**当字符串**：那是编号，不是十二 |
| 其他 | `t="s"` + sharedStrings 追加；没有 sst 时用 `t="inlineStr"` | |

🔴 **样式（`s=`）原样保留**：日期、千分位、货币格式都挂在 `s` 上，丢了就是"数字还在、
变成一串裸数字"。旧节点上没有 `s` 就不写。

🔴 **公式格改成值格时**：`<f>` 必须一起删（不然 Excel 打开会按老公式重算，用户看到
的还是旧值）。同时 `calcChain.xml` 里可能还留着一份指向它的条目 ⇒ 一并丢掉那个 part
（Excel 打开时会自己重建）—— 留着它的症状是"打开时提示需要修复"。

## 这个模块**不做**的事

- 不校验业务语义（`sheet` / `ref` 的合法性只到"能不能定位"）；
- 不重算 `.parsed.txt`（那是 `AgentAttachments.replace_cell` 的事：先落盘、再重解析、
  再落表，失败回滚）；
- 不处理 `.xls`（OLE2，不是 zip，结构级写回是另一个物种 ⇒ 由调用方按后缀拒）。
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from xml.sax.saxutils import escape

logger = logging.getLogger(__name__)

WB_PATH = "xl/workbook.xml"
WB_RELS = "xl/_rels/workbook.xml.rels"
SST_PATH = "xl/sharedStrings.xml"
CALC_PATH = "xl/calcChain.xml"
CT_PATH = "[Content_Types].xml"

ZIP_MAGIC = b"PK\x03\x04"

#: Excel 对**单个单元格**文本的硬上限。超了不是"存得下但显示不全"：Excel 打开时
#: 会提示"内容有问题，是否修复"—— 那个对话框会把用户吓回去，而且修复结果未定义。
MAX_CELL_CHARS = 32767

#: `<c>` / `<row>` / `<sheetData>` 都可能带命名空间前缀（Excel 本体用默认 ns，
#: 但别的写入器会写成 `x:c`）。前置一段可选的 `前缀:` 就不会"看着像没有"。
_PFX = r"(?:[A-Za-z_][\w.-]*:)?"

_REF_RE = re.compile(r"^([A-Z]{1,3})([1-9][0-9]{0,6})$")
_NUM_RE = re.compile(r"-?\d{1,18}(?:\.\d{1,12})?")


class XlsxPatchError(ValueError):
    """这份工作簿**改不了**（⇒ 调用方回 400，⛔ 不是 500）。

    与"读不到 / 写不进"分开：那是一份工作簿内容的问题，重试一万次也一样，
    而 500 会让用户以为是服务端抖了。
    """


# ── 小工具 ────────────────────────────────────────────────────────────────

def _attr(tag: str, name: str) -> str | None:
    """从一段标签原文里取属性。⚠️ `name` 前面必须没有 `:` 或单词字符 ——
    否则 `r:id` 会被 `id` 抢走、`sheetId` 会被 `id` 抢走。"""
    m = re.search(r'(?<![:\w])' + re.escape(name) + r'\s*=\s*"([^"]*)"', tag)
    return m.group(1) if m else None


def parse_ref(ref: str) -> tuple[int, int]:
    """`"B12"` → `(12, 2)`（行, 列）。非法 ⇒ `XlsxPatchError`。"""
    m = _REF_RE.match(str(ref or "").strip().upper())
    if not m:
        raise XlsxPatchError(f"单元格坐标不合法：{ref!r}（要写成 B12 这样）")
    col = 0
    for ch in m.group(1):
        col = col * 26 + (ord(ch) - 64)
    return int(m.group(2)), col


def col_letters(col: int) -> str:
    out = ""
    while col > 0:
        col, rem = divmod(col - 1, 26)
        out = chr(65 + rem) + out
    return out


def _looks_numeric(s: str) -> bool:
    if not _NUM_RE.fullmatch(s):
        return False
    # 🔴 前导零当**字符串**：`0012` / `007` 是编号（工号、批次号），存成数字就变成了 12 / 7，
    # 而且再取出来显示时前导零永远回不来。
    body = s[1:] if s.startswith("-") else s
    if body.startswith("0") and len(body) > 1 and body[1] != ".":
        return False
    return True


# ── 工作簿结构（只读）────────────────────────────────────────────────────

def _sheet_part(zf: zipfile.ZipFile, sheet: str) -> str:
    """工作表名 → `xl/worksheets/sheetN.xml`（走 workbook.xml + 它的 rels）。

    ⚠️ 工作表的**顺序**与文件名**不对应**（`sheet3.xml` 可能是第一张表），
    按顺序猜会改到另一张表上 —— 而用户看到的是"改错了地方"，没有任何报错。
    """
    try:
        wb = zf.read(WB_PATH).decode("utf-8", "replace")
        rels = zf.read(WB_RELS).decode("utf-8", "replace")
    except KeyError as e:
        raise XlsxPatchError("不是标准工作簿（缺 workbook.xml 或它的关系表）") from e

    rid = None
    for tag in re.findall(r"<" + _PFX + r"sheet\b[^>]*>", wb):
        if _attr(tag, "name") == sheet:
            rid = _attr(tag, "r:id")
            break
    if rid is None:
        raise XlsxPatchError(f"没有这张工作表：{sheet!r}")

    target = None
    for tag in re.findall(r"<" + _PFX + r"Relationship\b[^>]*>", rels):
        if _attr(tag, "Id") == rid:
            target = _attr(tag, "Target")
            break
    if not target:
        raise XlsxPatchError(f"工作表 {sheet!r} 没有对应的文件（关系表里找不到 {rid}）")

    if target.startswith("/"):
        return target.lstrip("/")
    return "xl/" + target.lstrip("./") if not target.startswith("xl/") else target


# ── 单元格节点 ────────────────────────────────────────────────────────────

def _cell_re(ref: str) -> re.Pattern:
    return re.compile(
        r"<" + _PFX + r'c\s+r="' + re.escape(ref) + r'"(?:\s[^>]*)?(?:/>|>.*?</' + _PFX + r"c>)",
        re.S)


def _row_re(row: int) -> re.Pattern:
    return re.compile(
        r"<" + _PFX + r'row\s+r="' + str(row) + r'"(?:\s[^>]*)?(?:/>|>.*?</' + _PFX + r"row>)",
        re.S)


def _cell_xml(ref: str, style: str | None, inner: str, *, string: bool,
              inline: str | None = None) -> str:
    s = f' s="{style}"' if style else ""
    if string:
        if inline is not None:
            return (f'<c r="{ref}"{s} t="inlineStr"><is><t xml:space="preserve">'
                    f"{escape(inline)}</t></is></c>")
        return f'<c r="{ref}"{s} t="s"><v>{inner}</v></c>'
    return f'<c r="{ref}"{s}><v>{inner}</v></c>'


def _insert_cell_in_row(row_xml: str, ref: str, cell_xml: str) -> str:
    """把 `<c>` 插进已有的 `<row>` 里，**按列排序**（Excel 容忍乱序，但排序后
    兄弟节点的顺序才和"人看到的样子"一致，diff 也好读）。"""
    row, col = parse_ref(ref)
    open_end = row_xml.find(">")
    if row_xml[:open_end + 1].rstrip().endswith("/>"):
        # `<row r="3"/>` —— 自闭合，补成容器
        head = row_xml[:open_end - 1].rstrip()
        return f"{head}>{cell_xml}</row>"

    body_start = open_end + 1
    body_end = row_xml.rfind("</")
    body = row_xml[body_start:body_end]
    pos = len(body)
    for m in re.finditer(r"<" + _PFX + r'c\s+r="([A-Z]{1,3})[0-9]+"', body):
        if _col_of(m.group(1)) > col:
            pos = m.start()
            break
    return row_xml[:body_start] + body[:pos] + cell_xml + body[pos:] + row_xml[body_end:]


def _col_of(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n


def _put_cell(sheet_xml: str, ref: str, cell_xml: str, *, remove: bool) -> str:
    m = _cell_re(ref).search(sheet_xml)
    if m:
        if remove:
            return sheet_xml[:m.start()] + sheet_xml[m.end():]
        return sheet_xml[:m.start()] + cell_xml + sheet_xml[m.end():]
    if remove:
        return sheet_xml  # 本来就没有这个格子 ⇒ 清空是幂等的

    row = parse_ref(ref)[0]
    rm = _row_re(row).search(sheet_xml)
    if rm:
        new_row = _insert_cell_in_row(rm.group(0), ref, cell_xml)
        return sheet_xml[:rm.start()] + new_row + sheet_xml[rm.end():]
    return _insert_row(sheet_xml, row, cell_xml)


def _insert_row(sheet_xml: str, row: int, cell_xml: str) -> str:
    new_row = f'<row r="{row}">{cell_xml}</row>'
    sd = re.search(r"<" + _PFX + r"sheetData\b[^>]*(?:/>|>)", sheet_xml)
    if not sd:
        raise XlsxPatchError("这张工作表里没有 sheetData（不是标准的工作表）")
    tag = sd.group(0)
    if tag.rstrip().endswith("/>"):
        head = tag.rstrip()[:-2].rstrip()
        return (sheet_xml[:sd.start()] + f"{head}>{new_row}</sheetData>"
                + sheet_xml[sd.end():])

    body_start = sd.end()
    body_end = re.search(r"</" + _PFX + r"sheetData>", sheet_xml).start()
    body = sheet_xml[body_start:body_end]
    pos = len(body)
    for m in re.finditer(r"<" + _PFX + r'row\s+r="([0-9]+)"', body):
        if int(m.group(1)) > row:
            pos = m.start()
            break
    return sheet_xml[:body_start] + body[:pos] + new_row + body[pos:] + sheet_xml[body_end:]


# ── 共享字符串 ────────────────────────────────────────────────────────────

def _append_shared_string(sst: str, value: str) -> tuple[str, int]:
    """往 `sharedStrings.xml` 末尾追加一条，返回新文件内容与**下标**。

    ⚠️ 不做去重：去重要把每一条 `<si>` 的纯文本都扫一遍，大表上比省下的那几个
    字节贵得多；Excel 下次保存时会自己合并。
    """
    idx = len(re.findall(r"<" + _PFX + r"si(?=[\s>/])", sst))
    si = f'<si><t xml:space="preserve">{escape(value)}</t></si>'
    m = re.search(r"</" + _PFX + r"sst>", sst)
    if not m:
        raise XlsxPatchError("sharedStrings.xml 结构异常（找不到 </sst>）")
    sst = sst[:m.start()] + si + sst[m.start():]
    # `count` = 被引用的总次数、`uniqueCount` = 去重后的条数。两个都 +1。
    # ⚠️ 缺这两个属性是合法的（有些写入器不写）；没有就不补 —— 凭空造一个数
    # 反而可能和实际对不上。
    for name in ("count", "uniqueCount"):
        head = re.search(r"<" + _PFX + r"sst\b[^>]*>", sst)
        if not head:
            break
        tag = head.group(0)
        a = re.search(r'(?<![:\w])' + name + r'\s*=\s*"(\d+)"', tag)
        if not a:
            continue
        tag2 = tag[:a.start(1)] + str(int(a.group(1)) + 1) + tag[a.end(1):]
        sst = sst[:head.start()] + tag2 + sst[head.end():]
    return sst, idx


# ── 主入口 ────────────────────────────────────────────────────────────────

def patch_cell(raw: bytes, sheet: str, ref: str, value: str) -> bytes:
    """把 `sheet!ref` 的值改成 `value`，返回**新的整份 xlsx 字节**。

    ⛔ 不原地改 `raw`；调用方拿返回值落盘。
    抛 `XlsxPatchError` = 这份文件改不了（400）；其余异常都是真故障（500）。
    """
    try:
        return _patch_cell(raw, sheet, ref, value)
    except zipfile.BadZipFile as e:
        # 魔数对得上、中央目录却是坏的（截断传输 / 磁盘写坏）。
        # 🔴 这也是"这份文件改不了"，⛔ 不能漏成 500 —— 用户会以为服务端抖了，
        # 反复重试同一份坏文件，而它一次都不会成功。
        raise XlsxPatchError("工作簿打不开（zip 结构损坏）") from e


def _patch_cell(raw: bytes, sheet: str, ref: str, value: str) -> bytes:
    if not raw.startswith(ZIP_MAGIC):
        raise XlsxPatchError("这不是一个 xlsx 文件（不是 zip）")
    ref = str(ref or "").strip().upper()
    parse_ref(ref)  # 形状闸：非法坐标在这里就抛，⛔ 别等到正则拼进 XML
    sheet = str(sheet or "")
    value = "" if value is None else str(value)

    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        names = set(zf.namelist())
        if WB_PATH not in names:
            raise XlsxPatchError("不是标准工作簿（缺 xl/workbook.xml）")
        part = _sheet_part(zf, sheet)
        if part not in names:
            raise XlsxPatchError(f"工作表 {sheet!r} 的文件不存在：{part}")

        sheet_xml = zf.read(part).decode("utf-8")
        old = _cell_re(ref).search(sheet_xml)
        old_xml = old.group(0) if old else ""
        style_m = re.search(r'(?<![:\w])s="(\d+)"', old_xml)
        style = style_m.group(1) if style_m else None
        had_formula = "<f" in old_xml

        sst_xml: str | None = None
        if not value:
            new_sheet = _put_cell(sheet_xml, ref, "", remove=True)
        elif _looks_numeric(value):
            new_sheet = _put_cell(sheet_xml, ref, _cell_xml(ref, style, value, string=False),
                                  remove=False)
        elif SST_PATH in names:
            sst_xml = zf.read(SST_PATH).decode("utf-8")
            sst_xml, idx = _append_shared_string(sst_xml, value)
            new_sheet = _put_cell(sheet_xml, ref,
                                  _cell_xml(ref, style, str(idx), string=True), remove=False)
        else:
            # 没有共享字符串表的写入器（openpyxl 就是这一类）⇒ 行内字符串，
            # 效果一样且**不用新造一个 part**（新造 part 要同时改 Content_Types
            # 与 workbook 的关系表，动三处就为写一个格子，不值）。
            new_sheet = _put_cell(sheet_xml, ref,
                                  _cell_xml(ref, style, "", string=True, inline=value),
                                  remove=False)

        drop_calc = had_formula and CALC_PATH in names
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zf.infolist():
                if drop_calc and item.filename == CALC_PATH:
                    continue
                data = zf.read(item.filename)
                if item.filename == part:
                    data = new_sheet.encode("utf-8")
                elif sst_xml is not None and item.filename == SST_PATH:
                    data = sst_xml.encode("utf-8")
                elif drop_calc and item.filename == WB_RELS:
                    data = re.sub(rb"<" + _PFX.encode() + rb"Relationship\b[^>]*calcChain[^>]*/>",
                                  b"", data)
                elif drop_calc and item.filename == CT_PATH:
                    data = re.sub(rb'<Override\b[^>]*PartName="/xl/calcChain.xml"[^>]*/>',
                                  b"", data)
                zout.writestr(item, data)
    return out.getvalue()


def read_cell(raw: bytes, sheet: str, ref: str) -> str | None:
    """调试 / 用例用的最小读取：只认 `<v>` 与 `<is><t>`，⛔ 不解引用 sharedStrings。

    ⚠️ 它**不是**产品路径（产品路径是前端 SheetJS）—— 存在的理由只有一个：
    用例要能断言"写进去的那一格到底是什么形状"，而不必把 openpyxl 拉进来。
    """
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        part = _sheet_part(zf, sheet)
        xml = zf.read(part).decode("utf-8")
        m = _cell_re(ref).search(xml)
        if not m:
            return None
        cell = m.group(0)
        if 't="s"' in cell or 't="inlineStr"' in cell:
            t = re.search(r"<" + _PFX + r"t\b[^>]*>(.*?)</" + _PFX + r"t>", cell, re.S)
            return t.group(1) if t else ""
        v = re.search(r"<" + _PFX + r"v>(.*?)</" + _PFX + r"v>", cell, re.S)
        return v.group(1) if v else ""

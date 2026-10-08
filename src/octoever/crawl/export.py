"""爬虫导出 —— 任务结果（落库表 / 留存快照转 CSV/XLSX）+ 站点入口链接清单转 CSV。

- 与 routes_query._csv_cell_safe 同款 Excel 公式注入防护（=+-@ 及制表/回车开头加单引号）；
- UTF-8 BOM 保证 Excel 打开不乱码（导出端点 / 文件产物统一 encode utf-8-sig）；
- 上限 max_rows（默认 10000），防大表一次性拉爆内存；
- **单元格守卫**（_cell_text / _clamp_cell）：控制字符剥离 + 超 32767 字截断标记，见下；
- **超长自动外置**（build_rows_export）：命中超限单元格 → 改出 zip（表格 + content/*.txt），
  表格格式装不下抓来的长正文，这是「下载下来内部数据格式错乱」的根治点。

快照行生成（snapshot_row_csv/xlsx）：mode=none/file 的 run 不留业务表，产出行在
crawl_versions.data（留存快照），文件产物 / 跑后导出都从这些 dict 行直接构建。
入口链接清单（url_rows_csv）：数据源档案「入口链接」的归档 / 盘点导出，列固定全字段。
"""

from __future__ import annotations

import json
import logging
import re
import zipfile
from collections.abc import Callable
from io import BytesIO

logger = logging.getLogger(__name__)

# 附件原件列名（落库列 / 快照键 / 导出列三者同名，承重：合并快照会剥掉 `_attach` 内部键，
# 落库表路径也看不到它，故两条导出路径**只能**靠这一列定位磁盘原件）。值 = 定位符（相对
# attach_root），不是包内路径 —— 包内路径只在导出时按行序现算（见 build_rows_export）。
ATTACH_COL = "附件文件"

# 附件定位符 → (原文件名, 原件字节) | None（None = 已被 TTL 清理 / 越界 / 读失败）。
# 由调用方注入（persist 的 file 分支 / 导出端点），export.py 自己不碰磁盘。
AttachResolver = Callable[[str], "tuple[str, bytes] | None"]

# ── 单元格守卫 ─────────────────────────────────────────────────────────────
# Excel / WPS 单元格硬上限 32767 字符。超限的表格不是"显示不全"而是**打开即串行**：超出的
# 部分被挤到后续行、整表列错位（CSV 文件本身仍是合法 RFC4180，Python csv 回读也完全正确
# —— 乱的是 Excel 侧）；openpyxl 则是另一种坏法：不报错、**静默截断**到 32767。
# 所以「表格装不下长正文」是格式本身的限制，换 csv/xlsx 都躲不掉，只能把长正文挪出表格。
CELL_LIMIT = 32767
# 外置进 zip 时，表格里给超长格保留的摘要长度
SUMMARY_CHARS = 500
# C0 控制字符 + DEL（保留 \t \n \r）：openpyxl 写入抛 IllegalCharacterError 致整个 xlsx
# 导出失败（抓取正文常带 \x00 \x0b \x1f），CSV 打开也易错行 —— 一切出口统一剥离。
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _cell_text(value) -> str:
    """单元格 → 文本：None → ''、其余 str()，并剥掉控制字符（保留 \\t \\n \\r）。"""
    s = "" if value is None else str(value)
    return _CTRL_RE.sub("", s) if s else s


def _clamp_cell(s: str) -> str:
    """超 32767 → 截断并标注原始长度。宁可显式截断，也不让 Excel 挤串行 / openpyxl 静默丢。

    build_rows_export 命中超限时会把完整正文外置，这里截的只是表格里的那一格。
    """
    if len(s) <= CELL_LIMIT:
        return s
    tail = f"\n…[已截断，原始 {len(s)} 字]"
    return s[: CELL_LIMIT - len(tail)] + tail


def _out(v):
    """行导出前的统一值处理：content/text 密文（`oc1:` 前缀）→ 明文给读者；明文/数值/日期原样直通。

    content_crypt（v0.41）落库时正文压密，导出是「人类读出口」须还原；legacy 明文行 /
    混合来源（extraction 旁路明文）非前缀直通——统一前缀判定，无需源配置列集。
    """
    if isinstance(v, str):
        from .content_crypt import PREFIX, decrypt_text  # lazy：仅遇密文格才引模块，保持本模块 import 轻量

        if v.startswith(PREFIX):
            return decrypt_text(v)
    return v


def _csv_cell_safe(value) -> str:
    """单元格统一入口：剥控制字符 + 超长截断标记 + Excel 公式注入防护。

    所有出口（CSV/XLSX、下载/文件产物）都经这里，故表格格子的两条硬约束只在此实现一次。
    """
    s = _clamp_cell(_cell_text(value))
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def _csv_escape(value) -> str:
    return '"' + _csv_cell_safe(value).replace('"', '""') + '"'


def _sheet_cell(value):
    """openpyxl 单元格值钳制：非标量（dict/list）JSON 化，防写入时报错。"""
    if isinstance(value, (dict, list)):
        try:
            return json.dumps(value, ensure_ascii=False)
        except Exception:
            return str(value)
    return value


def _row_cols(rows: list[dict]) -> list[str]:
    """快照行列集：复用 versioning.snapshot_columns（跳过 `_` 前缀内部键与 id），顺序稳定。"""
    from .versioning import snapshot_columns

    return snapshot_columns(rows)


def run_rows_csv(engine, table_name: str, max_rows: int = 10000) -> str | None:
    """落库表 → CSV 字符串（含 BOM）。表不存在 → None。

    engine 由调用方经 `get_connector(tenant_id, datasource_id)` 取到，
    落库表即 crawl_runs.target_table 指向的业务表。
    """
    import sqlalchemy as sa

    inspector = sa.inspect(engine)
    if table_name not in inspector.get_table_names():
        return None
    table = sa.Table(table_name, sa.MetaData(), autoload_with=engine)
    cols = [c.name for c in table.columns]
    limit = max(1, int(max_rows or 10000))
    lines = [",".join(_csv_escape(c) for c in cols)]
    with engine.connect() as conn:
        for row in conn.execute(sa.select(table).limit(limit)).mappings():
            lines.append(",".join(_csv_escape(_out(row[c])) for c in cols))
    return "\n".join(lines)


def table_rows(engine, table_name: str, max_rows: int = 10000) -> list[dict] | None:
    """落库表 → 行 dict 列表（供 xlsx 等非 CSV 导出）。表不存在 → None。"""
    import sqlalchemy as sa

    inspector = sa.inspect(engine)
    if table_name not in inspector.get_table_names():
        return None
    table = sa.Table(table_name, sa.MetaData(), autoload_with=engine)
    limit = max(1, int(max_rows or 10000))
    out: list[dict] = []
    with engine.connect() as conn:
        for row in conn.execute(sa.select(table).limit(limit)).mappings():
            out.append({k: _out(v) for k, v in row.items()})
    return out


def snapshot_row_csv(rows: list[dict]) -> bytes:
    """留存快照行 → CSV bytes（UTF-8 BOM，Excel 直开不乱码）。"""
    cols = _row_cols(rows)
    lines = [",".join(_csv_escape(c) for c in cols)]
    for r in rows:
        lines.append(",".join(_csv_escape(_out(r.get(c))) for c in cols))  # _csv_escape 自带公式注入防护
    return "\n".join(lines).encode("utf-8-sig")


def snapshot_row_xlsx(rows: list[dict]) -> bytes:
    """留存快照行 → XLSX bytes（openpyxl；缺依赖 raise RuntimeError）。"""
    try:
        from openpyxl import Workbook
    except ImportError as e:  # noqa: BLE001
        raise RuntimeError("导出 xlsx 需要 openpyxl：pip install openpyxl") from e
    from io import BytesIO

    cols = _row_cols(rows)
    wb = Workbook()
    ws = wb.active
    ws.title = "crawl"
    ws.append(cols)
    for r in rows:
        ws.append([_sheet_cell(_csv_cell_safe(_out(r.get(c)))) for c in cols])
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def render_rows(rows: list[dict], fmt: str) -> bytes:
    """留存快照行 → 目标格式 bytes（csv|xlsx 白名单）。routes 导出端点共用。"""
    fmt = (fmt or "csv").strip().lower()
    if fmt == "xlsx":
        return snapshot_row_xlsx(rows)
    return snapshot_row_csv(rows)


# ── 超长自动外置（导出端点 / 文件产物共用）────────────────────────────────────

_EXPORT_README = """\
※ 为什么下载下来是个 zip？

表格格式装不下抓来的长正文：Excel / WPS 的单元格上限是 {limit} 个字符，超出的部分
打开时会挤到后面的行，整张表列错位、内容被截断（CSV 文件本身是好的，是 Excel 打开时
才乱的）。本次导出有 {n} 个单元格超限，因此不再硬塞进表格，改为：

  data.{fmt}       表格主体。超限的格子只保留前 {summary} 字摘要，
                   并在格子里标注对应的 content/ 文件名
  content/*.txt    完整正文（UTF-8 原文，控制字符已剥离），
                   命名「{{数据行号}}_{{列名}}.txt」，行号从 1 开始
  README.txt       本说明

只要正文、不需要表格时，直接用 content/ 下的 .txt 即可。
"""


def _safe_part(name) -> str:
    """侧车文件名里的一段（列名）：只留 \\w（Unicode 字母数字，含中文），其余换成 _。"""
    return re.sub(r"[^\w]+", "_", str(name)).strip("_") or "col"


def _overlong_cells(rows: list[dict], cols: list[str]) -> list[tuple[int, str, str]]:
    """[(行号, 列名, 明文原文)]：超过 CELL_LIMIT 的单元格。

    判定必须在**解密后**的明文上做 —— `oc1:` 密文长度与明文不等价（见 _out）。
    """
    hits: list[tuple[int, str, str]] = []
    for i, r in enumerate(rows, start=1):
        for c in cols:
            v = _out(r.get(c))
            if isinstance(v, str) and len(v) > CELL_LIMIT:
                hits.append((i, c, v))
    return hits


# 单次导出包内附件总量的兜底上限：单附件上限已有（crawl_attachment_max_mb，默认 20MB），
# 但一轮几百个附件全读进内存再压 zip 会打爆进程（服务端常跑在用户本机）。超出的不打包，
# 表格该格标注、README 记数 —— 宁可少交付几个，不能让整个导出 500。
_ATTACH_EXPORT_MAX_BYTES = 200 * 1024 * 1024


def _attachment_cells(rows: list[dict], resolver) -> list[tuple[int, str]]:
    """[(行号, 定位符)]：`附件文件` 列有值的行。resolver 为 None（未注入）时恒空 → 零行为变化。"""
    if resolver is None:
        return []
    out: list[tuple[int, str]] = []
    for i, r in enumerate(rows, start=1):
        v = r.get(ATTACH_COL)
        if isinstance(v, str) and v.strip():
            out.append((i, v.strip()))
    return out


def _export_readme(*, fmt: str, overlong_n: int, attach_n: int,
                   missing_n: int, oversize_n: int) -> str:
    """按本次导出实际命中的情况拼 README（超长段 / 附件段各自独立出现，不硬凑）。"""
    parts: list[str] = []
    if overlong_n:
        parts.append(_EXPORT_README.format(
            limit=CELL_LIMIT, summary=SUMMARY_CHARS, n=overlong_n, fmt=fmt))
    if attach_n or missing_n or oversize_n:
        parts.append(
            "※ 本次导出包含附件原件\n\n"
            f"  data.{fmt}         表格主体。「{ATTACH_COL}」列即该行附件在**本包内**的相对路径\n"
            "  attachments/*     附件原件（PDF/Word 等），命名「序号_原文件名」\n"
            "  README.txt        本说明\n\n"
            "同一附件被多行引用时**只打包一份**，多行指向同一文件。\n")
        if missing_n:
            parts.append(
                f"\n注意：有 {missing_n} 个附件原件已过保留期被清理，表格对应格标为"
                "「原件已过期清理」——表格与其余附件不受影响。\n")
        if oversize_n:
            parts.append(
                f"\n注意：有 {oversize_n} 个附件因超出单次导出包上限未打包，表格对应格标为"
                "「超出导出包上限未打包」。\n")
    return "\n".join(parts)


def build_rows_export(rows: list[dict], fmt: str, *, attach_resolver: "AttachResolver | None" = None):
    """行 → (bytes, 扩展名)。**单元格超 32767 字 或 有附件原件，就改出 zip**，否则单文件。

    - 都没有 → `(本格式 bytes, "csv"|"xlsx")`，与历史行为**逐字节一致**（常态零变化）；
    - 有其一 → `(zip bytes, "zip")`：`data.<fmt>` 表格 + `content/*.txt`（超长正文）
      + `attachments/*`（原件）+ README。**两条来源合进同一个 zip**（`content/` 与 `attachments/`
      并列）—— `render_rows` 全程只调一次、`ZipFile` 只开一个，故结构上不可能出现 zip 套 zip。

    表格里的超限格降级为「摘要 + 侧车文件名」；`附件文件` 列重写为**包内路径**（原始定位符
    只在库里，见 ATTACH_COL）。扩展名随返回一起给调用方 —— 它决定下载文件名与 media type。

    `attach_resolver` 由调用方注入（`locator -> (名, 字节) | None`）；**不传 = 不处理附件**，
    历史调用方逐字节不受影响。解析器返回 None（已被 TTL 清理 / 越界）时降级标注，**绝不抛**。
    """
    fmt = (fmt or "csv").strip().lower()
    fmt = "xlsx" if fmt == "xlsx" else "csv"
    cols = _row_cols(rows)
    hits = _overlong_cells(rows, cols)
    att_hits = _attachment_cells(rows, attach_resolver)
    if not hits and not att_hits:
        return render_rows(rows, fmt), fmt

    # 附件成员：按导出行顺序编号、按定位符去重（同一 PDF 被两行引用 → 一个成员、两格都指它）
    member_of: dict[str, str] = {}
    members: list[tuple[str, bytes]] = []
    missing: list[str] = []
    oversize: list[str] = []
    total = 0
    for _i, loc in att_hits:
        if loc in member_of or loc in missing or loc in oversize:
            continue
        got = attach_resolver(loc)
        if got is None:
            missing.append(loc)
            continue
        name, data = got
        if total + len(data) > _ATTACH_EXPORT_MAX_BYTES:
            oversize.append(loc)
            continue
        total += len(data)
        stem, dot, ext = name.rpartition(".")
        member = f"attachments/{len(members) + 1:06d}_{_safe_part(stem)}"
        if dot:
            member += f".{_safe_part(ext)}"
        member_of[loc] = member
        members.append((member, data))

    side: dict[str, str] = {}
    table: list[dict] = []
    by_cell = {(i, c): text for i, c, text in hits}
    for i, r in enumerate(rows, start=1):
        row = dict(r)
        for c in cols:
            text = by_cell.get((i, c))
            if text is None:
                continue
            name = f"content/{i:06d}_{_safe_part(c)}.txt"
            side[name] = text
            row[c] = text[:SUMMARY_CHARS] + f"\n…[完整内容见 {name}（共 {len(text)} 字）]"
        loc = r.get(ATTACH_COL)
        if isinstance(loc, str) and loc.strip():
            loc = loc.strip()
            if loc in member_of:
                row[ATTACH_COL] = member_of[loc]
            elif loc in missing:
                row[ATTACH_COL] = f"{loc}（原件已过期清理）"
            elif loc in oversize:
                row[ATTACH_COL] = f"{loc}（超出导出包上限未打包）"
        table.append(row)

    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"data.{fmt}", render_rows(table, fmt))
        for name, text in side.items():
            z.writestr(name, _cell_text(text))  # 侧车同样剥控制字符（纯文本文件里它们只是噪音）
        for member, data in members:
            # 附件多为已压缩格式（PDF/压缩包），再 DEFLATE 一遍纯烧 CPU 且几乎不缩
            z.writestr(member, data, compress_type=zipfile.ZIP_STORED)
        z.writestr("README.txt", _export_readme(
            fmt=fmt, overlong_n=len(hits), attach_n=len(members),
            missing_n=len(missing), oversize_n=len(oversize)))
    return buf.getvalue(), "zip"


# 入口链接导出列（固定顺序即 CSV 表头；id 属内部键不导，与快照列跳过内部键同口径）
# col_type=栏目类型（主题标注，v0.47）；parse_override=单 URL 解析覆盖（v0.49.1），dict → JSON 单元格；
# 旧行无值导空单元格。
URL_EXPORT_COLS = ("url", "url_desc", "url_type", "col_type", "enabled", "remark", "template_id",
                   "parse_override", "created_at")

# 入口链接表里嵌 `parse_override` 的那一列名（导入侧按名取，见 data_source_routes.batch_import_ds_urls）
URL_PARSE_COL = "parse_override"


def _url_cell(row: dict, c: str) -> str:
    """入口链接行 → 单格文本。enabled 布尔转「是/否」；dict/list（parse_override）转 JSON。

    ⚠️ dict 不能直接进 `_csv_escape` —— `_cell_text` 走 `str(v)` 会吐 Python repr（单引号、
    True 而非 true），导入侧 `json.loads` 解不开 ⇒ 静默丢这一列，正是本列要修的病灶。
    """
    v = row.get(c)
    if c == "enabled":
        return "是" if v else "否"
    if isinstance(v, (dict, list)):
        # 空解析覆盖（声明式剔空后的 `{}`）导空格：与「空 = 不参与」同语义，也让人眼好读
        return json.dumps(v, ensure_ascii=False) if v else ""
    return "" if v is None else str(v)


def url_rows_csv(urls: list[dict]) -> bytes:
    """站点入口链接清单 → CSV bytes（UTF-8 BOM + Excel 公式注入防护）。

    数据源档案「入口链接」归档 / 盘点导出：列固定（URL_EXPORT_COLS），
    enabled 布尔转「是/否」便于 Excel 直读；created_at 保持 ISO 字符串原样；
    parse_override 转 JSON 单元格（导入侧还原，见 batch_import_ds_urls）。
    只读站点侧即可取数，不必经落库连接，故不走 run_rows_csv（表/连接语义不同）。
    """
    lines = [",".join(_csv_escape(c) for c in URL_EXPORT_COLS)]
    for r in urls or []:
        lines.append(",".join(_csv_escape(_url_cell(r, c)) for c in URL_EXPORT_COLS))
    return "\n".join(lines).encode("utf-8-sig")


# 跨站入口链接表的归属两列（前置）。⚠️ 表头以 site_name 开头是**刻意**的：各站
# 「入口链接」页的批量导入靠 `head[0] == "url"` 判 CSV 模式 ⇒ 本表**结构上不可能**被
# 误当成单站导入文件吃进去（那层要的是单站、以 url 开头的表）。见 sites_archive_zip。
SITE_URL_LEAD_COLS = ("site_name", "site_domain")


def url_rows_csv_multi(pairs: list[tuple[dict, list[dict]]]) -> bytes:
    """全部站点的入口链接 → 一张线性 CSV（`pairs` = [(站点 dict, 该站入口链接列表), ...]）。

    每链接一行、前置 site_name/site_domain 两列做归属（站点台账是「一行一站」，入口链接是
    一对多 ⇒ 合表会把站点表撑坏，故站点档案导出勾「含入口链接」时改出 zip 的两张表，
    见 sites_archive_zip）。无链接的站点不产生行。
    """
    cols = list(SITE_URL_LEAD_COLS) + list(URL_EXPORT_COLS)
    lines = [",".join(_csv_escape(c) for c in cols)]
    for ds, urls in pairs or []:
        lead = {"site_name": ds.get("name"), "site_domain": ds.get("domain")}
        for r in urls or []:
            merged = {**lead, **{c: _url_cell(r, c) for c in URL_EXPORT_COLS}}
            lines.append(",".join(_csv_escape(merged.get(c)) for c in cols))
    return "\n".join(lines).encode("utf-8-sig")


_ARCHIVE_README = """\
※ 这个 zip 里有什么

  sites.{fmt}      站点台账主体 —— 与单文件导出（with_urls=0）拿到的那份**逐字节相同**
  entry_links.csv  全部站点的入口链接，每链接一行（前置 site_name / site_domain 两列做归属）
  README.txt       本说明

入口链接为什么单独一张表：它是**一对多**（一个站点 N 条链接）。塞进站点表要么把表头撑坏、
要么得把多条压进一个单元格里（Excel 里就没法筛选了）。想按站点看，用前两列筛即可。

⚠️ 本包是**盘点 / 归档 / 交接**用的，回导有两条路：
   · **整个 zip** 交给站点档案页的「批量导入」⇒ 站点与入口链接**一次还原**
     （同主域名的站点行会跳过、不覆盖；它的入口链接照常并进去）。
   · 只想导站点：把 sites.{fmt} 取出来贴进「批量导入」，与历史完全一样。
   · ⛔ entry_links.csv **不要**单独拿去各站「入口链接」页导 —— 它的表头以 site_name 开头，
     那一层认不出来（它要的是单站、以 url 开头的表）。要走这张表就用整个 zip。
"""


def sites_archive_zip(sites_bytes: bytes, fmt: str, pairs: list[tuple[dict, list[dict]]]) -> bytes:
    """站点台账 + 跨站入口链接表 + README → zip bytes（勾「含入口链接」时才走这条）。

    站点主体原样打包（`sites.<fmt>` 就是单文件导出那份的字节），故**不破坏既有的
    「导出 CSV ⇄ 批量导入」文件对**：不勾这个选项时逐字节与历史一致。
    """
    fmt = "xlsx" if (fmt or "").strip().lower() == "xlsx" else "csv"
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"sites.{fmt}", sites_bytes)
        z.writestr("entry_links.csv", url_rows_csv_multi(pairs))
        z.writestr("README.txt", _ARCHIVE_README.format(fmt=fmt))
    return buf.getvalue()



# 站点台账导出列（固定顺序即 CSV 表头；id 属内部键不导，与入口链接导出同口径）。
# access 块传输键拉平为独立列（B 轮站点级风控）；proxy/proxies 凭据永不导
# （与 _redact_ds_for_api 脱敏同口径，跨实例迁移也不携带可内嵌 user:pass@ 的代理地址）。
DS_EXPORT_COLS = ("name", "domain", "extra_domains", "unrestricted_domains", "auto_attachment", "category", "tags", "description",
                  "site_remark", "enabled", "rate_per_min", "timeout", "retry", "render",
                  "render_scope", "legacy_tls", "user_agent", "created_by", "created_at", "updated_at",
                  "url_count", "linked_source_count")
_DS_ACCESS_FLAT = ("rate_per_min", "timeout", "retry", "render", "render_scope",
                   "legacy_tls", "user_agent")


def _ds_export_row(ds: dict) -> list:
    """站点台账行 → DS_EXPORT_COLS 顺序的单元格值序列。

    列表字段（tags/extra_domains）分号连接；enabled / unrestricted_domains 转「是/否」；
    access 数值键从 access 块取值。
    """
    ac = ds.get("access") if isinstance(ds.get("access"), dict) else {}
    out = []
    for c in DS_EXPORT_COLS:
        if c in _DS_ACCESS_FLAT:
            v = ac.get(c)
        elif c in ("enabled", "unrestricted_domains", "auto_attachment"):
            # 布尔列一律「是/否」：导入侧 _coerce_enabled/as_bool 认得，人看也一眼懂
            v = "是" if ds.get(c) else "否"
        elif c in ("tags", "extra_domains"):
            v = ";".join(str(x) for x in (ds.get(c) or []))
        else:
            v = ds.get(c)
        out.append("" if v is None else v)
    return out


def ds_rows_csv(rows: list[dict]) -> bytes:
    """站点台账清单 → CSV bytes（UTF-8 BOM + Excel 公式注入防护）。

    全字段（DS_EXPORT_COLS）：名称/主域名/附加域/分类/标签/描述/备注/启停 +
    access 传输键拉平 + 归属记账/时间/计数。入口链接内容不在此（各站 /urls/export 单导）。
    """
    lines = [",".join(_csv_escape(c) for c in DS_EXPORT_COLS)]
    for ds in rows or []:
        lines.append(",".join(_csv_escape(v) for v in _ds_export_row(ds)))
    return "\n".join(lines).encode("utf-8-sig")


def ds_rows_xlsx(rows: list[dict]) -> bytes:
    """站点台账清单 → XLSX bytes（openpyxl；缺依赖 raise RuntimeError）。列同 ds_rows_csv。"""
    try:
        from openpyxl import Workbook
    except ImportError as e:  # noqa: BLE001
        raise RuntimeError("导出 xlsx 需要 openpyxl：pip install openpyxl") from e
    from io import BytesIO

    wb = Workbook()
    ws = wb.active
    ws.title = "sites"
    ws.append(list(DS_EXPORT_COLS))
    for ds in rows or []:
        ws.append([_sheet_cell(_csv_cell_safe(v)) for v in _ds_export_row(ds)])
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()

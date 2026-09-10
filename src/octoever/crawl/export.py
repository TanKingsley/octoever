"""爬虫导出 —— 任务结果（落库表 / 留存快照转 CSV/XLSX）+ 站点入口链接清单转 CSV。

- 与 routes_query._csv_cell_safe 同款 Excel 公式注入防护（=+-@ 及制表/回车开头加单引号）；
- UTF-8 BOM 保证 Excel 打开不乱码（导出端点 / 文件产物统一 encode utf-8-sig）；
- 上限 max_rows（默认 10000），防大表一次性拉爆内存。

快照行生成（snapshot_row_csv/xlsx）：mode=none/file 的 run 不留业务表，产出行在
crawl_versions.data（留存快照），文件产物 / 跑后导出都从这些 dict 行直接构建。
入口链接清单（url_rows_csv）：数据源档案「入口链接」的归档 / 盘点导出，列固定全字段。
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)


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
    """Excel 公式注入防护：单元格以 =+-@ 或制表/回车开头时加单引号前缀。"""
    s = "" if value is None else str(value)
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


# 入口链接导出列（固定顺序即 CSV 表头；id 属内部键不导，与快照列跳过内部键同口径）
# col_type=栏目类型（主题标注，v0.47）；旧行无值导空单元格
URL_EXPORT_COLS = ("url", "url_desc", "url_type", "col_type", "enabled", "remark", "template_id", "created_at")


def url_rows_csv(urls: list[dict]) -> bytes:
    """站点入口链接清单 → CSV bytes（UTF-8 BOM + Excel 公式注入防护）。

    数据源档案「入口链接」归档 / 盘点导出：列固定（URL_EXPORT_COLS），
    enabled 布尔转「是/否」便于 Excel 直读；created_at 保持 ISO 字符串原样。
    只读站点侧即可取数，不必经落库连接，故不走 run_rows_csv（表/连接语义不同）。
    """
    lines = [",".join(_csv_escape(c) for c in URL_EXPORT_COLS)]
    for r in urls or []:
        vals = []
        for c in URL_EXPORT_COLS:
            v = r.get(c)
            if c == "enabled":
                v = "是" if v else "否"
            vals.append("" if v is None else v)
        lines.append(",".join(_csv_escape(x) for x in vals))
    return "\n".join(lines).encode("utf-8-sig")


# 站点台账导出列（固定顺序即 CSV 表头；id 属内部键不导，与入口链接导出同口径）。
# access 块传输键拉平为独立列（B 轮站点级风控）；proxy/proxies 凭据永不导
# （与 _redact_ds_for_api 脱敏同口径，跨实例迁移也不携带可内嵌 user:pass@ 的代理地址）。
DS_EXPORT_COLS = ("name", "domain", "extra_domains", "category", "tags", "description",
                  "site_remark", "enabled", "rate_per_min", "timeout", "retry", "render",
                  "user_agent", "created_by", "created_at", "updated_at",
                  "url_count", "linked_source_count")
_DS_ACCESS_FLAT = ("rate_per_min", "timeout", "retry", "render", "user_agent")


def _ds_export_row(ds: dict) -> list:
    """站点台账行 → DS_EXPORT_COLS 顺序的单元格值序列。

    列表字段（tags/extra_domains）分号连接；enabled 转「是/否」；access 数值键从 access 块取值。
    """
    ac = ds.get("access") if isinstance(ds.get("access"), dict) else {}
    out = []
    for c in DS_EXPORT_COLS:
        if c in _DS_ACCESS_FLAT:
            v = ac.get(c)
        elif c == "enabled":
            v = "是" if ds.get("enabled") else "否"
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

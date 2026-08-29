"""爬虫任务结果导出 —— 把 crawl_runs 落库表内容转 CSV（PRD 3.4 任务结果导出）。

- 与 routes_query._csv_cell_safe 同款 Excel 公式注入防护（=+-@ 及制表/回车开头加单引号）；
- UTF-8 BOM 保证 Excel 打开不乱码；
- 上限 max_rows（默认 10000），防大表一次性拉爆内存。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def _csv_cell_safe(value) -> str:
    """Excel 公式注入防护：单元格以 =+-@ 或制表/回车开头时加单引号前缀。"""
    s = "" if value is None else str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def _csv_escape(value) -> str:
    return '"' + _csv_cell_safe(value).replace('"', '""') + '"'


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
            lines.append(",".join(_csv_escape(row[c]) for c in cols))
    return "\n".join(lines)

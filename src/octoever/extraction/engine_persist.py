"""
数据落库 —— 提取结果写入数据库 + 统计重算。
"""

from __future__ import annotations

import logging
import re
import time as _time
from typing import Callable

logger = logging.getLogger(__name__)


async def _save_results_to_db(task, store, emit_log: Callable[[str, str], None],
                              result_ids: list[str] | None = None, tenant_id: str = "default") -> int:
    """将成功的提取结果写入数据库。可指定 result_ids 仅落库部分结果。"""
    from ..db.tenant_connector import get_connector
    import sqlalchemy as sa

    connector = get_connector(tenant_id)
    engine = connector.engine
    config = store.get_config(task.config_id) if task.config_id else None
    exec_s = task.exec_settings or {}
    target_table = exec_s.get("target_table", "").strip()
    conflict_strategy = exec_s.get("conflict_strategy", "skip")
    source = task.source or {}

    if not target_table:
        # 自动命名：extract_result_{YYYYMMDD}
        date_suffix = _time.strftime("%Y%m%d")
        target_table = f"extract_result_{date_suffix}"

    results = store.get_results(task.id, status="success", limit=99999)
    if result_ids:
        results = [r for r in results if r.get("id") in result_ids]
    if not results:
        return 0

    # 收集所有字段名
    all_keys = set()
    for r in results:
        all_keys.update(r.get("extracted", {}).keys())
    field_names = sorted(all_keys)

    inspector = sa.inspect(engine)
    table_exists = target_table in inspector.get_table_names()

    with engine.connect() as conn:
        if not table_exists:
            # 建表：字段列 + 元数据列
            columns = [
                sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
                sa.Column("task_id", sa.String(32)),
                sa.Column("source_ref", sa.String(500)),
                sa.Column("source_content", sa.Text),
                sa.Column("model_name", sa.String(100)),
                sa.Column("duration_ms", sa.Float),
                sa.Column("confidence_avg", sa.Float),
                sa.Column("status", sa.String(20)),
                sa.Column("error", sa.Text),
                sa.Column("created_at", sa.String(20)),
            ]
            for fn in field_names:
                # 字段名转 snake_case 列名
                col_name = re.sub(r'[^a-zA-Z0-9_]', '_', fn).lower() or f"f_{len(columns)}"
                columns.append(sa.Column(col_name, sa.Text))

            table = sa.Table(target_table, sa.MetaData(), *columns)
            table.create(engine)
            emit_log("INFO", f"建表: {target_table} ({len(field_names)} 个字段)")

        # 写入数据
        meta = sa.MetaData()
        table = sa.Table(target_table, meta, autoload_with=engine)

        saved = 0
        for r in results:
            extracted = r.get("extracted", {})
            confidence = r.get("confidence", {})
            conf_values = [v for v in confidence.values() if isinstance(v, (int, float))]
            conf_avg = round(sum(conf_values) / len(conf_values), 2) if conf_values else 0.0

            row_data = {
                "task_id": task.id,
                "source_ref": r.get("source_ref", ""),
                "source_content": r.get("source_content", ""),
                "model_name": r.get("model_name", ""),
                "duration_ms": r.get("duration_ms", 0),
                "confidence_avg": conf_avg,
                "status": r.get("status", ""),
                "error": r.get("error", ""),
                "created_at": r.get("created_at", ""),
            }
            for fn in field_names:
                col_name = re.sub(r'[^a-zA-Z0-9_]', '_', fn).lower()
                row_data[col_name] = str(extracted.get(fn, "")) if extracted.get(fn) is not None else ""

            try:
                if conflict_strategy == "overwrite":
                    # 按 source_ref 覆盖
                    existing = conn.execute(
                        table.select().where(table.c.source_ref == row_data["source_ref"])
                    ).first()
                    if existing:
                        conn.execute(
                            table.update().where(table.c.id == existing.id).values(**row_data)
                        )
                    else:
                        conn.execute(table.insert().values(**row_data))
                    saved += 1
                elif conflict_strategy == "append":
                    conn.execute(table.insert().values(**row_data))
                    saved += 1
                else:  # skip
                    existing = conn.execute(
                        table.select().where(table.c.source_ref == row_data["source_ref"])
                    ).first()
                    if not existing:
                        conn.execute(table.insert().values(**row_data))
                        saved += 1
            except Exception as e:
                emit_log("WARN", f"落库失败 [{r.get('source_ref','')}]: {e}")

        conn.commit()

    # 更新结果标记
    for r in results:
        store.update_result(task.id, r.get("id", ""), {"saved_to_db": True})

    # 关联回写：如果数据源是 db_field，将 extract_id 写回原表
    if source.get("type") == "db_field" and source.get("table_name") and source.get("pk_field"):
        pk_field = source["pk_field"]
        src_table = source["table_name"]
        try:
            from .engine_sources import _valid_ident
            if not (_valid_ident(src_table) and _valid_ident(pk_field)):
                raise ValueError("table_name/pk_field 包含非法字符")
            src_meta = sa.MetaData()
            src_tbl = sa.Table(src_table, src_meta, autoload_with=engine)
            # 确保源表有 extract_id 列
            col_names = [c.name for c in src_tbl.columns]
            writeback_col = "extract_id"
            if writeback_col not in col_names:
                conn.execute(sa.text(f"ALTER TABLE {src_table} ADD COLUMN {writeback_col} VARCHAR(32)"))
                conn.commit()
            # 写回
            for r in results:
                ref = r.get("source_ref", "")  # 格式: db:{table}:{pk}:{pk_val}
                parts = ref.split(":")
                if len(parts) >= 4:
                    pk_val = parts[3]
                    conn.execute(
                        sa.text(f"UPDATE {src_table} SET {writeback_col} = :rid WHERE {pk_field} = :pk"),
                        {"rid": task.id, "pk": pk_val}
                    )
            conn.commit()
            emit_log("INFO", f"关联回写完成: {src_table}.{writeback_col} ← {task.id}")
        except Exception as e:
            emit_log("WARN", f"关联回写失败: {e}")

    return saved


def _recalc_stats(task, store) -> None:
    """重新统计任务成功/失败数。"""
    results = store.get_results(task.id, limit=99999)
    success = sum(1 for r in results if r.get("status") == "success")
    failed = sum(1 for r in results if r.get("status") == "failed")
    store.update_task(task.id, {
        "success_count": success,
        "failed_count": failed,
        "total_count": len(results),
        "pending_count": 0,
        "progress_pct": round(len(results) / max(task.total_count, 1) * 100, 1),
    })

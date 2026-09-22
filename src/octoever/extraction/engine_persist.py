"""
数据落库 —— 提取结果写入数据库 + 统计重算。
"""

from __future__ import annotations

import logging
import re
import time as _time
from collections.abc import Callable

logger = logging.getLogger(__name__)


def _crawl_row_domain(row: dict) -> str:
    """快照行的归属域名：source_ref 形如 `crawl:{url}`，取 URL 的注册域（去 www）。"""
    ref = row.get("source_ref", "") or ""
    url = ref.removeprefix("crawl:")
    try:
        from ..crawl.robots import domain_of
        return domain_of(url)
    except Exception:  # noqa: BLE001 归属归类尽力而为：坏 URL 视作无归属源行
        return ""


# 系统元数据列（建表固定列）——抽取出字段不得占用，防把抽取值写进 id/task_id 等系统列。
_META_COLUMNS = {
    "id", "task_id", "source_ref", "source_content", "model_name",
    "duration_ms", "confidence_avg", "status", "error", "created_at",
}


def _field_column_map(field_names: list[str]) -> dict[str, str]:
    """抽出字段 → 落库列名 的稳定映射，建表 / 漂移补列 / 逐行写入三处同源。

    - 列名沿用历史 mangling（`[^a-zA-Z0-9_]`→`_` + 小写），旧表已建列名可复算匹配，
      不因命名微调产生孤儿列；
    - 空字段名 → `col`；与系统元数据列同名 → 后缀 `_2`（漂移 run 里防值写进系统列）；
    - 多字段 mangle 到同列 → 稳定 `_2/_3` 去重（此前建表会因重复列直接失败）。

    替换历史上「建表 (:86) 与写入 (:117) 两套内联命名」的双站点漂移。
    """
    col_map: dict[str, str] = {}
    used = set(_META_COLUMNS)
    for fn in field_names:
        base = re.sub(r"[^a-zA-Z0-9_]", "_", (fn or "")).lower() or "col"
        col = base
        n = 2
        while col in used:
            col = f"{base}_{n}"
            n += 1
        used.add(col)
        col_map[fn] = col
    return col_map


async def _save_results_to_db(task, store, emit_log: Callable[[str, str], None],
                              *, result_ids: list[str] | None = None, tenant_id: str) -> int:
    """将成功的提取结果写入数据库。可指定 result_ids 仅落库部分结果。

    `tenant_id` 必填（无默认），决定目标连接与数据源归属。

    exec_settings.datasource_id 非空 → 落到指定数据源（get_connector(tenant, datasource_id)），
    否则落空间默认库。crawl 源落库后自动注册目标库为数据源 + 触发 schema 索引。
    """
    import sqlalchemy as sa

    from ..crawl.settings import effective_extraction_link  # B9：落库接线与直落路径同开关
    from ..db.tenant_connector import get_connector

    exec_s = task.exec_settings or {}
    datasource_id = (exec_s.get("datasource_id") or "").strip() or None
    connector = get_connector(tenant_id, datasource_id)
    engine = connector.engine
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
    col_map = _field_column_map(field_names)  # 字段→列名：建表/补列/写入同源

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
                columns.append(sa.Column(col_map[fn], sa.Text))

            table = sa.Table(target_table, sa.MetaData(), *columns)
            table.create(engine)
            emit_log("INFO", f"建表: {target_table} ({len(field_names)} 个字段)")
        else:
            # schema 漂移：本批出现表里没有的新字段 → 幂等补 TEXT 列。此前缺列会让整行
            # INSERT 抛异常被 except 吞掉（静默丢数据，且仍标 saved_to_db=True）。
            # 复用 crawl/versioning 全仓唯一 ADD COLUMN 拼接点（D8），不另起第二份 f-string。
            from ..crawl.versioning import add_missing_columns
            added = add_missing_columns(conn, inspector, target_table,
                                        [col_map[fn] for fn in field_names])
            if added:
                emit_log("INFO", f"落库补列: {target_table} +{','.join(added)}")

        # 写入数据
        meta = sa.MetaData()
        table = sa.Table(target_table, meta, autoload_with=engine)

        saved = 0
        saved_rows: list[dict] = []  # 本次实际写入的行（供 crawl 版本快照）
        failed_ids: list[str] = []   # 落库抛异常未写入的结果 id（不标 saved_to_db）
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
                row_data[col_map[fn]] = str(extracted.get(fn, "")) if extracted.get(fn) is not None else ""

            # 快照行：落库行 + 爬取时刻（_ 前缀内部键，仅供版本展示，不物化为落库列）
            snap_row = {**row_data, "_crawled_at": r.get("_crawled_at", "")}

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
                    saved_rows.append(dict(snap_row))
                elif conflict_strategy == "append":
                    conn.execute(table.insert().values(**row_data))
                    saved += 1
                    saved_rows.append(dict(snap_row))
                else:  # skip
                    existing = conn.execute(
                        table.select().where(table.c.source_ref == row_data["source_ref"])
                    ).first()
                    if not existing:
                        conn.execute(table.insert().values(**row_data))
                        saved += 1
                        saved_rows.append(dict(snap_row))
            except sa.exc.SQLAlchemyError as e:
                # 收窄到 DB 层错误：单行失败只弃该行不进 failed 账（代码级 bug 不受掩蔽）
                emit_log("WARN", f"落库失败 [{r.get('source_ref','')}]: {e}")
                failed_ids.append(str(r.get("id", "")))

        conn.commit()

    # 爬虫落库后的可查性接线：目标库未注册为数据源则自动注册 + 新表立即入 schema。
    # B9：与直落路径 persist.py 同口径，受「闭环联动」开关门控（默认关=独立模式）。
    # 独立模式下抽取路径也仅写目标库、不做默认库自动注册/schema 索引——开关对两条落库
    # 路径语义一致，避免「同一份 crawl 数据走两条路径接线行为不同」。
    if source.get("type") == "crawl" and effective_extraction_link():
        await _ensure_crawl_landing_queryable(tenant_id, datasource_id, target_table, emit_log)

    # 爬虫版本快照（P2-①）：本次实际写入的行落一条不可变快照，支持时间回溯查看/恢复
    # 多源批量：逐源记录快照，行按域名归属到该源 allowed_domains（restore 只还原该源数据）
    if source.get("type") == "crawl" and saved_rows:
        try:
            from ..crawl.source_store import get_crawl_source_store
            from ..crawl.versioning import record_snapshot

            ids = [s for s in (source.get("crawl_source_ids") or []) if s]
            if not ids and (source.get("crawl_source_id") or "").strip():
                ids = [source.get("crawl_source_id").strip()]
            if ids:
                src_store = get_crawl_source_store()
                if len(ids) == 1:
                    cs_id = ids[0]
                    src = src_store.get(tenant_id, cs_id) or {}
                    record_snapshot(tenant_id, cs_id, src.get("name", ""),
                                    target_table, datasource_id or "", task.id, saved_rows)
                else:
                    unclaimed = list(saved_rows)
                    for cs_id in ids:
                        src = src_store.get(tenant_id, cs_id) or {}
                        domains = {str(d).lower().removeprefix("www.") for d in (src.get("allowed_domains") or []) if d}
                        if not domains:
                            continue
                        rows = [r for r in saved_rows if _crawl_row_domain(r) in domains]
                        if rows:
                            record_snapshot(tenant_id, cs_id, src.get("name", ""),
                                            target_table, datasource_id or "", task.id, rows)
                            unclaimed = [r for r in unclaimed if r not in rows]
                    if unclaimed:
                        emit_log("WARN", f"[crawl] {len(unclaimed)} 行未归属到具体采集源（源未配置 allowed_domains），不入版本快照")
        except Exception as e:  # noqa: BLE001 快照是增强项，失败绝不阻断落库
            emit_log("WARN", f"[crawl] 版本快照记录失败（不影响落库）: {e}")

    # 更新结果标记：只标实际未报错的行（skip 命中已存在行=内容已在表中，仍 True）；
    # 落库失败的行保持 saved_to_db=False——此前一律 True 会把「没写进去」谎报成「已保存」。
    failed_set = set(failed_ids)
    for r in results:
        if str(r.get("id", "")) in failed_set:
            continue
        store.update_result(task.id, r.get("id", ""), {"saved_to_db": True})
    if failed_ids:
        shown = failed_ids[:10]
        emit_log("WARN", f"{len(failed_ids)} 行落库失败未写入（保持 saved_to_db=False）："
                         + ",".join(shown) + ("…" if len(failed_ids) > 10 else ""))

    # 关联回写：如果数据源是 db_field，将 extract_id 写回原表
    if source.get("type") == "db_field" and source.get("table_name") and source.get("pk_field"):
        pk_field = source["pk_field"]
        src_table = source["table_name"]
        try:
            from .engine_sources import _valid_ident
            if not (_valid_ident(src_table) and _valid_ident(pk_field)):
                raise ValueError("table_name/pk_field 包含非法字符")
            # 独立连接执行回写：主落库的 `with engine.connect()` 已在上面 commit 处关闭，
            # 不能复用那个 conn（此前此处一直用已关闭连接 → 回写必失败被吞成 WARN）。
            with engine.connect() as conn:
                # 标识符按 `schema.table` 逐段加 dialect 引号（MySQL 反引号 / SQLite 双引号），
                # 消除保留字（如 order/select）做列名时裸拼 ALTER/UPDATE 的失败。
                prep = conn.dialect.identifier_preparer
                qt = prep.quote
                qtable = ".".join(qt(p) for p in src_table.split("."))
                qpk = ".".join(qt(p) for p in pk_field.split("."))
                writeback_col = "extract_id"
                src_meta = sa.MetaData()
                src_tbl = sa.Table(src_table, src_meta, autoload_with=engine)
                # 确保源表有 extract_id 列
                col_names = [c.name for c in src_tbl.columns]
                if writeback_col not in col_names:
                    conn.execute(sa.text(f"ALTER TABLE {qtable} ADD COLUMN {qt(writeback_col)} VARCHAR(32)"))
                    conn.commit()
                # 写回
                for r in results:
                    ref = r.get("source_ref", "")  # 格式: db:{table}:{pk}:{pk_val}
                    parts = ref.split(":")
                    if len(parts) >= 4:
                        pk_val = parts[3]
                        conn.execute(
                            sa.text(f"UPDATE {qtable} SET {qt(writeback_col)} = :rid WHERE {qpk} = :pk"),
                            {"rid": task.id, "pk": pk_val}
                        )
                conn.commit()
                emit_log("INFO", f"关联回写完成: {src_table}.{writeback_col} ← {task.id}")
        except Exception as e:  # noqa: BLE001 回写是增强项，失败不阻断落库
            emit_log("WARN", f"关联回写失败: {e}")

    return saved


async def _ensure_crawl_landing_queryable(tenant_id: str, datasource_id: str | None,
                                          target_table: str, emit_log: Callable[[str, str], None]) -> None:
    """爬虫落库可查性接线（设计 §2.2 接线 ③）。

    - 指定了 datasource_id 但数据源已不存在 → 回退默认库并告警；
    - 落默认库时若该库未注册为租户数据源 → 自动注册（数据源选择器可见）；
    - 触发 ensure_schema_indexed：新表立即入 schema 索引，NL2SQL 无需等首次查询懒补齐。
    """
    # 🔴 能力闸门（R10）：租户未开通**数据问答**时跳过接线。
    #
    # 判据是 `nl2sql` 而**不是** `extraction` —— 调用方那个开关叫 `crawl_extraction_link`，
    # 但它干的事是「把爬虫落地表接入数据问答」（自动注册数据源 + 建 schema 索引），
    # 消费方是数据问答。按名字判 `extraction` 是最自然的误写，且多数场景看起来是对的
    # （客户往往两模块一起开），只在「爬虫开、提取关、问数关/开」这种组合下才暴露。
    #
    # 为什么安全（不会留洞）：ensure_schema_indexed 是**自愈**的（api/deps.py 比对已索引
    # 表名集合与当前库表名集合，不一致即 rebuild_index），且跑在正常查询路径上 ⇒
    # 关闭期间落库的表，在重新开通后的**下一次任意查询**即自动补齐。
    # 本函数整体被 try/except 兜底降级成 WARN，guard 放开头不改变任何异常语义。
    from ..utils.tenant_features import is_enabled
    if not is_enabled(tenant_id, "nl2sql"):
        emit_log("INFO", f"[crawl] 租户未开通数据问答，跳过可查性接线: table={target_table}")
        return

    try:
        from ..api.deps import ensure_schema_indexed
        from ..db.tenant_connector import resolve_tenant_database_url
        from ..utils.datasource_store import get_datasource_store

        ds = get_datasource_store()
        if datasource_id and ds.get(tenant_id, datasource_id) is None:
            emit_log("WARN", f"[crawl] 目标数据源 {datasource_id} 不存在，回退空间默认库")
            datasource_id = None
        if not datasource_id:
            url = resolve_tenant_database_url(tenant_id)
            if url:
                # D5：不再反向依赖 admin.routes，用 utils/db_url 单点事实源
                from ..utils.db_url import parse_db_url
                parts = parse_db_url(url)
                exists = any(
                    it.get("db_type") == parts["db_type"] and it.get("db_name") == parts["db_name"]
                    for it in ds.list(tenant_id)
                )
                if not exists:
                    ds.create(tenant_id, {
                        "name": "空间默认库（爬虫自动注册）",
                        "db_type": parts["db_type"],
                        "host": parts["db_host"],
                        "port": parts["db_port"],
                        "user": parts["db_user"],
                        "pass": parts["db_pass"],
                        "db_name": parts["db_name"],
                    })
                    emit_log("INFO", "[crawl] 空间默认库已自动注册为数据源（爬取结果可被选择）")
        await ensure_schema_indexed(tenant_id, datasource_id)
        emit_log("INFO", f"[crawl] 新表已入 schema: {target_table}")
    except Exception as e:  # noqa: BLE001 接线失败降级：首次查询懒补齐兜底
        emit_log("WARN", f"[crawl] 可查性接线失败（首次查询会自动补齐）: {e}")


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

"""爬虫落库 —— 手动「立即抓取」/定时调度的结果直接落库（业务库）+ 版本快照 + NL2SQL 可查性接线。

与 extraction 的 _save_results_to_db 分工：
- extraction 落库 = 抽取任务消费 crawl 源后，把「抽取结果」落库（含 model_name/duration 等元数据）；
- 本模块 = 直接跑 run_crawl 后，把「原始抓取内容」落库（url/title/content/source_ref/task_id），
  打通验收主链：新建 → 审批 → 手动抓取 → 任务记录 → 版本快照 → NL2SQL。

目标表列集由快照行键推导（snapshot_columns），`_` 前缀内部键（如 _crawled_at）只进快照展示、
不物化为落库列（与 restore_version / as-of 影子表同构）。
"""

from __future__ import annotations

import logging
from datetime import datetime

from .settings import effective_extraction_link

logger = logging.getLogger(__name__)

_OUTPUT_STRATEGIES = ("skip", "overwrite", "append")
# 产出去向 mode 与读方兜底口径对齐（source_store._normalize_output）：缺省/非法 ⇒ db。
_OUTPUT_MODES = ("db", "none", "file")
_OUTPUT_FILE_FORMATS = ("csv", "xlsx")


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _output_mode(source: dict) -> tuple[str, str]:
    """读源 output 的产出去向：返回 (mode, file_format)。缺省/非法一律回退 db / csv。"""
    output = source.get("output") if isinstance(source.get("output"), dict) else {}
    mode = (output.get("mode") or "db").strip().lower()
    if mode not in _OUTPUT_MODES:
        mode = "db"
    fmt = (output.get("file_format") or "csv").strip().lower()
    if fmt not in _OUTPUT_FILE_FORMATS:
        fmt = "csv"
    return mode, fmt


def _build_rows(items: list[dict], task_id: str) -> list[dict]:
    """run_crawl items → 落库行。`_` 前缀内部键仅作快照展示，snapshot_columns 跳过不建列。"""
    rows = []
    for it in items or []:
        rows.append({
            "source_ref": it.get("ref", ""),
            "url": it.get("_url", ""),
            "title": it.get("_title", ""),
            "content": it.get("content", ""),
            "task_id": task_id,
            "created_at": _now_iso(),
            "_crawled_at": it.get("_crawled_at", ""),
        })
    return rows


def write_rows_to_table(engine, target_table: str, rows: list[dict], strategy: str = "skip",
                        emit=None) -> int:
    """同步写行到业务表：建表/补列 + 按 conflict_strategy 幂等 upsert。返回实际写入行数。

    persist 落库路径与跑后「推送落库」共用同一份写逻辑，杜绝两份建表/写行实现漂移。
    - target_table 须为安全表名（调用方已 safe_table_name）；
    - strategy 白名单外回退 skip；rows 空 → 0（不建表不写）；
    - emit 可选日志回调 (level, msg)。
    """
    import sqlalchemy as sa

    from .versioning import add_missing_columns, build_typed_table, snapshot_columns

    _emit = emit or (lambda lv, msg: None)
    if not rows:
        return 0
    if (strategy or "").strip().lower() not in _OUTPUT_STRATEGIES:
        strategy = "skip"
    cols = snapshot_columns(rows)  # 跳过 `_` 前缀内部键与 id
    inspector = sa.inspect(engine)
    with engine.connect() as conn:
        if target_table not in inspector.get_table_names():
            build_typed_table(target_table, cols).create(engine)
            _emit("INFO", f"落库建表: {target_table} ({len(cols)} 列)")
        else:
            missing = add_missing_columns(conn, inspector, target_table, cols)
            if missing:
                _emit("INFO", f"落库补列: {target_table} +{','.join(missing)}")

        table = sa.Table(target_table, sa.MetaData(), autoload_with=engine)
        saved = 0
        for row in rows:
            data = {k: v for k, v in row.items() if k in cols}
            ref = row.get("source_ref", "")
            if strategy == "append":
                conn.execute(table.insert().values(**data))
                saved += 1
                continue
            existing_row = conn.execute(
                table.select().where(table.c.source_ref == ref)
            ).first()
            if existing_row:
                if strategy == "overwrite":
                    conn.execute(table.update().where(table.c.id == existing_row.id).values(**data))
                    saved += 1
                # skip：已存在则跳过（幂等，重复运行不产生重复行）
            else:
                conn.execute(table.insert().values(**data))
                saved += 1
        conn.commit()
    return saved


async def persist_crawl_results(tenant_id: str, source: dict, items: list[dict],
                                *, task_id: str) -> dict:
    """按产出去向 mode 处理 run_crawl 的 items：
    - db    = 现状不变：落业务库（目标表/数据源从 output 解析，空则空间默认库+按源自动建表）
              + 一条具体投放快照（target_table 有值）；空产出仍回填目标表名（兼容旧行为）；
    - none/file = 完全不碰 connector/业务库，产出行留存 meta 快照（target_table="", datasource_id=""）；
      file 额外把产出行写落盘文件（csv/xlsx，artifacts.py 原子写，TTL 30 天调度清理）。

    返回 result.target_table 空串 → finish_run 回填后 run 行「未落库」，UI 落库表列显 —；
    跑后可经 deliver/db 推送落库 / export（?format）从留存快照导出。

    produced/质量/漂移在落库前计算（runner._execute_run），本函数只决定「去向」，不影响抓取成败。
    任一步失败降级 WARN 不冒泡（抓取本身已成功，投放失败不应使任务报错悬挂）。
    """
    from ..db.tenant_connector import get_connector
    from .versioning import record_snapshot, safe_table_name

    output = source.get("output") if isinstance(source.get("output"), dict) else {}
    mode, file_format = _output_mode(source)
    sid = source.get("id") or ""
    emit = lambda level, msg: logger.info("[crawl][%s] %s", sid, msg)
    rows = _build_rows(items, task_id)
    result = {
        "saved": 0,
        "rows": len(rows),
        "target_table": "",
        "datasource_id": "",
        "snapshot_id": None,
        "file_format": file_format if mode == "file" else "",
        "error": "",
    }

    # ── db：落业务库（原行为） ──
    if mode == "db":
        target_table = (output.get("target_table") or "").strip() or source.get("id") or "crawl_landing"
        datasource_id = (output.get("datasource_id") or "").strip() or None
        strategy = (output.get("conflict_strategy") or "skip").strip().lower()
        # 表名白名单：非法标识符（注入字符/带点 schema）回退安全默认，防 ALTER 裸拼注入面
        target_table = safe_table_name(target_table, fallback=source.get("id") or "crawl_landing", emit=emit)
        result["target_table"] = target_table
        result["datasource_id"] = datasource_id or ""
        if not rows:
            return result  # 空产出：回填了目标表名但不建表不写（兼容旧行为）
        try:
            engine = get_connector(tenant_id, datasource_id).engine
            saved = write_rows_to_table(engine, target_table, rows, strategy, emit=emit)
            result["saved"] = saved

            # 版本快照（meta 库，本次实际写入的行 + 脱敏源配置；失败仅 WARN）
            try:
                result["snapshot_id"] = record_snapshot(
                    tenant_id, sid, source.get("name", ""),
                    target_table, datasource_id or "", task_id, rows,
                    config=source,
                )
            except Exception as e:
                emit("WARN", f"版本快照失败: {e}")

            # NL2SQL 可查性接线（爬虫→抽取引擎闭环联动）：由 crawl_extraction_link 有效值控制
            # （env 默认 + meta 库持久化覆盖），默认关=爬虫板块独立自洽，落库仅写目标库；
            # 开启后无效数据源回退默认库 + 默认库自动注册为数据源 + ensure_schema_indexed。
            if effective_extraction_link():
                from ..extraction.engine_persist import _ensure_crawl_landing_queryable
                await _ensure_crawl_landing_queryable(tenant_id, datasource_id, target_table, emit)
                emit("INFO", f"落库完成（闭环联动）: table={target_table} saved={saved}/{len(rows)} strategy={strategy}")
            else:
                emit("INFO", f"落库完成（独立模式，联动关闭）: table={target_table} saved={saved}/{len(rows)} strategy={strategy}")
        except Exception as e:
            logger.warning("[crawl][%s] 落库失败（不影响抓取）: %s", sid, type(e).__name__)
            result["error"] = f"{type(e).__name__}: {e}"
        return result

    # ── none / file：不碰业务库，只留存快照 ──
    if not rows:
        return result  # 空产出：无留存可记，run 行保持未落库
    try:
        if mode == "file":
            from .artifacts import write_artifact_bytes
            from .export import render_rows
            try:
                day = datetime.now().strftime("%Y%m%d")
                data = render_rows(rows, file_format)
                write_artifact_bytes(tenant_id, int(task_id), file_format, day, data)
                emit("INFO", f"文件输出完成: {file_format}, rows={len(rows)}")
            except Exception as e:
                logger.warning("[crawl][%s] 文件输出失败（留存快照兜底）: %s", sid, type(e).__name__)
                result["error"] = f"{type(e).__name__}: {e}"
        # 留存快照（空 target_table = 未落库，供跑后推送/导出/as-of 数据源）
        try:
            result["snapshot_id"] = record_snapshot(
                tenant_id, sid, source.get("name", ""), "", "", task_id, rows,
                config=source,
            )
        except Exception as e:
            emit("WARN", f"版本快照失败: {e}")
        emit("INFO", f"运行完成（{mode} 模式，未落业务库）: rows={len(rows)}"
                     + (f", artifact={file_format}" if mode == "file" else ""))
    except Exception as e:
        logger.warning("[crawl][%s] %s 模式投放失败（不影响抓取）: %s", sid, mode, type(e).__name__)
        result["error"] = f"{type(e).__name__}: {e}"
    return result

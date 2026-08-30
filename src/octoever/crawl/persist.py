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


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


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


async def persist_crawl_results(tenant_id: str, source: dict, items: list[dict],
                                *, task_id: str) -> dict:
    """把 run_crawl 的 items 落库（业务库）+ 记版本快照 + 可查性接线。

    - target_table 空 → 默认 source_id；datasource_id 空 → 空间默认库；
    - conflict_strategy: skip(默认)=source_ref 已存在则跳过（幂等）/ overwrite=按 source_ref 覆盖 /
      append=全量追加；
    - 任一步失败降级 WARN 不冒泡（抓取本身已成功，落库失败不应使任务报错悬挂）。
    """
    from ..db.tenant_connector import get_connector
    from .versioning import build_typed_table, record_snapshot, safe_table_name, snapshot_columns

    output = source.get("output") or {}
    target_table = (output.get("target_table") or "").strip() or source.get("id") or "crawl_landing"
    datasource_id = (output.get("datasource_id") or "").strip() or None
    strategy = (output.get("conflict_strategy") or "skip").strip().lower()
    if strategy not in _OUTPUT_STRATEGIES:
        strategy = "skip"

    sid = source.get("id") or ""
    emit = lambda level, msg: logger.info("[crawl][%s] %s", sid, msg)
    # 表名白名单：非法标识符（注入字符/带点 schema）回退安全默认，防 ALTER 裸拼注入面
    target_table = safe_table_name(target_table, fallback=source.get("id") or "crawl_landing", emit=emit)
    rows = _build_rows(items, task_id)
    result = {
        "saved": 0,
        "rows": len(rows),
        "target_table": target_table,
        "datasource_id": datasource_id or "",
        "snapshot_id": None,
        "error": "",
    }
    if not rows:
        return result

    try:
        import sqlalchemy as sa

        engine = get_connector(tenant_id, datasource_id).engine
        cols = snapshot_columns(rows)  # 跳过 `_` 前缀内部键与 id
        inspector = sa.inspect(engine)
        with engine.connect() as conn:
            if target_table not in inspector.get_table_names():
                build_typed_table(target_table, cols).create(engine)
                emit("INFO", f"落库建表: {target_table} ({len(cols)} 列)")
            else:
                existing = {c["name"] for c in inspector.get_columns(target_table)}
                missing = [c for c in cols if c not in existing]
                for c in missing:
                    conn.execute(sa.text(f"ALTER TABLE {target_table} ADD COLUMN {c} TEXT"))
                if missing:
                    conn.commit()
                    emit("INFO", f"落库补列: {target_table} +{','.join(missing)}")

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

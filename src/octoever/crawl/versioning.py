"""爬虫历史快照版本 —— 落库记录 + 列表/查看 + 超管恢复（P2-①）。

每次 crawl 落库（`_save_results_to_db`）调用 `record_snapshot` 写一条不可变快照，
记录**本次实际写入的行**（flattened row_data，含 source_ref 血缘键）。之后：
- 版本列表 / 快照查看：回溯「某时刻数据长什么样」；
- 超管恢复：把历史快照 upsert 回落库表 → 现有问答即可对「该时刻数据」提问。

快照表在 meta 库（crawl_versions），与落库目标（分析库）解耦；`data` 行内含
`_crawled_at`（爬取时刻，`_` 前缀内部键，不物化为落库列，仅供展示）。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from ..models.base import get_meta_session
from ..models.crawl import CrawlVersion

logger = logging.getLogger(__name__)


def _row_to_dict(row: CrawlVersion, *, with_data: bool) -> dict:
    d = {
        "id": row.id,
        "tenant_id": row.tenant_id,
        "source_id": row.source_id,
        "source_name": row.source_name,
        "target_table": row.target_table,
        "datasource_id": row.datasource_id,
        "task_id": row.task_id,
        "snapshot_at": str(row.snapshot_at) if row.snapshot_at else "",
        "row_count": row.row_count,
    }
    if with_data:
        d["data"] = row.data or []
    return d


def snapshot_columns(rows: list[dict]) -> list[str]:
    """快照行的列集 = 所有行键的并集，跳过 `_` 前缀内部键（如 _crawled_at）与 id。

    恢复建表 / as-of 影子表物化共用，保证与快照行逐列对应。
    """
    cols: list[str] = []
    for row in rows:
        for k in row.keys():
            if k == "id" or k.startswith("_"):
                continue
            if k not in cols:
                cols.append(k)
    return cols


def build_typed_table(table_name: str, cols: list[str]):
    """按快照列集构建带类型的表对象（id 自增主键 + 元数据列类型）。

    duration_ms/confidence_avg → Float，source_ref → String(500)，task_id → String(32)，其余 Text。
    与 engine_persist 落库建表类型一致，保证同构可查。
    """
    import sqlalchemy as sa

    columns = [sa.Column("id", sa.Integer, primary_key=True, autoincrement=True)]
    for cn in cols:
        if cn in ("duration_ms", "confidence_avg"):
            coltype = sa.Float
        elif cn == "source_ref":
            coltype = sa.String(500)
        elif cn == "task_id":
            coltype = sa.String(32)
        else:
            coltype = sa.Text
        columns.append(sa.Column(cn, coltype))
    return sa.Table(table_name, sa.MetaData(), *columns)


def record_snapshot(tenant_id: str, source_id: str, source_name: str,
                    target_table: str, datasource_id: str, task_id: str,
                    rows: list[dict]) -> int | None:
    """写一条版本快照。异常降级 WARN 不冒泡（版本失败不应阻断爬取落库）。"""
    if not source_id or not rows:
        return None
    session = get_meta_session()
    try:
        ver = CrawlVersion(
            tenant_id=tenant_id,
            source_id=source_id,
            source_name=(source_name or "")[:128],
            target_table=(target_table or "")[:128],
            datasource_id=(datasource_id or "")[:64],
            task_id=(task_id or "")[:32],
            snapshot_at=datetime.now(),
            row_count=len(rows),
            data=rows,
        )
        session.add(ver)
        session.commit()
        session.refresh(ver)
        logger.info(f"[crawl] 版本快照已记录: tenant={tenant_id}, source={source_id}, "
                    f"table={target_table}, rows={len(rows)}, ver_id={ver.id}")
        return ver.id
    except Exception:
        session.rollback()
        logger.warning(f"[crawl] 版本快照记录失败（不影响落库）: tenant={tenant_id}, source={source_id}",
                       exc_info=True)
        return None
    finally:
        session.close()


def list_versions(tenant_id: str, source_id: str | None = None,
                  target_table: str | None = None, limit: int = 50) -> list[dict]:
    """版本列表，snapshot_at 倒序，**不含 data**（列表轻量）。

    可按 source_id 或 target_table 过滤（空 = 不过滤，向后兼容）。
    """
    session = get_meta_session()
    try:
        q = session.query(CrawlVersion).filter(CrawlVersion.tenant_id == tenant_id)
        if source_id:
            q = q.filter(CrawlVersion.source_id == source_id)
        if target_table:
            q = q.filter(CrawlVersion.target_table == target_table)
        rows = q.order_by(CrawlVersion.snapshot_at.desc(), CrawlVersion.id.desc()).limit(
            max(1, min(int(limit), 500))
        ).all()
        return [_row_to_dict(r, with_data=False) for r in rows]
    finally:
        session.close()


def latest_snapshot_before(tenant_id: str, target_table: str, dt: datetime) -> dict | None:
    """目标表在 dt 时刻（含）之前最近的一条版本快照，含 data。

    as-of 时间回溯：`snapshot_at <= dt` 取最新；无则 None。
    """
    session = get_meta_session()
    try:
        row = session.query(CrawlVersion).filter(
            CrawlVersion.tenant_id == tenant_id,
            CrawlVersion.target_table == target_table,
            CrawlVersion.snapshot_at <= dt,
        ).order_by(CrawlVersion.snapshot_at.desc(), CrawlVersion.id.desc()).first()
        return _row_to_dict(row, with_data=True) if row else None
    finally:
        session.close()


def get_version(tenant_id: str, version_id: int) -> dict | None:
    """版本详情（含 data 快照行）。不存在 / 非本空间返回 None。"""
    session = get_meta_session()
    try:
        row = session.query(CrawlVersion).filter(
            CrawlVersion.tenant_id == tenant_id,
            CrawlVersion.id == version_id,
        ).first()
        return _row_to_dict(row, with_data=True) if row else None
    finally:
        session.close()


def delete_version(tenant_id: str, version_id: int) -> bool:
    """删除版本记录（超管清理）。"""
    session = get_meta_session()
    try:
        row = session.query(CrawlVersion).filter(
            CrawlVersion.tenant_id == tenant_id,
            CrawlVersion.id == version_id,
        ).first()
        if row is None:
            return False
        session.delete(row)
        session.commit()
        return True
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def restore_version(tenant_id: str, version_id: int,
                    emit_log: Callable[[str, str], None] | None = None) -> dict:
    """超管恢复：把版本快照 upsert 回落库表（按 source_ref，有则 UPDATE、无则 INSERT）。

    目标表不存在 → 自动建表；存在但缺快照列 → 幂等 ALTER ADD。返回恢复统计。
    版本不存在 / 无行 → 抛 ValueError（由路由转 4xx）。
    """
    import sqlalchemy as sa

    from ..db.tenant_connector import get_connector

    _log = emit_log or (lambda lv, msg: None)
    ver = get_version(tenant_id, version_id)
    if ver is None:
        raise ValueError("版本不存在")
    rows = ver.get("data") or []
    if not rows:
        raise ValueError("该版本无数据可恢复")

    target_table = ver["target_table"]
    engine = get_connector(tenant_id, ver.get("datasource_id") or None).engine

    # 列集 = 所有行键的并集，跳过 `_` 前缀内部键（如 _crawled_at）与 id
    cols = snapshot_columns(rows)

    inspector = sa.inspect(engine)
    table_exists = target_table in inspector.get_table_names()
    with engine.connect() as conn:
        if not table_exists:
            tb = build_typed_table(target_table, cols)
            tb.create(engine)
            _log("INFO", f"[crawl] 恢复建表: {target_table} ({len(cols)} 列)")
        else:
            existing = {c["name"] for c in inspector.get_columns(target_table)}
            missing = [c for c in cols if c not in existing]
            for c in missing:
                conn.execute(sa.text(f"ALTER TABLE {target_table} ADD COLUMN {c} TEXT"))
            if missing:
                conn.commit()
                _log("INFO", f"[crawl] 恢复补列: {target_table} +{','.join(missing)}")

        table = sa.Table(target_table, sa.MetaData(), autoload_with=engine)
        restored = 0
        for row in rows:
            data = {k: v for k, v in row.items() if k in cols}
            existing_row = conn.execute(
                table.select().where(table.c.source_ref == row.get("source_ref", ""))
            ).first()
            if existing_row:
                conn.execute(table.update().where(table.c.id == existing_row.id).values(**data))
            else:
                conn.execute(table.insert().values(**data))
            restored += 1
        conn.commit()

    _log("INFO", f"[crawl] 版本恢复完成: table={target_table}, rows={restored}, ver_id={version_id}")
    return {
        "restored": restored,
        "rows": len(rows),
        "target_table": target_table,
        "snapshot_at": ver["snapshot_at"],
        "version_id": version_id,
    }

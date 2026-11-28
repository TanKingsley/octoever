"""研判图谱运行台账（E8）：每次跑完落一条「统计 + 步骤摘要」。

## 为什么只存摘要

研判的**结果图不落库**（一次跑太久只会得到一张看不完的图，路线图 §9.9），
这里要回答的是**运营口径**问题：这个空间最近失败率多少、失败在哪一档、
每次跑了几步花了多久。所以：

- ✅ 存：终止原因、E4 单主因、步数、失败/空结果步数、节点/边数、耗时、逐步骤摘要；
- ⛔ 不存：节点载荷、边、行样本、`brief` 全文、模型原文；
- ⛔ 默认不存 SQL 原文（`entity_graph_run_keep_sql`，默认关）——
  台账可能被更多人看到，SQL 里带业务表名与常量。

## 失败形态

**写台账 fail-soft**（记 warning 后继续）：这是一条旁路遥测，⛔ 不能因为它把
SSE 流打断 —— 用户没拿到研判结果比少一条统计严重得多。
（对比：实体归一**判断**的写路径不 fail-soft，那是"用户点了确认"，见
`entity_graph_merge_store` 的模块注释。）

## 保留

`entity_graph_run_retention_days`（默认 30 天；0 = 不清理）。每次写入时顺手清
**本租户**过期行 —— 不需要后台任务，表按 `(tenant_id, created_at)` 有索引。
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

__all__ = [
    "count_for_tenant",
    "count_since",
    "purge_expired",
    "recent",
    "record",
    "rows_since",
    "summarize_done",
]

logger = logging.getLogger(__name__)

#: 台账里 `steps_summary` 最多保留多少步（done.steps 本身已按 steps 预算有界，
#: 这里只是给"以后预算改大"留一道闸，⛔ 不改变统计口径 —— 截断时如实带回 `steps_dropped`）。
MAX_SUMMARY_STEPS = 40
#: 单步 purpose / sql 的落库上限。
_MAX_TEXT = 200
_MAX_SQL = 500


def _session():
    from ..models.base import get_meta_session

    return get_meta_session()


def _settings():
    from ..config import settings

    return settings


def summarize_step(step: dict, *, keep_sql: bool = False) -> dict:
    """一步 ⇒ 摘要行。**只留可聚合的键**，⛔ 行样本 / 列名 / RLS 详情都不进台账。"""
    state = str(step.get("state") or "")
    out: dict[str, Any] = {
        "step_id": step.get("step_id"),
        "purpose": str(step.get("purpose") or "")[:_MAX_TEXT],
        "state": state,
        "row_count": int(step.get("row_count") or 0),
        "elapsed_ms": int(step.get("elapsed_ms") or 0),
        "llm_ms": int(step.get("llm_ms") or 0),
        "truncated": bool(step.get("truncated")),
    }
    cause = str(step.get("cause") or "")
    if cause:
        out["cause"] = cause
    if state in ("denied", "failed"):
        out["gate"] = str(step.get("gate") or "")
        out["code"] = str(step.get("code") or "")
    if step.get("degraded"):
        out["degraded"] = True
    if keep_sql:
        out["sql"] = str(step.get("sql") or "")[:_MAX_SQL]
    return out


def summarize_done(done: dict, *, keep_sql: bool = False) -> dict:
    """`done` 载荷 ⇒ 台账行字段（纯函数，便于用例钉口径）。

    🔴 三态：`stats.steps_used = 0` 是合法的（一个 SQL 都没跑就终止）；
    失败归因 `primary = ""` 表示"这轮不是失败"，⛔ 别补一个"正常"档。
    """
    stats = done.get("stats") or {}
    steps = list(done.get("steps") or [])
    summary = [summarize_step(s, keep_sql=keep_sql) for s in steps[:MAX_SUMMARY_STEPS]]
    buckets = done.get("failure_buckets") or {}
    counts = {k: int(v or 0) for k, v in (buckets.get("counts") or {}).items()}
    # 🆕 预警流三态：`labels` 块**有没有真的判**。`evaluated=False` 时把原因留下，
    # 读面据此显示「最近一次没判标签」，⛔ 不把 0 命中画成平安。
    labels_block = done.get("labels") or {}
    labels_evaluated = bool(labels_block.get("evaluated"))
    labels_reason = "；".join(
        str(s.get("reason") or "") for s in (labels_block.get("skipped") or [])
        if str(s.get("reason") or ""))[:200]
    return {
        "termination": str((done.get("termination") or {}).get("reason") or "")[:32],
        "termination_message": str(
            (done.get("termination") or {}).get("message") or "")[:255],
        "primary_cause": str(buckets.get("primary") or "")[:32],
        "failure_counts": json.dumps(counts, ensure_ascii=False),
        # 按**步状态**数，不按归因分布求和：归因的 `unknown` 里混着政策拦截，
        # 按 counts 求和会与 `denied_steps` 各算一遍（同一件事两个数）。
        "failed_steps": sum(1 for s in summary if s["state"] == "failed"),
        "denied_steps": sum(1 for s in summary if s["state"] == "denied"),
        "empty_steps": sum(1 for s in summary if s["state"] == "empty"),
        "steps_used": int(stats.get("steps_used") or 0),
        "steps_total": len(steps),
        "steps_dropped": max(0, len(steps) - MAX_SUMMARY_STEPS),
        "nodes": int(stats.get("nodes") or 0),
        "edges": int(stats.get("edges") or 0),
        "elapsed_ms": int(stats.get("elapsed_ms") or 0),
        "llm_ms": sum(int(s.get("llm_ms") or 0) for s in steps),
        "truncated": bool(done.get("truncated")),
        "prompt_version": str(done.get("prompt_version") or "")[:16],
        "steps_summary": json.dumps(summary, ensure_ascii=False),
        # 🆕 预警流三态（列可空：老行没有这个信息 ⇒ NULL = 未知，⛔ 回填 False）。
        "labels_evaluated": labels_evaluated,
        "labels_reason": labels_reason,
    }


def _tenant_of(tenant_id: Any) -> str:
    return str(tenant_id or "").strip()


def purge_expired(tenant_id: str, *, days: int | None = None) -> int:
    """删本租户超过保留期的台账行。`days <= 0` ⇒ 不清理。返回删除条数（尽力而为）。"""
    from ..models.utilities import EntityGraphRun

    tenant_id = _tenant_of(tenant_id)
    if not tenant_id:
        return 0
    if days is None:
        days = int(getattr(_settings(), "entity_graph_run_retention_days", 30) or 0)
    if int(days) <= 0:
        return 0
    cutoff = datetime.now() - timedelta(days=int(days))  # noqa: DTZ005 —— 元库本地时间口径
    session = _session()
    try:
        n = session.query(EntityGraphRun).filter(
            EntityGraphRun.tenant_id == tenant_id,
            EntityGraphRun.created_at < cutoff).delete(synchronize_session=False)
        session.commit()
        return int(n or 0)
    except Exception:  # noqa: BLE001 —— 清理失败不影响写入（下次再清）
        session.rollback()
        logger.warning("研判台账：清理过期行失败（不影响本次写入）", exc_info=True)
        return 0
    finally:
        session.close()


def record(*, tenant_id: str, username: str = "", run_id: str = "",
           request_id: str = "", question: str = "", datasource_id: str = "",
           db_name: str = "", pack_id: str = "", pack_version: str = "",
           trigger: str = "manual", plan_id: str = "",
           done: dict | None = None,
           created_at: datetime | None = None) -> dict | None:
    """写一条运行台账。**fail-soft**：任何异常只记日志并返回 `None`。

    返回写入行的字典（便于用例断言）；未启用 / 无租户 / 失败 ⇒ `None`。
    """
    tenant_id = _tenant_of(tenant_id)
    if not tenant_id:
        return None
    settings = _settings()
    if not bool(getattr(settings, "entity_graph_runs_enabled", True)):
        return None
    try:
        summary = summarize_done(done or {},
                                 keep_sql=bool(getattr(
                                     settings, "entity_graph_run_keep_sql", False)))
        row = {
            "id": uuid.uuid4().hex[:16],
            "tenant_id": tenant_id,
            "run_id": str(run_id or request_id or "")[:64],
            "username": str(username or "")[:64],
            "question": str(question or "")[:500],
            "datasource_id": str(datasource_id or "")[:64],
            "db_name": str(db_name or "")[:128],
            "pack_id": str(pack_id or "")[:64],
            "pack_version": str(pack_version or "")[:32],
            # 🆕 A9：来源三态口径 `manual` / `schedule`；空串回落 `manual`
            # （⛔ 空串会让驾驶舱的"自动 vs 手工"分组多出一个无名档）。
            "trigger": (str(trigger or "manual").strip() or "manual")[:16],
            "plan_id": str(plan_id or "")[:32],
            "created_at": created_at or datetime.now(),  # noqa: DTZ005
            **summary,
        }
        from ..models.utilities import EntityGraphRun

        session = _session()
        try:
            session.add(EntityGraphRun(**row))
            session.commit()
        finally:
            session.close()
        # 顺手清过期行（每天最多清一次的量级：台账条数 << 查询条数；失败已 fail-soft）
        purge_expired(tenant_id)
        return row
    except Exception:  # noqa: BLE001 —— 旁路遥测，⛔ 不许打断 SSE 流
        logger.warning("研判台账：写入失败（不影响本次研判结果）", exc_info=True)
        return None


def recent(tenant_id: str, *, limit: int = 50,
           offset: int = 0) -> dict[str, Any]:
    """本空间最近的运行台账（按时间倒序）。返回 `{items, total}`。

    🔴 `total` 是**本空间总条数**（分页用），不是本页条数。
    """
    from ..models.utilities import EntityGraphRun

    tenant_id = _tenant_of(tenant_id)
    limit = max(1, min(int(limit or 50), 200))
    offset = max(0, int(offset or 0))
    if not tenant_id:
        return {"items": [], "total": 0}
    session = _session()
    try:
        q = session.query(EntityGraphRun).filter(
            EntityGraphRun.tenant_id == tenant_id)
        total = q.count()
        rows = (q.order_by(EntityGraphRun.created_at.desc())
                .offset(offset).limit(limit).all())
        return {"items": [_row_dict(r) for r in rows], "total": int(total or 0)}
    finally:
        session.close()


def rows_since(tenant_id: str, since: datetime, *, limit: int = 5000) -> dict:
    """本空间**时间窗内**的台账行（按时间正序，供聚合/趋势）。

    - `total` 是窗口内总条数；`truncated` = 超过 `limit` 被截（聚合要认真对待它，
      ⛔ 把「只统计了一部分」说成「全窗口」）。
    - 正序：趋势按日期从左到右画，调用方不必再排。
    """
    from ..models.utilities import EntityGraphRun

    tenant_id = _tenant_of(tenant_id)
    limit = max(1, int(limit or 5000))
    if not tenant_id:
        return {"items": [], "total": 0, "truncated": False}
    session = _session()
    try:
        q = session.query(EntityGraphRun).filter(
            EntityGraphRun.tenant_id == tenant_id,
            EntityGraphRun.created_at >= since)
        total = q.count()
        rows = (q.order_by(EntityGraphRun.created_at.asc())
                .limit(limit).all())
        return {"items": [_row_dict(r) for r in rows],
                "total": int(total or 0),
                "truncated": int(total or 0) > len(rows)}
    finally:
        session.close()


def count_for_tenant(tenant_id: str) -> int:
    """本空间台账条数（体检 / 用例用）。"""
    from ..models.utilities import EntityGraphRun

    tenant_id = _tenant_of(tenant_id)
    if not tenant_id:
        return 0
    session = _session()
    try:
        return int(session.query(EntityGraphRun).filter(
            EntityGraphRun.tenant_id == tenant_id).count() or 0)
    finally:
        session.close()


def count_since(tenant_id: str, plan_id: str, since: datetime) -> int:
    """某个计划在 `since` 之后跑了多少次（每日上限用）。

    🔴 按 `plan_id` 数，⛔ 不按 `trigger="schedule"` 数：手工「试跑一次」也写
    台账且同样带 `plan_id` —— 它是真花了钱的模型调用，不该从成本闸里漏掉。
    `plan_id` 为空 ⇒ `0`（⛔ 不要把"没有计划"当成"某个计划"）。
    """
    from ..models.utilities import EntityGraphRun

    tenant_id = _tenant_of(tenant_id)
    plan_id = str(plan_id or "").strip()
    if not tenant_id or not plan_id:
        return 0
    session = _session()
    try:
        return int(session.query(EntityGraphRun).filter(
            EntityGraphRun.tenant_id == tenant_id,
            EntityGraphRun.plan_id == plan_id,
            EntityGraphRun.created_at >= since).count() or 0)
    finally:
        session.close()


def _row_dict(row) -> dict:
    try:
        steps = json.loads(row.steps_summary) if row.steps_summary else []
    except (TypeError, ValueError):
        steps = []
    return {
        "id": row.id,
        "run_id": row.run_id or "",
        "username": row.username or "",
        "question": row.question or "",
        "datasource_id": row.datasource_id or "",
        "db_name": row.db_name or "",
        "pack_id": row.pack_id or "",
        "pack_version": row.pack_version or "",
        "trigger": getattr(row, "trigger", "") or "manual",
        "plan_id": getattr(row, "plan_id", "") or "",
        # 🆕 预警流三态：`None` = 升级前的老行（未知），⛔ 当 False。
        "labels_evaluated": getattr(row, "labels_evaluated", None),
        "labels_reason": getattr(row, "labels_reason", "") or "",
        "termination": row.termination or "",
        "termination_message": row.termination_message or "",
        "primary_cause": row.primary_cause or "",
        "failure_counts": json.loads(row.failure_counts) if row.failure_counts else {},
        "failed_steps": int(row.failed_steps or 0),
        "denied_steps": int(row.denied_steps or 0),
        "empty_steps": int(row.empty_steps or 0),
        "steps_used": int(row.steps_used or 0),
        "steps_total": int(row.steps_total or 0),
        "steps_dropped": int(row.steps_dropped or 0),
        "nodes": int(row.nodes or 0),
        "edges": int(row.edges or 0),
        "elapsed_ms": int(row.elapsed_ms or 0),
        "llm_ms": int(row.llm_ms or 0),
        "truncated": bool(row.truncated),
        "prompt_version": row.prompt_version or "",
        "steps": steps,
        "created_at": row.created_at.isoformat() if row.created_at else "",
    }

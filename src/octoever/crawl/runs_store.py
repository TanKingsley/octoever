"""爬虫任务表 crawl_runs 读写 —— 持久化运行记录（任务历史页数据源）。

一次「立即抓取」（trigger=manual）或定时调度（trigger=schedule）对应一条任务行：
start_run 写 running 行，任务执行完 finish_run 回写状态/抓取数/产出/错误/落库目标。
与 crawl_versions 同走 meta 库 get_meta_session 模式，append-only 无界历史独立建表。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, time as dtime

from ..models.base import get_meta_session
from ..models.crawl import CrawlRun

logger = logging.getLogger(__name__)


def _parse_failed(raw: str) -> list:
    """失败 URL 样本：Text 列存 JSON 字符串，读回解析为 [{url, reason}]（容错空/损坏）。"""
    if not raw:
        return []
    try:
        arr = json.loads(raw)
        return arr if isinstance(arr, list) else []
    except Exception:
        logger.warning("crawl_runs.failed_urls JSON 解析失败，已忽略")
        return []


def _row_to_dict(r: CrawlRun) -> dict:
    return {
        "id": r.id,
        "tenant_id": r.tenant_id,
        "source_id": r.source_id,
        "source_name": r.source_name,
        "status": r.status,
        "trigger": r.trigger,
        "started_at": str(r.started_at) if r.started_at else "",
        "finished_at": str(r.finished_at) if r.finished_at else "",
        "fetched": r.fetched or 0,
        "produced": r.produced or 0,
        "error": r.error or "",
        "target_table": r.target_table or "",
        "datasource_id": r.datasource_id or "",
        "failed_urls": _parse_failed(r.failed_urls or ""),
    }


def start_run(tenant_id: str, source_id: str, source_name: str, trigger: str) -> int:
    """写一条 running 任务行，返回 run_id（作为版本快照的 task_id 血缘键）。"""
    session = get_meta_session()
    try:
        run = CrawlRun(
            tenant_id=tenant_id,
            source_id=source_id,
            source_name=(source_name or "")[:128],
            status="running",
            trigger=(trigger or "manual")[:20],
            started_at=datetime.now(),
            finished_at=None,
            fetched=0,
            produced=0,
            error="",
            target_table="",
            datasource_id="",
        )
        session.add(run)
        session.commit()
        session.refresh(run)
        return run.id
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def finish_run(run_id: int, *, status: str, fetched: int, produced: int,
               error: str = "", target_table: str = "", datasource_id: str = "",
               failed_urls: list | None = None) -> None:
    """任务执行完毕回写：状态/抓取/产出/错误/落库目标 + finished_at。

    `failed_urls`：失败 URL 样本 `[{url, reason}]`，JSON 序列化存 Text 列。
    """
    session = get_meta_session()
    try:
        row = session.query(CrawlRun).filter(CrawlRun.id == run_id).first()
        if row is None:
            return
        row.status = (status or "success")[:20]
        row.finished_at = datetime.now()
        row.fetched = int(fetched or 0)
        row.produced = int(produced or 0)
        row.error = (error or "")[:2000]
        row.target_table = (target_table or "")[:128]
        row.datasource_id = (datasource_id or "")[:64]
        row.failed_urls = json.dumps(failed_urls or [], ensure_ascii=False)[:8000]
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _sum_fetched_today(tenant_id: str) -> int:
    """今天（本地自然日 00:00 起）该租户 crawl_runs.fetched 之和（配额用量口径）。"""
    from sqlalchemy import func
    start = datetime.combine(datetime.now().date(), dtime.min)
    session = get_meta_session()
    try:
        total = session.query(func.coalesce(func.sum(CrawlRun.fetched), 0)).filter(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.started_at >= start,
        ).scalar()
        return int(total or 0)
    finally:
        session.close()


def list_runs(tenant_id: str, source_id: str | None = None, limit: int = 100) -> list[dict]:
    """任务列表，started_at 倒序。可按 source_id 过滤（空 = 全部）。"""
    session = get_meta_session()
    try:
        q = session.query(CrawlRun).filter(CrawlRun.tenant_id == tenant_id)
        if source_id:
            q = q.filter(CrawlRun.source_id == source_id)
        rows = q.order_by(CrawlRun.started_at.desc(), CrawlRun.id.desc()).limit(
            max(1, min(int(limit), 500))
        ).all()
        return [_row_to_dict(r) for r in rows]
    finally:
        session.close()


def get_run(tenant_id: str, run_id: int) -> dict | None:
    """任务详情。不存在 / 非本空间返回 None。"""
    session = get_meta_session()
    try:
        row = session.query(CrawlRun).filter(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.id == run_id,
        ).first()
        return _row_to_dict(row) if row else None
    finally:
        session.close()

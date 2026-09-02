"""crawl_seen 表读写 —— 持续增量抓取的源级「已见 URL」基线账本。

source.incremental=true 且类型 ∈ (list_page, sitemap) 时，每次运行**前**把该源整集读进
内存作 diff（只抓未见过的新 detail），运行**收尾**把新抓 URL 追加进表 → 后续轮不重复抓。

与 crawl_runs/crawl_versions 同走 meta 库 get_meta_session 模式（append-only 无界历史
独立建表，塞 Tenant.config JSON cell 会让每次 update_runtime 深拷贝整 cell + 行锁）。

去重放本层（crawl_seen.url 无跨方言 utf8mb4 唯一键）：add 时若调用方已装载基线集
（runner run 开头 load_seen_urls 过）可传 `skip` 直接 diff，否则按源查存量集。同源并发
由调度/手动单飞守卫；重复行仅属崩溃兜底，读整集为 set 不受影响、无害。
"""

from __future__ import annotations

import logging
from datetime import datetime

from ..models.base import get_meta_session
from ..models.crawl import CrawlSeen

logger = logging.getLogger(__name__)


def load_seen_urls(tenant_id: str, source_id: str) -> set[str]:
    """返回该源「已见 URL」整集（增量 run 开头的 diff 基线）。"""
    session = get_meta_session()
    try:
        rows = session.query(CrawlSeen.url).filter(
            CrawlSeen.tenant_id == tenant_id,
            CrawlSeen.source_id == source_id,
        ).all()
        return {r[0] for r in rows if r[0]}
    finally:
        session.close()


def add_seen_urls(tenant_id: str, source_id: str, urls: list[str],
                  skip: set[str] | None = None) -> int:
    """把本次新抓的 detail URL 追加进基线，返回实际插入条数。

    `skip`：调用方已装载的存量集（runner run 开头 load_seen_urls 的结果）——传了直接
    diff，省一次重复读；不传则按源查存量集去重。失败 URL 不入表（下轮仍会重试）。
    """
    urls = [str(u).strip() for u in (urls or []) if u and str(u).strip()]
    if not urls:
        return 0
    if skip is None:
        skip = load_seen_urls(tenant_id, source_id)
    fresh = [u for u in dict.fromkeys(urls) if u not in skip]
    if not fresh:
        return 0
    now = datetime.now()
    session = get_meta_session()
    try:
        session.add_all([
            CrawlSeen(tenant_id=tenant_id, source_id=source_id, url=u, first_seen_at=now)
            for u in fresh
        ])
        session.commit()
        return len(fresh)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def count_seen_urls(tenant_id: str, source_id: str) -> int:
    """该源基线规模（详情页/API 展示「已见 N 条」）。"""
    session = get_meta_session()
    try:
        return int(session.query(CrawlSeen.id).filter(
            CrawlSeen.tenant_id == tenant_id,
            CrawlSeen.source_id == source_id,
        ).count() or 0)
    finally:
        session.close()


def clear_seen_urls(tenant_id: str, source_id: str) -> int:
    """重置该源基线（删除全部已见 URL）→ 下一次运行恢复全量重抓。返回删除条数。"""
    session = get_meta_session()
    try:
        rows = session.query(CrawlSeen).filter(
            CrawlSeen.tenant_id == tenant_id,
            CrawlSeen.source_id == source_id,
        ).all()
        n = len(rows)
        for row in rows:
            session.delete(row)
        session.commit()
        return n
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

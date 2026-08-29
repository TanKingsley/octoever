"""租户级每日抓取配额 —— 用量计数 + 预算计算 + 运行前拦截。

口径：每日抓取量 = 当天（本地自然日 00:00 起）crawl_runs.fetched 之和。
crawl_quota_daily_pages=0 → 每日无限（默认，行为零变化）。

- launch_run 启动前查预算：剩余 ≤ 0 → 拒绝启动（手动端点 429 / 调度器跳过）；
- run_crawl 收到 fetch_budget：单次运行被限到「当日剩余预算」，预算跑满即优雅停止（不报错，
  已抓部分照常落库），stats.quota_hit=True 供前端/日志提示。
"""

from __future__ import annotations

import logging
from datetime import datetime, time as dtime

from ..config import settings

logger = logging.getLogger(__name__)


def daily_pages() -> int:
    """每日配额（页数）：>0 表示启用，0=每日无限。"""
    return max(0, int(settings.crawl_quota_daily_pages or 0))


def used_today(tenant_id: str) -> int:
    """今天（本地自然日）已抓取页数：crawl_runs.fetched 之和（started_at >= 今日 00:00）。"""
    from .runs_store import _sum_fetched_today  # 懒 import 防环（quota ← runs_store）
    return _sum_fetched_today(tenant_id)


def remaining(tenant_id: str) -> int | None:
    """当日剩余可抓取页数；None=每日无限（配额未启用）。"""
    cap = daily_pages()
    if cap <= 0:
        return None
    return max(0, cap - used_today(tenant_id))


def budget(tenant_id: str) -> int | None:
    """启动一次运行的抓取预算（None=不限）；≤0 表示当日配额已用尽。"""
    return remaining(tenant_id)


class QuotaExceeded(RuntimeError):
    """当日抓取配额已用尽：手动端点转 429；调度器按 RuntimeError 拦截跳过。"""

"""爬虫定时调度器 —— asyncio 原生实现，每分钟检查一次。

消费采集源的 `schedule` 字段（前端形态：daily 每天定时 / cron 表达式 / manual 仅手动）：
- 仅 `status==approved` 且 `enabled` 的源参与调度；
- daily → 每天 `schedule.hour:00` 触发；cron → 标准 5 字段 cron（共享 utils.cron.cron_match，与抽取调度同实现）；
- manual / 其他 → 永不触发（等同仅手动抓取）；
- 重叠保护：同源仍在 running（_run_state）跳过本次；
- 同分钟防双跑：_last_triggered 内存去重（重启/抖动不会同分钟重复触发）。

镜像 extraction/scheduler.py 的 _loop/_tick 形态，与「立即抓取」共用 crawl/runner.launch_run，
因此定时触发的运行同样落 crawl_runs 任务行 + 版本快照 + 落库表。
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time

from ..config import settings
from ..utils.cron import cron_match as _cron_match  # 共享标准 5 字段 cron 匹配（与 extraction 同实现，无漂移）
from .runner import is_running, launch_run
from .source_store import STATUS_APPROVED, get_crawl_source_store
from .versioning import cleanup_expired_versions

logger = logging.getLogger(__name__)


class CrawlScheduler:
    """爬虫定时调度器：每分钟 tick 一次，触发到点的已启用采集源。"""

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id
        self._running = False
        self._task: asyncio.Task | None = None
        self._last_triggered: dict[str, str] = {}  # source_id -> "YYYY-MM-DD HH:MM"（同分钟防双跑）
        self._last_cleanup_day = ""  # "YYYY-MM-DD"，每日最多跑一次 TTL 清理

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        logger.info("⏰ 爬虫定时调度器已启动 (每分钟检查, tenant=%s)", self._tenant_id)

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("⏰ 爬虫定时调度器已停止 (tenant=%s)", self._tenant_id)

    async def _loop(self) -> None:
        while self._running:
            try:
                await self._tick()
            except Exception as e:
                logger.warning(f"爬虫定时调度异常: {e}")
            await asyncio.sleep(60)

    async def _tick(self) -> None:
        now = time.localtime()
        minute_key = time.strftime("%Y-%m-%d %H:%M", now)
        self._maybe_cleanup(now)
        for source in get_crawl_source_store().list(self._tenant_id):
            if source.get("status") != STATUS_APPROVED or not source.get("enabled"):
                continue
            sched = source.get("schedule") or {}
            if not self._due(sched, now):
                continue
            sid = source.get("id")
            if self._last_triggered.get(sid) == minute_key:
                continue  # 本分钟已触发过
            if is_running(sid):
                continue  # 重叠保护：仍在运行则跳过本次
            self._last_triggered[sid] = minute_key
            logger.info("⏰ 爬虫定时触发: [%s] @ %s", source.get("name"), minute_key)
            try:
                await launch_run(source, self._tenant_id, trigger="schedule")
            except RuntimeError as e:
                logger.warning("⏰ 爬虫定时触发被拦截 [%s]: %s", source.get("name"), e)
            except Exception as e:
                logger.error("⏰ 爬虫定时触发失败 [%s]: %s", source.get("name"), type(e).__name__)

    def _due(self, sched: dict, now: time.struct_time) -> bool:
        """前端调度类型：daily（每天 hour:00）/ cron（5 字段）/ manual（永不）。"""
        t = (sched.get("type") or "").strip().lower()
        if t == "daily":
            return now.tm_hour == int(sched.get("hour", 8) or 8) and now.tm_min == 0
        if t == "cron":
            cron = (sched.get("cron") or "").strip()
            return bool(cron) and _cron_match(cron, now)
        return False  # manual / off / 未知

    def _maybe_cleanup(self, now: time.struct_time) -> None:
        """每日一次：按 crawl_snapshot_ttl_days 清理超期版本快照（0=关闭）。"""
        day = time.strftime("%Y-%m-%d", now)
        if day == self._last_cleanup_day:
            return
        self._last_cleanup_day = day
        ttl = settings.crawl_snapshot_ttl_days
        if not ttl or ttl <= 0:
            return
        try:
            n = cleanup_expired_versions(self._tenant_id, ttl)
            if n:
                logger.info("⏰ 快照 TTL 清理: tenant=%s, days=%s, deleted=%s", self._tenant_id, ttl, n)
        except Exception as e:
            logger.warning("⏰ 快照 TTL 清理失败: %s", e)


# ── 全局单例 ──

_schedulers: dict[str, CrawlScheduler] = {}
_scheduler_lock = threading.Lock()


def get_crawl_scheduler(tenant_id: str = "default") -> CrawlScheduler:
    with _scheduler_lock:
        if tenant_id not in _schedulers:
            _schedulers[tenant_id] = CrawlScheduler(tenant_id=tenant_id)
        return _schedulers[tenant_id]

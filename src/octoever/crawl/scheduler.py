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
from datetime import datetime, time as dtime, timedelta

from ..config import settings
from ..utils.cron import cron_match as _cron_match  # 共享标准 5 字段 cron 匹配（与 extraction 同实现，无漂移）
from . import metrics
from .access import site_health_paused  # 纯谓词（B 轮站点级暂停判定，不触发 DB）
from .anticrawl import is_source_paused
from .artifacts import cleanup_expired_export
from .handoff import cleanup_expired_handoffs
from .locks import distributed_lock
from .quota import QuotaExceeded, budget
from .runner import get_running_run_ids, is_running, launch_run
from .runs_store import (claim_due_retry, cleanup_expired_tasks, list_due_retries,
                         mark_stale_runs, reschedule_retry)
from .source_store import STATUS_APPROVED, get_crawl_source_store
from .versioning import cleanup_expired_versions

logger = logging.getLogger(__name__)


def _continuous_enabled() -> bool:
    """真·单行持续任务开关：开 → 定时/重试轮次复用常驻父行；关 → 退回旧语义每轮新行。"""
    return bool(settings.crawl_continuous_schedule)


def _next_local_midnight() -> datetime:
    """下一个本地自然日 00:00 —— 每日配额重置点（B11 防死循环）。

    配额耗尽时把到期重试行退避到这里，替代原「每 5 分钟重排一次、整天死循环」：
    每日配额当天不会恢复，只有跨过自然日 0 点才真正具备重试条件。
    """
    tomorrow = datetime.now().date() + timedelta(days=1)
    return datetime.combine(tomorrow, dtime.min)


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
        # 分布式锁（P0 生产加固）：多实例下同一租户每轮只有一个实例的 tick 生效。
        # timeout=0 非阻塞 —— 拿不到锁 = 另有实例本轮已 tick，直接跳过防双触发。
        async with distributed_lock(f"crawl:scheduler:{self._tenant_id}", timeout=0) as acquired:
            if not acquired:
                return
            now = time.localtime()
            minute_key = time.strftime("%Y-%m-%d %H:%M", now)
            self._maybe_cleanup(now)
            due_skipped = 0  # 到期但未启动（运行重叠/锁/配额拦截）→ 近似队列深度
            # 🔴 能力闸门（商业分层）**只包住「源触发」这一段**。
            #
            # 绝不能写成 _tick 开头 `return`：`_retry_due_runs` 在本段**之后**（下面一行），
            # 开头 return 会把禁用租户的**全部到期重试**一起杀掉 —— 正面违反决策 D2，
            # 且验收项「关掉 crawl 后已排队的 retry 仍然执行」会当场变红。
            #
            # 另外这里也不逐源 raise：逐源 raise 会让 due_skipped 随租户的采集源数量每分钟累加，
            # 经 metrics.set_queue_depth 表现为「队列积压」—— 一个已关闭的租户在监控上看起来像在积压。
            # 整段跳过 ⇒ due_skipped 恒 0，监控口径干净。
            from ..utils.tenant_features import is_enabled
            if is_enabled(self._tenant_id, "crawl"):
                # B 轮：每 tick 一次站点 access 装载 → {ds_id: health} 映射（热循环禁逐源 effective/DB 查）。
                # 装载失败降级为空映射（站点暂停按未暂停处理，本次 tick 保守放行，下轮再试）。
                site_health_map: dict[str, dict] = {}
                try:
                    from .data_source_store import get_data_source_store
                    for _ds in get_data_source_store().list(self._tenant_id):
                        _ac = _ds.get("access")
                        if isinstance(_ac, dict) and isinstance(_ac.get("health"), dict):
                            site_health_map[_ds["id"]] = _ac["health"]
                except Exception as e:
                    logger.warning("⏰ 站点 health 映射装载失败（本轮站点暂停按未暂停处理）: %s", e)
                for source in get_crawl_source_store().list(self._tenant_id):
                    if source.get("status") != STATUS_APPROVED or not source.get("enabled"):
                        continue
                    if is_source_paused(source) or site_health_paused(
                            site_health_map.get((source.get("data_source_id") or "").strip())):
                        due_skipped += 1  # 源级或所属站点级反爬暂停冷却期：跳过本轮（到期自动放行）
                        continue
                    sched = source.get("schedule") or {}
                    if not self._due(sched, now):
                        continue
                    sid = source.get("id")
                    if self._last_triggered.get(sid) == minute_key:
                        continue  # 本分钟已触发过
                    if is_running(sid):
                        due_skipped += 1  # 重叠保护：仍在运行则跳过本次
                        continue
                    self._last_triggered[sid] = minute_key
                    logger.info("⏰ 爬虫定时触发: [%s] @ %s", source.get("name"), minute_key)
                    try:
                        # 真·单行持续任务：有定时源走常驻父行复用（crawl_continuous_schedule 开时），
                        # 每轮不新建 crawl_runs 行，只写 crawl_run_rounds 账本并累加父行。
                        await launch_run(source, self._tenant_id, trigger="schedule",
                                         continuous=_continuous_enabled())
                    except RuntimeError as e:
                        due_skipped += 1  # 配额/单飞锁等拦截 → 下轮再试
                        logger.warning("⏰ 爬虫定时触发被拦截 [%s]: %s", source.get("name"), e)
                    except Exception as e:
                        logger.error("⏰ 爬虫定时触发失败 [%s]: %s", source.get("name"), type(e).__name__)
            # 🔴 重试阶段**在闸门之外**，始终执行（D2：已进入系统的工作要走完）。
            await self._retry_due_runs(minute_key)
            metrics.set_queue_depth(self._tenant_id, due_skipped)

    async def _retry_due_runs(self, minute_key: str) -> None:
        """重试阶段（P0 生产加固）：捞起到期失败行重新 launch（trigger=schedule_retry）。

        - 原子 `claim_due_retry` 防多实例重复捞起（谁 rowcount==1 谁 launch）；
        - 新任务行继承原行 `retry_count` → 链式全局上限（max_retries 跨行累计）；
        - 源已删/停用 → 留行等终局（不自动重试）；
        - 配额耗尽（含 claim 后竞态）→ 退避到下一个本地自然日 00:00（每日配额重置点）再试，
          而非每 5 分钟空转重排（B11 防死循环：每日配额当天不会恢复）；
        - 与正常调度阶段共用 `_last_triggered` 同分钟防双跑。
        """
        rows = list_due_retries(self._tenant_id)
        if not rows:
            return
        for row in rows:
            sid = row.get("source_id", "")
            if not sid:
                continue
            if is_running(sid):
                continue  # 重叠保护
            if self._last_triggered.get(sid) == minute_key:
                continue  # 本分钟已触发过（正常调度或前一个重试）
            source = get_crawl_source_store().get(self._tenant_id, sid)
            if source is None:
                continue  # 源已删除：留行展示终局，不重试
            if source.get("status") != STATUS_APPROVED or not source.get("enabled"):
                continue  # 源已停用：不自动重试
            # B 轮：源级或所属站点级暂停都不自动重试（避免空耗配额与对方资源）。
            # 重试逐行低频 → 直接 effective_source（一次合并站点 health）判定，无需 tick 级映射。
            from .access import effective_source
            if is_source_paused(effective_source(source, self._tenant_id)):
                continue
            remain = budget(self._tenant_id)
            if remain is not None and remain <= 0:
                # B11：配额耗尽退避到配额重置点（下一个本地自然日 00:00）而非每 5 分钟空转。
                # 每日配额当天不会恢复，原实现把到期重试行每 5 分钟重排一次、整天死循环不落终局。
                when = _next_local_midnight()
                reschedule_retry(row["id"], when)
                logger.warning("⏰ 爬虫重试遇配额耗尽，退避到 %s 再试（B11 防死循环）: 源=%s",
                               when.strftime("%m-%d %H:%M"), source.get("name"))
                continue  # 配额重置点恢复后再试
            if not claim_due_retry(row["id"]):
                continue  # 已被其他实例捞走
            self._last_triggered[sid] = minute_key
            attempt = int(row.get("retry_count") or 0) + 1
            logger.info("⏰ 爬虫重试触发: [%s] 原任务=%s 第 %s 次尝试", source.get("name"), row["id"], attempt)
            try:
                # 持续任务父行的自动重试：复用同一父行（不再另开行），
                # 失败计数在父行单行上由 finish_continuous_round 累加。
                if row.get("continuous") and _continuous_enabled():
                    await launch_run(source, self._tenant_id, trigger="schedule_retry",
                                     continuous=True, reuse_run_id=row.get("id"))
                else:
                    await launch_run(source, self._tenant_id, trigger="schedule_retry",
                                     initial_retry_count=int(row.get("retry_count") or 0))
            except QuotaExceeded:
                # B11：claim 后 launch 时配额被并发耗尽（竞态）→ 同退避到配额重置点，
                # 而非每 5 分钟重排（当天配额不会恢复，空转死循环）。
                when = _next_local_midnight()
                reschedule_retry(row["id"], when)
                logger.warning("⏰ 爬虫重试遇配额竞态，退避到 %s 再试（B11 防死循环）: 源=%s",
                               when.strftime("%m-%d %H:%M"), source.get("name"))
            except RuntimeError as e:
                # 单飞锁/正在抓取等瞬时拦截：已 claim 的重试不能静默丢 → 短退避重排
                reschedule_retry(row["id"], datetime.now() + timedelta(minutes=5))
                logger.warning("⏰ 爬虫重试被拦截 [%s]: %s", source.get("name"), e)
            except Exception as e:
                logger.error("⏰ 爬虫重试失败 [%s]: %s", source.get("name"), type(e).__name__)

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
        """每日一次：(1) 快照 TTL 清理（crawl_snapshot_ttl_days，0=关闭）；
        (2) 清扫崩溃残留的 running 任务行（P0 生产加固，与 TTL 开关无关）。
        """
        day = time.strftime("%Y-%m-%d", now)
        if day == self._last_cleanup_day:
            return
        self._last_cleanup_day = day
        ttl = settings.crawl_snapshot_ttl_days
        if ttl and ttl > 0:
            try:
                n = cleanup_expired_versions(self._tenant_id, ttl)
                if n:
                    logger.info("⏰ 快照 TTL 清理: tenant=%s, days=%s, deleted=%s", self._tenant_id, ttl, n)
            except Exception as e:
                logger.warning("⏰ 快照 TTL 清理失败: %s", e)
        # 任务台账 TTL（B5-A①）：crawl_runs/rounds/seen 超期清理（crawl_tasks_ttl_days，0=关闭）
        ttl = settings.crawl_tasks_ttl_days
        if ttl and ttl > 0:
            try:
                runs_n, rounds_n, seen_n = cleanup_expired_tasks(self._tenant_id, ttl)
                if runs_n or rounds_n or seen_n:
                    logger.info("⏰ 任务台账 TTL 清理: tenant=%s, days=%s, runs=%s rounds=%s seen=%s",
                                self._tenant_id, ttl, runs_n, rounds_n, seen_n)
            except Exception as e:  # noqa: BLE001 单日清理失败不阻断本轮 tick 其余
                logger.warning("⏰ 任务台账 TTL 清理失败: %s", e)
        # 联动事件 TTL（crawl_handoff_ttl_days，0=关闭）：终局按 TTL、挂起按 2×TTL 当孤儿收走
        # ⚠️ 与上面两段一样，单段失败只 WARN —— 清理是维护动作，绝不能拖垮本轮 tick。
        try:
            n_term, n_orphan = cleanup_expired_handoffs(self._tenant_id, settings.crawl_handoff_ttl_days)
            if n_term or n_orphan:
                logger.info("⏰ 联动事件 TTL 清理: tenant=%s, days=%s, terminal=%s orphan=%s",
                            self._tenant_id, settings.crawl_handoff_ttl_days, n_term, n_orphan)
        except Exception as e:  # noqa: BLE001 单日清理失败不阻断本轮 tick 其余
            logger.warning("⏰ 联动事件 TTL 清理失败: %s", e)
        try:
            n = mark_stale_runs(self._tenant_id, settings.crawl_stale_run_hours,
                                exclude_run_ids=get_running_run_ids())
            if n:
                logger.info("⏰ stale running 清扫: tenant=%s, 标记失效=%s", self._tenant_id, n)
        except Exception as e:
            logger.warning("⏰ stale running 清扫失败: %s", e)
        # 文件输出产物 TTL 清理（output.mode=file，crawl_export_ttl_days，0=关闭）
        try:
            n = cleanup_expired_export(self._tenant_id, settings.crawl_export_ttl_days)
            if n:
                logger.info("⏰ 导出产物 TTL 清理: tenant=%s, deleted=%s", self._tenant_id, n)
        except Exception as e:
            logger.warning("⏰ 导出产物 TTL 清理失败: %s", e)
        # 反爬暂停冷却到期的源：清掉过期 paused 标志（读侧 is_source_paused 已惰性放行，此处整理状态）
        try:
            from .anticrawl import _lazy_clear_expired
            store = get_crawl_source_store()
            cleared = 0
            for s in store.list(self._tenant_id):
                fresh = _lazy_clear_expired(s)
                if fresh:
                    store.update_runtime(self._tenant_id, s.get("id", ""), {"anti_crawl": fresh})
                    cleared += 1
            if cleared:
                logger.info("⏰ 反爬暂停过期清除: tenant=%s, 清除=%s", self._tenant_id, cleared)
        except Exception as e:
            logger.warning("⏰ 反爬暂停过期清除失败: %s", e)
        # B 轮：站点级反爬暂停冷却到期的站点：清 ds.access.health 过期 paused（读侧已惰性放行）
        try:
            from .data_source_store import get_data_source_store
            from .access import lazy_clear_expired_site_health
            ds_store = get_data_source_store()
            cleared = 0
            for _ds in ds_store.list(self._tenant_id):
                patch = lazy_clear_expired_site_health(_ds)
                if patch:
                    ds_store.set_access_health(self._tenant_id, _ds["id"], patch)
                    cleared += 1
            if cleared:
                logger.info("⏰ 站点反爬暂停过期清除: tenant=%s, 清除=%s", self._tenant_id, cleared)
        except Exception as e:
            logger.warning("⏰ 站点反爬暂停过期清除失败: %s", e)


# ── 全局单例 ──

_schedulers: dict[str, CrawlScheduler] = {}
_scheduler_lock = threading.Lock()


def get_crawl_scheduler(tenant_id: str = "default") -> CrawlScheduler:
    with _scheduler_lock:
        if tenant_id not in _schedulers:
            _schedulers[tenant_id] = CrawlScheduler(tenant_id=tenant_id)
        return _schedulers[tenant_id]

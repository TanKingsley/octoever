"""
租户注册中心 —— 管理 per-tenant 后台任务生命周期。

每个租户首次被 API 命中时，延迟启动其 ExtractingScheduler + ScheduleEngine。
后台任务（成本巡检、文件清理等）通过 iter_active() 遍历所有活跃租户。
"""

from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)


class TenantRegistry:
    """租户注册中心：跟踪活跃租户并管理后台任务启停。"""

    def __init__(self):
        self._active: dict[str, bool] = {}
        self._lock = asyncio.Lock()

    async def ensure_active(self, tenant_id: str) -> None:
        """幂等启动：首次为 tenant_id 启动后台任务，后续调用跳过。"""
        if tenant_id in self._active:
            return

        async with self._lock:
            if tenant_id in self._active:
                return

            try:
                # ── 1. 定时调度器 ──
                from octoever.extraction.scheduler import get_extraction_scheduler
                sched = get_extraction_scheduler(tenant_id)
                await sched.start()

                # ── 1b. 爬虫定时调度器（消费采集源 schedule） ──
                from octoever.crawl.scheduler import get_crawl_scheduler
                await get_crawl_scheduler(tenant_id).start()

                # ── 1c. 定期报告调度器（B1d：消费 report_plans） ──
                # 与上面两个**同一个 60s tick 家族**，但去重靠计划表的 `last_fired_key`
                # 而不是历史数组（见 report/scheduler.py 模块 docstring）。
                from octoever.report.scheduler import get_report_scheduler
                await get_report_scheduler(tenant_id).start()

                # ── 1d. 研判自动计划调度器（A9：消费 `investigation_plans`） ──
                # 🔴 计划存 Tenant.config，执行身份 = 创建者；模块门在 tick 里自己判
                # （调度器绕过 HTTP 门）。见 entity_graph/scheduler.py 模块 docstring。
                from octoever.entity_graph.scheduler import get_investigation_scheduler
                await get_investigation_scheduler(tenant_id).start()

                # ── 2. 任务调度引擎 + 提取引擎 ──
                from octoever.schedule.engine import get_schedule_engine
                from octoever.extraction.engine import get_extraction_engine
                sched_engine = await get_schedule_engine(tenant_id)
                ext_engine = get_extraction_engine(tenant_id)
                # origin="dequeue"：出队回调拉起的是**入队那刻就已进入系统**的任务（决策 D2 放行）
                sched_engine.set_executor(lambda tid, eng=ext_engine: eng.run_task(tid, origin="dequeue"))
                sched_engine.start()

                self._active[tenant_id] = True
                logger.info(f"🐙 租户 [{tenant_id}] 后台任务已启动 "
                            f"(调度器 + 任务引擎)")
            except Exception as e:
                logger.error(f"🐙 租户 [{tenant_id}] 后台任务启动失败: {e}")

    def iter_active(self) -> list[str]:
        """返回所有已启动后台任务的租户 ID 列表。"""
        return list(self._active.keys())

    async def shutdown(self) -> None:
        """停止所有活跃租户的后台任务（提取调度器 + 任务调度引擎）。"""
        for tenant_id in list(self._active.keys()):
            try:
                from octoever.extraction.scheduler import get_extraction_scheduler
                await get_extraction_scheduler(tenant_id).stop()
            except Exception as e:
                logger.warning(f"停止租户 [{tenant_id}] 提取调度器失败: {e}")
            try:
                from octoever.schedule.engine import get_schedule_engine
                engine = await get_schedule_engine(tenant_id)
                engine.stop()
            except Exception as e:
                logger.warning(f"停止租户 [{tenant_id}] 调度引擎失败: {e}")
            try:
                from octoever.crawl.scheduler import get_crawl_scheduler
                await get_crawl_scheduler(tenant_id).stop()
            except Exception as e:
                logger.warning(f"停止租户 [{tenant_id}] 爬虫调度器失败: {e}")
            try:
                from octoever.report.scheduler import get_report_scheduler
                await get_report_scheduler(tenant_id).stop()
            except Exception as e:
                logger.warning(f"停止租户 [{tenant_id}] 报告调度器失败: {e}")
            try:
                from octoever.entity_graph.scheduler import get_investigation_scheduler
                await get_investigation_scheduler(tenant_id).stop()
            except Exception as e:
                logger.warning(f"停止租户 [{tenant_id}] 研判调度器失败: {e}")
        self._active.clear()
        logger.info("🐙 所有租户后台任务已停止")


def ensure_tenant_active(tenant_id: str) -> None:
    """同步 fire-and-forget：从 get_tenant() 中调用，为首次命中的租户启动后台任务。

    内部检查 _active 标志，幂等 —— 已激活租户立即返回。
    """
    try:
        loop = asyncio.get_running_loop()
        reg = get_tenant_registry()
        if tenant_id not in reg._active:
            loop.create_task(reg.ensure_active(tenant_id))
    except RuntimeError:
        pass  # 无事件循环（测试/同步上下文）


# ── 全局单例 ──

_registry: TenantRegistry | None = None


def get_tenant_registry() -> TenantRegistry:
    global _registry
    if _registry is None:
        _registry = TenantRegistry()
    return _registry

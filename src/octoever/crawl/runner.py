"""爬虫运行启动器 —— 手动「立即抓取」与定时调度共用的运行入口。

一次运行 = crawl_runs 任务行（持久化）+ run_crawl + 漂移评估 + 落库/版本快照 + 完成回写。
task_id = crawl_runs.id，让「任务记录 → 版本快照 → 落库表」血缘可追踪。

_run_state 原在 routes.py（进程内存态，GET /sources 的 run_state 展示），迁至此以便
调度器与路由共用同一并发守卫（运行中 → 不重复启动）。
"""

from __future__ import annotations

import asyncio
import logging
import time

logger = logging.getLogger(__name__)

# 运行状态（进程内）：source_id -> {running, started_at, finished_at, fetched, produced, error, run_id}
_run_state: dict[str, dict] = {}
_run_state_lock = asyncio.Lock()

# 手动终止信号：run_id -> asyncio.Event（POST /crawl/tasks/{run_id}/stop 置位，
# run_crawl 边界检查后抛出 CrawlCancelled → 任务按 status=cancelled 回写）
_cancel_by_run_id: dict[int, asyncio.Event] = {}
_cancel_lock = asyncio.Lock()


def get_run_state(source_id: str) -> dict:
    """供路由 enrich GET /sources 的 run_state 字段（不在运行时则空 dict）。"""
    return _run_state.get(source_id, {})


def is_running(source_id: str) -> bool:
    cur = _run_state.get(source_id)
    return bool(cur and cur.get("running"))


def get_cancel_event(run_id: int) -> asyncio.Event | None:
    """返回 run_id 对应的终止信号（任务不在运行中/未知 → None）。stop 端点调用。"""
    return _cancel_by_run_id.get(run_id)


async def launch_run(source: dict, tenant_id: str, *, trigger: str, fetch_limit: int = 200) -> dict:
    """创建任务行 + 置运行态 + 后台执行。已在运行 → 抛 RuntimeError（路由转 409）。

    手动端点与调度器共用；source 必须是 approved + enabled（调用方负责校验）。
    当日配额已用尽 → 抛 QuotaExceeded（RuntimeError 子类）：手动端点转 429，调度器跳过。
    """
    from .quota import QuotaExceeded, budget
    from .runs_store import start_run

    # 配额预算先于建任务行：剩余 ≤ 0 → 拒绝启动（不产生任务行，避免「占坑 0 抓取」）
    budget_remaining = budget(tenant_id)
    if budget_remaining is not None and budget_remaining <= 0:
        raise QuotaExceeded(f"每日抓取配额已用尽（{budget(tenant_id)} 页剩余），请明日再试或调整配额")

    sid = source["id"]
    cancel_event = asyncio.Event()
    async with _run_state_lock:
        cur = _run_state.get(sid)
        if cur and cur.get("running"):
            raise RuntimeError("该采集源正在抓取中，请稍候")
        run_id = start_run(tenant_id, sid, source.get("name", ""), trigger)
        _run_state[sid] = {
            "running": True,
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "finished_at": "",
            "fetched": 0,
            "produced": 0,
            "error": "",
            "run_id": run_id,
        }
        async with _cancel_lock:
            _cancel_by_run_id[run_id] = cancel_event
    limit = max(1, min(1000, int(fetch_limit or 200)))
    asyncio.create_task(_execute_run(source, tenant_id, run_id, limit, cancel_event, budget_remaining))
    return {"run_id": run_id, "trigger": trigger, "fetch_limit": limit}


async def _execute_run(source: dict, tenant_id: str, run_id: int, fetch_limit: int,
                       cancel_event: asyncio.Event | None = None,
                       fetch_budget: int | None = None) -> None:
    """后台执行：run_crawl → 漂移评估 → 落库/快照 → 任务行完成回写。异常写 error 不悬挂。

    手动终止（stop 端点置位 cancel_event → run_crawl 抛 CrawlCancelled）按
    status=cancelled 回写，与普通失败区分。fetch_budget=当日剩余配额预算（None=不限）。
    """
    from .engine import CrawlCancelled, run_crawl
    from .drift import record_run
    from .persist import persist_crawl_results
    from .runs_store import finish_run

    sid = source["id"]
    emit = lambda level, msg: logger.info("[爬取运行][%s] %s: %s", sid, level, msg)
    status = "success"
    error = ""
    persist: dict = {}
    fetched = 0
    produced = 0
    failed_urls: list = []
    try:
        stats: dict = {}
        items = await run_crawl(source, emit_log=emit, tenant_id=tenant_id,
                                fetch_limit=fetch_limit, stats=stats,
                                cancel_event=cancel_event, fetch_budget=fetch_budget)
        failed_urls = stats.get("failed_urls", [])
        try:
            await record_run(source, stats, emit_log=emit, tenant_id=tenant_id)
        except Exception as e:
            logger.warning("[爬取运行][%s] 漂移评估失败: %s", sid, type(e).__name__)
        fetched = int(stats.get("fetched") or 0)
        produced = len(items)
        persist = await persist_crawl_results(tenant_id, source, items, task_id=str(run_id))
        if persist.get("error"):
            error = persist["error"]
        logger.info("[爬取运行][%s] 完成: 产出 %d 条, 落库 %d/%d",
                    sid, produced, persist.get("saved", 0), produced)
    except CrawlCancelled:
        status = "cancelled"
        error = "已手动终止"
        # run_crawl 抛异常 → 上方「fetched = stats[...]」未执行；终止时补抓已抓取部分
        fetched = int(stats.get("fetched") or 0)
        failed_urls = stats.get("failed_urls", [])
        logger.info("[爬取运行][%s] 已手动终止 (run_id=%s, fetched=%s)", sid, run_id, fetched)
    except Exception as e:
        status = "error"
        error = f"{type(e).__name__}: {e}"
        logger.error("[爬取运行][%s] 失败: %s", sid, type(e).__name__)
    finally:
        try:
            finish_run(run_id, status=status, fetched=fetched, produced=produced, error=error,
                       target_table=persist.get("target_table", ""),
                       datasource_id=persist.get("datasource_id", ""),
                       failed_urls=failed_urls)
        except Exception as e:
            logger.error("[爬取运行][%s] 任务行回写失败: %s", sid, type(e).__name__)
        async with _cancel_lock:
            _cancel_by_run_id.pop(run_id, None)
        _run_state[sid].update({
            "running": False,
            "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "fetched": fetched,
            "produced": produced,
            "error": error,
        })

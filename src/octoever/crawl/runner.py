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


def get_run_state(source_id: str) -> dict:
    """供路由 enrich GET /sources 的 run_state 字段（不在运行时则空 dict）。"""
    return _run_state.get(source_id, {})


def is_running(source_id: str) -> bool:
    cur = _run_state.get(source_id)
    return bool(cur and cur.get("running"))


async def launch_run(source: dict, tenant_id: str, *, trigger: str, fetch_limit: int = 200) -> dict:
    """创建任务行 + 置运行态 + 后台执行。已在运行 → 抛 RuntimeError（路由转 409）。

    手动端点与调度器共用；source 必须是 approved + enabled（调用方负责校验）。
    """
    from .runs_store import start_run

    sid = source["id"]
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
    limit = max(1, min(1000, int(fetch_limit or 200)))
    asyncio.create_task(_execute_run(source, tenant_id, run_id, limit))
    return {"run_id": run_id, "trigger": trigger, "fetch_limit": limit}


async def _execute_run(source: dict, tenant_id: str, run_id: int, fetch_limit: int) -> None:
    """后台执行：run_crawl → 漂移评估 → 落库/快照 → 任务行完成回写。异常写 error 不悬挂。"""
    from .engine import run_crawl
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
    try:
        stats: dict = {}
        items = await run_crawl(source, emit_log=emit, tenant_id=tenant_id,
                                fetch_limit=fetch_limit, stats=stats)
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
    except Exception as e:
        status = "error"
        error = f"{type(e).__name__}: {e}"
        logger.error("[爬取运行][%s] 失败: %s", sid, type(e).__name__)
    finally:
        try:
            finish_run(run_id, status=status, fetched=fetched, produced=produced, error=error,
                       target_table=persist.get("target_table", ""),
                       datasource_id=persist.get("datasource_id", ""))
        except Exception as e:
            logger.error("[爬取运行][%s] 任务行回写失败: %s", sid, type(e).__name__)
        _run_state[sid].update({
            "running": False,
            "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "fetched": fetched,
            "produced": produced,
            "error": error,
        })

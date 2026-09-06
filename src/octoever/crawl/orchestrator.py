"""多采集源并发编排 —— 一个任务并发跑多个已批准采集源，跨源按 ref 去重合并。

接入点：`run_crawl_batch(sources, concurrency, ...)`。

- 每个源仍独立走 `run_crawl`（各自限速/robots/反爬配置/原始 HTML 留存），编排层不越权；
- 并发上限用项目现成 `ResizableSemaphore`（schedule/engine.py，1~20）；
- 单源失败隔离：一源异常只 WARN 跳过，不拖垮整批；
- 漂移告警逐源评估（record_run）继续生效；
- 跨源按 `ref = crawl:{url}` 去重合并（同一 URL 多源命中只留一次）。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

logger = logging.getLogger(__name__)

# emit_log 缺省兜底的级别映射（与 engine.py 同语义）：SUCCESS→INFO，WARN→WARNING
_EMIT_LOG_LEVELS = {"DEBUG": logging.DEBUG, "INFO": logging.INFO, "SUCCESS": logging.INFO,
                    "WARN": logging.WARNING, "WARNING": logging.WARNING, "ERROR": logging.ERROR}


def _default_emit_log(level: str, msg: str) -> None:
    """无 emit_log 回调时的兜底：按级别落 orchestrator 模块 logger（原缺省完全静默）。"""
    lv = str(level or "").upper() or "INFO"
    logger.log(_EMIT_LOG_LEVELS.get(lv, logging.INFO), "[emit][%s] %s", lv, msg)


async def run_crawl_batch(
    sources: list[dict],
    *,
    concurrency: int = 1,
    emit_log: Callable[[str, str], None] | None = None,
    tenant_id: str,
    fetch_limit: int | None = None,
    fetch_budget: int | None = None,
    fetcher=None,
) -> list[dict]:
    """并发跑多个采集源，返回跨源去重后的 `[{ref, content, ...}]`。

    - `tenant_id`：**必填**（无默认），透传给每个源的 run_crawl/record_run。
    - `concurrency`：并发上限，自动钳制到 [1, 20]（与 ResizableSemaphore 一致）。
    - `fetch_limit`：**每源**详情页抓取上限（不是总额）。
    - `fetch_budget`：每日配额剩余预算，**每源**单独透传（配额门槛由调用方在启动前判定）。
    - `fetcher`：注入抓取器（各源共用），测试用桩；默认各源自建。
    """
    emit_log = emit_log or _default_emit_log
    concurrency = max(1, min(20, int(concurrency or 1)))

    from ..schedule.engine import ResizableSemaphore
    from .engine import run_crawl

    sem = ResizableSemaphore(concurrency)

    async def _run_one(cfg: dict, idx: int) -> list[dict]:
        name = cfg.get("name") or cfg.get("id") or f"#{idx + 1}"
        async with sem:
            try:
                # 反爬暂停兜底：用 store 最新读判定（入参可能是启动时的旧快照），
                # 暂停中的源跳过（SourcePaused → 失败隔离返回空，不拖垮整批）。
                # B 轮：闸 + 运行共用一次 merge（源级或所属站点级暂停判定；已归属读站点 access 档）
                from .source_store import get_crawl_source_store
                from .access import assert_run_active
                latest = get_crawl_source_store().get(tenant_id, cfg.get("id") or "")
                run_cfg = cfg
                if latest is not None:
                    run_cfg = assert_run_active(latest, tenant_id)
                stats: dict = {}
                items = await run_crawl(
                    run_cfg,
                    fetcher=fetcher,
                    emit_log=emit_log,
                    tenant_id=tenant_id,
                    fetch_limit=fetch_limit,
                    fetch_budget=fetch_budget,
                    stats=stats,
                )
                try:
                    from .drift import record_run
                    await record_run(cfg, stats, emit_log=emit_log, tenant_id=tenant_id)
                except Exception as e:
                    emit_log("WARN", f"[批量] 漂移告警评估失败 {name}: {type(e).__name__}")
                return items
            except Exception as e:
                # 失败隔离：单源异常不拖垮整批
                emit_log("WARN", f"[批量] 采集源失败（跳过）{name}: {type(e).__name__}: {e}")
                return []

    emit_log("INFO", f"[批量爬取] 源数={len(sources)} 并发={concurrency} 每源上限={fetch_limit or '默认'}")
    groups = await asyncio.gather(*[_run_one(cfg, i) for i, cfg in enumerate(sources)])

    seen: set[str] = set()
    merged: list[dict] = []
    dedup = 0
    for items in groups:
        for it in items:
            ref = it.get("ref", "")
            if ref:
                if ref in seen:
                    dedup += 1
                    emit_log("INFO", f"跨源去重跳过 {ref}")
                    continue
                seen.add(ref)
            merged.append(it)
    emit_log("SUCCESS", f"[批量爬取] 完成: {len(sources)} 个源 → 产出 {len(merged)} 条（跨源去重 {dedup}）")
    return merged

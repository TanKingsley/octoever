"""反爬自适应 —— 403/429 连续阻断 → 源自动暂停 + 冷却自动恢复 + 超管手动恢复。

四层护栏（默认全关，`crawl_anticrawl_enabled=False` 时零行为变化）：
1. engine `_get`：status 403/429 时退避 `crawl_anticrawl_backoff_seconds`，连续
   `crawl_anticrawl_pause_threshold` 次 → 抛 `AntiCrawlBlocked` 终止本轮抓取；
2. runner `_execute_run`：捕获 `AntiCrawlBlocked` → 任务行 status=error（错误含「反爬」
   进非重试标记，不自动重试空耗配额）+ `pause_source` 落暂停态 + 告警
   （rule_id=`crawl_anticrawl_pause`，源 alerts 渠道）；
3. `assert_source_active` 公共闸：`launch_run`（手动 409 + 定时跳过）、调度器跳过、
   extraction `_read_crawl`/orchestrator 兜底，全部走同一判定；
4. 恢复：`paused_until` 到期后 `is_source_paused` 惰性放行（读侧判定，无写竞态）；
   `_maybe_cleanup` 每日清扫过期暂停标志；超管 `POST /sources/{id}/resume` 手动恢复。

暂停态存 `Tenant.config` JSON 的 `anti_crawl` 键（`_RUNTIME_KEYS` 白名单，经
`update_runtime` 写），零迁移。preview 不落暂停（试抓探测性，误伤源）。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)


class AntiCrawlBlocked(Exception):
    """连续 403/429 超阈值：引擎终止本轮抓取，交由 runner 落暂停状态 + 告警。"""


class SourcePaused(RuntimeError):
    """采集源处于反爬暂停冷却期。RuntimeError 子类 → 路由统一 `except RuntimeError` 转 409。"""


def default_anti_crawl_state() -> dict:
    return {
        "paused": False,
        "paused_at": "",
        "paused_until": "",
        "pause_reason": "",
        "consecutive_blocks": 0,
        "last_blocked_at": "",
    }


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _anti_crawl(source: dict) -> dict:
    return source.get("anti_crawl") if isinstance(source.get("anti_crawl"), dict) else {}


def is_source_paused(source: dict, now: datetime | None = None) -> bool:
    """暂停中且未到 `paused_until` → True。到期自动视作未暂停（惰性恢复，无写竞态）。"""
    try:
        st = _anti_crawl(source)
        if not st.get("paused"):
            return False
        until = st.get("paused_until") or ""
        if not until:
            return False  # 无到期时间 → 防御性放行
        until_dt = datetime.fromisoformat(until)
        return (now or datetime.now()) < until_dt
    except Exception:
        return False  # 解析失败不误伤（宁可放行不可错拦）


def assert_source_active(source: dict) -> None:
    """公共闸：暂停中 → raise SourcePaused（launch_run / 调度器 / extraction 共用）。"""
    if is_source_paused(source):
        st = _anti_crawl(source)
        reason = (st.get("pause_reason") or "连续 403/429").strip()
        until = (st.get("paused_until") or "").strip()
        detail = f"采集源已因反爬自动暂停（{reason}），冷却至 {until} 后自动恢复，或请超管手动恢复"
        raise SourcePaused(detail)


def pause_source(store, tenant_id: str, source_id: str, reason: str,
                 cooldown_seconds: int) -> dict | None:
    """落暂停态（`anti_crawl` runtime state，白名单键）。返回新 state；源不存在 → None。"""
    source = store.get(tenant_id, source_id)
    if source is None:
        return None
    st = dict(_anti_crawl(source) or default_anti_crawl_state())
    now = datetime.now()
    cooldown = max(60, int(cooldown_seconds or 1800))
    st.update({
        "paused": True,
        "paused_at": now.isoformat(timespec="seconds"),
        "paused_until": (now + timedelta(seconds=cooldown)).isoformat(timespec="seconds"),
        "pause_reason": (reason or "")[:200],
        "consecutive_blocks": int(st.get("consecutive_blocks", 0)),
        "last_blocked_at": now.isoformat(timespec="seconds"),
    })
    out = store.update_runtime(tenant_id, source_id, {"anti_crawl": st})
    if out is not None:
        logger.warning("采集源已暂停（反爬冷却 %ss）: tenant=%s source=%s reason=%s until=%s",
                       cooldown, tenant_id, source_id, (reason or "")[:120], st["paused_until"])
    return out


def resume_source(store, tenant_id: str, source_id: str) -> dict | None:
    """超管手动恢复：清暂停态（保留 consecutive_blocks 供观测）。源不存在 → None。"""
    source = store.get(tenant_id, source_id)
    if source is None:
        return None
    st = dict(_anti_crawl(source) or default_anti_crawl_state())
    st.update({
        "paused": False,
        "paused_at": "",
        "paused_until": "",
        "pause_reason": "",
        "last_blocked_at": "",
    })
    out = store.update_runtime(tenant_id, source_id, {"anti_crawl": st})
    if out is not None:
        logger.info("采集源反爬暂停已手动恢复: tenant=%s source=%s", tenant_id, source_id)
    return out


def _lazy_clear_expired(source: dict) -> dict | None:
    """过期暂停 → 返回清掉 paused 的新 state（None=无需更新）。调度器每日清扫用。"""
    st = _anti_crawl(source)
    if not st.get("paused"):
        return None
    if is_source_paused(source):
        return None  # 仍在冷却期，不清
    fresh = dict(st)
    fresh.update({"paused": False, "paused_at": "", "paused_until": "", "pause_reason": ""})
    return fresh

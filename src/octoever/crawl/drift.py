"""漂移告警 —— 选择器命中率监控 → alerts 模块通知。

站点改版最常见信号：列表/正文选择器命中率陡降。每次爬取由 `run_crawl` 收集
`stats = {list_total, list_hit, detail_total, content_hit}`（engine.py 就地填充），
引擎跑完调 `record_run`：

- 命中率低于 `drift.threshold` 记为一次低命中；连续 `drift.consecutive` 次后触发告警；
- 通过 alerts 模块 `deliver_alert` 推送受众到 `drift.channels`，并写 AlertHistory；
- 「triggered 闩锁」：持续偏低只告警一次，恢复（命中率回到阈值）后重置可再次告警；
- 渠道留空 → 只更新连续计数、不发送（用户之后配置渠道仍能告警，且报告真实连续次数）；
- 全程防御式：任何异常 WARN 记录，绝不让漂移检测破坏爬取主流程。
"""

from __future__ import annotations

import logging

from ..alerts.senders import deliver_alert
from ..alerts.store import get_alert_store

logger = logging.getLogger(__name__)


def hit_rate(stats: dict) -> float:
    """命中率（0-100）。total==0 防御返回 100.0（无信号不判低）。"""
    total = int(stats.get("list_total", 0)) + int(stats.get("detail_total", 0))
    if total <= 0:
        return 100.0
    hits = int(stats.get("list_hit", 0)) + int(stats.get("content_hit", 0))
    return round(hits / total * 100, 1)


def _default_state() -> dict:
    return {"consecutive_low": 0, "last_rate": 100.0, "last_checked_at": "", "triggered": False}


async def record_run(
    source: dict,
    stats: dict | None,
    *,
    emit_log=None,
    tenant_id: str,
) -> dict | None:
    """评估一次爬取的命中率并更新漂移状态。永不抛异常；返回新 drift_state 或 None。

    `tenant_id` **必填**（无默认）：漂移状态写回该租户的采集源配置、告警历史进该租户的告警 store。
    """
    emit_log = emit_log or (lambda level, msg: None)
    try:
        cfg = source.get("drift") or {}
        if not cfg.get("enabled"):
            return None
        stats = stats or {}
        rate = hit_rate(stats)
        total = int(stats.get("list_total", 0)) + int(stats.get("detail_total", 0))
        if total <= 0:
            return None  # 无页可判（单页无正文选择器、全被 robots 拦等）
        threshold = float(cfg.get("threshold", 50) or 0)
        if threshold <= 0:
            return None  # 阈值 0 = 关闭判定
        consecutive = max(1, int(cfg.get("consecutive", 3) or 1))

        state = dict(source.get("drift_state") or _default_state())
        state["last_rate"] = rate
        state["last_checked_at"] = _now_iso()

        if rate < threshold:
            state["consecutive_low"] = int(state.get("consecutive_low", 0)) + 1
        else:
            state["consecutive_low"] = 0
            state["triggered"] = False

        if state["consecutive_low"] >= consecutive and not state.get("triggered"):
            hits = int(stats.get("list_hit", 0)) + int(stats.get("content_hit", 0))
            message = (
                f"采集源「{source.get('name', '')}」选择器命中率持续偏低："
                f"连续 {state['consecutive_low']} 次低于 {threshold:g}%，"
                f"最近命中率 {rate:g}%（{hits}/{total}）。站点可能改版，请检查选择器配置。"
            )
            entries = await deliver_alert(
                get_alert_store(tenant_id), cfg.get("channels") or [], message,
                audience=cfg.get("audience") or "user",
                target_type="source", target_id=source.get("id", "") or "",
            )
            # 仅当实际产生发送记录才闩锁：空渠道 → 不闩锁，连续次数继续累加（之后配渠道仍能告警）
            if entries:
                for entry in entries:
                    entry.rule_id = "drift"
                    entry.rule_name = "采集源漂移告警"
                    entry.task_id = source.get("id", "")
                    entry.task_name = source.get("name", "")
                    get_alert_store(tenant_id).add_history(entry)
                state["triggered"] = True
                emit_log("WARN", f"漂移告警触发: 源={source.get('id')} 连续{state['consecutive_low']}次低命中率 {rate:g}%")
            else:
                emit_log("INFO", f"漂移达到阈值但渠道为空，未推送: 源={source.get('id')} 连续{state['consecutive_low']}次")
        else:
            emit_log(
                "INFO" if state["consecutive_low"] == 0 else "WARN",
                f"漂移状态: 源={source.get('id')} 命中率={rate:g}% 连续低={state['consecutive_low']}",
            )

        # 持久化回采集源（源可能已被删 → 返回 None，忽略）
        from ..crawl.source_store import get_crawl_source_store
        updated = get_crawl_source_store().update_runtime(
            tenant_id, source.get("id", ""), {"drift_state": state},
        )
        if updated is None:
            emit_log("WARN", f"漂移状态回写失败（采集源不存在）: {source.get('id')}")
        return state
    except Exception as e:
        emit_log("WARN", f"漂移检测异常: {type(e).__name__}: {e}")
        logger.warning("漂移检测异常", exc_info=True)
        return None


def _now_iso() -> str:
    from datetime import datetime
    return datetime.now().isoformat(timespec="seconds")

"""内容质量护栏 —— 空产出 / 全重复 / 低文本 检测 → 告警（不改变成功状态）。

背景：一次「抓了 N 页但产出 0 条」以前会被记为 status=success 静默通过（JS 渲染空壳、
选择器全不中、内容全重复都是这个表现）。本轮加质量信号：

- `evaluate_quality(stats, items, source)`：跑完一次运行后计算质量指标
  - `empty` = fetched>0 且 produced==0（主判定：全空/全失败/全去重）→ 唯一驱动告警闩锁的信号
  - `dedup_ratio` = 本次运行内容 hash 去重率（重复页信号）
  - `low_text` = 产出文本平均长度过短（< crawl_quality_min_text_len）
  - `ratio` = produced/fetched（比例口径，fetched 混列表+详情页，仅供展示）
- `record_quality(source, stats, quality, ...)`：连续 N 次全空（crawl_quality_consecutive）
  才触发告警（rule_id=crawl_quality），复用 drift 的「triggered 闩锁」模式——持续偏低只告警
  一次，恢复后重置。渠道取源 `alerts`（enabled + channels，与任务失败告警同源）；
  渠道留空 → 只更新连续计数、不发送。

任务行 status 保持 success（抓取执行成功），quality_flags 列标注质量详情供 UI。
全程防御式：任何异常 WARN，绝不影响爬取主流程。
"""

from __future__ import annotations

import logging

from ..alerts.senders import send_alert_to_channels
from ..alerts.store import get_alert_store
from ..config import settings

logger = logging.getLogger(__name__)


def evaluate_quality(stats: dict | None, items: list | None, source: dict) -> dict:
    """计算一次运行的质量指标（全防御返回，永不抛异常）。"""
    stats = stats or {}
    items = items or []
    fetched = int(stats.get("fetched") or 0)
    produced = len(items)
    dedup_content = int(stats.get("dedup_content") or 0)
    seen_total = dedup_content + produced
    dedup_ratio = round(dedup_content / seen_total, 2) if seen_total > 0 else 0.0
    empty = bool(fetched > 0 and produced == 0)
    # 0=关闭低文本判定；None/缺省 → 50。注意不能用 `or 50`（0 会被吞成 50）。
    min_text_len = settings.crawl_quality_min_text_len
    min_text_len = 50 if min_text_len is None else max(0, int(min_text_len))
    low_text = False
    if produced > 0 and min_text_len > 0:
        lens = [len(str(i.get("content") or "")) for i in items]
        low_text = (sum(lens) / produced) < min_text_len
    ratio = round(produced / fetched, 2) if fetched > 0 else 0.0
    return {
        "empty": empty,
        "low_text": low_text,
        "dedup_ratio": dedup_ratio,
        "ratio": ratio,
        "fetched": fetched,
        "produced": produced,
    }


def _default_state() -> dict:
    return {"consecutive_empty": 0, "last_empty": False, "last_checked_at": "", "triggered": False}


async def record_quality(
    source: dict,
    stats: dict | None,
    quality: dict | None,
    *,
    emit_log=None,
    tenant_id: str,
) -> dict | None:
    """评估一次运行的内容质量并更新闩锁状态。永不抛异常；返回新 quality_state 或 None。"""
    emit_log = emit_log or (lambda level, msg: None)
    try:
        quality = quality or {}
        consecutive = max(1, int(settings.crawl_quality_consecutive or 3))
        # had_prior_state：恢复（空→非空）时即使回到 0 也必须回写，否则闩锁永不解除
        had_prior_state = bool(source.get("quality_state"))
        state = dict(source.get("quality_state") or _default_state())
        empty = bool(quality.get("empty"))
        state["last_empty"] = empty
        state["last_checked_at"] = _now_iso()

        if empty:
            state["consecutive_empty"] = int(state.get("consecutive_empty", 0)) + 1
        else:
            state["consecutive_empty"] = 0
            state["triggered"] = False

        # 连续全空达阈值且未闩锁 → 告警（渠道取源 alerts，enabled=False 或渠道留空只计数不发送）
        if empty and state["consecutive_empty"] >= consecutive and not state.get("triggered"):
            alerts = source.get("alerts") if isinstance(source.get("alerts"), dict) else {}
            channels = [str(c) for c in (alerts.get("channels") or []) if c]
            if not alerts.get("enabled"):
                channels = []
            message = (
                f"采集源「{source.get('name', '')}」连续 {state['consecutive_empty']} 次抓取全空："
                f"抓取 {quality.get('fetched', 0)} 页产出 0 条"
                f"（内容去重率 {quality.get('dedup_ratio', 0):g}）。"
                f"可能是 JS 渲染空壳 / 选择器失效 / 内容全重复，请检查源配置或站点是否改版。"
            )
            entries = await send_alert_to_channels(channels, get_alert_store(tenant_id), message)
            # 仅当实际产生发送记录才闩锁：渠道为空/未启用 → 不闩锁，连续次数继续累加
            if entries:
                for entry in entries:
                    entry.rule_id = "crawl_quality"
                    entry.rule_name = "内容质量告警"
                    entry.task_id = source.get("id", "")
                    entry.task_name = source.get("name", "")
                    get_alert_store(tenant_id).add_history(entry)
                state["triggered"] = True
                emit_log("WARN", f"质量告警触发: 源={source.get('id')} 连续{state['consecutive_empty']}次全空")
            else:
                emit_log("INFO", f"质量达到阈值但渠道为空/未启用，未推送: 源={source.get('id')}")
        elif state["consecutive_empty"] > 0:
            emit_log(
                "WARN" if state["consecutive_empty"] >= consecutive else "INFO",
                f"质量状态: 源={source.get('id')} 连续全空={state['consecutive_empty']}",
            )

        # 只在有质量信号（空产出/连续记录/曾有闩锁需解除）时回写，避免每轮都动源配置
        if empty or state["consecutive_empty"] > 0 or had_prior_state:
            from ..crawl.source_store import get_crawl_source_store
            updated = get_crawl_source_store().update_runtime(
                tenant_id, source.get("id", ""), {"quality_state": state},
            )
            if updated is None:
                emit_log("WARN", f"质量状态回写失败（采集源不存在）: {source.get('id')}")
        return state
    except Exception as e:
        emit_log("WARN", f"质量检测异常: {type(e).__name__}: {e}")
        logger.warning("质量检测异常", exc_info=True)
        return None


def _now_iso() -> str:
    from datetime import datetime
    return datetime.now().isoformat(timespec="seconds")

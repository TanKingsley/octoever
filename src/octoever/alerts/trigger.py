"""告警触发引擎 —— 任务状态变化时检查规则并发送通知。"""

from __future__ import annotations

import logging
import time as _time
from typing import TYPE_CHECKING

from .senders import send_alert_to_channels
from .store import AlertHistory, get_alert_store

if TYPE_CHECKING:
    from ..extraction.store import ExtractionTask

logger = logging.getLogger(__name__)

# 触发期间的最小间隔（秒），防止同任务短时间内重复触发
_MIN_GAP_SECONDS = 30


async def check_and_trigger(
    task: "ExtractionTask",
    tenant_id: str = "default",
) -> list[AlertHistory]:
    """任务状态变化后检查所有启用的告警规则，匹配则发送通知。"""
    store = get_alert_store(tenant_id)
    rules = store.list_rules()
    triggered: list[AlertHistory] = []

    for rule in rules:
        if not rule.enabled:
            continue

        # 作用域过滤
        if not _match_scope(rule, task):
            continue

        # 条件匹配
        if not _match_condition(rule, task):
            continue

        # 抑制检查
        if _is_suppressed(store, rule, task):
            logger.info(f"[告警] 规则 {rule.name} 触发但被抑制: task={task.id}")
            continue

        # 构建通知内容
        message = _build_message(rule, task)

        # 发送
        entries = await send_alert_to_channels(
            rule.channels, store, message,
        )

        # 记录历史
        for entry in entries:
            entry.rule_id = rule.id
            entry.rule_name = rule.name
            entry.task_id = task.id
            entry.task_name = task.name
            entry.triggered_at = _time.strftime("%Y-%m-%d %H:%M:%S")
            store.add_history(entry)
            triggered.append(entry)

        logger.info(
            f"[告警] 规则 '{rule.name}' 触发: task={task.name} "
            f"channels={rule.channels} results={[(e.channel, e.status) for e in entries]}"
        )

    return triggered


def _match_scope(rule, task) -> bool:
    """检查任务是否在规则作用域内。"""
    scope_type = rule.scope_type
    if scope_type == "all":
        return True
    scope_cfg = rule.scope_config or {}
    if scope_type == "config":
        config_ids = scope_cfg.get("config_ids", [])
        return task.config_id in config_ids
    if scope_type == "tag":
        # 标签匹配暂留
        return True
    return False


def _match_condition(rule, task) -> bool:
    """检查任务状态是否满足触发条件（支持新版多条件 + 旧版单选兼容）。"""
    # 新版多条件
    conds = getattr(rule, "conditions", None) or []
    if conds:
        results = [_match_single_cond(c, task) for c in conds]
        # AND/OR 逻辑：第一条默认 AND，后续按 logic 字段
        final = results[0] if results else False
        for i in range(1, len(results)):
            logic = conds[i].get("logic", "and")
            if logic == "or":
                final = final or results[i]
            else:
                final = final and results[i]
        return final

    # 旧版单选兼容
    trigger_type = rule.trigger_type
    tcfg = rule.trigger_config or {}
    return _match_single_cond({"type": trigger_type, **tcfg}, task)


def _match_single_cond(c: dict, task) -> bool:
    """匹配单条条件。"""
    ctype = c.get("type", "task_status")

    if ctype == "task_status":
        status = c.get("status", "failed")
        operator = c.get("operator", ">")
        threshold = float(c.get("threshold", 0))
        if task.status != status:
            return False
        # 有阈值 → 检查百分比
        if threshold > 0 and task.total_count > 0:
            if status == "failed":
                actual = task.failed_count / task.total_count * 100
            elif status == "completed":
                actual = task.success_count / task.total_count * 100
            elif status == "partial":
                actual = (task.success_count + task.failed_count) / task.total_count * 100
            else:
                actual = 0
            return _compare(actual, operator, threshold)
        return True

    if ctype == "metric":
        metric = c.get("metric", "response_time")
        operator = c.get("operator", ">")
        threshold = float(c.get("threshold", 0))
        actual = _get_metric_value(task, metric)
        return _compare(actual, operator, threshold)

    if ctype == "quality":
        actual = _get_quality_value(task)
        operator = c.get("operator", "<")
        threshold = float(c.get("threshold", 80))
        return _compare(actual, operator, threshold)

    if ctype == "resource":
        return False

    return False


def _is_suppressed(store, rule, task) -> bool:
    """检查是否在抑制期内，并处理升级逻辑。"""
    recent = store.get_rule_history(rule.id, days=1, limit=50)
    task_hits = [h for h in recent if h.task_id == task.id]
    # 抑制期内：最大通知次数限制
    if len(task_hits) >= rule.max_notifications:
        # 检查是否需要升级
        if rule.escalate_threshold > 0 and len(task_hits) >= rule.escalate_threshold:
            logger.info(f"[告警] 规则 {rule.name} 触发升级: task={task.id} 连续{len(task_hits)}次")
            return False  # 升级，不抑制
        return True
    # 时间窗口抑制
    if task_hits and rule.suppress_interval > 0:
        latest = task_hits[0]
        try:
            latest_ts = _time.mktime(_time.strptime(latest.created_at, "%Y-%m-%d %H:%M:%S"))
            now_ts = _time.time()
            if now_ts - latest_ts < rule.suppress_interval * 60:
                return True
        except Exception:
            pass
    return False


def _build_message(rule, task) -> str:
    """构建通知内容。"""
    tmpl = rule.notification_template or ""
    if not tmpl:
        status_map = {"completed": "已完成", "failed": "失败", "partial": "部分完成"}
        status_text = status_map.get(task.status, task.status)
        return f"任务「{task.name}」{status_text}\n时间: {_time.strftime('%Y-%m-%d %H:%M:%S')}"
    tmpl = tmpl.replace("{{taskName}}", task.name or "")
    tmpl = tmpl.replace("{{status}}", task.status or "")
    tmpl = tmpl.replace("{{time}}", _time.strftime("%Y-%m-%d %H:%M:%S"))
    tmpl = tmpl.replace("{{detailUrl}}", f"/tasks/{task.id}")
    return tmpl


def _get_metric_value(task, metric: str) -> float:
    """从任务获取指标值。"""
    if metric == "response_time":
        return float(task.avg_duration_ms or 0) / 1000.0
    if metric == "duration":
        return float(task.total_duration_ms or 0) / 1000.0
    if metric == "total_count":
        return float(task.total_count or 0)
    return 0.0


def _get_quality_value(task) -> float:
    """计算质量控制指标的当前值（置信度相关）。"""
    # 默认返回 100，表示"未触发质量告警"（因为没有低置信度数据）
    return 100.0  # 后续可接入 results 统计


def _compare(actual: float, operator: str, threshold: float) -> bool:
    if operator == ">":
        return actual > threshold
    if operator == ">=":
        return actual >= threshold
    if operator == "<":
        return actual < threshold
    if operator == "<=":
        return actual <= threshold
    return False

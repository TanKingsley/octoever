"""告警触发引擎 —— 任务状态变化时检查规则并发送通知。"""

from __future__ import annotations

import logging
import time as _time
from typing import TYPE_CHECKING

from .senders import deliver_alert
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

    logger.info(f"[告警] 开始检查告警: task={task.id} status={task.status} success={task.success_count}/{task.total_count} failed={task.failed_count} rules_count={len(rules)}")
    for rule in rules:
        if not rule.enabled:
            continue

        # 作用域过滤
        if not _match_scope(rule, task):
            continue

        # 条件匹配
        matched = _match_condition(rule, task, tenant_id)
        logger.info(f"[告警] 规则 '{rule.name}' 条件匹配: {matched} (conditions={getattr(rule,'conditions','N/A')})")
        if not matched:
            continue

        # 抑制检查
        if _is_suppressed(store, rule, task):
            logger.info(f"[告警] 规则 {rule.name} 触发但被抑制: task={task.id}")
            continue

        # 构建通知内容
        message = _build_message(rule, task)

        # 发送 —— 受众 = 规则订阅者 ∪ 发起人种子（task.created_by，零额外查询）
        #
        # 🔴 `owner_user_id` 非空 = 个人规则：收件人**恒为规则所有者本人**，
        # 上面那两样（`audience` 与 `initiator`）在解析层被整体忽略。别以为传了没用就删掉 ——
        # `initiator` 与所有者是**不同的人**（前者是触发者的 `task.created_by`），
        # 个人规则分支靠「同时跳过 ① 与 ②」来保证不投给别人，参数照传只是把 diff 压到最小。
        entries = await deliver_alert(
            store, rule.channels, message,
            audience=rule.audience,
            initiator=task.created_by or "",
            target_type="rule", target_id=rule.id,
            owner_user_id=rule.owner_user_id,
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


def _match_condition(rule, task, tenant_id: str = "default") -> bool:
    """检查任务状态是否满足触发条件（支持新版多条件 + 旧版单选兼容）。"""
    # 新版条件组：组内 AND，组间 OR
    groups = getattr(rule, "condition_groups", None) or []
    if groups:
        for grp in groups:
            if not grp: continue
            if all(_match_single_cond(c, task, tenant_id) for c in grp):
                return True
        return False
    # 旧版 linear 兼容
    conds = getattr(rule, "conditions", None) or []
    if conds:
        results = [_match_single_cond(c, task, tenant_id) for c in conds]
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
    return _match_single_cond({"type": trigger_type, **tcfg}, task, tenant_id)


def _match_single_cond(c: dict, task, tenant_id: str = "default") -> bool:
    """匹配单条条件。"""
    ctype = c.get("type", "task_status")

    if ctype == "task_status":
        status = c.get("status", "failed")
        operator = c.get("operator", ">")
        threshold = float(c.get("threshold", 0))
        # 有阈值 → 统计对应占比，不要求任务状态精确匹配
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
        # 无阈值 → 精确匹配任务状态
        return task.status == status

    if ctype == "metric":
        metric = c.get("metric", "response_time")
        operator = c.get("operator", ">")
        threshold = float(c.get("threshold", 0))
        unit = c.get("unit", "s")
        actual = _get_metric_value(task, metric, unit)
        return _compare(actual, operator, threshold)

    if ctype == "quality":
        actual = _get_quality_value(task, tenant_id)
        operator = c.get("operator", "<")
        threshold = float(c.get("threshold", 80))
        return _compare(actual, operator, threshold)

    if ctype == "resource":
        actual = _get_resource_value(task, tenant_id)
        operator = c.get("operator", ">")
        threshold = float(c.get("threshold", 1000000))
        return _compare(actual, operator, threshold)

    return False


# ── 条件的人类可读摘要（写侧唯一实现）──
#
# 为什么放这个文件：条件语义的**归属地**就是 `_match_single_cond`。label 与 matcher 同处
# 一文件，才是「看到 matcher 改了就知道 label 也要改」；抄到路由层或前端必然漂移。
#
# 前端 `frontend-extraction/src/views/AlertsView.vue` 的 `condText` / `alertLogicPreview` 是
# **另一份独立实现**（SPA 有自己的构建与生命周期）。这里刻意**不去复用它**，也不去改它 ——
# 手写页 user.html 拿不到 SPA 的 helper，若在那里再抄一遍就是第三份。
# 🔴 改这里的 label 时，请顺带看一眼那两个前端函数是否也该同步。
# ⚠️ 那句指针曾写的是 `frontend-alerts/.../SettingsAlerts.vue`：v0.96 告警通知并回各模块
# 子页后该文件已删，而成本 SPA 整目录也已在成本管理并进用户中心时删除。

_COND_TYPE_LABEL = {
    "task_status": "任务状态", "metric": "执行指标",
    "quality": "结果质量", "resource": "资源用量",
}
_COND_STATUS_LABEL = {"failed": "失败", "completed": "完成", "partial": "部分完成"}
_COND_METRIC_LABEL = {
    "response_time": "响应时间", "duration": "执行时长", "total_count": "处理条目数",
}


def _num(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _fmt_num(value) -> str:
    """数字去掉无意义的 `.0`（80.0 → 80），整数阈值读起来才不别扭。"""
    f = _num(value)
    return str(int(f)) if f == int(f) else f"{f:g}"


def condition_text(c: dict) -> str:
    """单条条件 → 人话。**默认值逐个抄 `_match_single_cond` 的分支**（那里才是语义）。

    🔴 操作符的默认值**按类型不同**：quality 是 `<`，其余是 `>`。曾经在这里写一个
    共用的 `c.get("operator", ">")`，结果「置信度 > 80%」——与求值方向正好相反，
    是一句读起来通顺、但和实际判定相反的错话。
    """
    if not isinstance(c, dict):
        return ""
    ctype = c.get("type", "task_status")

    if ctype == "task_status":
        status = c.get("status", "failed")
        operator = c.get("operator", ">")
        if _num(c.get("threshold")) > 0:
            return f"{_COND_STATUS_LABEL.get(status, status)}占比 {operator} {_fmt_num(c.get('threshold'))}%"
        # 阈值为 0 = 精确匹配任务状态（见 `_match_single_cond` 的同一分叉）
        return f"任务{_COND_STATUS_LABEL.get(status, status)}"
    if ctype == "metric":
        metric = c.get("metric", "response_time")
        operator = c.get("operator", ">")
        unit = c.get("unit", "s") or "s"
        return f"{_COND_METRIC_LABEL.get(metric, metric)} {operator} {_fmt_num(c.get('threshold'))}{unit}"
    if ctype == "quality":
        operator = c.get("operator", "<")
        return f"置信度 {operator} {_fmt_num(c.get('threshold', 80))}%"
    if ctype == "resource":
        operator = c.get("operator", ">")
        return f"Token 用量 {operator} {_fmt_num(c.get('threshold', 1000000))}"
    return _COND_TYPE_LABEL.get(ctype, ctype)


def summarize_conditions(rule) -> str:
    """规则 → 人话摘要。分支顺序与 `_match_condition` 逐条对齐。

    新版条件组（组内 AND、组间 OR）能表达结构，就**保留结构**：
    `(A AND B) OR C`。旧的线性 `conditions` 按各自的 `logic` 左折叠 ——
    与 `_match_condition` 的求值顺序同形，读起来才对得上。
    """
    groups = getattr(rule, "condition_groups", None) or []
    if groups:
        parts = []
        for grp in groups:
            if not grp:
                continue
            inner = " AND ".join(t for t in (condition_text(c) for c in grp) if t)
            if not inner:
                continue
            parts.append(f"({inner})" if len(grp) > 1 else inner)
        if parts:
            return " OR ".join(parts)

    conds = getattr(rule, "conditions", None) or []
    if conds:
        texts = [condition_text(c) for c in conds]
        out = texts[0] if texts else ""
        for i in range(1, len(texts)):
            logic = conds[i].get("logic", "and") if isinstance(conds[i], dict) else "and"
            out += (" OR " if logic == "or" else " AND ") + texts[i]
        return out

    trigger_type = getattr(rule, "trigger_type", "") or "task_status"
    tcfg = getattr(rule, "trigger_config", None) or {}
    return condition_text({"type": trigger_type, **tcfg})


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
    tmpl = tmpl.replace("{{successCount}}", str(task.success_count or 0))
    tmpl = tmpl.replace("{{failedCount}}", str(task.failed_count or 0))
    tmpl = tmpl.replace("{{totalCount}}", str(task.total_count or 0))
    tmpl = tmpl.replace("{{progressPct}}", str(task.progress_pct or 0) + "%")
    tmpl = tmpl.replace("{{duration}}", _fmt_duration(task.total_duration_ms or 0))
    tmpl = tmpl.replace("{{avgDuration}}", f"{task.avg_duration_ms or 0:.0f}ms")
    # 兼容旧模板：字面量 \n 转为真实换行
    tmpl = tmpl.replace("\\n", "\n")
    return tmpl


def _fmt_duration(ms: float) -> str:
    """格式化耗时。"""
    if ms >= 60000:
        return f"{ms / 60000:.1f}min"
    if ms >= 1000:
        return f"{ms / 1000:.1f}s"
    return f"{ms:.0f}ms"


def _get_metric_value(task, metric: str, unit: str = "s") -> float:
    """从任务获取指标值，按单位换算为统一基准。"""
    if metric == "response_time":
        raw_ms = float(task.avg_duration_ms or 0)
    elif metric == "duration":
        raw_ms = float(task.total_duration_ms or 0)
    elif metric == "total_count":
        return float(task.total_count or 0)
    else:
        return 0.0
    # 按单位换算为秒
    if unit == "ms":
        return raw_ms / 1000.0
    if unit == "min":
        return raw_ms / 60000.0
    return raw_ms / 1000.0  # 默认秒


def _get_quality_value(task, tenant_id: str = "default") -> float:
    """读取任务所有结果的置信度，返回平均置信度 × 100。"""
    try:
        from ..extraction.store import get_extraction_store
        store = get_extraction_store(tenant_id)
        results = store.get_results(task.id, limit=99999)
        if not results:
            return 100.0
        confidences = []
        for r in results:
            c = r.get("confidence", {})
            if c:
                vals = [v for v in c.values() if isinstance(v, (int, float))]
                if vals:
                    confidences.append(sum(vals) / len(vals))
        if not confidences:
            return 100.0
        return sum(confidences) / len(confidences) * 100
    except Exception:
        return 100.0


def _get_resource_value(task, tenant_id: str = "default") -> float:
    """统计任务的 Token 消耗。"""
    try:
        from ..extraction.store import get_extraction_store
        store = get_extraction_store(tenant_id)
        results = store.get_results(task.id, limit=99999)
        return sum(r.get("token_usage", 0) or 0 for r in results)
    except Exception:
        return 0.0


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

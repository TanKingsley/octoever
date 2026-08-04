"""提取任务审核触发 —— 条件匹配 + 审核记录创建。"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


async def _trigger_review(task, tenant_id: str = "default") -> None:
    """任务完成后检查审核规则，匹配则创建审核记录（异步）。"""
    try:
        from ..review.store import get_review_store, ReviewRecord
        from ..extraction.store import get_extraction_store
        review_store = get_review_store(tenant_id)
        ext_store = get_extraction_store(tenant_id)
        rules = review_store.list_rules()
        if not rules:
            return
        results = ext_store.get_results(task.id, limit=99999)
        if not results:
            return
        for rule in rules:
            if not rule.enabled:
                continue
            # 作用域检查
            if rule.config_ids and rule.config_ids[0] != "all":
                if task.config_id not in rule.config_ids:
                    continue
            # 条件匹配
            for result in results:
                if result.get("status") not in ("success", "pending_review"):
                    continue
                if _match_review_conditions(rule, result):
                    record = ReviewRecord(
                        task_id=task.id, result_id=result.get("id", ""),
                        rule_id=rule.id, auditor_username=rule.primary_auditor,
                        status="pending",
                    )
                    review_store.add_record(record)
                    logger.info(f"[审核] 已创建审核记录: task={task.id} result={result.get('id','')} auditor={rule.primary_auditor}")
    except Exception as e:
        logger.warning(f"[审核] 创建审核记录失败: {e}")


def _match_review_conditions(rule, result: dict) -> bool:
    """检查单个结果是否满足审核规则的条件。"""
    conditions = rule.conditions or []
    if rule.trigger_mode == "none" or not conditions:
        return True
    extracted = result.get("extracted", {})
    confidence = result.get("confidence", {})

    def _check(c) -> bool:
        field = c.get("field", "")
        op = c.get("operator", "<")
        val = str(c.get("value", ""))
        if field == "confidence":
            conf_vals = [v for v in confidence.values() if isinstance(v, (int, float))]
            avg = sum(conf_vals) / len(conf_vals) if conf_vals else 0
            threshold = float(val) / 100 if val.replace(".", "").isdigit() else 0
            return _compare_val(avg, op, threshold)
        if field == "extracted_field":
            for k, v in extracted.items():
                sv = str(v).lower() if v else ""
                if op == "contains" and val.lower() in sv:
                    return True
                if op == "not_contains" and val.lower() not in sv:
                    return True
                if op == "is_empty" and not sv:
                    return True
                if op == "not_empty" and sv:
                    return True
            return False
        if field == "task_type":
            task_type = "extraction"
            return _compare_str(task_type, op, val)
        if field == "data_size":
            return _compare_val(result.get("source_content", ""), op, float(val) if val.isdigit() else 0)
        return True

    if rule.trigger_mode == "any":
        return any(_check(c) for c in conditions)
    return all(_check(c) for c in conditions)


def _compare_val(actual, op: str, expected) -> bool:
    try:
        a, e = float(actual), float(expected)
    except (ValueError, TypeError):
        return False
    if op == "<":
        return a < e
    if op == ">":
        return a > e
    if op == "<=":
        return a <= e
    if op == ">=":
        return a >= e
    if op == "=":
        return a == e
    if op == "!=":
        return a != e
    return False


def _compare_str(actual: str, op: str, expected: str) -> bool:
    if op == "=":
        return actual == expected
    if op == "!=":
        return actual != expected
    if op == "contains":
        return expected in actual
    return False

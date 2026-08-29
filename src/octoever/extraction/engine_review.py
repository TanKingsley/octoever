"""提取任务审核触发 —— 条件匹配 + 审核记录创建 + 抽样人工确认闸门。"""

from __future__ import annotations

import logging
import random

logger = logging.getLogger(__name__)


def _confidence_avg(result: dict) -> float:
    """计算结果置信度均值（与 engine_persist 同公式：非空数值取平均）。"""
    confidence = result.get("confidence", {}) or {}
    vals = [v for v in confidence.values() if isinstance(v, (int, float))]
    return round(sum(vals) / len(vals), 2) if vals else 0.0


async def _apply_sampling_gate(task, store, emit_log=None) -> int:
    """抽样人工确认闸门：任务完成后把部分/全部成功结果置为 pending_review，待人工核对。

    配置在 exec_settings.sampling = {mode:"off"|"sample"|"all", sample_size, confidence_max}。
    - off：不采样，原样落库。
    - sample：抽 sample_size 条；confidence_max>0 时优先抽低置信度结果，不足再随机补足。
    - all：全部成功结果进入人工确认。

    必须在引擎 gather 之后、数据落库之前**无条件**调用——被抽中的结果 status 不再为 success，
    任务完成时不会落库，审批通过后由 routes_review 重存目标库。返回本次被抽中的条数。
    """
    exec_s = task.exec_settings or {}
    sampling = exec_s.get("sampling") or {}
    mode = sampling.get("mode", "off")
    if mode == "off":
        return 0
    results = store.get_results(task.id, status="success", limit=99999)
    if not results:
        return 0
    if mode == "all":
        picked = list(results)
    else:
        sample_size = int(sampling.get("sample_size", 10) or 0)
        if sample_size <= 0:
            return 0
        confidence_max = float(sampling.get("confidence_max", 0) or 0)
        if confidence_max > 0:
            low = [r for r in results if _confidence_avg(r) < confidence_max]
            picked = low[:sample_size]
            if len(picked) < sample_size:
                # 低置信度不足 → 从剩余结果随机补足
                picked_ids = {r.get("id") for r in picked}
                rest = [r for r in results if r.get("id") not in picked_ids]
                picked += random.sample(rest, min(sample_size - len(picked), len(rest)))
        else:
            picked = random.sample(results, min(sample_size, len(results)))
    total = len(picked)
    reason = "抽样人工确认" if mode == "sample" else "全量人工确认"
    for i, r in enumerate(picked, 1):
        store.update_result(task.id, r.get("id", ""), {
            "status": "pending_review",
            "review_reason": reason,
            "error": f"{reason}：请核对后通过（第{i}/{total}条）",
        })
    if emit_log:
        emit_log("INFO", f"抽样人工确认: {total} 条进入审核 (mode={mode})")
    return total


async def _trigger_review(task, tenant_id: str = "default") -> None:
    """任务完成后触发审核：

    1. PIPL 敏感字段命中（引擎标 pending_review + review_reason）→ 无条件建审核记录，
       无需配置规则——命中即须人工确认后才允许落库。
    2. 抽样人工确认（抽样闸门标 pending_review + "抽样人工确认"/"全量人工确认"）→ 建 rule_id=sample
       审核记录，去重逻辑与敏感分支同款。
    3. 配置了审核规则 → 按规则条件匹配建审核记录（原有逻辑）。
    """
    try:
        from ..review.store import get_review_store, ReviewRecord
        from ..extraction.store import get_extraction_store
        review_store = get_review_store(tenant_id)
        ext_store = get_extraction_store(tenant_id)
        results = ext_store.get_results(task.id, limit=99999)
        if not results:
            return
        rules = review_store.list_rules()

        # ① PIPL 敏感字段命中 → 无条件建审核记录（去重：同任务同结果已有则不重复建）
        sensitive_results = [
            r for r in results
            if r.get("status") == "pending_review"
            and r.get("review_reason") == "敏感字段命中（需人工确认）"
        ]
        if sensitive_results:
            auditor = _pick_auditor(review_store)
            existing = {r.result_id for r in review_store.list_records(days=3650, limit=99999)
                        if r.task_id == task.id and r.rule_id == "sensitive"}
            for r in sensitive_results:
                rid = r.get("id", "")
                if rid in existing:
                    continue
                review_store.add_record(ReviewRecord(
                    task_id=task.id, result_id=rid,
                    rule_id="sensitive", auditor_username=auditor,
                    status="pending",
                ))
                logger.info(f"[审核] PIPL 敏感字段命中 → 审核记录: task={task.id} result={rid} auditor={auditor}")

        # ② 抽样人工确认命中 → 建 rule_id=sample 审核记录（去重：同任务同结果已有则不重复建）
        sample_results = [
            r for r in results
            if r.get("status") == "pending_review"
            and (r.get("review_reason", "").startswith("抽样人工确认")
                 or r.get("review_reason", "").startswith("全量人工确认"))
        ]
        if sample_results:
            auditor = _pick_auditor(review_store)
            existing = {r.result_id for r in review_store.list_records(days=3650, limit=99999)
                        if r.task_id == task.id and r.rule_id == "sample"}
            for r in sample_results:
                rid = r.get("id", "")
                if rid in existing:
                    continue
                review_store.add_record(ReviewRecord(
                    task_id=task.id, result_id=rid,
                    rule_id="sample", auditor_username=auditor,
                    status="pending",
                ))
                logger.info(f"[审核] 抽样人工确认 → 审核记录: task={task.id} result={rid} auditor={auditor}")

        # ③ 规则条件匹配（原有）
        if not rules:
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


def _pick_auditor(review_store) -> str:
    """敏感字段审核记录优先派给在线审核员，其次任一审核员；都无则留空（审核台可处理）。"""
    try:
        auditors = review_store.list_auditors()
        for a in auditors:
            if getattr(a, "status", "") == "online":
                return a.username or ""
        if auditors:
            return auditors[0].username or ""
    except Exception:
        pass
    return ""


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

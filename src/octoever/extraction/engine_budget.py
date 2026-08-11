"""提取任务预算检查 —— 成本记录 + 限流 + 预算告警/拦截/降级。"""

from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)

# ── 限流信号量（进程内共享）──
_throttle_semaphores: dict[str, asyncio.Semaphore] = {}
_throttle_lock = asyncio.Lock()


async def _record_task_cost(task, tenant_id: str = "default") -> None:
    """逐条记录每个 LLM 调用的成本（异步，不影响任务流程）。

    支持 Token 计量 / 多媒体混合 / 按请求 / 按推理时长 / 周期定额。
    """
    try:
        from ..cost.store import get_cost_store, CostRecord
        from ..extraction.store import get_extraction_store
        cost_store = get_cost_store(tenant_id)
        ext_store = get_extraction_store(tenant_id)
        results = ext_store.get_results(task.id, limit=99999)
        if not results:
            logger.debug(f"[成本] 提取任务 {task.id} 无结果，跳过")
            return
        models = {m.identifier: m for m in cost_store.list_models()}
        if not models:
            logger.debug(f"[成本] 提取任务 {task.id}: 无成本模型配置，跳过")
            return

        username = getattr(task, "created_by", "") or getattr(task, "username", "") or ""
        recorded = 0

        for r in results:
            model_name = (r.get("model_name") or "").strip().lower()
            if not model_name or model_name == "regex":
                continue
            model = models.get(model_name)
            if not model or not model.enabled:
                continue

            input_t = int(r.get("input_tokens") or r.get("token_usage", 0) or 0)
            output_t = int(r.get("output_tokens", 0) or 0)
            images = int(r.get("image_count", 0) or 0)
            duration = float(r.get("duration_ms", 0) or 0)
            status = r.get("status", "")

            if model.pricing_mode == "token":
                cost_val = (input_t / 1_000_000) * model.input_price + (output_t / 1_000_000) * model.output_price
            elif model.pricing_mode == "token_media":
                cost_val = (input_t / 1_000_000) * model.input_price + (output_t / 1_000_000) * model.output_price + images * model.image_price
            elif model.pricing_mode == "request":
                cost_val = model.request_price
            elif model.pricing_mode == "duration":
                cost_val = (duration / 1000) * model.duration_price
            else:
                cost_val = r.get("cost", 0) or 0  # periodic 由人工填写

            record = CostRecord(
                model_id=model.identifier,
                model_name=model.name,
                task_id=task.id,
                task_name=task.name,
                username=username,
                input_tokens=input_t,
                output_tokens=output_t,
                image_count=images,
                duration_ms=duration,
                cost=round(cost_val, 6),
                currency=model.currency,
                status=status,
            )
            cost_store.add_record(record)
            logger.info(f"[成本] model={model.identifier} input={input_t} output={output_t}"
                        f" images={images} duration={duration:.0f}ms"
                        f" cost={round(cost_val,6)} {model.currency}"
                        f" status={status} task={task.id}")
            recorded += 1

        if recorded > 0:
            logger.info(f"[成本] 任务 {task.id} 共记录 {recorded} 条调用")
    except Exception as e:
        logger.warning(f"[成本] 记录失败: {e}")


async def _get_throttle_sem(model_id: str, tenant_id: str = "default") -> asyncio.Semaphore | None:
    """获取模型的限流信号量。已达限额的模型会受限。"""
    try:
        from ..cost.store import get_cost_store
        store = get_cost_store(tenant_id)
        model = store.get_model(model_id)
        if not model or not model.enabled:
            return None
        if model.limit_action != "throttle":
            return None
        budget = model.budget_limit or 0
        if budget <= 0:
            return None
        period_cost = model.month_cost or 0
        warn_val = model.warn_value if model.warn_enabled else 0
        if period_cost / budget * 100 < warn_val:
            return None  # 未超预警，不限速

        rps = max(0.1, model.throttle_rps or 1.0)
        async with _throttle_lock:
            sem = _throttle_semaphores.get(model_id)
            if sem is None or abs(sem._value - rps) > 0.01:
                sem = asyncio.Semaphore(int(rps))
                _throttle_semaphores[model_id] = sem
        return sem
    except Exception:
        return None


async def _check_budget_blocked(model_id: str, tenant_id: str = "default") -> str | None:
    """检查模型是否因预算超限被 block。返回 None = 放行，返回字符串 = 错误原因。"""
    try:
        from ..cost.store import get_cost_store
        store = get_cost_store(tenant_id)
        m = store.get_model(model_id)
        if not m or not m.enabled:
            return None  # 已停用的模型由上层处理
        if m.limit_action != "block" or not m.limit_enabled:
            return None
        budget = m.budget_limit or 0
        if budget <= 0:
            return None
        period_cost = m.month_cost or 0
        limit_val = m.limit_value if m.limit_type == "percent" else (m.limit_value / budget * 100 if budget > 0 else 0)
        pct = period_cost / budget * 100 if budget > 0 else 0
        if pct >= limit_val:
            logger.warning(f"[预算] 模型 {model_id} 已达限额: {pct:.1f}%/{limit_val:.0f}% period_cost={period_cost:.2f} budget={budget}")
            return f"预算超限（{pct:.1f}%/{limit_val:.0f}%），模型调用已暂停，请等待下个预算周期"
    except Exception:
        pass
    return None


async def _check_budget_fallback(model_id: str, tenant_id: str = "default") -> bool:
    """检查模型是否因预算超限应触发 fallback 降级。"""
    try:
        from ..cost.store import get_cost_store
        store = get_cost_store(tenant_id)
        m = store.get_model(model_id)
        if not m or not m.enabled or not m.limit_enabled:
            return False
        if m.limit_action != "fallback":
            return False
        budget = m.budget_limit or 0
        if budget <= 0:
            return False
        period_cost = m.month_cost or 0
        limit_val = m.limit_value if m.limit_type == "percent" else (m.limit_value / budget * 100 if budget > 0 else 0)
        pct = period_cost / budget * 100 if budget > 0 else 0
        if pct >= limit_val:
            logger.warning(f"[预算] 模型 {model_id} 超限触发 fallback: {pct:.1f}%/{limit_val:.0f}% → 降为系统默认模型")
            return True
    except Exception:
        pass
    return False

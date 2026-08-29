"""提取任务预算检查 —— 成本记录 + 限流 + 预算告警/拦截/降级。"""

from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)

# ── 限流信号量（进程内共享）──
_throttle_semaphores: dict[str, asyncio.Semaphore] = {}
_throttle_lock = asyncio.Lock()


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

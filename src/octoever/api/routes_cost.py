"""成本管理 API —— 模型计费配置 + 成本统计 + 调用明细。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Request

from ..cost.store import get_cost_store, CostModel, invalidate_models_cache

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/cost", tags=["cost"])


def _require_role(request: Request, min_role: str = "analyst") -> None:
    role = request.scope.get("role", "")
    levels = {"admin": 100, "analyst": 60, "editor": 40, "viewer": 20}
    required = levels.get(min_role, 60)
    current = levels.get(role, 0)
    if current < required:
        raise HTTPException(status_code=403, detail=f"需 {min_role} 及以上权限")


# ═══════════════════════════════════════════════════════════
# 模型 CRUD
# ═══════════════════════════════════════════════════════════

@router.get("/models")
async def list_models():
    store = get_cost_store()
    models = store.list_models()
    store.get_stats()  # 刷新运行时统计字段
    # 自动迁移旧数据（仅首次）
    if not getattr(_migrate_old_models, "_done", False):
        _migrate_old_models()
        _migrate_old_models._done = True

    return {"models": [
        {"id": m.id, "name": m.name, "identifier": m.identifier,
         "provider": m.provider, "pricing_mode": m.pricing_mode, "enabled": m.enabled,
         "currency": m.currency,
         "input_price": m.input_price, "output_price": m.output_price,
         "image_price": m.image_price, "request_price": m.request_price,
         "duration_price": m.duration_price, "periodic_cost": m.periodic_cost,
         "price_unit": m.price_unit,
         "context_limit": m.context_limit, "max_output_tokens": m.max_output_tokens,
         "timeout": m.timeout, "max_retries": m.max_retries, "remark": m.remark,
         "budget_period": m.budget_period, "budget_limit": m.budget_limit,
         "warn_enabled": m.warn_enabled, "warn_type": m.warn_type, "warn_value": m.warn_value,
         "warn_channels": m.warn_channels, "warn_template": m.warn_template or "",
         "limit_enabled": m.limit_enabled, "limit_type": m.limit_type, "limit_value": m.limit_value, "limit_action": m.limit_action,
         "limit_channels": m.limit_channels, "limit_template": m.limit_template or "", "throttle_rps": m.throttle_rps or 1.0,
         "blocked_reason": m.blocked_reason or "", "blocked_at": m.blocked_at or "",
         "month_cost": m.month_cost, "budget_usage_pct": m.budget_usage_pct,
         "total_calls": m.total_calls, "today_calls": m.today_calls,
         "sort_order": m.sort_order, "created_at": m.created_at, "updated_at": m.updated_at}
        for m in models
    ]}


@router.get("/models/available")
async def list_available_models():
    """返回提取配置中已测试成功、可用于设置成本的模型列表。

    优先使用 model_name 作为标识；未填 model_name 时用连接名称兜底。
    """
    from ..extraction.store import get_extraction_store
    ext_store = get_extraction_store()
    cost_store = get_cost_store()

    ext_models = ext_store.list_models()
    cost_identifiers = {m.identifier for m in cost_store.list_models()}

    available = []
    for em in ext_models:
        # 只展示测试成功的模型
        if em.last_test_ok is not True:
            continue
        # 优先用 model_name，否则用连接名称兜底
        identifier = (em.model_name or em.name).strip().lower()
        display_name = em.model_name or em.name
        available.append({
            "model_name": identifier,
            "name": display_name,
            "raw_name": em.name,
            "id": em.id,
            "identifier": identifier,
            "has_pricing": identifier in cost_identifiers,
            "mode": em.mode,
            "max_tokens": em.max_tokens or 4096,
            "timeout": em.timeout or 60,
        })
    return {"models": available}


@router.post("/models")
async def create_model(request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    identifier = (body.get("identifier", "") or "").strip().lower()
    if not identifier:
        raise HTTPException(status_code=400, detail="模型标识不能为空")
    if get_cost_store().identifier_exists(identifier):
        raise HTTPException(status_code=400, detail="该模型标识已被使用")
    m = CostModel(
        name=body.get("name", ""),
        identifier=identifier,
        provider=body.get("provider", ""),
        pricing_mode=body.get("pricing_mode", "token"),
        enabled=body.get("enabled", True),
        currency=body.get("currency", "CNY"),
        input_price=float(body.get("input_price", 0)),
        output_price=float(body.get("output_price", 0)),
        image_price=float(body.get("image_price", 0)),
        request_price=float(body.get("request_price", 0)),
        duration_price=float(body.get("duration_price", 0)),
        periodic_cost=float(body.get("periodic_cost", 0)),
        price_unit=body.get("price_unit", "1M"),
        context_limit=int(body.get("context_limit", 4096)),
        max_output_tokens=int(body.get("max_output_tokens", 8192)),
        timeout=int(body.get("timeout", 60)),
        max_retries=int(body.get("max_retries", 3)),
        remark=body.get("remark", ""),
        budget_period=body.get("budget_period", "monthly"),
        budget_limit=float(body.get("budget_limit", 0)),
        warn_enabled=body.get("warn_enabled", True),
        warn_type=body.get("warn_type", "percent"),
        warn_value=float(body.get("warn_value", 80)),
        warn_channels=list(body.get("warn_channels", []) or []),
        warn_template=body.get("warn_template", ""),
        limit_enabled=body.get("limit_enabled", False),
        limit_type=body.get("limit_type", "percent"),
        limit_value=float(body.get("limit_value", 100)),
        limit_channels=list(body.get("limit_channels", []) or []),
        limit_template=body.get("limit_template", ""),
        throttle_rps=float(body.get("throttle_rps", 1.0)),
        limit_action=body.get("limit_action", "alert"),
    )
    result = get_cost_store().create_model(m)
    invalidate_models_cache()
    logger.info(f"成本模型创建: name={m.name} id={result.id}")
    return {"status": "ok", "id": result.id}


@router.put("/models/{identifier}")
async def update_model(identifier: str, request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    new_id = (body.get("identifier", "") or "").strip().lower()
    if new_id and new_id != identifier:
        if get_cost_store().identifier_exists(new_id):
            raise HTTPException(status_code=400, detail="该模型标识已被使用")
    result = get_cost_store().update_model(identifier, body)
    if not result:
        raise HTTPException(status_code=404, detail="模型不存在")
    invalidate_models_cache()
    return {"status": "ok"}


@router.delete("/models/{identifier}")
async def delete_model(identifier: str, request: Request):
    _require_role(request, "admin")
    ok = get_cost_store().delete_model(identifier)
    invalidate_models_cache()
    if not ok:
        raise HTTPException(status_code=404, detail="模型不存在")
    return {"status": "deleted"}


@router.post("/models/{identifier}/check")
async def check_identifier(identifier: str):
    exists = get_cost_store().identifier_exists(identifier)
    return {"exists": exists}


def _migrate_old_models() -> None:
    """兼容存量旧数据：旧计费模式映射 + 预算字段初始化。"""
    store = get_cost_store()
    store._ensure_loaded()
    migrated = False
    for m in list(store._models.values()):
        changed = False
        # 旧计费模式映射
        if m.pricing_mode == "time":
            m.pricing_mode = "request"
            changed = True
        elif m.pricing_mode == "request" and not m.input_price and not m.output_price:
            m.pricing_mode = "request"
            changed = True
        # 旧预算字段迁移
        if m.monthly_budget > 0 and m.budget_limit == 0:
            m.budget_limit = m.monthly_budget
            changed = True
        if m.warn_value == 0 and m.alert_threshold_80:
            m.warn_value = 80.0
            m.warn_enabled = True
            changed = True
        if m.limit_value == 0 and m.alert_threshold_100:
            m.limit_value = 100.0
            m.limit_enabled = True
            changed = True
        if m.limit_action == "block":
            m.limit_action = "block"
            changed = True
        if changed:
            migrated = True
    if migrated:
        store._save_models()
        logger.info("✅ 旧成本模型数据已迁移到新字段")


# ═══════════════════════════════════════════════════════════
# 统计与明细
# ═══════════════════════════════════════════════════════════

@router.get("/stats")
async def get_stats():
    return get_cost_store().get_stats()


@router.get("/models/{identifier}/records")
async def get_model_records(
    identifier: str,
    days: int = Query(30),
    offset: int = Query(0),
    limit: int = Query(50),
):
    store = get_cost_store()
    m = store.get_model(identifier)
    if not m:
        raise HTTPException(status_code=404, detail="模型不存在")
    records = store.get_records(model_id=identifier, days=days, offset=offset, limit=limit)
    return {"records": [
        {"id": r.id, "task_id": r.task_id, "task_name": r.task_name, "username": r.username,
         "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
         "image_count": r.image_count, "duration_ms": r.duration_ms,
         "cost": r.cost, "currency": r.currency, "status": r.status, "created_at": r.created_at}
        for r in records
    ]}

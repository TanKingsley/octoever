"""成本管理 API —— 模型计费配置 + 成本统计 + 调用明细。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Request

from ..cost.store import get_cost_store, CostModel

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
    return {"models": [
        {"id": m.id, "name": m.name, "identifier": m.identifier,
         "provider": m.provider, "pricing_mode": m.pricing_mode, "enabled": m.enabled,
         "currency": m.currency, "input_price": m.input_price, "output_price": m.output_price,
         "price_unit": m.price_unit,
         "context_limit": m.context_limit, "max_output_tokens": m.max_output_tokens,
         "timeout": m.timeout, "max_retries": m.max_retries, "remark": m.remark,
         "monthly_budget": m.monthly_budget,
         "alert_threshold_80": m.alert_threshold_80, "alert_threshold_100": m.alert_threshold_100,
         "overrun_action": m.overrun_action,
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
        price_unit=body.get("price_unit", "1M"),
        context_limit=int(body.get("context_limit", 64000)),
        max_output_tokens=int(body.get("max_output_tokens", 8192)),
        timeout=int(body.get("timeout", 30)),
        max_retries=int(body.get("max_retries", 3)),
        remark=body.get("remark", ""),
        monthly_budget=float(body.get("monthly_budget", 0)),
        alert_threshold_80=body.get("alert_threshold_80", True),
        alert_threshold_100=body.get("alert_threshold_100", True),
        overrun_action=body.get("overrun_action", "alert"),
    )
    result = get_cost_store().create_model(m)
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
    return {"status": "ok"}


@router.delete("/models/{identifier}")
async def delete_model(identifier: str, request: Request):
    _require_role(request, "admin")
    ok = get_cost_store().delete_model(identifier)
    if not ok:
        raise HTTPException(status_code=404, detail="模型不存在")
    return {"status": "deleted"}


@router.post("/models/{identifier}/check")
async def check_identifier(identifier: str):
    exists = get_cost_store().identifier_exists(identifier)
    return {"exists": exists}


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
        {"id": r.id, "task_id": r.task_id, "task_name": r.task_name,
         "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
         "cost": r.cost, "currency": r.currency, "created_at": r.created_at}
        for r in records
    ]}

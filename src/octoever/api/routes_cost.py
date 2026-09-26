"""成本管理 API —— 模型计费配置 + 成本统计 + 调用明细。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Request

from ..cost.store import get_cost_store, CostModel, invalidate_models_cache
from ..api.routes_extraction_utils import get_tenant, _require_role

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/cost", tags=["cost"])




# ═══════════════════════════════════════════════════════════
# 模型 CRUD
# ═══════════════════════════════════════════════════════════

@router.get("/models")
async def list_models(request: Request):
    _require_role(request, "analyst")
    store = get_cost_store(get_tenant(request))
    models = store.list_models()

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
async def list_available_models(request: Request):
    """返回提取配置中已测试成功、可用于设置成本的模型列表。

    优先使用 model_name 作为标识；未填 model_name 时用连接名称兜底。

    ⚠️ 这条**不是纯成本接口**：它读的是**提取模块**的 store，吐出租户下所有测试通过的
    模型连接（连接名 / model_name / mode / max_tokens / timeout）。不加门就等于让任何
    登录用户绕过提取模块的权限枚举这份连接清单，故与其余租户级读接口同口径收 analyst+。
    它唯一的消费场景是成本页的模型选择器，而那页本身就是 analyst+。
    """
    _require_role(request, "analyst")
    from ..extraction.store import get_extraction_store
    ext_store = get_extraction_store(get_tenant(request))
    cost_store = get_cost_store(get_tenant(request))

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
    if get_cost_store(get_tenant(request)).identifier_exists(identifier):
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
    result = get_cost_store(get_tenant(request)).create_model(m)
    invalidate_models_cache(get_tenant(request))
    logger.info(f"成本模型创建: name={m.name} id={result.id}")
    return {"status": "ok", "id": result.id}


@router.put("/models/{identifier}")
async def update_model(identifier: str, request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    new_id = (body.get("identifier", "") or "").strip().lower()
    if new_id and new_id != identifier:
        if get_cost_store(get_tenant(request)).identifier_exists(new_id):
            raise HTTPException(status_code=400, detail="该模型标识已被使用")
    result = get_cost_store(get_tenant(request)).update_model(identifier, body)
    if not result:
        raise HTTPException(status_code=404, detail="模型不存在")
    invalidate_models_cache(get_tenant(request))
    logger.info(f"更新成本模型: id={identifier} fields={list(body.keys())}")
    return {"status": "ok"}


@router.delete("/models/{identifier}")
async def delete_model(identifier: str, request: Request):
    _require_role(request, "admin")
    ok = get_cost_store(get_tenant(request)).delete_model(identifier)
    invalidate_models_cache(get_tenant(request))
    if not ok:
        raise HTTPException(status_code=404, detail="模型不存在")
    logger.info(f"删除成本模型: id={identifier}")
    return {"status": "deleted"}


@router.post("/models/{identifier}/check")
async def check_identifier(identifier: str, request: Request):
    """「这个模型标识配过没有」—— 纯存在性探针。

    它本身只泄漏「某 identifier 存不存在」，敏感度低（标识通常就是公开的模型名，
    且 `/models` 的 `has_pricing` 已给出同样信息）。但它是**新建模型前的可用性预检**，
    消费方只可能是 analyst+ 的成本编辑面，故一并收口，不留「为什么这条例外」的解释负担。
    """
    _require_role(request, "analyst")
    exists = get_cost_store(get_tenant(request)).identifier_exists(identifier)
    return {"exists": exists}


# ═══════════════════════════════════════════════════════════
# 统计与明细
# ═══════════════════════════════════════════════════════════

@router.get("/stats")
async def get_stats(request: Request):
    _require_role(request, "analyst")
    return get_cost_store(get_tenant(request)).get_stats()


@router.get("/models/{identifier}/records")
async def get_model_records(
    request: Request,
    identifier: str,
    days: int = Query(30),
    offset: int = Query(0),
    limit: int = Query(50),
    record_type: str = Query("", description="按模块筛；留空 = 全部模块")):
    _require_role(request, "analyst")
    store = get_cost_store(get_tenant(request))
    m = store.get_model(identifier)
    if not m:
        raise HTTPException(status_code=404, detail="模型不存在")
    records = store.get_records(model_id=identifier, days=days, offset=offset,
                                limit=limit, record_type=record_type)
    return {"records": [
        {"id": r.id, "record_type": r.record_type,
         "task_id": r.task_id, "task_name": r.task_name, "username": r.username,
         "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
         # 🔴 `None`（不知道：历史行 / 该 provider 不上报）与 `0`（确实没命中）
         # 必须原样传出去，⛔ 别在这里 `or 0` 抹平 —— 前端靠它决定显示「—」还是「0」。
         "cached_tokens": r.cached_tokens,
         "image_count": r.image_count, "duration_ms": r.duration_ms,
         "cost": r.cost, "currency": r.currency, "status": r.status, "created_at": r.created_at}
        for r in records
    ]}


# ═══════════════════════════════════════════════════════════
# 个人消耗（用户中心「我的消耗」）
# ═══════════════════════════════════════════════════════════

@router.get("/my-usage")
async def get_my_usage(request: Request, days: int = Query(30), limit: int = Query(100)):
    """当前登录用户**本人**的成本消耗 —— 按模块 × 模型聚合 + 最近明细。

    🔴 **无角色门**（与用户中心「通知渠道」同口径）：这是低权限用户唯一能读的成本接口，
    低权限用户本就该看得到自己的花销。越权风险由身份来源封死而非角色门：
    username **只从 `request.scope["username"]` 取**（TenantMiddleware 注入的服务端身份），
    请求里塞 `?username=xxx` / body 里的同名字段**一律不读**。
    """
    username = (request.scope.get("username") or "").strip()
    if not username:
        raise HTTPException(status_code=401, detail="未登录")
    return get_cost_store(get_tenant(request)).get_user_usage(
        username, days=days, limit=limit)

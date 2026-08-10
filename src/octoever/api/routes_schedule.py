"""调度管理 API —— 策略管理 + 队列 + 限流 + 任务链。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Request

from ..schedule.store import get_schedule_store, SchedulePolicy

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/schedule", tags=["schedule"])


def _require_role(request: Request, min_role: str = "analyst") -> None:
    role = request.scope.get("role", "")
    levels = {"admin": 100, "analyst": 60, "editor": 40, "viewer": 20}
    required = levels.get(min_role, 60)
    current = levels.get(role, 0)
    if current < required:
        raise HTTPException(status_code=403, detail=f"需 {min_role} 及以上权限")


# ═══════════════════════════════════════════════════════════
# 调度策略 CRUD
# ═══════════════════════════════════════════════════════════

@router.get("/policies")
async def list_policies():
    return {"policies": [
        {"id": p.id, "name": p.name, "enabled": p.enabled,
         "policy_type": p.policy_type, "scope_type": p.scope_type, "scope_ids": p.scope_ids,
         "config": p.config, "sort_order": p.sort_order,
         "created_at": p.created_at, "updated_at": p.updated_at}
        for p in get_schedule_store().list()
    ]}


@router.post("/policies")
async def create_policy(request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    name = (body.get("name", "") or "").strip()
    if not name or len(name) > 64:
        raise HTTPException(status_code=400, detail="策略名称 1-64 字")
    p = SchedulePolicy(
        name=name, enabled=body.get("enabled", True),
        policy_type=body.get("policy_type", "priority"),
        scope_type=body.get("scope_type", "all"),
        scope_ids=body.get("scope_ids", []),
        config=body.get("config", {}),
    )
    result = get_schedule_store().create(p)
    logger.info(f"创建调度策略: name={name} type={p.policy_type} id={result.id[:12]}")
    return {"status": "ok", "id": result.id}


@router.put("/policies/{policy_id}")
async def update_policy(policy_id: str, request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    result = get_schedule_store().update(policy_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="策略不存在")
    logger.info(f"更新调度策略: id={policy_id[:12]} fields={list(body.keys())}")
    return {"status": "ok"}


@router.delete("/policies/{policy_id}")
async def delete_policy(policy_id: str, request: Request):
    _require_role(request, "admin")
    ok = get_schedule_store().delete(policy_id)
    if not ok:
        raise HTTPException(status_code=404, detail="策略不存在")
    logger.info(f"删除调度策略: id={policy_id[:12]}")
    return {"status": "deleted"}


# ═══════════════════════════════════════════════════════════
# 队列 + 资源监控（占位）
# ═══════════════════════════════════════════════════════════

@router.get("/queue")
async def get_queue():
    from ..schedule.engine import get_schedule_engine
    sched = await get_schedule_engine()
    status = sched.get_queue_status()
    policies = get_schedule_store().list()
    max_c = 10
    for p in policies:
        if p.enabled and p.policy_type == "rate_limit" and (p.config or {}).get("dimension") == "global":
            max_c = int((p.config or {}).get("max_concurrent", 10))
    return {**status, "max_concurrent": max_c}


@router.get("/stats")
async def get_stats():
    from ..schedule.engine import get_schedule_engine
    from ..config import settings
    sched = await get_schedule_engine()
    status = sched.get_queue_status()
    max_c = settings.max_concurrent_tasks or 10
    # 策略值覆盖系统默认
    from ..schedule.store import get_schedule_store
    for p in (get_schedule_store().list() or []):
        if p.enabled and p.policy_type == "rate_limit":
            mc = int((p.config or {}).get("max_concurrent", 0) or 0)
            if mc > 0: max_c = mc; break
    running = status["running_count"]
    return {
        "running": running,
        "queued": status["queued_count"],
        "max_concurrent": max_c,
        "completed_today": 0,
        "utilization": round(running / max_c * 100, 1) if max_c > 0 else 0,
    }

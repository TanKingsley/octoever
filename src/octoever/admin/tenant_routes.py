"""
空间（租户）管理 API —— 仅 super_admin 可操作。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from ..api.schemas import TenantCreateRequest, TenantUpdateRequest, TenantOut
from ..utils.tenant_store import get_tenant_store

from .routes import _mask_url_password

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/tenants", tags=["tenants"])


def _require_super_admin(request: Request) -> tuple[str, str]:
    """校验 super_admin 角色，返回 (username, tenant_id)。"""
    username = request.scope.get("username", "")
    role = request.scope.get("role", "")
    tenant_id = request.scope.get("tenant_id", "default")
    if not username:
        raise HTTPException(status_code=401, detail="未认证")
    if role != "super_admin":
        raise HTTPException(status_code=403, detail="仅超级管理员可管理空间")
    return username, tenant_id


@router.get("", response_model=list[TenantOut])
async def list_tenants(request: Request):
    """列出所有空间（super_admin 专属）。"""
    _require_super_admin(request)
    store = get_tenant_store()
    tenants = store.list_all()
    return [
        TenantOut(
            id=t.id,
            name=t.name,
            description=t.description,
            database_url=_mask_url_password(t.database_url),
            created_at=t.created_at,
            user_count=t.user_count,
        )
        for t in tenants
    ]


@router.post("", response_model=TenantOut)
async def create_tenant(req: TenantCreateRequest, request: Request):
    """创建新空间（super_admin 专属）。"""
    _require_super_admin(request)
    store = get_tenant_store()
    t = store.create(req.id, req.name, req.description, database_url=req.database_url)
    if t is None:
        raise HTTPException(status_code=409, detail=f"空间 '{req.id}' 已存在")
    return TenantOut(
        id=t.id,
        name=t.name,
        description=t.description,
        database_url=_mask_url_password(t.database_url),
        created_at=t.created_at,
        user_count=t.user_count,
    )


@router.put("/{tenant_id}", response_model=TenantOut)
async def update_tenant(tenant_id: str, req: TenantUpdateRequest, request: Request):
    """更新空间名称/描述（super_admin 专属）。"""
    _require_super_admin(request)
    store = get_tenant_store()
    database_url = req.database_url
    # 回传的是脱敏值 → 保留原 database_url，避免把 *** 写进连接串
    if database_url is not None and "***" in database_url:
        existing = store.get(tenant_id)
        database_url = existing.database_url if existing else ""
    t = store.update(tenant_id, name=req.name, description=req.description, database_url=database_url)
    if t is None:
        raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")
    return TenantOut(
        id=t.id,
        name=t.name,
        description=t.description,
        database_url=_mask_url_password(t.database_url),
        created_at=t.created_at,
        user_count=t.user_count,
    )


@router.delete("/{tenant_id}")
async def delete_tenant(tenant_id: str, request: Request):
    """删除空间（super_admin 专属，有用户存在的空间不可删除）。"""
    _require_super_admin(request)
    if tenant_id == "default":
        raise HTTPException(status_code=400, detail="不能删除默认空间")
    store = get_tenant_store()
    ok = store.delete(tenant_id)
    if not ok:
        # 检查是否因为存在用户
        t = store.get(tenant_id)
        if t and t.user_count > 0:
            raise HTTPException(
                status_code=409,
                detail=f"空间 '{tenant_id}' 还有 {t.user_count} 个用户，请先迁移或删除用户",
            )
        raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")
    return {"status": "deleted", "id": tenant_id}

"""
空间（租户）管理 API —— 仅 super_admin 可操作。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from ..api.schemas import TenantCreateRequest, TenantUpdateRequest, TenantOut
from ..cost.store import RECORD_TYPES
from ..utils.tenant_features import features_of, invalidate_features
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
            features=features_of(t.features),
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
        # 新建空间 features 为空 ⇒ 归一化成「三个模块全开」（R7：缺键=开）
        features=features_of(t.features),
    )


@router.put("/{tenant_id}", response_model=TenantOut)
async def update_tenant(tenant_id: str, req: TenantUpdateRequest, request: Request):
    """更新空间名称/描述/能力开关（super_admin 专属）。"""
    username = _require_super_admin(request)[0]
    store = get_tenant_store()

    # ── 能力开关校验：未知键**拒绝**，不静默忽略 ──
    # 静默忽略的后果是「管理员以为关掉了，其实没关」—— 这是安全开关，不能猜。
    features = None
    if req.features is not None:
        unknown = sorted(set(req.features) - set(RECORD_TYPES))
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"未知的能力键: {', '.join(unknown)}（可用: {', '.join(RECORD_TYPES)}）",
            )
        features = {k: bool(v) for k, v in req.features.items()}

    database_url = req.database_url
    # 回传的是脱敏值 → 保留原 database_url，避免把 *** 写进连接串
    if database_url is not None and "***" in database_url:
        existing = store.get(tenant_id)
        database_url = existing.database_url if existing else ""
    t = store.update(tenant_id, name=req.name, description=req.description,
                     database_url=database_url, features=features)
    if t is None:
        raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")

    if features is not None:
        # 主动失效：本进程立即生效。
        # 🔴 只在单进程下成立 —— 扩副本时其他副本要等 TTL（utils/tenant_features._TTL）自然过期，
        #    不会报错、不会崩，只是**静默地**晚几十秒。与「扩 worker/副本前须先补跨进程终止」同类。
        invalidate_features(tenant_id)
        from ..utils.audit_log import audit
        audit(username, "修改租户能力",
              f"空间={tenant_id} 能力={t.features}",
              request.client.host if request.client else "")

    return TenantOut(
        id=t.id,
        name=t.name,
        description=t.description,
        database_url=_mask_url_password(t.database_url),
        created_at=t.created_at,
        user_count=t.user_count,
        features=features_of(t.features),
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

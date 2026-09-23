"""
空间（租户）管理 API —— 仅 super_admin 可操作。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from ..api.schemas import TenantCreateRequest, TenantUpdateRequest, TenantOut
from ..cost.store import RECORD_TYPES
from ..utils.tenant_features import features_of, invalidate_features
from ..utils.tenant_mcp_ext import invalidate_mcp_ext, mcp_ext_on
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
            mcp_ext={"enabled": mcp_ext_on(t.mcp_ext)},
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
        # ⚠️ 方向相反：外部工具**新建空间一律未开通**（缺键=关），要超管显式勾。
        mcp_ext={"enabled": mcp_ext_on(t.mcp_ext)},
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

    # ── 外部工具开关（⑤）：同样未知键**拒绝** ──
    # 这里比 features 更要紧：本开关的语义是"允不允许把本租户数据发给平台外的第三方"，
    # 静默忽略一个拼错的键 ⇒ 管理员以为开通了（或以为关掉了），而实际相反。
    mcp_ext = None
    if req.mcp_ext is not None:
        unknown = sorted(set(req.mcp_ext) - {"enabled"})
        if unknown:
            raise HTTPException(
                status_code=400, detail=f"未知的外部工具键: {', '.join(unknown)}（可用: enabled）")
        mcp_ext = {"enabled": bool(req.mcp_ext.get("enabled"))}

    database_url = req.database_url
    # 回传的是脱敏值 → 保留原 database_url，避免把 *** 写进连接串
    if database_url is not None and "***" in database_url:
        existing = store.get(tenant_id)
        database_url = existing.database_url if existing else ""
    t = store.update(tenant_id, name=req.name, description=req.description,
                     database_url=database_url, features=features, mcp_ext=mcp_ext)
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

    if mcp_ext is not None:
        # 与 features 同款：本进程立即生效，扩副本要等 TTL（utils/tenant_mcp_ext._TTL）。
        invalidate_mcp_ext(tenant_id)
        # 🔴 **这一笔审计比能力开关那笔重要**：它是"数据可以出平台"这件事的唯一记录。
        # 写清楚"开/关"和操作人，而不是只记一个 dict（回看时 dict 还得人脑解释）。
        from ..utils.audit_log import audit
        audit(username, "修改租户外部工具开关",
              f"空间={tenant_id} {'已开通' if mcp_ext['enabled'] else '已关闭'}外部工具",
              request.client.host if request.client else "")

    return TenantOut(
        id=t.id,
        name=t.name,
        description=t.description,
        database_url=_mask_url_password(t.database_url),
        created_at=t.created_at,
        user_count=t.user_count,
        features=features_of(t.features),
        mcp_ext={"enabled": mcp_ext_on(t.mcp_ext)},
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

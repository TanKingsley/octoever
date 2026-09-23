"""
空间（租户）管理 API —— 仅 super_admin 可操作。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from ..api.schemas import TenantCreateRequest, TenantUpdateRequest, TenantOut
from ..cost.store import RECORD_TYPES
from ..utils.tenant_features import features_of, invalidate_features
from ..utils.tenant_mcp_ext import invalidate_mcp_ext, mcp_ext_on, skills_on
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


#: 能力包键（`<服务id>/<能力包id>`）的长度上限。**宽松形状校验**，不是字符集白名单 ——
#: 严格的字符集在这里会变成**第二份**实现（真值在 `mcp_ext/config_store`），
#: 而两边漂移的症状是"平台配得出来、空间却勾不上"，且不报错。
_SKILL_KEY_MAX = 128


def _mcp_ext_out(raw) -> dict:
    """回显这一列。🔴 **必须同时带 `skills`** —— 少了它，前端保存一次就把勾选全丢掉。

    归一方向与读侧**同源**（`mcp_ext_on` / `skills_on`，都是同一个模块）：
    库里是脏值时回显的是「关 + 空」，而不是把脏值原样丢给前端去猜。
    ⚠️ 排序（`sorted`）只为**输出稳定**：`frozenset` 的迭代顺序跨进程不保证，
    不稳定的话同一份数据两次请求回显不同 ⇒ 前端 diff/测试都变成随机。
    """
    return {"enabled": mcp_ext_on(raw),
            "skills": {k: True for k in sorted(skills_on(raw))}}


def _parse_skills_payload(raw) -> dict:
    """校验空间侧提交的能力包勾选。**非法 ⇒ 400**（绝不静默丢弃、绝不宽容解读）。

    🔴 **值必须是真布尔**（不是 `bool(v)`）：读侧只认 `v is True`，写侧若把 `"no"` /
    `1` / `{}` 归一成 `True`，症状是**静默开通一个第三方工具面** —— 这正是本模块
    全篇在防的那件事（`utils/tenant_mcp_ext` 的模块 docstring）。

    ⚠️ 这里**不校验"这个包存在"**：空间里允许保留指向**已删除**的能力包的键
    （读了不算数即可，见 `skills_on`）。多一条"存在性"校验就得同步两份配置，
    而那份配置随时可能变 —— 删包时按这里校验会把删除操作卡死。
    """
    if not isinstance(raw, dict):
        raise HTTPException(status_code=400,
                            detail="skills 必须是一个对象：{<服务id>/<能力包id>: true}")
    out: dict[str, bool] = {}
    for k, v in raw.items():
        if not isinstance(v, bool):
            raise HTTPException(status_code=400,
                                detail=f"能力包 {k!r} 的取值必须是 true / false")
        sid, sep, kid = k.partition("/") if isinstance(k, str) else ("", "", "")
        if not sep or not sid or not kid or "/" in kid or len(k) > _SKILL_KEY_MAX \
                or any(c.isspace() for c in k):
            raise HTTPException(
                status_code=400,
                detail=f"能力包键 {k!r} 形状不对（应为 <服务id>/<能力包id>，如 legal/law_search）")
        out[k] = v
    return out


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
            mcp_ext=_mcp_ext_out(t.mcp_ext),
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
        mcp_ext=_mcp_ext_out(t.mcp_ext),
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
        unknown = sorted(set(req.mcp_ext) - {"enabled", "skills"})
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"未知的外部工具键: {', '.join(unknown)}（可用: enabled, skills）")
        mcp_ext = {"enabled": bool(req.mcp_ext.get("enabled"))}
        # 🔴 **只在客户端**带了这个键时**才下发它**（不写成 `.get("skills", {})`）：
        # `store.update` 的合并是**顶层按键**的，传了 `skills` 就会整块替换。
        # 老前端（本批之前的门户页）根本不发这个键 ⇒ 补默认值等于**每次改名字都把
        # 这个空间勾好的能力包全抹掉**（表现是"工具莫名其妙全没了"）。
        if "skills" in req.mcp_ext:
            # ⚠️ 整块替换**保留**，不做嵌套合并：嵌套合并 = 永远删不掉一个键
            # （只能置 false 让它变成永久噪声），而这里的方向是 fail-closed
            # （少勾 = 少挂工具），且 UI 每次都提交完整的一份。
            mcp_ext["skills"] = _parse_skills_payload(req.mcp_ext.get("skills"))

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
        # ⑥ 起带上"勾了几个能力包"：只有"开通/关闭"的话，回看时看不出
        # 「开通了但一个包都没勾」（正是让整空间完全没有外部工具的那种状态）。
        packs = ""
        if "skills" in mcp_ext:
            packs = f"、已勾选 {sum(1 for v in mcp_ext['skills'].values() if v is True)} 个能力包"
        audit(username, "修改租户外部工具开关",
              f"空间={tenant_id} {'已开通' if mcp_ext['enabled'] else '已关闭'}外部工具{packs}",
              request.client.host if request.client else "")

    return TenantOut(
        id=t.id,
        name=t.name,
        description=t.description,
        database_url=_mask_url_password(t.database_url),
        created_at=t.created_at,
        user_count=t.user_count,
        features=features_of(t.features),
        mcp_ext=_mcp_ext_out(t.mcp_ext),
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

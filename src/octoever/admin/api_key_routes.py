"""API Key 管理面 —— 签发 / 列表 / 吊销 / 连坐吊销。

挂 `/api/v1/admin/api-keys`（`admin_router` 的前缀），因此：

* 天然被 `cost/store.py` 的 `NON_MODULE_ROUTES` 里的 `/api/v1/admin` 覆盖 ——
  密钥管理是平台能力，**不随任何业务模块开关一起关**。否则关掉爬虫就连
  「吊销一把泄露的 key」都做不了，那是把安全操作绑在业务授权上。
* 复用 `admin/routes.py` 的 `_require_admin`，全仓没有 `get_current_user` /
  `require_role` 这两个东西，别照着别的项目习惯造。

🔴 明文只在 `POST` 的响应里出现一次，之后库里只有 sha256，任何 `GET` 都不会返回它
（`ApiKeyStore.list` 另外还会把 `key_hash` 也剥掉）。
"""

from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..api.deps import audit_action, get_user_store
from ..auth.api_key_store import get_api_key_store
from ..utils.permissions import get_role_level
from .routes import _require_admin

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api-keys", tags=["api-keys"])

ACTION_CREATE = "创建API密钥"
ACTION_REVOKE = "吊销API密钥"


class CreateApiKeyRequest(BaseModel):
    name: str = Field(default="", max_length=64)
    username: str = Field(min_length=1, max_length=64)
    tenant_id: str = Field(min_length=1, max_length=64)
    expires_at: datetime | None = None
    #: 作用域。None / [] = **不限制**（与历史 key 的 NULL 同义）。
    #: 只在明确要收窄机器凭据时才填，见 `utils/api_scopes.py`。
    scopes: list[str] | None = None


class RevokeAllRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    tenant_id: str = Field(min_length=1, max_length=64)


def _resolve_target(username: str, tenant_id: str, caller_role: str, is_super: bool):
    """校验「调用者能不能给这个用户、在这个租户下签 key」。返回目标 User。

    三条门槛（**逐条给具体理由** —— 这是管理员自助排障的场合，笼统的 403
    只会逼人去翻日志）：
    1. 目标用户必须存在 —— I1 不变式：key 必须挂在一个真实 User 行上。
    2. 非超管不能给**级别高于自己**的人签 key。否则一个 admin 可以给自己造一把
       super_admin 身份的长期凭据，把角色体系整个绕过去。
    3. 目标租户必须在**该用户**的可达集合内 —— 否则签出来的是把用户身份
       平移到别的租户的越权凭据。
    """
    target = get_user_store().get(username)
    if target is None:
        raise HTTPException(status_code=404, detail=f"用户不存在：{username}")

    if not is_super and get_role_level(target.role) > get_role_level(caller_role):
        raise HTTPException(status_code=403, detail="不能为级别高于自己的用户签发密钥")

    accessible = {target.tenant_id} | set(target.tenant_ids or [])
    if tenant_id not in accessible:
        raise HTTPException(
            status_code=403,
            detail=f"用户 {username} 不属于租户 {tenant_id}",
        )
    return target


@router.post("")
async def create_api_key(request: Request, body: CreateApiKeyRequest):
    """签发一把新 key。**响应里的明文只此一次**。"""
    caller, _caller_tenant, is_super = _require_admin(request)
    _resolve_target(body.username, body.tenant_id, request.scope.get("role", ""), is_super)

    try:
        row, plaintext = get_api_key_store().generate(
            username=body.username,
            tenant_id=body.tenant_id,
            name=body.name,
            created_by=caller,
            expires_at=body.expires_at,
            scopes=body.scopes,
        )
    except ValueError as e:          # 未知作用域名 —— 别静默丢掉它签一把"全权限"的 key
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit_action(
        request, ACTION_CREATE,
        f"name={body.name} id={row['id']} user={body.username} tenant={body.tenant_id}"
        f" scopes={row['scopes'] or '不限制'}",
    )
    # 唯一一次返回明文的地方。前端必须提示「关闭后无法再次查看」。
    return {"key": plaintext, "id": row["id"], "key_prefix": row["key_prefix"],
            "name": row["name"], "username": row["username"], "tenant_id": row["tenant_id"],
            "scopes": row["scopes"],
            "expires_at": row["expires_at"], "created_at": row["created_at"]}


@router.get("")
async def list_api_keys(request: Request, tenant_id: str | None = None,
                        include_revoked: bool = True, usage_days: int = 7):
    """列出 key。默认只看本租户；超管可指定任意租户，或传 `tenant_id=` 看全部。

    🔴 返回体里**没有明文，也没有 hash**。

    每行带 `usage`：近 `usage_days` 天的**指标服务**调用 / 失败（口径见
    `models/core.py::ApiKeyUsage`）。⚠️ 它**不是**「这把 key 的全部请求」——
    只有 `/api/v1/metrics/*` 在记账。
    """
    _caller, caller_tenant, is_super = _require_admin(request)
    if tenant_id is None or tenant_id == "":
        scope_tenant = None if (is_super and tenant_id == "") else caller_tenant
    else:
        if not is_super and tenant_id != caller_tenant:
            raise HTTPException(status_code=403, detail="只能查看本租户的密钥")
        scope_tenant = tenant_id

    store = get_api_key_store()
    keys = store.list(scope_tenant, include_revoked=include_revoked)
    usage = store.usage_summary([k["id"] for k in keys], days=usage_days)
    for k in keys:
        # 没有用量的 key 显式补零，⛔ 不能让字段缺席 —— 前端读到 undefined
        # 会渲染成空白，而空白读起来像「加载失败」。
        k["usage"] = usage.get(k["id"], {"calls": 0, "failures": 0, "last_at": None})
    return {"keys": keys, "total": len(keys), "usage_days": usage_days}


@router.delete("/{key_id}")
async def revoke_api_key(request: Request, key_id: str):
    """吊销一把 key。**立即生效**：吊销后下一个请求就 401，无缓存 TTL 可等。"""
    caller, caller_tenant, is_super = _require_admin(request)
    store = get_api_key_store()
    row = store.get(key_id)
    if row is None:
        raise HTTPException(status_code=404, detail="密钥不存在")
    if not is_super and row["tenant_id"] != caller_tenant:
        raise HTTPException(status_code=403, detail="只能吊销本租户的密钥")

    ok = store.revoke(key_id, revoked_by=caller)
    if not ok:
        raise HTTPException(status_code=409, detail="密钥已被吊销")
    audit_action(
        request, ACTION_REVOKE,
        f"name={row['name']} id={key_id} user={row['username']} tenant={row['tenant_id']}",
    )
    return {"ok": True, "id": key_id}


@router.post("/revoke-all")
async def revoke_all_api_keys(request: Request, body: RevokeAllRequest):
    """**连坐吊销**：某人在某租户下的全部未吊销 key。

    这是 D6（改密码不连坐吊销 key）的配套出口 —— 平时不动，真出事了用这条
    显式且独立审计的路径一次清干净。
    """
    caller, caller_tenant, is_super = _require_admin(request)
    if not is_super and body.tenant_id != caller_tenant:
        raise HTTPException(status_code=403, detail="只能操作本租户的密钥")

    n = get_api_key_store().revoke_all_for_user(
        body.tenant_id, body.username, revoked_by=caller
    )
    audit_action(
        request, ACTION_REVOKE,
        f"revoke-all user={body.username} tenant={body.tenant_id} count={n}",
    )
    return {"ok": True, "revoked": n}


@router.get("/_meta")
async def api_key_meta(request: Request):
    """前端渲染用的小元数据：前缀与节流窗口，避免前端硬编码 `oct_`。"""
    # 🔴 返回值**有意**丢弃（2026-09-26 逐处标注，见 docs/archive/agent-write-tools-design.md §16）：
    # 本端点只做角色门，作用域就是调用者自己、不按超管分叉。对照同文件 :78/:105/:120/:145
    # —— 签名一模一样，但那些要点名"替谁建/看谁的 key"，**必须**接返回值（漏接 = 越权）。
    _require_admin(request)
    from ..auth.api_key_store import API_KEY_PREFIX
    from ..utils.api_scopes import scope_catalog
    # 作用域清单同样由服务端下发：新增作用域只改 `ALLOWED_SCOPES` 一处，
    # 前端 ⛔ 不再抄一份（抄一份就会出现「界面能选、后端拒签」）。
    return {"prefix": API_KEY_PREFIX, "scopes": scope_catalog()}

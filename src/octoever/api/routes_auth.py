"""
路由 —— 认证/授权/健康检查
"""
from __future__ import annotations

import asyncio, json, logging, re, secrets, time, uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, AsyncGenerator
from urllib.parse import quote as _urlquote

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, StreamingResponse, Response
import openpyxl

from ..config import settings
from ..auth import oidc
from ..auth.cookies import clear_session_cookie, extract_token, set_session_cookie
from ..auth.oidc import SSOConfig
from ..auth.sso_flows import SsoFlowStore
from ..cache import CacheResult, SemanticCache
from ..db.connector import DatabaseConnector
from ..db.executor import SQLExecutor
from ..fewshot.retriever import FewShotRetriever
from ..fewshot.store import FewShotExample, FewShotStore
from ..llm.base import GenerationResult
from ..llm.langchain_agent import LangChainSQLAgent
from ..auth import create_token, UserStore
from .deps import (
    get_tenant, fix_llm_json, insight_to_text,
    get_connector, get_executor, get_validator, get_engine,
    get_schema_retriever, get_fewshot_store, get_fewshot_retriever,
    get_cache, get_history_store, get_annotation_store,
    get_conversation_store, get_prompt_store, get_stats_aggregator,
    shutdown_resources, reset_schema_index, ensure_schema_indexed,
    quote_identifier, audit_action, get_user_store,
)
from .schemas import (
    AnnotationCreate, AnnotationListOut, AnnotationOut, AnnotationUpdate,
    AuthLoginRequest, ChangePasswordRequest, ForgotPasswordRequest,
    ConversationDetailOut, ConversationOut, ConversationTurnOut, ConversationUpdateRequest,
    DashboardOut, ExportRequest, FormatSQLRequest,
    HealthResponse, HistoryEntryOut, HistoryListOut, HistoryStatsOut,
    InsightTemplateCreate, InsightTemplateUpdate,
    NLQueryRequest, ExecuteSQLRequest, PaginationParams,
    ProfileUpdateRequest, TOTPVerifyRequest, TOTPDisableRequest,
    SSOExchangeRequest,
    PromptTemplateCreate, PromptTemplateOut, PromptTemplateUpdate, PromptVariablesOut,
    SemanticTermCreate, SemanticTermUpdate,
    SemanticMetricCreate, SemanticMetricUpdate,
    SemanticRelationCreate, SemanticRelationUpdate,
    SQLResult, SchemaInfo,
    TenantSwitchRequest,
    TrainBatchRequest, TrainExampleRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# 续签宽限期：token 过期后 7 天内仍可续签，超过则必须重新登录
_REFRESH_GRACE_SECONDS = 7 * 24 * 3600

# 忘记密码重置冷却：防止连发骚扰邮件（内存态，进程重启即清）
_RESET_COOLDOWN_SECONDS = 600
_reset_cooldowns: dict[str, float] = {}

# ---- Auth 端点 (无需鉴权) ----

def _login_response(user, token: str, *, role: str | None = None,
                    department: str = "") -> dict:
    """登录成功响应体（密码登录 / SSO exchange 共用同一形状，前端一次写入）。

    🔴 `role` 必须是**当前活动空间**的角色；缺省才回落 `user.role`（迁移期兼容）。
    """
    from ..utils.role_labels import get_role_label_store
    from ..utils.tenant_store import tenant_ids_with_names
    active_role = role or user.role
    return {
        "token": token, "tenant_id": user.tenant_id, "tenant_ids": user.tenant_ids,
        "tenant_info": tenant_ids_with_names(user.tenant_ids),
        "username": user.username,
        "role": active_role,
        "role_label": get_role_label_store().label(user.tenant_id, active_role),
        "department": department,
        "nickname": user.nickname or user.username,
        "must_change_password": user.must_change_password,
    }


@router.post("/auth/login")
async def auth_login(req: AuthLoginRequest, request: Request, response: Response):
    """登录 → 返回 JWT Token，同时写 httpOnly 会话 cookie（B3：浏览器主通道，body token 保留供 header 自动化）。"""
    store = get_user_store()
    ok, user, err_msg = store.authenticate(req.username, req.password)
    if not ok:
        raise HTTPException(status_code=401, detail=err_msg or "用户名或密码错误")
    store.record_login(user.username)
    # 🔴 角色取**主空间**的成员关系，⛔ 不再用全局 user.role。
    active = user.tenant_id or "default"
    role = store.role_for(user.username, active) or user.role
    department = store.department_for(user.username, active)
    token = create_token(user.username, active, role, token_version=user.token_version)
    set_session_cookie(response, token)
    logger.info(f"用户登录: username={user.username} role={role} tenant={active}")
    from ..utils.audit_log import audit; audit(user.username, "登录", f"用户 {user.username} 登录", request.client.host if request.client else "")
    return _login_response(user, token, role=role, department=department)


# ── SSO / OIDC 单点登录 ──
# 流程：GET /auth/sso 302 到 IdP → IdP 回跳 /auth/sso/callback（校验 state/验签/供给）
# → 签一次性 ticket → 302 /login?exchange=<ticket> → 前端 POST /auth/sso/exchange
# 换正式 JWT（JWT 不进 URL，防浏览器历史/代理日志/Referer 泄漏）。全匿名可达。

def _sso_config() -> SSOConfig | None:
    """完整配置才算启用：enabled + client_id + (generic 需 issuer / feishu 预设即可)。"""
    cfg = oidc.sso_config_from_settings()
    if not cfg.enabled or not cfg.client_id:
        return None
    if cfg.provider not in ("feishu", "lark") and not cfg.issuer:
        return None
    return cfg


def _sso_cfg_or_404() -> SSOConfig:
    cfg = _sso_config()
    if cfg is None:
        raise HTTPException(status_code=404, detail="SSO 未启用")
    return cfg


def _resolve_sso_user(store, identity: oidc.Identity, cfg: SSOConfig):
    """按供给规则解析/创建本地账号（canonical，见方案）。

    1. (provider, sub) authoritative 命中 → 直接用
    2. email 关联：未绑定 identity 的本地账号 → 绑定（保留角色/租户/密码）；已被别的 sub 占用 → 拒绝
    3. sso_auto_create_user → 自动建号（username 冲突加确定性后缀）；否则拒绝
    """
    from ..auth.oidc import SSOError
    user = store.get_by_identity(identity.provider, identity.sub)
    if user:
        return user
    if identity.email and identity.email_verified is not False:
        local = store.get_by_email(identity.email)
        if local:
            if local.external_id:
                raise SSOError("该邮箱已绑定其他身份，请联系管理员", code="identity_conflict")
            if not store.link_identity(local.username, identity.provider, identity.sub):
                raise SSOError("身份绑定失败", code="sso_link_failed")
            return store.get(local.username)
    if cfg.auto_create_user:
        domain = (cfg.email_domain or "").strip().lstrip("@")
        if domain and (not identity.email or not identity.email.lower().endswith(f"@{domain.lower()}")):
            raise SSOError("邮箱域不在允许白名单内", code="email_domain_denied")
        username = _unique_username(store, identity.username, identity.sub)
        return store.create_sso_user(
            username=username, email=identity.email, nickname=identity.nickname,
            provider=identity.provider, external_id=identity.sub,
            role=cfg.default_role, tenant_id=cfg.default_tenant,
        )
    raise SSOError("账号未开通，请联系管理员", code="not_provisioned")


def _unique_username(store, base: str, sub: str) -> str:
    """用户名冲突时加确定性后缀（sub 哈希前 4/8/12 位），保幂等。"""
    import hashlib as _hashlib
    base = (base or "sso").strip()
    if not base:
        base = "sso"
    if store.get(base) is None:
        return base
    digest = _hashlib.sha256(sub.encode()).hexdigest()
    for length in (4, 8, 12):
        cand = f"{base}_{digest[:length]}"
        if store.get(cand) is None:
            return cand
    for _ in range(5):
        cand = f"{base}_{secrets.token_hex(3)}"
        if store.get(cand) is None:
            return cand
    from ..auth.oidc import SSOError
    raise SSOError("用户名冲突", code="username_conflict")


@router.get("/auth/sso")
async def sso_start(request: Request):
    """SSO 登录入口：生成 state/nonce 落库 → 302 到 IdP authorize。"""
    from ..auth.oidc import SSOError
    cfg = _sso_cfg_or_404()
    store = SsoFlowStore()
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(24)
    redirect_uri = cfg.redirect_uri or (
        str(request.base_url).rstrip("/") + "/api/v1/auth/sso/callback"
    )
    cfg.redirect_uri = redirect_uri  # 两跳必须一致：落库 + token 请求共用
    try:
        endpoints = oidc.resolve_endpoints(cfg)
        if not endpoints.get("authorize"):
            raise SSOError("SSO 端点解析为空", code="sso_misconfig")
        auth_url = oidc.build_auth_url(cfg, endpoints, state, nonce)
        if not store.create(state, nonce, cfg.provider, redirect_uri):
            raise SSOError("SSO 流程落库失败", code="sso_state_conflict")
    except SSOError as e:
        raise HTTPException(status_code=502, detail=e.message)
    logger.info(f"SSO 流程启动: provider={cfg.provider} state={state[:8]}")
    return RedirectResponse(auth_url, status_code=302)


@router.get("/auth/sso/callback")
async def sso_callback(request: Request, state: str = "", code: str = "",
                       error: str = ""):
    """IdP 回跳：校验 state（存在/未占票/未过期）→ 换码 → 验签/拉身份 → 供给 → 发 ticket。"""
    from ..auth.oidc import SSOError

    def _fail(reason: str):
        return RedirectResponse(f"/login?sso_error={_urlquote(reason)}", status_code=302)

    if error:
        logger.warning(f"SSO 授权被拒: error={error}")
        return _fail("sso_denied")
    if not state or not code:
        return _fail("sso_bad_callback")
    store = SsoFlowStore()
    flow = store.get_by_state(state)
    if not flow or flow["used"] or store.is_expired(flow["created_at"]):
        return _fail("sso_state_invalid")
    if flow.get("ticket"):
        return _fail("sso_state_used")
    cfg = _sso_cfg_or_404()
    cfg.redirect_uri = flow["redirect_uri"]  # 两跳一致（代理下 scheme/host 可能变）
    try:
        endpoints = oidc.resolve_endpoints(cfg)
        tokens = oidc.exchange_code(cfg, endpoints, code)
        claims = None
        if tokens.get("id_token"):
            jwks = oidc.fetch_jwks(endpoints.get("jwks_uri") or "")
            claims = oidc.verify_id_token(tokens["id_token"], jwks, cfg,
                                          flow.get("nonce"), endpoints.get("issuer"))
        userinfo = oidc.fetch_userinfo(endpoints, tokens.get("access_token") or "")
        identity = oidc.extract_identity(cfg, claims, userinfo)
        user = _resolve_sso_user(get_user_store(), identity, cfg)
    except SSOError as e:
        logger.warning(f"SSO callback 失败: {e.message} (code={e.code})")
        return _fail(e.code)
    except Exception as e:
        logger.warning(f"SSO callback 异常: {e}")
        return _fail("sso_internal")
    ticket = secrets.token_urlsafe(32)
    if not store.claim_ticket(state, ticket, user.username):
        return _fail("sso_state_used")
    logger.info(f"SSO 登录成功: user={user.username} provider={identity.provider} "
                f"role={user.role} tenant={user.tenant_id}")
    return RedirectResponse(f"/login?exchange={_urlquote(ticket)}", status_code=302)


@router.post("/auth/sso/exchange")
async def sso_exchange(req: SSOExchangeRequest, request: Request, response: Response):
    """用一次性 ticket 换正式 JWT（原子占票：仅未被用过的 ticket 能抢到）。"""
    store = SsoFlowStore()
    flow = store.redeem_ticket(req.ticket)
    if not flow:
        raise HTTPException(status_code=400, detail="兑换凭证无效或已过期，请重新登录")
    if store.is_expired(flow["created_at"]):
        raise HTTPException(status_code=400, detail="兑换凭证已过期，请重新登录")
    username = flow.get("username")
    if not username:
        raise HTTPException(status_code=400, detail="兑换凭证未关联用户")
    store = get_user_store()
    user = store.get(username)
    if not user:
        raise HTTPException(status_code=400, detail="账号不存在或已被删除")
    active = user.tenant_id or "default"
    role = store.role_for(user.username, active) or user.role
    department = store.department_for(user.username, active)
    token = create_token(user.username, active, role, token_version=user.token_version)
    set_session_cookie(response, token)
    store.record_login(user.username)
    from ..utils.audit_log import audit
    audit(user.username, "登录", f"用户 {user.username} SSO 登录", request.client.host if request.client else "")
    logger.info(f"SSO 兑换成功: user={user.username} role={role} tenant={active}")
    return _login_response(user, token, role=role, department=department)


@router.get("/auth/sso/status")
async def sso_status():
    """登录页探测：SSO 是否完整配置（前端据此显示「企业 SSO」按钮）。"""
    cfg = _sso_config()
    return {"enabled": cfg is not None, "label": cfg.label if cfg else ""}


@router.post("/auth/forgot-password")
async def forgot_password(req: ForgotPasswordRequest, request: Request):
    """忘记密码：账号锁定时，向绑定邮箱发送随机新密码，用新密码登录。

    安全约束：
    - 仅在账号处于锁定状态时允许（防止凭用户名即可重置正常账号、把真人挤下线）
    - 管理员账号不锁定，也不走邮箱自助重置（由其他超管在成员管理里改密）
    - 未绑定邮箱 / SMTP 未配置 → 明确提示，降级为联系管理员
    - 10 分钟冷却，防止连发骚扰
    """
    store = get_user_store()
    user = store.get(req.username)
    if not user:
        raise HTTPException(status_code=404, detail="账号不存在")
    # 管理员账号永远不锁定 → 邮箱重置不适用于管理员
    if user.role in ("admin", "super_admin"):
        raise HTTPException(status_code=400, detail="管理员账号不支持邮箱自助重置，请联系其他超管处理")
    # 冷却检查
    now = time.monotonic()
    last = _reset_cooldowns.get(user.username, 0.0)
    if now - last < _RESET_COOLDOWN_SECONDS:
        remain_min = int((_RESET_COOLDOWN_SECONDS - (now - last)) / 60) + 1
        raise HTTPException(status_code=429, detail=f"操作过于频繁，请 {remain_min} 分钟后再试")
    # 必须在锁定状态下才能重置
    locked = False
    if user.locked_until:
        try:
            from datetime import datetime as _dt, timezone as _tz
            locked_dt = _dt.strptime(user.locked_until, "%Y-%m-%d %H:%M:%S").replace(tzinfo=_tz.utc)
            locked = locked_dt > _dt.now(_tz.utc)
        except (ValueError, TypeError):
            locked = False
    if not locked:
        raise HTTPException(status_code=400, detail="账号未锁定，无需重置密码")
    if not user.email:
        raise HTTPException(status_code=400, detail="该账号未绑定邮箱，请联系管理员重置密码")
    # 生成随机新密码（先发邮件、确认成功后落库，避免"改密但邮件没发出去"把人锁死）
    import secrets as _secrets
    import string as _string
    alphabet = _string.ascii_letters + _string.digits
    from ..auth.user_store import validate_password_strength
    new_pw = ""
    for _ in range(10):
        cand = ''.join(_secrets.choice(alphabet) for _ in range(12))
        if validate_password_strength(cand) is None:
            new_pw = cand
            break
    if not new_pw:
        new_pw = "Reset@%s" % _secrets.token_hex(6)
    try:
        from ..utils.email_scheduler import EmailScheduler
        scheduler = EmailScheduler(user.tenant_id or "default")
        result = await asyncio.to_thread(
            scheduler.send_single,
            user.email,
            "OctoEver — 密码重置",
            f"您好 {user.nickname or user.username}！\n\n"
            f"您刚刚申请了密码重置，新的临时密码如下：\n\n{new_pw}\n\n"
            f"请使用该密码登录。登录后请立即到「用户中心 → 修改密码」更换新密码。\n\n"
            f"如果这不是您本人的操作，请立即联系管理员。",
        )
    except Exception as e:
        logger.warning(f"密码重置邮件发送失败: {e}")
        result = str(e)
    if result != "ok":
        # 把 SMTP 真实返回暴露出来，方便定位（认证失败/网络/缺配置等）
        logger.warning(f"密码重置邮件发送失败，SMTP 返回: {result}")
        raise HTTPException(status_code=502, detail=f"邮件发送失败：{result}")
    if not store.reset_password(user.username, new_pw):
        raise HTTPException(status_code=500, detail="重置密码失败，请稍后重试")
    _reset_cooldowns[user.username] = time.monotonic()
    from ..utils.audit_log import audit
    audit(user.username, "密码重置", f"用户 {user.username} 通过邮箱重置密码", request.client.host if request.client else "")
    logger.info(f"密码重置邮件已发送: username={user.username}")
    return {"status": "ok", "message": "重置密码已发送至绑定邮箱，请查收后登录"}



@router.put("/auth/password")
async def change_password(req: ChangePasswordRequest, request: Request, response: Response):
    """修改当前用户密码 → 递增 token_version 使所有旧 token 失效，重签并发新 cookie。"""
    username = request.scope.get("username", "")
    from ..auth.user_store import validate_password_strength
    err = validate_password_strength(req.new_password)
    if err:
        raise HTTPException(status_code=400, detail=err)
    store = get_user_store()
    ok, new_token = store.change_password(username, req.old_password, req.new_password)
    if not ok:
        raise HTTPException(status_code=403, detail="旧密码错误")
    set_session_cookie(response, new_token)  # 本设备持新 token 继续（tv 已 +1，旧 cookie 在别的设备失效）
    from ..utils.audit_log import audit; audit(username, "密码修改", f"用户 {username} 修改密码", request.client.host if request.client else "")
    logger.info(f"密码修改: username={username}")
    return {"status": "ok", "message": "密码已更新，其它设备已登出", "token": new_token}


@router.get("/auth/profile")
async def get_profile(request: Request):
    """获取当前用户的账户信息。"""
    username = request.scope.get("username", "")
    store = get_user_store()
    user = store.get(username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    from ..utils.role_labels import get_role_label_store
    from ..utils.tenant_store import tenant_ids_with_names
    active = request.scope.get("tenant_id", user.tenant_id or "default")
    role = request.scope.get("role") or store.role_for(username, active) or user.role
    return {
        "username": user.username,
        "nickname": user.nickname or user.username,
        "email": user.email,
        "avatar": user.avatar,
        "tenant_id": active,
        "tenant_ids": user.tenant_ids,
        "tenant_info": tenant_ids_with_names(user.tenant_ids),
        "role": role,
        "role_label": get_role_label_store().label(active, role),
        "role_labels": get_role_label_store().get(active),
        "department": store.department_for(username, active),
        "memberships": store.memberships(username),
        "created_at": user.created_at,
        "last_login_at": user.last_login_at,
        "totp_enabled": user.totp_enabled,
    }


@router.put("/auth/profile")
async def update_profile(req: ProfileUpdateRequest, request: Request):
    """更新当前用户的昵称/头像/邮箱。"""
    username = request.scope.get("username", "")
    user = get_user_store().get(username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    ok = get_user_store().update_profile(
        username,
        nickname=req.nickname,
        email=req.email,
        avatar=req.avatar,
    )
    if not ok:
        raise HTTPException(status_code=409, detail="邮箱已被其他用户占用")
    logger.info(f"更新资料: username={username}")
    return {"status": "ok", "message": "资料已更新"}


@router.get("/auth/sessions")
async def list_sessions(request: Request):
    """返回当前会话列表（基于 JWT 签发时间模拟）。"""
    username = request.scope.get("username", "")
    token = extract_token(request)
    try:
        import jwt as _jwt
        from ..config import settings as _settings
        payload = _jwt.decode(token, _settings.jwt_secret, algorithms=["HS256"])
        iat = payload.get("iat", 0)
        ip = request.client.host if request.client else ""
        import time as _time
        return [{
            "id": f"session_{iat}",
            "device": "当前会话",
            "ip": ip,
            "created_at": _time.strftime("%Y-%m-%d %H:%M:%SZ", _time.gmtime(iat)),
            "current": True,
        }]
    except Exception:
        return []


@router.post("/auth/refresh")
async def refresh_token(request: Request, response: Response):
    """续签 JWT：使用当前 token 换取新 token（24h 内有效 token 均可续签以容忍短期过期）。"""
    token = extract_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="未提供 Token")
    try:
        import jwt as _jwt
        import time as _time
        from ..config import settings as _settings
        # 容忍短期过期（7天内均可续签）：仍校验签名，但对过期时间做手动窗口校验，
        # 避免 verify_exp=False 导致任意久远的过期 token 也能无限续签。
        payload = _jwt.decode(token, _settings.jwt_secret, algorithms=["HS256"],
                              options={"verify_exp": False})
        exp = payload.get("exp", 0)
        if not exp or exp < _time.time() - _REFRESH_GRACE_SECONDS:
            raise HTTPException(status_code=401, detail="Token 已过期，请重新登录")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=401, detail="Token 无效")
    username = payload.get("sub", "")
    tenant_id = payload.get("tenant", "default")
    tv = payload.get("tv", 1)
    if not username:
        raise HTTPException(status_code=401, detail="Token 缺少用户信息")
    # 检查 token_version 是否仍然有效
    store = get_user_store()
    user = store.get(username)
    if not user:
        raise HTTPException(status_code=401, detail="用户不存在")
    if user.token_version != tv:
        raise HTTPException(status_code=401, detail="Token 已失效（密码已修改）")
    # 🔴 不信任旧 token 里的 role：按**当前空间**的成员关系重取（成员角色变了，
    #    续签不能把旧权限再续 24 小时）。
    role = store.role_for(username, tenant_id)
    if role is None:
        raise HTTPException(status_code=403, detail="你不属于该空间，无法续签")
    department = store.department_for(username, tenant_id)
    from ..utils.role_labels import get_role_label_store
    role_label = get_role_label_store().label(tenant_id, role)
    new_token = create_token(username, tenant_id, role, token_version=user.token_version)
    set_session_cookie(response, new_token)
    logger.info(f"Token 续签: username={username} role={role} tenant={tenant_id}")
    from ..utils.tenant_store import tenant_ids_with_names
    return {"token": new_token, "username": username, "role": role,
            "role_label": role_label, "department": department,
            "tenant_id": tenant_id,
            "tenant_ids": user.tenant_ids, "tenant_info": tenant_ids_with_names(user.tenant_ids)}


@router.post("/auth/switch-tenant")
async def switch_tenant(req: TenantSwitchRequest, request: Request, response: Response):
    """切换活动空间：验证用户属于目标空间后重新签发 JWT（cookie 同步换租户 claims）。"""
    username = request.scope.get("username", "")
    if not username:
        raise HTTPException(status_code=401, detail="未认证")

    store = get_user_store()
    user = store.get(username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    # 🔴 角色按**目标空间**的成员关系重取（同一用户在不同空间角色不同）。
    target_role = store.role_for(username, req.tenant_id)
    if target_role is None:
        raise HTTPException(status_code=403, detail="你不属于该空间，无法切换")

    # 验证目标空间存在
    from ..utils.tenant_store import get_tenant_store
    tenant = get_tenant_store().get(req.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail=f"空间 '{req.tenant_id}' 不存在")

    department = store.department_for(username, req.tenant_id)
    from ..utils.role_labels import get_role_label_store
    role_label = get_role_label_store().label(req.tenant_id, target_role)
    new_token = create_token(username, req.tenant_id, target_role,
                             token_version=user.token_version)
    set_session_cookie(response, new_token)
    logger.info(f"空间切换: user={username}, tenant={request.scope.get('tenant_id','')} "
                f"→ {req.tenant_id} role={target_role}")
    from ..utils.tenant_store import tenant_ids_with_names
    return {
        "token": new_token,
        "username": username,
        "tenant_id": req.tenant_id,
        "tenant_ids": user.tenant_ids,
        "tenant_info": tenant_ids_with_names(user.tenant_ids),
        "role": target_role,
        "role_label": role_label,
        "department": department,
        "tenant_name": tenant.name,
    }


@router.delete("/auth/sessions")
async def revoke_all_sessions(request: Request, response: Response):
    """全端登出：递增 token_version 使所有旧 token 失效 + 清除本机会话 cookie。"""
    username = request.scope.get("username", "")
    user = get_user_store().get(username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    user.token_version += 1
    get_user_store()._save(user)
    clear_session_cookie(response)
    from ..utils.audit_log import audit; audit(username, "会话注销", f"用户 {username} 全端登出", request.client.host if request.client else "")
    logger.info(f"全端登出: username={username}")
    return {"status": "ok", "message": "所有设备已登出"}


@router.post("/auth/logout")
async def logout(response: Response, request: Request):
    """登出：清除本机会话 httpOnly cookie（cookie 前端无法自清，须服务端下发过期）。

    与 DELETE /auth/sessions（全端登出）不同：这里不动 token_version，只结束本浏览器会话。
    token 本身无人可再取（httpOnly）→ 会话终止即安全；走 /auth 前缀需已鉴权，
    过期/无 cookie 时由 TenantMiddleware 返回 401（前端照常跳登录，无残留会话）。
    """
    username = request.scope.get("username", "")
    clear_session_cookie(response)
    logger.info(f"登出: username={username}")
    return {"status": "ok", "message": "已登出"}


@router.post("/auth/totp/setup")
async def setup_totp(request: Request):
    """生成 TOTP 密钥和 provisioning URI（需再次验证并启用）。"""
    username = request.scope.get("username", "")
    user = get_user_store().get(username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    import pyotp as _pyotp
    secret = _pyotp.random_base32()
    user.totp_secret = secret
    get_user_store()._save(user)
    uri = _pyotp.totp.TOTP(secret).provisioning_uri(name=username, issuer_name="OctoEver")
    logger.info(f"TOTP 设置: username={username}")
    return {"secret": secret, "uri": uri, "qr_hint": f"otpauth://... (使用 pyotp 客户端扫描)"}


@router.post("/auth/totp/verify")
async def verify_totp(req: TOTPVerifyRequest, request: Request):
    """验证 TOTP 码并启用二次验证。"""
    username = request.scope.get("username", "")
    user = get_user_store().get(username)
    if not user or not user.totp_secret:
        raise HTTPException(status_code=400, detail="请先设置 TOTP")
    import pyotp as _pyotp
    totp = _pyotp.TOTP(user.totp_secret)
    if not totp.verify(req.code):
        raise HTTPException(status_code=400, detail="验证码错误")
    user.totp_enabled = True
    get_user_store()._save(user)
    logger.info(f"TOTP 启用: username={username}")
    return {"status": "ok", "message": "二次验证已启用"}


@router.delete("/auth/totp")
async def disable_totp(req: TOTPDisableRequest, request: Request):
    """关闭二次验证（需验证密码 + TOTP）。"""
    username = request.scope.get("username", "")
    ok, user, _ = get_user_store().authenticate(username, req.password)
    if not ok:
        raise HTTPException(status_code=403, detail="密码错误")
    import pyotp as _pyotp
    totp = _pyotp.TOTP(user.totp_secret)
    if not totp.verify(req.code):
        raise HTTPException(status_code=400, detail="验证码错误")
    user.totp_enabled = False
    user.totp_secret = ""
    get_user_store()._save(user)
    logger.info(f"TOTP 关闭: username={username}")
    return {"status": "ok", "message": "二次验证已关闭"}


@router.get("/auth/me")
async def get_me(request: Request):
    """返回当前登录用户信息（供前端初始化）。"""
    from ..utils.permissions import get_user_info
    return get_user_info(request)

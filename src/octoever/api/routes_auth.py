"""
路由 —— 认证/授权/健康检查
"""
from __future__ import annotations

import asyncio, json, logging, re, time, uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, AsyncGenerator

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse, Response
import openpyxl

from ..config import settings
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

@router.post("/auth/login")
async def auth_login(req: AuthLoginRequest, request: Request):
    """登录 → 返回 JWT Token。"""
    ok, user, err_msg = get_user_store().authenticate(req.username, req.password)
    if not ok:
        raise HTTPException(status_code=401, detail=err_msg or "用户名或密码错误")
    get_user_store().record_login(user.username)
    token = create_token(user.username, user.tenant_id, user.role, token_version=user.token_version)
    logger.info(f"用户登录: username={user.username} role={user.role}")
    from ..utils.audit_log import audit; audit(user.username, "登录", f"用户 {user.username} 登录", request.client.host if request.client else "")
    from ..utils.tenant_store import tenant_ids_with_names
    return {
        "token": token, "tenant_id": user.tenant_id, "tenant_ids": user.tenant_ids,
        "tenant_info": tenant_ids_with_names(user.tenant_ids),
        "username": user.username,
        "role": user.role, "nickname": user.nickname or user.username,
        "must_change_password": user.must_change_password,
    }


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
async def change_password(req: ChangePasswordRequest, request: Request):
    """修改当前用户密码 → 递增 token_version 使所有旧 token 失效。"""
    username = request.scope.get("username", "")
    from ..auth.user_store import validate_password_strength
    err = validate_password_strength(req.new_password)
    if err:
        raise HTTPException(status_code=400, detail=err)
    store = get_user_store()
    ok, new_token = store.change_password(username, req.old_password, req.new_password)
    if not ok:
        raise HTTPException(status_code=403, detail="旧密码错误")
    from ..utils.audit_log import audit; audit(username, "密码修改", f"用户 {username} 修改密码", request.client.host if request.client else "")
    logger.info(f"密码修改: username={username}")
    return {"status": "ok", "message": "密码已更新，其它设备已登出", "token": new_token}


@router.get("/auth/profile")
async def get_profile(request: Request):
    """获取当前用户的账户信息。"""
    username = request.scope.get("username", "")
    user = get_user_store().get(username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    from ..utils.tenant_store import tenant_ids_with_names
    return {
        "username": user.username,
        "nickname": user.nickname or user.username,
        "email": user.email,
        "avatar": user.avatar,
        "tenant_id": user.tenant_id,
        "tenant_ids": user.tenant_ids,
        "tenant_info": tenant_ids_with_names(user.tenant_ids),
        "role": user.role,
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
    auth = request.headers.get("Authorization", "")
    token = auth.replace("Bearer ", "")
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
async def refresh_token(request: Request):
    """续签 JWT：使用当前 token 换取新 token（24h 内有效 token 均可续签以容忍短期过期）。"""
    auth = request.headers.get("Authorization", "")
    token = auth.replace("Bearer ", "")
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
    role = payload.get("role", "user")
    tv = payload.get("tv", 1)
    if not username:
        raise HTTPException(status_code=401, detail="Token 缺少用户信息")
    # 检查 token_version 是否仍然有效
    user = get_user_store().get(username)
    if not user:
        raise HTTPException(status_code=401, detail="用户不存在")
    if user.token_version != tv:
        raise HTTPException(status_code=401, detail="Token 已失效（密码已修改）")
    new_token = create_token(username, tenant_id, role, token_version=user.token_version)
    logger.info(f"Token 续签: username={username}")
    from ..utils.tenant_store import tenant_ids_with_names
    return {"token": new_token, "username": username, "role": role, "tenant_id": tenant_id,
            "tenant_ids": user.tenant_ids, "tenant_info": tenant_ids_with_names(user.tenant_ids)}


@router.post("/auth/switch-tenant")
async def switch_tenant(req: TenantSwitchRequest, request: Request):
    """切换活动空间：验证用户属于目标空间后重新签发 JWT。"""
    username = request.scope.get("username", "")
    role = request.scope.get("role", "")
    if not username:
        raise HTTPException(status_code=401, detail="未认证")

    user = get_user_store().get(username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    # super_admin 可切换到任意空间，普通用户只能切换到自己的空间
    if role != "super_admin" and req.tenant_id not in user.tenant_ids:
        raise HTTPException(status_code=403, detail="你不属于该空间，无法切换")

    # 验证目标空间存在
    from ..utils.tenant_store import get_tenant_store
    tenant = get_tenant_store().get(req.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail=f"空间 '{req.tenant_id}' 不存在")

    new_token = create_token(username, req.tenant_id, role, token_version=user.token_version)
    logger.info(f"空间切换: user={username}, tenant={request.scope.get('tenant_id','')} → {req.tenant_id}")
    from ..utils.tenant_store import tenant_ids_with_names
    return {
        "token": new_token,
        "username": username,
        "tenant_id": req.tenant_id,
        "tenant_ids": user.tenant_ids,
        "tenant_info": tenant_ids_with_names(user.tenant_ids),
        "role": role,
        "tenant_name": tenant.name,
    }


@router.delete("/auth/sessions")
async def revoke_all_sessions(request: Request):
    """全端登出：递增 token_version 使所有旧 token 失效。"""
    username = request.scope.get("username", "")
    user = get_user_store().get(username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    user.token_version += 1
    get_user_store()._save(user)
    from ..utils.audit_log import audit; audit(username, "会话注销", f"用户 {username} 全端登出", request.client.host if request.client else "")
    logger.info(f"全端登出: username={username}")
    return {"status": "ok", "message": "所有设备已登出"}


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

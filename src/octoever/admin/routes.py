"""
管理 API —— 系统配置读写。
"""

from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import Response

from ..api.schemas import (
    AdminCreateUserRequest, AdminUpdateUserRequest,
    InviteRequest, InviteAcceptRequest, AuditQueryParams,
)
from ..api.deps import get_user_store
from ..auth.cookies import set_session_cookie
from ..auth.jwt_handler import create_token
from ..auth.user_store import validate_password_strength
from ..config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


def _get_auth(request: Request) -> tuple[str, str, str]:
    """从中间件注入的 request.scope 读取用户信息（TenantMiddleware 已验证 JWT）。"""
    username = request.scope.get("username", "")
    tenant_id = request.scope.get("tenant_id", "default")
    role = request.scope.get("role", "viewer")
    if not username:
        raise HTTPException(status_code=401, detail="Missing authentication")
    return username, tenant_id, role


def _require_admin(request: Request) -> tuple[str, str, bool]:
    """校验管理员角色（admin 或 super_admin）。

    返回 (username, tenant_id, is_super_admin)。
    """
    username, tenant_id, role = _get_auth(request)
    if role not in ("admin", "super_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    return username, tenant_id, (role == "super_admin")


def _require_super_admin(request: Request) -> tuple[str, str]:
    """校验超级管理员角色。

    返回 (username, tenant_id)。
    """
    username, tenant_id, role = _get_auth(request)
    if role != "super_admin":
        raise HTTPException(status_code=403, detail="Super admin access required")
    return username, tenant_id


@router.get("/readiness")
async def get_readiness(request: Request) -> dict:
    """生产就绪度检查（B2 出厂配置引导）——超管控制台横幅数据源。

    返回 {ready, total, items:[{key,level,title,detail,action,href}]}；
    无缺口 → ready=true, items=[]，前端横幅自动隐藏。
    """
    _require_super_admin(request)
    from .readiness import readiness_items

    items = readiness_items()
    return {"ready": not items, "total": len(items), "items": items}


def _check_tenant_scope(target_username: str, admin_username: str,
                        admin_tenant_id: str, is_super_admin: bool) -> None:
    """检查管理员是否有权操作目标用户。

    规则：
    - super_admin → 通行
    - admin → 只能操作自己租户内的用户
    - admin 不能操作超级管理员（平台级账号，不属于空间管辖）
    - admin 不能操作自己（防止误删/降级）
    """
    if is_super_admin:
        return
    user = get_user_store().get(target_username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.role == "super_admin":
        raise HTTPException(status_code=403, detail="不能操作超级管理员")
    if admin_tenant_id not in user.tenant_ids:
        raise HTTPException(status_code=403, detail="不能操作其他租户的用户")

# 配置项白名单：允许前端读写的字段
#: 🔴 凭据类（`openai_api_key` / `anthropic_api_key` / `sso_client_secret`）**已迁走**：
#: 它们继续留在这里 = 每次保存都往 `project_root/.env` 写**明文**，而 compose 不挂载
#: `/app/.env` ⇒ `up -d` 重建即丢（V4 方案 §2.5.6）。改走「平台配置」（加密落库）。
_MOVED_TO_PLATFORM = {"openai_api_key", "anthropic_api_key", "sso_client_secret"}

_ALLOWED_FIELDS = {
    "llm_provider",
    "openai_base_url", "sql_gen_model", "sql_gen_mode", "light_model",
    "database_url", "embedding_provider", "embedding_model",
    "cache_enabled", "cache_similarity_threshold",
    "sql_timeout", "max_result_rows", "allow_execution",
    "rate_limit_per_minute", "jwt_secret",
    "llm_models", "llm_failover_cooldown",
    # SSO/OIDC 单点登录（login.html 按钮由 /auth/sso/status 探测，无需前端设置卡）
    "sso_enabled", "sso_provider", "sso_oidc_issuer", "sso_client_id",
    "sso_redirect_uri", "sso_scope", "sso_auto_create_user",
    "sso_default_role", "sso_default_tenant", "sso_email_domain", "sso_label",
}

# 敏感字段：返回时打码
_SENSITIVE = {"openai_api_key", "anthropic_api_key", "jwt_secret", "smtp_pass", "database_url",
              "sso_client_secret"}

# 模型池支持的 provider（openai/anthropic/ollama 走 _build_llm；poweragent/dify/fastgpt
# 为智能提取定制业务平台，走 extraction.engine_providers 适配器，密钥字段见下）
_VALID_LLM_PROVIDERS = {"openai", "anthropic", "ollama", "poweragent", "dify", "fastgpt"}
_CUSTOM_LLM_PROVIDERS = {"poweragent", "dify", "fastgpt"}

# 模型池条目内会打码回填的密钥字段（含 *** → 按 key 取存量明文）
_POOL_SECRET_FIELDS = ("api_key", "access_key", "secret_key", "authorization")

# 串行化模型池持久化写（连通性测试并发时多次 read-modify-write .env）
_POOL_PERSIST_LOCK = threading.Lock()


def _persist_pool_test_result(key: str, ok: bool, msg: str) -> str | None:
    """把单条连通性测试结果写回模型池（.env + 内存 + 热更新）。

    这样测试失败会立即影响轮询顺序（healthy_llms 沉底），不依赖用户点保存；
    也保证「测试全部」并发写 .env 时串行、不互相覆盖。
    """
    from ..llm.model_pool import parse_model_entries
    if not key:
        return None
    with _POOL_PERSIST_LOCK:
        entries = parse_model_entries(settings.llm_models)
        target = next((e for e in entries if e.key == key), None)
        if target is None:
            return None
        target.last_test_ok = bool(ok)
        target.last_test_msg = (msg or "")[:200]
        target.last_test_at = datetime.now().isoformat(timespec="seconds")
        new_json = json.dumps([e.to_dict(mask_secret=False) for e in entries], ensure_ascii=False)
        _persist_pool(new_json)
        # 热更新：清引擎 + 轻量池 + RAG 池，下次轮询按新 last_test_ok 沉底
        _apply_pool(new_json)
        return target.last_test_at


def _env_path() -> Path:
    """系统 .env 文件路径。测试通过 settings._env_file_override 重定向到临时目录，
    避免配置测试污染真实 .env（此前会把 gpt-4o-mini、假 API Key 写进仓库 .env）。"""
    override = getattr(settings, "_env_file_override", None)
    if override:
        return Path(override)
    return settings.project_root / ".env"


def _read_env_file() -> dict[str, str]:
    """读取 .env 文件，没有则从 settings 生成。"""
    env_path = _env_path()
    result = {}
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").split("\n"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, val = line.partition("=")
                result[key.strip()] = val.strip().strip('"').strip("'")
    # 从 settings 补充缺失值
    for field in _ALLOWED_FIELDS:
        env_key = field.upper()
        if env_key not in result:
            val = getattr(settings, field, "")
            if val is None: val = ""
            result[env_key] = str(val)
    return result


def _write_env_file(updates: dict[str, str]) -> None:
    """原子增量更新 .env 文件。"""
    from ..utils.atomic_write import atomic_write_text
    env_path = _env_path()
    current = _read_env_file()
    current.update(updates)

    lines = []
    for k, v in sorted(current.items()):
        # 含 `"` 的值（JSON 如 LLM_MODELS）用单引号包裹：双引号包裹会留下未转义内部引号，
        # 重启后 python-dotenv 解析失败 → 模型池静默消失（配置"失效"的又一根因）。
        # 值内裸单引号会把 python-dotenv 的单引号值提前闭合（如 last_test_msg 里的 {'task_id': ...}），
        # 同样解析失败 → 模型池空。转义为 JSON 合法转义 '：dotenv 单引号内容不解析、原样透传，
        # json.loads 消费时还原回 `'`；_read_env_file 朴素 strip 也原样往返，无损。
        if '"' in v:
            escaped = v.replace(chr(39), chr(92) + "u0027")
            lines.append(f"{k}='{escaped}'")
        elif any(c in v for c in (" ", "#", "=")):
            lines.append(f'{k}="{v}"')
        else:
            lines.append(f"{k}={v}")

    atomic_write_text(env_path, "\n".join(lines) + "\n")
    logger.info(f"配置已更新: {list(updates.keys())}")


# ── 模型池持久化（V4f）────────────────────────────────────────
# 池条目自带 api_key ⇒ 配了根钥就走加密库（`platform_settings`），**不再写 .env**；
# 缺根钥时维持旧行为（写 .env）。这是「新路径不可用 ⇒ 保持原状」，
# ⛔ 不是「退回明文落库」：明文进 DB 的缺口一次都不开。


def _pool_uses_db() -> bool:
    from ..utils import secret_box

    return secret_box.has_key()


def _persist_pool(new_json: str) -> None:
    """模型池持久化：有根钥 ⇒ 密文进库；缺钥 ⇒ 写 `.env`。"""
    if _pool_uses_db():
        from ..utils.settings_overrides import store_secret_value

        store_secret_value("llm_models", new_json)
    else:
        _write_env_file({"LLM_MODELS": new_json})


def _apply_pool(new_json: str) -> None:
    """内存热生效 + 丢掉持有模型客户端的缓存（走 `llm_models` 的写后钩子）。

    ⛔ 别在这里只清 `_engine`：池里新的 base_url/key 也会被嵌入、RAG 池、
    doc_store 等缓存握着（V4b 定稿的七个缓存清单）。
    """
    from ..utils.settings_overrides import run_hooks

    setattr(settings, "llm_models", new_json)
    for note in run_hooks(["llm_models"]):
        logger.info(note)


# D5：DB URL 解析/拼接收敛到 utils/db_url.py 单点事实源（extraction 层不再反向依赖本模块）。
from ..utils.db_url import compose_db_url as _compose_db_url
from ..utils.db_url import parse_db_url as _parse_db_url


def _mask_value(key: str, val: str) -> str:
    if key in _SENSITIVE and val:
        return "***"
    return val


def _mask_url_password(url: str) -> str:
    """将连接串中的 user:pass@ 密码打码，避免明文回显（sqlite 等无认证 URL 原样返回）。"""
    import re as _re
    if not url:
        return url
    return _re.sub(r"(://[^:/@]+:)[^@]*(@)", r"\1***\2", url)


# ---- 用户管理 ----

@router.get("/users")
async def list_users(request: Request):
    _, tenant_id, is_sa = _require_admin(request)
    store = get_user_store()
    users = store.list_all() if is_sa else store.list_by_tenant(tenant_id)
    return [{
        "username": u.username, "tenant_id": u.tenant_id, "tenant_ids": u.tenant_ids,
        "role": u.role,
        # 🆕 按空间的角色/部门（权威）；旧 `role` 只用于兼容展示。
        "memberships": [m for m in store.memberships(u.username)
                        if is_sa or m["tenant_id"] == tenant_id],
        "nickname": u.nickname or u.username, "email": u.email, "avatar": u.avatar,
        "created_at": u.created_at, "last_login_at": u.last_login_at,
        "locked_until": u.locked_until, "failed_login_attempts": u.failed_login_attempts,
    } for u in users]


def _clean_memberships(items, *, is_sa: bool, admin_tenant: str) -> list[dict]:
    """校验并归一管理面传入的空间成员列表。"""
    allowed = {"admin", "analyst", "editor", "viewer"}
    rows: list[dict] = []
    seen: set[str] = set()
    for item in items or []:
        tid = str(getattr(item, "tenant_id", "") or "").strip()[:64]
        role = str(getattr(item, "role", "") or "").strip()
        dept = str(getattr(item, "department", "") or "").strip()[:64]
        if not tid:
            continue
        if tid in seen:
            raise HTTPException(status_code=400, detail=f"空间重复: {tid}")
        seen.add(tid)
        if role == "super_admin":
            raise HTTPException(
                status_code=400,
                detail="super_admin 是平台级角色，不能写进空间成员关系")
        if role not in allowed:
            raise HTTPException(status_code=400,
                                detail=f"未知角色: {role}（可用: {'/'.join(sorted(allowed))}）")
        if not is_sa and tid != admin_tenant:
            raise HTTPException(status_code=403,
                                detail="空间管理员只能管理自己空间的成员角色")
        rows.append({"tenant_id": tid, "role": role, "department": dept})
    if not rows:
        raise HTTPException(status_code=400, detail="memberships 不能为空")
    return rows


@router.post("/users")
async def create_user(req: AdminCreateUserRequest, request: Request):
    admin_user, tenant_id, is_sa = _require_admin(request)
    memberships = None
    if req.memberships is not None:
        memberships = _clean_memberships(
            req.memberships, is_sa=is_sa, admin_tenant=tenant_id)
        if not is_sa and req.role == "super_admin":
            raise HTTPException(status_code=403, detail="只有超级管理员可以创建 super_admin 角色")
        req.tenant_id = memberships[0]["tenant_id"]
        req.tenant_ids = [m["tenant_id"] for m in memberships]
        req.role = memberships[0]["role"]
    # 租户 admin 只能在自有租户下创建用户
    if not is_sa:
        if req.role == "super_admin":
            raise HTTPException(status_code=403, detail="只有超级管理员可以创建 super_admin 角色")
        # 租户 admin 强制只能在自己的空间创建用户
        req.tenant_id = tenant_id
        req.tenant_ids = [tenant_id]
    err = validate_password_strength(req.password)
    if err:
        raise HTTPException(status_code=400, detail=err)
    # 检查成员数上限（按主租户统计）
    tenant_users = get_user_store().list_by_tenant(req.tenant_id)
    if len(tenant_users) >= settings.max_users_per_tenant:
        raise HTTPException(status_code=400, detail=f"成员数已达上限 ({settings.max_users_per_tenant})")
    store = get_user_store()
    user = store.create(req.username.strip(), req.password,
                        tenant_id=req.tenant_id, tenant_ids=req.tenant_ids,
                        role=req.role)
    if memberships:
        store.set_memberships(user.username, memberships)
        user = store.get(user.username) or user
    if req.nickname or req.email:
        store.update_profile(user.username, nickname=req.nickname, email=req.email)
    from ..utils.audit_log import audit; audit(admin_user, "用户管理", f"创建用户: {user.username} 角色={user.role} 租户={user.tenant_id} 空间={user.tenant_ids}", request.client.host if request.client else "")
    return {"username": user.username, "tenant_id": user.tenant_id,
            "tenant_ids": user.tenant_ids, "role": user.role,
            "memberships": store.memberships(user.username)}


@router.put("/users/{username}")
async def update_user(username: str, req: AdminUpdateUserRequest, request: Request):
    admin_user, tenant_id, is_sa = _require_admin(request)
    user = get_user_store().get(username)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    _check_tenant_scope(username, admin_user, tenant_id, is_sa)
    store = get_user_store()
    if req.memberships is not None:
        rows = _clean_memberships(
            req.memberships, is_sa=is_sa, admin_tenant=tenant_id)
        if is_sa:
            store.set_memberships(username, rows)
        else:
            # 空间管理员只能改自己空间那一行；⛔ 用整份写会把其它空间删掉。
            own = rows[0]
            if store.set_membership(username, tenant_id,
                                    role=own["role"],
                                    department=own["department"]) is None:
                raise HTTPException(
                    status_code=409,
                    detail="该用户在本空间没有成员关系（请重启完成回填或重新加入空间）")
        from ..utils.audit_log import audit
        audit(admin_user, "成员空间角色",
              f"变更 {username} 的空间角色: {rows}",
              request.client.host if request.client else "")
        # 旧字段已被成员集合覆盖，⛔ 再走一遍会把刚写的角色/空间改回去。
        req.role = None
        req.tenant_ids = None
    if req.role is not None:
        old_role = user.role
        # 非 super_admin 不能提升为 super_admin
        if not is_sa and req.role == "super_admin":
            raise HTTPException(status_code=403, detail="只有超级管理员可以授予 super_admin 角色")
        if is_sa:
            # 超管改的是「旧全局角色」语义：所有已加入空间一起改。
            store.set_role_all_spaces(username, req.role)
        else:
            # 🔴 空间管理员只能改**自己空间**的成员角色；⛔ 不能顺手改掉他在别的空间。
            updated = store.set_membership(username, tenant_id, role=req.role)
            if updated is None:
                raise HTTPException(
                    status_code=409,
                    detail="该用户在本空间没有成员关系（请重启完成回填或重新加入空间）")
        from ..utils.audit_log import audit; audit(admin_user, "角色变更", f"变更角色: {username} {old_role}→{req.role}", request.client.host if request.client else "")
    if req.tenant_ids is not None:
        # 只有 super_admin 可以修改用户的空间归属
        if not is_sa:
            raise HTTPException(status_code=403, detail="只有超级管理员可以修改空间归属")
        old_tids = user.tenant_ids
        store.sync_spaces(username, req.tenant_ids,
                          default_role=req.role or user.role)
        from ..utils.audit_log import audit; audit(admin_user, "用户管理", f"变更空间: {username} {old_tids}→{req.tenant_ids}", request.client.host if request.client else "")
    if req.nickname is not None or req.email is not None:
        ok = store.update_profile(username, nickname=req.nickname, email=req.email)
        if not ok and req.email:
            raise HTTPException(status_code=409, detail="邮箱已被占用")
    user = store.get(username) or user
    return {"username": user.username, "role": user.role, "tenant_ids": user.tenant_ids,
            "memberships": [m for m in store.memberships(username)
                            if is_sa or m["tenant_id"] == tenant_id],
            "nickname": user.nickname, "email": user.email}


@router.delete("/users/{username}")
async def delete_user(username: str, request: Request):
    admin_user, tenant_id, is_sa = _require_admin(request)
    _check_tenant_scope(username, admin_user, tenant_id, is_sa)
    if get_user_store().delete(username):
        from ..utils.audit_log import audit; audit(admin_user, "用户管理", f"删除用户: {username}", request.client.host if request.client else "")
        return {"status": "deleted", "username": username}
    raise HTTPException(status_code=400, detail="无法删除: 用户不存在或为最后一位管理员")


@router.put("/users/{username}/password")
async def reset_user_password(username: str, req: dict, request: Request):
    """Admin 重置用户密码（无需旧密码）。"""
    admin_user, tenant_id, is_sa = _require_admin(request)
    user = get_user_store().get(username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    _check_tenant_scope(username, admin_user, tenant_id, is_sa)
    new_pw = req.get("password", "")
    err = validate_password_strength(new_pw)
    if err:
        raise HTTPException(status_code=400, detail=err)
    user.password_hash = __import__('bcrypt').hashpw(new_pw.encode(), __import__('bcrypt').gensalt()).decode()
    user.token_version += 1  # 使该用户所有旧 token 失效
    user.must_change_password = True  # 重置后需要用户自己改密码
    user.failed_login_attempts = 0    # 清除锁定状态
    user.locked_until = ""
    get_user_store()._save(user)
    from ..utils.audit_log import audit; audit(admin_user, "密码修改", f"重置密码: {username}", request.client.host if request.client else "")
    return {"status": "ok", "message": f"已重置 {username} 的密码"}


@router.post("/users/{username}/unlock")
async def unlock_user(username: str, request: Request):
    """Admin 手动解锁被锁定的用户。"""
    admin_user, tenant_id, is_sa = _require_admin(request)
    user = get_user_store().get(username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    _check_tenant_scope(username, admin_user, tenant_id, is_sa)
    user.failed_login_attempts = 0
    user.locked_until = ""
    get_user_store()._save(user)
    from ..utils.audit_log import audit; audit(admin_user, "用户管理", f"解锁用户: {username}", request.client.host if request.client else "")
    return {"status": "ok", "message": f"已解锁 {username}"}


# ---- 邀请系统 ----

@router.post("/invite")
async def invite_user(req: InviteRequest, request: Request):
    """发送邀请邮件（含注册链接）。"""
    admin_user, tenant_id, is_sa = _require_admin(request)
    # 角色白名单：拒绝未知角色（与 create_user 一致，ROLES 是闭合集合）
    from ..utils.permissions import ROLES
    if req.role not in ROLES:
        raise HTTPException(status_code=400, detail=f"无效的角色: {req.role}")
    # 非 super_admin 不能邀请 super_admin 角色（与 create_user/update_user 保持一致，防提权）
    if not is_sa and req.role == "super_admin":
        raise HTTPException(status_code=403, detail="只有超级管理员可以邀请 super_admin 角色")
    # 租户 admin 只能邀请到自己的租户
    if not is_sa:
        if req.tenant_id and req.tenant_id != tenant_id:
            raise HTTPException(status_code=403, detail="不能邀请用户到其他租户")
        req.tenant_id = tenant_id
    # 检查邮箱是否已注册
    if get_user_store().get_by_email(req.email):
        raise HTTPException(status_code=409, detail="该邮箱已注册")
    # 生成邀请 token（24h 有效）
    from ..auth.jwt_handler import create_token as _ct
    import time as _time
    invite_token = _ct(
        username=f"invite:{req.email}",
        tenant_id=req.tenant_id,
        role=req.role,
        expire_hours=settings.invite_token_expire_hours,
        token_version=0,
    )
    # 用请求的 Origin 动态生成，HTTPS 部署下自动是 https://你的域名，
    # 不再出现 http://0.0.0.0:8000 这种打不开的链接（依赖 Nginx 转发 X-Forwarded-Proto）。
    origin = str(request.base_url).rstrip("/")
    invite_link = f"{origin}/api/v1/admin/invite/{invite_token}"
    # 尝试发送邮件（复用 SMTP 配置）
    try:
        from ..utils.email_scheduler import EmailScheduler
        scheduler = EmailScheduler()
        scheduler.send_single(
            to=req.email,
            subject="OctoEver — 邀请加入团队",
            body=f"您好！\n\n您被邀请加入 OctoEver 数据平台。\n\n角色: {req.role}\n请在 24 小时内点击以下链接完成注册：\n\n{invite_link}\n\n如果链接无法点击，请复制到浏览器中打开。",
        )
    except Exception as e:
        logger.warning(f"邀请邮件发送失败: {e}，返回链接供手动发送")
    from ..utils.audit_log import audit; audit(admin_user, "邀请用户", f"邀请: {req.email} 角色={req.role}", request.client.host if request.client else "")
    return {"status": "sent", "email": req.email, "invite_link": invite_link}


@router.post("/invite/{token}")
async def accept_invite(token: str, req: InviteAcceptRequest, response: Response):
    """接受邀请，设置密码并激活账户。"""
    from ..auth.jwt_handler import verify_token as _vt
    payload = _vt(token)
    if not payload:
        raise HTTPException(status_code=400, detail="邀请链接无效或已过期")
    if not payload.username.startswith("invite:"):
        raise HTTPException(status_code=400, detail="无效的邀请 token")
    email = payload.username.replace("invite:", "")
    # 检查是否已注册
    if get_user_store().get_by_email(email):
        raise HTTPException(status_code=409, detail="该邮箱已注册，请直接登录")
    # 密码校验
    err = validate_password_strength(req.password)
    if err:
        raise HTTPException(status_code=400, detail=err)
    # 生成用户名（邮箱前缀）
    uname = email.split("@")[0]
    base_name = uname
    counter = 1
    while get_user_store().get(uname):
        uname = f"{base_name}{counter}"
        counter += 1
    store = get_user_store()
    user = store.create(uname, req.password, payload.tenant_id, payload.role)
    store.update_profile(uname, nickname=req.nickname or uname, email=email)
    role = store.role_for(user.username, user.tenant_id) or user.role
    new_token = create_token(user.username, user.tenant_id, role,
                             token_version=user.token_version)
    set_session_cookie(response, new_token)  # 浏览器点邀请链接落地后直接持会话
    return {"token": new_token, "username": user.username,
            "tenant_id": user.tenant_id, "role": role}


# ---- 审计日志 ----

@router.get("/audit")
async def query_audit(request: Request, type: str = "", category: str = "", tenant: str = "",
                       username: str = "", date_from: str = "", date_to: str = "",
                       limit: int = 50, offset: int = 0):
    """查询审计日志（支持筛选和分页）。"""
    _, tenant_id, is_sa = _require_admin(request)
    from ..utils.audit_log import list_audit_logs, category_for_action
    entries = list_audit_logs(all_tenants=True)
    # 跨租户审计仅 super_admin 可见；租户管理员只能看本空间日志（防越权读他人审计）
    if not is_sa:
        entries = [e for e in entries if e.get("tenant_id", "default") == tenant_id]
    # 旧英文名 → 中文名兼容映射（反向）
    _legacy_reverse = {
        "login": "登录", "query": "查询", "config": "配置变更",
        "user_mgmt": "用户管理", "role_change": "角色变更", "password_change": "密码修改",
        "user_invite": "邀请用户", "session_revoke": "会话注销",
        "totp_enable": "启用二次验证", "totp_disable": "关闭二次验证",
        "email": "邮件配置", "execute": "SQL执行", "analyze": "轻量分析",
        "semantic": "语义层配置", "board": "看板管理", "favorite": "收藏管理",
        "share": "分享管理", "fewshot": "示例管理", "annotation": "标注管理",
        "feedback": "洞察反馈", "report": "报告导出",
    }
    # 筛选：同时匹配中文名和对应旧英文名
    if type:
        legacy_keys = [k for k, v in _legacy_reverse.items() if v == type]
        match_set = {type, *legacy_keys}
        entries = [e for e in entries if e.get("action") in match_set]
    if category:
        entries = [e for e in entries if category_for_action(e.get("action", "")) == category]
    if tenant:
        entries = [e for e in entries if e.get("tenant_id", "default") == tenant]
    if username:
        entries = [e for e in entries if e.get("user") == username]
    if date_from:
        entries = [e for e in entries if e.get("timestamp", "") >= date_from]
    if date_to:
        # date_to 只有日期时补上 23:59:59，确保当天记录被包含
        dt = date_to + " 23:59:59" if " " not in date_to else date_to
        entries = [e for e in entries if e.get("timestamp", "") <= dt]
    total = len(entries)
    page = entries[offset:offset + limit]
    for e in page:
        e["category"] = category_for_action(e.get("action", ""))
    # 涉及的租户 id → 名称映射（前端「所属空间」列显示）
    from ..utils.tenant_store import tenant_ids_with_names
    involved = {e.get("tenant_id") or "default" for e in page}
    tenant_names = {t["id"]: t["name"] for t in tenant_ids_with_names(list(involved))}
    return {"entries": page, "total": total, "tenants": tenant_names}


# ---- 备份恢复 ----
#
# 🔴 两个端点都是 **super_admin 专属**（2026-09-26 收门，与 B4 的 `/config`、`/test-llm`
# 同一条口径：全局状态不是空间级状态）。
# ① 路径**写死 `data/default`** —— 那不是「当前租户的目录」，是**平台自己的空间**。
#    挂 `_require_admin` 时，任何空间的 admin 都能整份导出/覆盖 default 的 JSON 状态
#    （含 `email_schedule.json` 里的 smtp 口令密文）。
# ② restore 收尾调的 `_clear_tenant_caches()`（api/deps.py:351）**清的是全部租户**的
#    LRU 缓存，`reset_schema_index()` 也是全局动作 —— 这是本仓**唯一**能从一次请求触发
#    它的端点，更不该由某个租户的 admin 按下去。
# ⛔ **别"顺手修"成 `data/{tenant_id}`**：参数化不是修越权，是发明一个新能力（任意空间
#    管理员可整份覆盖自己空间的 JSON 状态 + 触发上面那条全局清缓存）。真备份的正路是
#    `scripts/backup.py`（全量 + `--force` + 先停服务，见 docs/deploy.md §备份数据）。
# ⛔ 也别把门降回 `_require_admin` —— 它的返回值本来就是被丢掉的（两个 handler 都不用）。


@router.get("/backup")
async def backup_data(request: Request):
    """备份 `data/default` 的 JSON/SQLite 状态为 ZIP（递归包含子目录）。**超管专属。**"""
    _require_super_admin(request)
    import io, zipfile
    buf = io.BytesIO()
    data_dir = settings.project_root / "data" / "default"
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        if data_dir.exists():
            for f in sorted(data_dir.rglob("*")):
                # 🔴 `.db` 这道后缀过滤**保留**（2026-09-26 用户拍板 C②），但要知道它今天
                # 选不中任何东西：`data/default` 实测只有 4 个 `.json`（约 100K），**没有**
                # SQLite —— 全仓唯一的 SQLite 是 `data/chroma/chroma.sqlite3`，在
                # `data/default` **之外**。所以"备份拷到正在写的库 ⇒ 撕裂副本"这条**今天
                # 不成立**（登记时我把它当成在发生的事，是错的）。
                # ⚠️ 但真要有库落到这里，这个后缀就是**故意收的**：宁可备份里没有它，也别
                # 收一份边写边拷的撕裂副本 —— 撕裂的备份比没有备份更坏（恢复回去是坏库）。
                if f.is_file() and not f.name.startswith(".") and f.suffix in ('.json', '.db'):
                    arcname = str(f.relative_to(data_dir))
                    zf.write(f, arcname)
        # .env 包含密钥，不打包进备份
        # env_path = settings.project_root / ".env"
        # if env_path.exists():
        #     zf.write(env_path, "dot_env")
    buf.seek(0)
    return Response(content=buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": "attachment; filename=octoever_backup.zip"})

_MAX_RESTORE_SIZE = 50 * 1024 * 1024  # 50 MB
_MAX_DECOMPRESSION_RATIO = 10         # 最大解压比，防 ZIP 炸弹
# 🔴 **解压总量上限**（2026-09-26 用户拍板 200MB）。此前只有那条「单条目 vs 整个上传包」的
# 比值判定 ⇒ 一个 50MB 的包可以塞 N 个各 ~490MB 的条目（deflate 上限约 1032:1）⇒ 几十 GB 落盘。
# 取 200MB 的依据：`data/default` 里**会进包**的文件实测只有 4 个 json、共 **100K**
# （KB 文档 / `crawl_raw` 的 html / 附件**都不进包**，见 `backup_data` 的后缀过滤）
# ⇒ 这个上限比真实包大两千倍，正常恢复碰不到它。
_MAX_TOTAL_UNCOMPRESSED = 200 * 1024 * 1024  # 200 MB


@router.post("/restore")
async def restore_data(file: UploadFile = File(...), request: Request = None):
    """从 ZIP 恢复 `data/default`（含路径穿越防护 + ZIP 炸弹防护）。**超管专属。**

    🔴 **两遍法：先整包校验，一个字节都不写；全部通过才落盘**（2026-09-26）。
    单遍「边校验边写」时，任何**在后面**才发现的失败（总量超限 / 解压比异常 / 包损坏）
    都会把**前面已写下去**的条目留在盘上 ⇒ 用户拿到 400，数据却是**半还原**的 ——
    而他会以为"报错了，应该什么都没变"。

    ⚠️ 第一遍的职责**不止**"查大小"：凡是能让**第二遍中途抛异常**的形状都必须在第一遍
    挡掉（见下面那个祖先目录循环），否则两遍法只是把 500 推迟一遍。
    """
    _require_super_admin(request)
    import io, zipfile, os as _os
    data_dir = settings.project_root / "data" / "default"
    data_dir.mkdir(parents=True, exist_ok=True)

    # 读取上传内容，限制大小
    content = await file.read()
    compressed_size = len(content)
    if compressed_size > _MAX_RESTORE_SIZE:
        raise HTTPException(status_code=400, detail=f"文件过大（最大 50MB），当前 {compressed_size // 1024 // 1024}MB")

    # 体形状闸门：非 ZIP（乱码 / 改后缀的 .docx / 空文件）此前让 `BadZipFile` 冒泡成
    # **500**（"服务端坏了"），而它其实是**调用方给错了东西** ⇒ 400 人话。
    try:
        _zf = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as e:
        raise HTTPException(status_code=400, detail="上传的不是一个有效的 ZIP 文件") from e

    restored: list[str] = []
    root = data_dir.resolve()
    # ── 第一遍：**只校验，一个字节都不写** ──
    planned: list[str] = []
    # 第二遍要写到的**绝对路径**集合：第一遍靠它发现"包内既是文件又是目录前缀"的自冲突
    # （盘上还没写，`is_file()` 查不出来，见下面那个祖先循环）。
    planned_targets: set = set()
    total_uncompressed = 0
    with _zf as zf:
        for name in zf.namelist():
            # 不再恢复 .env（避免覆盖密钥配置）
            if name == "dot_env":
                logger.warning("备份恢复: 跳过 dot_env (密钥安全)")
                continue
            if name.startswith(".") or name.startswith("/"):
                continue
            # 🔴 越界判定必须按**路径层级**，不能按字符串前缀。此前是
            # `str(target).startswith(str(data_dir.resolve()))` —— 前缀没有分隔符，
            # 于是 `data/default_evil/x.json` **确实**以 `data/default` 开头 ⇒ 一条
            # `sub/../../default_evil/x.json` 就写到 default 的**隔壁**去了。
            # ⚠️ 别因为"看着像被上面那条点号规则挡住了"就放过：`..` **开头**的名字才被挡，
            # 中间带 `..` 的挡不住（这正是本闸门此前唯一的漏法，2026-09-26 修）。
            target = (data_dir / name).resolve()
            # 后半句 `is_dir()` 挡的是"条目名解析到一个**已存在的目录**"（如 `x/..` 解析回
            # data_dir 本身，或与数据目录里既有的子目录重名）⇒ 否则 write_bytes 抛
            # IsADirectoryError 变成 500。
            if not target.is_relative_to(root) or target.is_dir():
                logger.warning(f"备份恢复拒绝越界条目: {name}")
                continue
            # 目录条目（`zip -r` 造的包一律带 `dir/`）直接跳过：写下去会先在盘上造一个
            # **同名文件**，后面真正的 `dir/x.json` 再 `mkdir(parents=True, exist_ok=True)`
            # 撞上它 ⇒ FileExistsError ⇒ **500 且已恢复一半**。
            if name.endswith("/"):
                continue

            # 🔴 第一遍必须**替第二遍排掉所有能让它中途炸掉的东西**，否则"两遍法"只是空话：
            # 第二遍写到一半 500，盘上照样是半还原态。下面走 target 的每一级祖先目录
            # （不含 root 自己），排掉**两张同形的脸** —— 都会让第二遍的
            # `mkdir(parents=True, exist_ok=True)` 抛 FileExistsError（`exist_ok=True`
            # **只对目录生效**，与上面那条 `dir/` 跳过是同一个坑的两张脸）：
            #   ① 某一级**在本包第一遍里已被排进 planned**（包里同时有 `a` 与 `a/b.json`）
            #      —— 盘上此刻还没有它，`is_file()` **看不见** ⇒ 只能靠 planned 集合发现。
            #   ② 某一级**在盘上已经是个文件**（数据目录里有 `a` 这个文件，包里又来
            #      `a/b.json`）—— 内容与包无关，光靠本包查不出来。
            blocked = None
            _p = target.parent
            while _p != root and _p != _p.parent:
                if _p in planned_targets or _p.is_file():
                    blocked = _p
                    break
                _p = _p.parent
            if blocked is not None:
                raise HTTPException(
                    status_code=400,
                    detail=(f"包内条目与目录结构冲突：{name} 需要 `{blocked.name}` 是目录，"
                            f"但它{'在包内已是一个文件' if blocked in planned_targets else '在数据目录里已是一个文件'}"))

            # 🔴 **按剩余额度读**（`remaining + 1`）而不是读完再判：这样内存也一并被上限
            # 兜住 —— 否则一个声明/实际 5GB 的条目会在检查**之前**就被读进内存（OOM 先到）。
            # 判据是**实际解压字节**，⛔ 不信 zip 头部声明的 `file_size`（头可以撒谎）。
            remaining = _MAX_TOTAL_UNCOMPRESSED - total_uncompressed
            with zf.open(name) as src:
                entry_data = src.read(remaining + 1)
            entry_size = len(entry_data)
            if entry_size > remaining:
                raise HTTPException(
                    status_code=400,
                    detail=(f"包内解压总量过大：上限 "
                            f"{_MAX_TOTAL_UNCOMPRESSED // 1024 // 1024}MB，"
                            f"在 {name} 处就已超出"))
            # 原有那条「单条目 vs 整个上传包」的比值判定保留（第二道，管的是**单个**炸弹）
            if entry_size > compressed_size * _MAX_DECOMPRESSION_RATIO and compressed_size > 1024:
                raise HTTPException(status_code=400, detail=f"ZIP 解压比异常: {name} ({entry_size} vs {compressed_size})")

            total_uncompressed += entry_size
            planned.append(name)
            planned_targets.add(target)

        # ── 第二遍：整包都过了才落盘（第一遍已把大小 / 路径 / 包完整性全验完）──
        for name in planned:
            with zf.open(name) as src:
                entry_data = src.read()
            target = (data_dir / name).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(entry_data)
            restored.append(name)

    # 🔴 这两个函数在 `api/deps.py`，**不在** `api/routes.py`（本行此前写成
    # `from ..api.routes import ...`）⇒ `ImportError` ⇒ **恢复的成功路径一直返回 500**，
    # 而文件**已经全写完了**（上面的循环在这行之前）⇒ 界面报「恢复失败 / 请重启服务都没提示」，
    # 数据其实已被覆盖。同目录的 datasource_routes.py:104 用的就是下面这条正确路径。
    # 2026-09-26 随「收门」一并修（本批补了首个成功路径用例才暴露）。
    from ..api.deps import reset_schema_index, _clear_tenant_caches
    reset_schema_index()
    _clear_tenant_caches()
    return {"status": "ok", "restored": restored}


# ---- 配置管理 ----
# B4 越权面收紧：全局 .env 配置（含 DB 连接、模型池、密钥类字段）是平台级状态，
# 整表收为超管专属控制台 —— 租户 admin 改全局字段会跨租户热生效，因此 GET/PUT /config
# 与 /test-llm 全部 super_admin-only（数据源/脱敏等空间级配置各自走独立端点）。

@router.get("/config")
async def get_config(request: Request):
    """获取系统全局配置（超管专属，敏感字段打码）。"""
    _require_super_admin(request)
    env = _read_env_file()
    result = {}
    # 数据库连接拆分为独立字段
    db_url = env.get("DATABASE_URL") or settings.database_url
    db_parts = _parse_db_url(db_url)
    if db_parts.get("db_pass"):
        db_parts["db_pass"] = "********"  # 密码脱敏，不返回明文
    result["db"] = db_parts
    # 模型池：从内存热值解析为 list，api_key 打码；保留 key/name/provider/model/base_url/enabled/priority
    from ..llm.model_pool import parse_model_entries
    result["llm_models"] = [e.to_dict(mask_secret=True) for e in parse_model_entries(settings.llm_models)]
    for field in _ALLOWED_FIELDS:
        if field in ("database_url", "llm_models"):
            continue
        val = env.get(field.upper(), "")
        if not val:
            val = getattr(settings, field, "")
        if val is None: val = ""
        elif isinstance(val, bool): val = str(val).lower()
        else: val = str(val)
        result[field] = _mask_value(field, val)
    return {"config": result, "env_file": str(settings.project_root / ".env")}


@router.post("/test-db")
async def test_db_connection(req: dict, request: Request):
    """测试数据库连接。

    两种形态：
    - 表单测试：db 传 db_type/db_host/db_port/db_user/db_pass/db_name
    - 数据源重测：db 传 datasource_id（复用存储的凭据，数据源管理弹窗「测试」用）
    """
    _, tenant_id, is_sa = _require_admin(request)
    db = req.get("db", {})
    if not db:
        raise HTTPException(status_code=400, detail="Missing db config")
    list_mode = "tables"  # tables | databases（实例级数据源空库名时列库）
    if db.get("datasource_id"):
        # 数据源重测：用存储的完整凭据（含密码）拼 URL
        from ..utils.datasource_store import compose_db_url, get_datasource_store
        item = get_datasource_store().get(tenant_id, db["datasource_id"])
        if not item:
            raise HTTPException(status_code=404, detail="数据源不存在")
        url = compose_db_url(item)
        db_name = item.get("db_name") or ""
        db_type = item.get("db_type") or ""
    else:
        # 表单测试：请求体任意 host/port 组连接串有 SSRF 探测内网风险，仅超管可用；
        # 租户管理员请走上方 datasource_id 重测（凭据租户隔离，无法探测任意主机）。
        if not is_sa:
            raise HTTPException(status_code=403, detail="仅超级管理员可测试任意数据库连接，租户管理员请重测已配置的数据源")
        if not db.get("db_type"):
            raise HTTPException(status_code=400, detail="Missing db config")
        # 密码未填或回传的是脱敏值（GET 时 db_pass=********）→ 用存量密码兜底，
        # 否则拼出 root:********@... 必然认证失败（表单测试误报「数据库连接失效」）
        if not db.get("db_pass") or "***" in str(db.get("db_pass", "")):
            old = _parse_db_url(settings.database_url)
            db = dict(db)
            db["db_pass"] = old.get("db_pass", "")
        url = _compose_db_url(db)
        db_name = db.get("db_name") or ""
        db_type = db.get("db_type") or ""
    if not (db_name or "").strip() and db_type in ("mysql", "postgresql"):
        # 空库名 = 实例级数据源：服务器级 URL，列库而非列表（表单测试与保存后重测统一）
        list_mode = "databases"
    try:
        from sqlalchemy import create_engine, text
        engine = create_engine(url, connect_args={"connect_timeout": 5} if "mysql" in url else {})
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            # 尝试取表/库名列表
            try:
                if "mysql" in url:
                    rows = conn.execute(text("SHOW DATABASES" if list_mode == "databases" else "SHOW TABLES"))
                elif "postgresql" in url:
                    rows = conn.execute(text(
                        "SELECT datname FROM pg_database" if list_mode == "databases"
                        else "SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname='public'"))
                elif "sqlite" in url:
                    rows = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
                else:
                    rows = conn.execute(text("SELECT 1"))
                names = [row[0] for row in rows.fetchmany(20)]
            except Exception:
                names = []
        resp = {"ok": True, "list_mode": list_mode, "url": _mask_url_password(url)}
        if list_mode == "databases":
            resp["databases"] = names
        else:
            resp["tables"] = names
        return resp
    except Exception as e:
        return {"ok": False, "error": str(e)[:200], "url": _mask_url_password(url), "hint": "检查主机名、端口、用户名、密码是否正确，MySQL 服务是否在运行"}


def _resolve_pool_entry(entry: dict) -> dict:
    """把前端回传的模型池条目解析为完整凭据（masked 密钥按 key 回填存量值）。

    api_key 之外，poweragent/dify/fastgpt 定制平台的 access_key / secret_key /
    authorization 同样会打码回传，统一按 key 回填明文供连通性测试。"""
    from ..llm.model_pool import parse_model_entries
    persisted = {e.key: e for e in parse_model_entries(settings.llm_models)}
    entry = dict(entry)
    existing = persisted.get(str(entry.get("key", "")))
    for _f in _POOL_SECRET_FIELDS:
        _v = str(entry.get(_f, "") or "")
        if not _v or "***" in _v:
            if existing:
                entry[_f] = getattr(existing, _f, "") or ""
    entry["provider"] = str(entry.get("provider") or settings.llm_provider).lower()
    entry["model"] = str(entry.get("model") or "") or settings.sql_gen_model
    entry.setdefault("base_url", "")
    return entry


async def _test_custom_provider(e: dict, provider: str, model: str) -> dict:
    """测试定制平台 provider（poweragent/dify/fastgpt）连通性——走 extraction 适配器。"""
    from ..extraction.store import ModelConfig
    from ..extraction.engine_providers import _PowerAgentLLM, _DifyLLM, _FastGPTLLM
    from langchain_core.messages import HumanMessage
    m = ModelConfig(
        name=e.get("name", "") or model or provider,
        mode=provider,
        base_url=e.get("base_url", "") or "",
        api_key=e.get("api_key", "") or "",
        model_name=model,
        agent_id=e.get("agent_id", "") or "",
        access_key=e.get("access_key", "") or "",
        secret_key=e.get("secret_key", "") or "",
        sign_method=e.get("sign_method", "") or "HMAC-SHA256",
        app_id=e.get("app_id", "") or "",
        authorization=e.get("authorization", "") or "",
        dify_inputs=e.get("dify_inputs", "") or "",
        timeout=15,
    )
    _cls = {"poweragent": _PowerAgentLLM, "dify": _DifyLLM, "fastgpt": _FastGPTLLM}[provider]
    llm = _cls(m, 0.1)
    resp = await llm.ainvoke([HumanMessage(content="Reply with just: OK")])
    text = resp.content if hasattr(resp, "content") else str(resp)
    return {"ok": True, "response": (text or "").strip()[:300], "model": model}


async def _test_standard_llm(provider: str, api_key: str, base_url: str, model: str) -> dict:
    """标准 LLM（openai/anthropic/ollama 兼容系）连通性测试。"""
    if not api_key:
        return {"ok": False, "error": "API Key 未填写"}
    import httpx
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic
        llm = ChatAnthropic(model=model, temperature=0, api_key=api_key, max_tokens=50)
    elif provider == "ollama":
        from langchain_ollama import ChatOllama
        llm = ChatOllama(model=model, temperature=0, base_url=base_url or settings.ollama_base_url)
    else:
        from langchain_openai import ChatOpenAI
        kwargs: dict = {"model": model, "temperature": 0, "api_key": api_key, "max_tokens": 50}
        if base_url and base_url.strip():
            kwargs["base_url"] = base_url.strip()
        # 禁用系统代理（避免 macOS 失效代理导致 SSL 失败）
        # 🔴 同步/异步两个都要给：本函数下面走的是 `await llm.ainvoke(...)`（异步），
        # 只给 `http_client` 的话异步那条照样读系统代理。理由详见
        # `llm/langchain_agent.py` 同名注释。
        kwargs["http_client"] = httpx.Client(trust_env=False, timeout=15.0)
        kwargs["http_async_client"] = httpx.AsyncClient(trust_env=False, timeout=15.0)
        llm = ChatOpenAI(**kwargs)
    from ..cost.store import wrap_llm
    llm = wrap_llm(llm, label="test-llm")
    response = await llm.ainvoke("Reply with just: OK")
    text = response.content if hasattr(response, "content") else str(response)
    return {"ok": True, "response": text.strip(), "model": model}


@router.post("/test-llm")
async def test_llm_connection(req: dict, request: Request):
    """测试 LLM 连通性。

    支持两种形态：
    - 默认单模型测试：openai_api_key / openai_base_url / sql_gen_model
    - 模型池条目测试：entry 传 {key,provider,model,base_url,api_key,...}，
      masked 密钥按 key 回填存量凭据（不要求调用方持有明文）。
    定制平台（poweragent/dify/fastgpt）走 extraction 适配器，凭据字段为
    access_key/secret_key/authorization 等，不受 api_key 空检查约束。
    条目测试结束后立即把结果持久化回模型池（last_test_ok/msg/at），
    供重开/保存后展示，并让轮询按结果沉底。
    全局 LLM 凭据测试与池结果回写都影响平台级配置 → 超管专属。
    """
    _require_super_admin(request)
    entry = req.get("entry")
    e = None
    try:
        if entry:
            e = _resolve_pool_entry(entry)
            provider, api_key, base_url, model = e["provider"], e.get("api_key", ""), e.get("base_url", ""), e["model"]
            if provider in ("poweragent", "dify", "fastgpt"):
                result = await _test_custom_provider(e, provider, model)
            else:
                result = await _test_standard_llm(provider, api_key, base_url, model)
        else:
            provider = settings.llm_provider
            api_key = req.get("openai_api_key", "") or settings.openai_api_key
            base_url = req.get("openai_base_url", "") or settings.openai_base_url or ""
            model = req.get("sql_gen_model", "") or settings.sql_gen_model
            if not api_key or "***" in api_key:
                api_key = settings.openai_api_key
            result = await _test_standard_llm(provider, api_key, base_url, model)
    except Exception as ex:
        result = {"ok": False, "error": str(ex)[:300]}
    if entry and e is not None:
        at = _persist_pool_test_result(str(e.get("key", "")), bool(result.get("ok")),
                                       result.get("response") or result.get("error") or "")
        result = dict(result)
        result["msg"] = (result.get("response") or result.get("error") or "").strip()[:200]
        result["at"] = at
    return result


@router.post("/sync-extraction-models")
async def sync_extraction_models(request: Request):
    """把「智能提取-模型配置」的模型一键同步进模型池。

    全部 5 种模式均支持：public/anthropic → openai/anthropic（OpenAI 兼容，走 _build_llm）；
    poweragent/dify/fastgpt → 定制平台 provider（走 extraction.engine_providers 适配器，
    接入参数 agent_id/access_key/secret_key/app_id/authorization/dify_inputs 原样带入）。

    合并策略（只追加不覆盖）：key = ext-{模型id} 稳定标识——上次同步来的条目就地刷新
    （接入参数更新，用户后续调的 priority/enabled/tags 保留），手动添加的同名条目永不
    覆盖；纯新增追加到末尾（priority 顺延）。已删除的提取模型残留条目保留（快照语义）。
    """
    _, _, is_sa = _require_admin(request)
    if not is_sa:
        raise HTTPException(status_code=403, detail="仅超级管理员可同步提取模型到模型池")

    from ..api.routes_extraction_utils import get_tenant
    from ..extraction.store import get_extraction_store
    from ..llm.model_pool import parse_model_entries

    _MODE_PROVIDER = {
        "public": "openai",
        "anthropic": "anthropic",
        "poweragent": "poweragent",
        "dify": "dify",
        "fastgpt": "fastgpt",
    }

    models = get_extraction_store(get_tenant(request)).list_models()
    existing = parse_model_entries(settings.llm_models)

    # 以现有池为基础重建：手动条目原样保留，上次同步来的 ext-* 条目丢弃待按最新配置重建
    new_list: list[dict] = []
    for e in existing:
        if e.key.startswith("ext-"):
            continue
        new_list.append(e.to_dict(mask_secret=False))
    by_key = {e.key: e for e in existing}
    max_prio = max([e.priority for e in existing] or [0])

    synced_items: list[dict] = []
    added = 0
    for m in models:
        provider = _MODE_PROVIDER.get(m.mode or "public")
        if provider is None:
            continue  # 理论不可达：5 种模式全覆盖
        model = (m.model_name or "").strip() or (m.name or "").strip() or provider
        key = f"ext-{m.id}"
        entry = {
            "key": key,
            "name": m.name or m.model_name or key,
            "provider": provider,
            "model": model,
            "base_url": m.base_url or "",
            "api_key": m.api_key or "",
            "enabled": True,
            "as_main": True,
            "priority": 0,
            "tags": [],
            "agent_id": m.agent_id or "",
            "access_key": m.access_key or "",
            "secret_key": m.secret_key or "",
            "sign_method": m.sign_method or "HMAC-SHA256",
            "callback_url": m.callback_url or "",
            "app_id": m.app_id or "",
            "authorization": m.authorization or "",
            "dify_inputs": m.dify_inputs or "",
        }
        old = by_key.get(key)
        if old is not None:
            # 上次同步来的条目：刷新接入参数，保留用户调整的 priority/enabled/as_main/tags
            entry["priority"] = old.priority
            entry["enabled"] = old.enabled
            entry["as_main"] = old.as_main
            entry["tags"] = list(old.tags)
            synced_items.append({"name": entry["name"], "provider": provider, "updated": True})
        else:
            added += 1
            max_prio += 1
            entry["priority"] = max_prio
            synced_items.append({"name": entry["name"], "provider": provider, "updated": False})
        new_list.append(entry)

    new_json = _normalize_pool(new_list)
    _persist_pool(new_json)
    # 热生效：主生成引擎 + 轻量模型池 + RAG 池缓存失效，下次调用按新池重建
    _apply_pool(new_json)

    logger.info(f"模型池同步提取模型: {len(synced_items)} 条（新增 {added}）")
    return {"status": "ok", "synced": len(synced_items), "added": added, "items": synced_items}


def _normalize_pool(pool: Any) -> str:
    """校验 + 规范化模型池条目列表，返回持久化 JSON 字符串（含未打码密钥）。

    规则：provider 合法、model 非空（定制 provider 允许空 → name 兜底）、masked 密钥
    （api_key/access_key/secret_key/authorization 含 ***）须按 key 匹配存量条目、
    新条目补 uuid key、key 全局唯一。异常抛 400 给前端。
    """
    from uuid import uuid4
    from ..llm.model_pool import parse_model_entries, _parse_tags
    persisted = {e.key: e for e in parse_model_entries(settings.llm_models)}
    if not isinstance(pool, list):
        raise HTTPException(status_code=400, detail="llm_models 必须是数组")
    keys: set[str] = set()
    normalized: list[dict] = []
    for i, item in enumerate(pool):
        if not isinstance(item, dict):
            raise HTTPException(status_code=400, detail=f"模型池第 {i + 1} 项格式错误")
        provider = str(item.get("provider", "") or "").strip().lower()
        model = str(item.get("model", "") or "").strip()
        if provider not in _VALID_LLM_PROVIDERS:
            raise HTTPException(status_code=400, detail=f"模型池第 {i + 1} 项 provider 非法: {provider}")
        if not model:
            # 定制平台（poweragent/dify/fastgpt）的 model 只是标签，允许空 → 用 name 兜底；
            # OpenAI 兼容系必须有真实模型名。
            if provider in _CUSTOM_LLM_PROVIDERS:
                model = str(item.get("name", "") or "").strip() or provider
            else:
                raise HTTPException(status_code=400, detail=f"模型池第 {i + 1} 项缺少 model")
        key = str(item.get("key", "") or "").strip()
        if not key:
            key = uuid4().hex[:12]
        if key in keys:
            raise HTTPException(status_code=400, detail=f"模型池 key 重复: {key}")
        keys.add(key)
        # 全部密钥字段统一打码回填（api_key + poweragent/dify/fastgpt 专属密钥）
        secrets: dict[str, str] = {}
        for _f in _POOL_SECRET_FIELDS:
            _v = str(item.get(_f, "") or "")
            if "***" in _v:
                existing = persisted.get(key)
                if not existing:
                    raise HTTPException(status_code=400, detail=f"脱敏 {_f} 无匹配存量条目（key={key}）")
                secrets[_f] = getattr(existing, _f, "") or ""
            else:
                secrets[_f] = _v
        try:
            enabled = bool(item.get("enabled", True))
        except (ValueError, TypeError):
            enabled = True
        try:
            priority = int(item.get("priority", 0) or 0)
        except (ValueError, TypeError):
            priority = 0
        normalized.append({
            "key": key,
            "name": str(item.get("name", "") or ""),
            "provider": provider,
            "model": model,
            "base_url": str(item.get("base_url", "") or "") or "",
            "enabled": enabled,
            "as_main": True if item.get("as_main") is None else bool(item.get("as_main")),
            "priority": priority,
            "tags": _parse_tags(item.get("tags")),
            "agent_id": str(item.get("agent_id", "") or ""),
            "sign_method": str(item.get("sign_method", "") or "HMAC-SHA256"),
            "callback_url": str(item.get("callback_url", "") or ""),
            "app_id": str(item.get("app_id", "") or ""),
            "dify_inputs": str(item.get("dify_inputs", "") or ""),
            # 连通性测试结果（非密钥，保存时保留，供重开展示 + 轮询沉底）
            "last_test_ok": None if item.get("last_test_ok") is None else bool(item.get("last_test_ok")),
            "last_test_msg": str(item.get("last_test_msg", "") or "")[:200],
            "last_test_at": str(item.get("last_test_at", "") or ""),
            **secrets,
        })
    return json.dumps(normalized, ensure_ascii=False)


@router.put("/config")
async def update_config(req: dict, request: Request):
    """更新系统全局配置（写入 .env 并热生效）——超管专属。"""
    _require_super_admin(request)
    updates = {}
    # 处理数据库连接字段（全局连接串）
    db = req.get("db", {})
    if db and db.get("db_type"):
        # 密码未填写或回传的是脱敏值 → 保留旧密码
        if not db.get("db_pass") or "***" in db.get("db_pass", ""):
            old = _parse_db_url(settings.database_url)
            db["db_pass"] = old.get("db_pass", "")
        updates["DATABASE_URL"] = _compose_db_url(db)
    # 模型池（JSON 数组）：通用循环的 str(v) 会把它破坏成 Python repr，必须特判，
    # masked api_key 由下方 _normalize_pool 按 key 回填校验（无匹配存量 → 400）。
    pool = req.get("llm_models")
    for k, v in req.items():
        if k == "db" or k == "llm_models" or k not in _ALLOWED_FIELDS:
            continue
        if v is not None:
            val = str(v)
            # 打码值不写入：保留 .env 现有值或 settings 默认值
            if "***" in val:
                existing = _read_env_file().get(k.upper(), "")
                if existing and "***" not in existing:
                    val = existing
                else:
                    val = str(getattr(settings, k, ""))
            updates[k.upper()] = val

    # 模型池（V4f）：有根钥 ⇒ 密文进库、**不写 .env**；缺钥 ⇒ 照旧写 .env。
    # ⛔ 两条路都只留一个真值源：.env 里再留一份明文，等于没迁。
    pool_json = _normalize_pool(pool) if pool is not None else None
    pool_in_db = pool_json is not None and _pool_uses_db()
    if pool_json is not None and not pool_in_db:
        updates["LLM_MODELS"] = pool_json

    if not updates and not pool_in_db:
        raise HTTPException(status_code=400, detail="No valid config fields")

    if updates:
        _write_env_file(updates)
    if pool_in_db:
        from ..utils.settings_overrides import store_secret_value

        store_secret_value("llm_models", pool_json)
    for k, v in req.items():
        if k == "db" or k == "llm_models" or k not in _ALLOWED_FIELDS or v is None:
            continue
        # 打码值（***）不写入内存：否则会把密钥/API Key 热更新成字面量 "***"，
        # 导致运行中进程 JWT 验签失败（全员掉线）、LLM 调用报错，直到重启
        if "***" in str(v):
            continue
        if hasattr(settings, k):
            try:
                field_type = type(getattr(settings, k))
                if field_type == bool:
                    setattr(settings, k, v.lower() in ("true", "1", "yes"))
                elif field_type == int:
                    setattr(settings, k, int(v))
                elif field_type == float:
                    setattr(settings, k, float(v))
                else:
                    setattr(settings, k, v)
            except (ValueError, TypeError):
                pass

    # 热更新：同步内存 settings + 失效依赖旧配置的缓存组件（LLM 引擎 / 连接池），
    # 下次查询按新配置重建。此前缺两块：database_url 从未写进内存（只进 .env）、
    # 主生成引擎 _engine 缓存从未清空 → sql_gen_model / API Key 改了主生成仍走旧配置。
    _needs_restart: list[str] = []
    changed = {k.lower() for k in updates}
    # 旧页面（浏览器里缓存着上一版 JS）仍会把这三个字段回传。**忽略而不是 400**：
    # 400 会让整次保存失败，而那些字段现在已经不该由这里写 ⇒ 回包给出明确去处在。
    moved = sorted(k for k in req if k in _MOVED_TO_PLATFORM)

    # 数据库连接串补进内存（db 块只写了 .env，走不到下方 req 循环）
    if "database_url" in changed:
        try:
            setattr(settings, "database_url", str(updates["DATABASE_URL"]))
        except Exception as e:
            logger.warning(f"database_url 热更新失败: {e}")

    # 模型池补进内存 + 丢掉持有模型客户端的缓存（pool 走专属路径，走不到 req 循环）
    if pool_json is not None:
        _apply_pool(pool_json)

    # 主生成引擎缓存失效：模型/Key/代理/方言模式/库变更都会让已建引擎过期。
    # ⛔ `llm_models` 不在这个集合里：池走 `_apply_pool`（七个缓存全清），
    # 再加进来就是同一件事做两遍。
    _engine_changed = changed & {
        "light_model", "openai_base_url",
        "llm_provider", "sql_gen_model", "sql_gen_mode", "database_url",
        "llm_failover_cooldown",
    }
    if _engine_changed:
        try:
            from octoever.api import deps as _deps
            _deps._engine.clear()
            logger.info(f"🔧 主生成引擎缓存已失效（{sorted(_engine_changed)}），下次查询按新配置重建")
        except Exception as e:
            logger.warning(f"引擎缓存重置失败（非致命）: {e}")
    if changed & {"light_model", "openai_base_url", "llm_provider",
                  "llm_failover_cooldown"}:
        try:
            from octoever.interpreter import reset_light_llm
            reset_light_llm()
            logger.info("🔧 轻量 LLM 缓存（含轻量模型池）已失效，下次调用将使用新配置")
        except Exception as e:
            logger.warning(f"LLM 缓存重置失败（非致命）: {e}")
    if "database_url" in changed:
        try:
            from octoever.db import tenant_connector as _tc
            _tc.dispose_all()
            logger.info("🔧 数据库连接池已失效，下次连接按新连接串重建")
        except Exception as e:
            logger.warning(f"连接池重置失败（非致命）: {e}")
    if changed & {"embedding_provider", "embedding_model"}:
        _needs_restart.append("嵌入模型")
    if "rate_limit_per_minute" in changed:
        _needs_restart.append("速率限制")

    updated_keys = list(updates.keys()) + (["llm_models"] if pool_in_db else [])
    logger.info(f"🔧 配置变更: {updated_keys} ← {_get_auth(request)[0]}")
    from ..utils.audit_log import audit; audit(_get_auth(request)[0], "配置变更", f"更新配置: {updated_keys}", request.client.host if request.client else "")
    return {
        "status": "ok",
        "updated": updated_keys,
        "hot_reloaded": True,
        "needs_restart": _needs_restart or None,
        # 浏览器缓存着旧 JS 时会回传这三个字段：本次**没写**，必须回话（⛔ 静默丢）。
        "moved_to_platform": moved or None,
        "note": "LLM 模型/数据库连接配置立即生效"
                # 池到底落在哪，必须说出来：配了根钥进元库、没配写 .env，
                # 不说的话「我配了根钥怎么还在写 .env」会被当成迁移失败。
                + ("；模型池已加密存入元库" if pool_in_db
                   else "；模型池写入 .env（未配置 PLATFORM_SECRET_KEY）"
                   if pool_json is not None else "")
                + (f"；{'、'.join(moved)} 已迁到「平台配置」（本次未写入）" if moved else "")
                + (f"；{'、'.join(_needs_restart)}需重启" if _needs_restart else ""),
    }

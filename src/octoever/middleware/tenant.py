"""
多租户中间件 —— 凭据验证 + tenant_id 注入。

两种凭据，在 `dispatch` 里靠前缀分流：
- **JWT**（`eyJ...`）：人用，随密码轮换失效，可滑动续期；
- **API Key**（`oct_...`）：对外集成的机器身份，不随密码失效，不续期、不下发 cookie。

两条路都汇到 `_dispatch_with_tenant`，并把同一组 `scope` 键填好，
所以下游（审计、`require_module`、各端点）对两者无感。
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from datetime import datetime

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..auth.api_key_store import API_KEY_PREFIX, TOUCH_INTERVAL, get_api_key_store
from ..auth.cookies import extract_token, set_session_cookie
from ..auth.jwt_handler import maybe_reissue_token, verify_token
from ..auth.user_store import UserStore
from ..utils.api_scopes import check_request_scope
from ..utils.audit_log import set_api_key_context, set_tenant_context
from ..utils.cost_context import set_cost_user

logger = logging.getLogger(__name__)

# 中间件级别缓存 UserStore，避免每次请求重复读磁盘
_user_store_cache: UserStore | None = None


def _get_cached_user_store() -> UserStore:
    global _user_store_cache
    if _user_store_cache is None:
        _user_store_cache = UserStore()
    return _user_store_cache

# 公开路径（不需鉴权）
_PUBLIC_PREFIXES = (
    "/auth/",
    "/api/v1/auth/login",
    "/api/v1/auth/sso",  # SSO/OIDC 单点登录（state/callback/exchange/status 均匿名）
    "/api/v1/health",
    "/docs", "/api/docs", "/openapi.json", "/redoc",
    "/static/", "/js/", "/css/", "/img/", "/extraction-dist/", "/crawl-dist/",
    "/agent-dist/",  # 🔴 漏加 = 智能调度的 js/css 全 401 ⇒ **白屏**（不是报错，是空白）
    "/share/",  # 分享页面静态壳匿名可访问；数据由 /api/v1/shares/{sid} 匿名接口单独提供
    "/fs/",     # 文件分享页壳（同上：壳匿名，元数据与字节由 /api/v1/file-shares/{sid} 单独给）
    "/favicon.ico",
)
# 完整路径匹配（避免 "/" 误匹配所有路径）
_PUBLIC_EXACT = {
    "/login", "/user", "/dashboard", "/", "/board", "/share", "/extraction",
    # 老「空间管理」独立页地址（`spaces.html` 已于 2026-11-08 删除，只剩 307 跳
    # `/user?tab=spaces`）。**必须保持公开** —— 同 /cost、/alerts：否则匿名访问
    # 先被这里拦成 401，永远走不到那个跳转。
    "/spaces",
    "/bigscreen",  # 全局大屏页面壳（与 /dashboard 同）：壳里塞不进按租户的信息，
                   # 数据面走 /api/v1/stats/bigscreen —— 登录即可，敏感三块由端点回 denied
    "/nl2sql-eval",  # 标注队列页面壳；数据接口不公开（/api/v1/admin/... 走角色门）
    "/crawl",  # 爬虫采集板块（与 /extraction 同级，页面壳整页导航不带 Authorization）
    # 智能调度板块：页面壳匿名可达 —— 模块开关的**空态只能在 SPA 内渲染**
    # （壳里塞不进按租户的信息）。SPA 自己拉 /auth/me 判 features.agent。
    "/agent",
    # 智能研判（研判静态壳，与调度平级）：页面壳匿名可达 —— 同 /agent，壳里塞不进按租户的
    # 信息；数据面全在 /api/v1/entity-graph/* 与 /api/v1/reports/*，各自判登录。
    # 🔴 漏加 = 匿名/过期会话打开是 **401 JSON**（不是白屏，也不是跳登录），
    # 用户看到一屏 `{"detail":"Missing authentication token"}`。
    "/investigation",
    # 成本管理的两代老地址（v0.90 的 /alerts、v0.97 的 /cost）：页面已并进用户中心
    # （`?tab=cost-models`），这两个路径只做 307 跳转。**必须保持公开** ——
    # 否则匿名访问会先被这里拦成 401，永远走不到那个跳转。
    "/cost", "/alerts",
    "/healthz",  # 根路径轻量存活探针（编排 liveness 匿名探，深度健康检查走 /api/v1/health）
    "/login.html", "/dashboard.html", "/board.html", "/share.html",
    "/api/v1/auth/forgot-password",
}

def _is_public(path: str) -> bool:
    if path in _PUBLIC_EXACT:
        return True
    return any(path.startswith(p) for p in _PUBLIC_PREFIXES)


class TenantMiddleware(BaseHTTPMiddleware):
    """JWT 验证 + 租户上下文注入。

    验证通过后在 request.state 注入：
    - tenant_id: 租户标识
    - username: 用户名
    - role: 角色 (admin/user)

    公开路径和 OPTIONS 请求直接放行。
    """

    async def _dispatch_with_tenant(self, request: Request, call_next: Callable):
        """在请求处理期间注入租户 / API Key / 调用者三个 contextvar，结束后重置。

        - `tenant_id` / `api_key_id` → 供**审计记录**（`utils/audit_log.py`）
        - `username` → 供**成本记账**的归属（`utils/cost_context.py`）

        🔴 成本那一个（v0.114 新增）补的是「账算不到人头上」：13 个轻量角色
        （`precheck`/`dbprofile`/`semantic`/`meta`/`chat` …）经 `_get_light_llm(role)`
        构造，构造期 `username` 停在 `""`、`tenant_id` 停在 `"default"`，而全仓只有
        4 处调用点记得 `set_context`。从这里注入一次即全覆盖，理由与两条去重的
        代价论证见 `utils/cost_context.py` 与 `utils/audit_log.py::set_api_key_context`。

        三个变量**都在 `finally` 里置空**。⚠️ 理由**不是**「下一个请求会继承」——
        anyio 每个请求一份上下文副本，实测跨请求不会串。真实风险是**同任务派生的子任务**
        （请求期间 `create_task` 起的后台任务会继承这份上下文继续跑）。

        JWT 请求与匿名请求的 `api_key_id` 都是 `None` → 落库成空串（② P1）。

        ⚠️ 调用时机：本方法在三个鉴权分支里**都在 `scope` 写完之后**被调用
        （JWT 分支 :214 写 `username` → :221 调本方法），所以这里读得到调用者。
        """
        tenant_id = request.scope.get("tenant_id", "default")
        set_tenant_context(tenant_id)
        set_api_key_context(request.scope.get("api_key_id"))
        set_cost_user(request.scope.get("username"))
        try:
            return await call_next(request)
        finally:
            set_tenant_context(None)
            set_api_key_context(None)
            set_cost_user(None)

    async def _dispatch_apikey(self, request: Request, call_next: Callable, token: str):
        """API Key 鉴权分支。返回 None 以外的都是 Response。

        检查顺序（先便宜的先做，且**先把拒绝理由收窄到不泄露信息**）：
        存在 → 未吊销 → 未过期 → 绑定用户仍在 → 该用户确实可达 key 上的租户。

        🔴 与 JWT 分支的三点不同，都是有意的：
        1. **不校验 `token_version`** —— 改密码不连坐吊销 key（D6）。
        2. **不下发 `X-Refresh-Token` / 不种 cookie** —— key 不过期就没有续期一说，
           而给机器调用方种会话 cookie 只会让凭据面变模糊。
        3. **`tenant_id` 取自 key 行，不取 `user.tenant_id`** —— key 签发时钉死在
           某个租户上；用户后来切了默认租户，不代表这把 key 跟着换空间。
        """
        store = get_api_key_store()
        key_hash = hashlib.sha256(token.encode()).hexdigest()
        key = store.get_by_hash(key_hash)
        if key is None:
            return JSONResponse(status_code=401, content={"detail": "Invalid API key"})
        if key["revoked_at"] is not None:
            return JSONResponse(status_code=401, content={"detail": "API key has been revoked"})
        if key["expires_at"] is not None and key["expires_at"] < datetime.now():
            return JSONResponse(status_code=401, content={"detail": "API key has expired"})

        # 绑定用户必须真实存在 —— 删用户即等于吊销其全部 key。
        user = _get_cached_user_store().get(key["username"])
        if user is None:
            return JSONResponse(status_code=401, content={"detail": "User no longer exists"})

        # key 上的租户必须在用户**成员关系**里（防手改库把 key 指向别的租户）；
        # 角色也取该空间的成员角色 —— 同一用户多空间角色不同。
        store_user = _get_cached_user_store()
        member_role = store_user.role_for(key["username"], key["tenant_id"])
        if member_role is None:
            logger.warning(
                "🔑 API key 租户越界被拒: key=%s user=%s tenant=%s",
                key["id"], key["username"], key["tenant_id"],
            )
            return JSONResponse(status_code=401, content={"detail": "API key tenant mismatch"})

        # 写入和 JWT 分支同名的键 ⇒ 下游（审计上下文、require_module、各端点）无感。
        request.scope["tenant_id"] = key["tenant_id"]
        request.scope["username"] = key["username"]
        request.scope["role"] = member_role        # 活值：改成员角色即时生效
        request.scope["api_key_id"] = key["id"]
        request.scope["api_key_name"] = key["name"]
        # 作用域（批 1-4）：NULL/[] = 不限制（历史 key 全是 NULL ⇒ 升级零影响）。
        # 🔴 收窄过的 key 只能进映射表里登记过的路径，未映射 = 拒。
        request.scope["api_key_scopes"] = key.get("scopes") or []
        _denied = check_request_scope(request)
        if _denied:
            logger.warning("🔑 API key 作用域不足: key=%s path=%s",
                           key["id"], request.url.path)
            return JSONResponse(status_code=403, content={"detail": _denied})

        # 用量时间戳节流写入（不阻塞鉴权；失败也不影响放行）。
        last = key["last_used_at"]
        if last is None or (datetime.now() - last) > TOUCH_INTERVAL:
            store.touch(key["id"])

        return await self._dispatch_with_tenant(request, call_next)

    async def dispatch(self, request: Request, call_next: Callable):
        path = request.url.path

        # 公开路径放行
        if _is_public(path):
            return await self._dispatch_with_tenant(request, call_next)

        if request.method == "OPTIONS":
            return await self._dispatch_with_tenant(request, call_next)

        # 分享链接匿名可读：sid 即访问凭证（uuid hex，不可猜），分享列表与管理仍需登录
        if request.method == "GET" and path.startswith("/api/v1/shares/") and not path.endswith("/list"):
            return await self._dispatch_with_tenant(request, call_next)

        # 🆕 2026-11-07 文件分享：同一条口径。⛔ 只放 GET，且只放 `{sid}` 两条读路径
        # （`/file-shares` 本身是登录后的「查这份文件有没有链接」，不在这里放）。
        if request.method == "GET" and path.startswith("/api/v1/file-shares/"):
            return await self._dispatch_with_tenant(request, call_next)

        # 扩展名豁免仅对非 API 路径生效。所有业务数据接口都在 /api/v1 前缀下，
        # FastAPI 路径参数天然匹配带点号段（如 /api/v1/docs/{doc_id}），此前攻击者
        # 给任意 API 路径加 .json/.html 等后缀即可绕过 JWT 校验读取租户数据。
        # 静态资源路径已由上方 _PUBLIC_PREFIXES 覆盖，此处仅作兜底。
        if not path.startswith("/api/") and any(
            path.endswith(ext) for ext in (".js", ".css", ".html", ".png", ".ico", ".svg", ".json", ".mp4", ".woff2", ".woff", ".ttf", ".map")
        ):
            return await self._dispatch_with_tenant(request, call_next)

        # 测试环境旁路：需同时满足 jwt_secret="test-bypass" + test_auth_bypass="1"
        # test_auth_bypass 默认为空，仅测试代码通过 monkeypatch 显式启用
        from ..config import settings
        if settings.jwt_secret == "test-bypass" and settings.test_auth_bypass == "1":
            request.scope["tenant_id"] = "default"
            request.scope["username"] = "test"
            request.scope["role"] = "admin"
            return await self._dispatch_with_tenant(request, call_next)

        # 验证 JWT：header Bearer → httpOnly cookie（B3）。query ?token= 兜底已移除——
        # 会话凭据一律不进 URL（防 Referer/日志泄漏）；SSE EventSource 同源自动带 cookie，
        # 已不再需要 URL 传 token。cookie 关闭时 extract_token 只剩 header 通道（兼容旧部署/自动化）。
        token = extract_token(request)
        # API Key 也认 `X-API-Key` 头（对外集成的惯例写法；`/openapi.json` 里登记的
        # 就是它）。🔴 **只接受 `oct_` 前缀**：否则随手一个写错的头会被当成 JWT
        # 去解析，把「凭据放错位置」变成一句含糊的 401 invalid token。
        if not token:
            _hk = request.headers.get("X-API-Key", "")
            token = _hk if _hk.startswith(API_KEY_PREFIX) else ""
        if not token:
            return JSONResponse(status_code=401, content={"detail": "Missing authentication token"})

        # API Key 分流：必须在 verify_token 之前。JWT 是 `eyJ...`，两者前缀不相交。
        #  🔴 这里的顺序也是安全性的一部分：`oct_` 开头的串交给 JWT 解析只会得到
        #  「invalid」，永远不会被当成有效 token，反之亦然。
        if token.startswith(API_KEY_PREFIX):
            return await self._dispatch_apikey(request, call_next, token)

        payload = verify_token(token)
        if not payload:
            return JSONResponse(status_code=401, content={"detail": "Invalid or expired token"})

        # 校验用户仍存在 + token_version：删除用户 / 修改密码后旧 token 立即失效
        user = _get_cached_user_store().get(payload.username)
        if user is None:
            return JSONResponse(status_code=401, content={"detail": "User no longer exists"})
        if payload.token_version != user.token_version:
            return JSONResponse(status_code=401, content={"detail": "Token revoked (password changed)"})

        # 存入 scope（跨中间件不会丢失）
        request.scope["tenant_id"] = payload.tenant_id
        request.scope["username"] = payload.username
        request.scope["role"] = payload.role

        # 滑动续期：剩余有效期低于阈值时签发新 token。
        #  header 自动化仍读 X-Refresh-Token（其持有的 body token 过期前主动续）；cookie 模式浏览器
        #  无法读 header → 同步写 httpOnly cookie（max_age 滚动）。活跃会话永不过期；仅在成功鉴权路径触发。
        new_token = maybe_reissue_token(payload)
        response = await self._dispatch_with_tenant(request, call_next)
        if new_token:
            response.headers["X-Refresh-Token"] = new_token
            set_session_cookie(response, new_token)
        return response

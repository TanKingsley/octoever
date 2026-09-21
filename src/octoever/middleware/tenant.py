"""
多租户中间件 —— JWT 验证 + tenant_id 注入。
替代原 APIKeyMiddleware，支持 Bearer Token (JWT) 鉴权。
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..auth.cookies import extract_token, set_session_cookie
from ..auth.jwt_handler import maybe_reissue_token, verify_token
from ..auth.user_store import UserStore
from ..utils.audit_log import set_tenant_context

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
    "/share/",  # 分享页面静态壳匿名可访问；数据由 /api/v1/shares/{sid} 匿名接口单独提供
    "/favicon.ico",
)
# 完整路径匹配（避免 "/" 误匹配所有路径）
_PUBLIC_EXACT = {
    "/login", "/user", "/dashboard", "/", "/board", "/share", "/extraction", "/spaces",
    "/crawl",  # 爬虫采集板块（与 /extraction 同级，页面壳整页导航不带 Authorization）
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
        """在请求处理期间注入当前租户 contextvar（供审计记录使用），结束后重置。"""
        tenant_id = request.scope.get("tenant_id", "default")
        set_tenant_context(tenant_id)
        try:
            return await call_next(request)
        finally:
            set_tenant_context(None)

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
        if not token:
            return JSONResponse(status_code=401, content={"detail": "Missing authentication token"})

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

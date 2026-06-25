"""
多租户中间件 —— JWT 验证 + tenant_id 注入。
替代原 APIKeyMiddleware，支持 Bearer Token (JWT) 鉴权。
"""

from __future__ import annotations

import logging
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..auth.jwt_handler import verify_token

logger = logging.getLogger(__name__)

# 公开路径（不需鉴权）
_PUBLIC = (
    "/api/v1/auth/",      # 登录/注册
    "/api/v1/health",      # 健康检查
    "/docs", "/openapi.json", "/redoc",
    "/static", "/js", "/css",
    "/login", "/dashboard", "/",
    "/favicon.ico", "/metrics",
)


class TenantMiddleware(BaseHTTPMiddleware):
    """JWT 验证 + 租户上下文注入。

    验证通过后在 request.state 注入：
    - tenant_id: 租户标识
    - username: 用户名
    - role: 角色 (admin/user)

    公开路径和 OPTIONS 请求直接放行。
    """

    async def dispatch(self, request: Request, call_next: Callable):
        path = request.url.path

        # 公开路径放行
        if any(path.startswith(p) for p in _PUBLIC):
            return await call_next(request)

        if request.method == "OPTIONS":
            return await call_next(request)

        if any(path.endswith(ext) for ext in (".js", ".css", ".html", ".png", ".ico", ".svg", ".json")):
            return await call_next(request)

        # 测试环境旁路
        from ..config import settings
        if settings.jwt_secret == "test-bypass":
            request.scope["tenant_id"] = "default"
            request.scope["username"] = "test"
            request.scope["role"] = "admin"
            return await call_next(request)

        # 验证 JWT
        auth = request.headers.get("Authorization", "")
        token = auth.replace("Bearer ", "") if auth.startswith("Bearer ") else ""
        if not token:
            return JSONResponse(status_code=401, content={"detail": "Missing authentication token"})

        payload = verify_token(token)
        if not payload:
            return JSONResponse(status_code=401, content={"detail": "Invalid or expired token"})

        # 存入 scope（跨中间件不会丢失）
        request.scope["tenant_id"] = payload.tenant_id
        request.scope["username"] = payload.username
        request.scope["role"] = payload.role
        return await call_next(request)

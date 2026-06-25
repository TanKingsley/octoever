"""
API Key 鉴权中间件 —— Bearer Token 验证。
"""

from __future__ import annotations

import logging
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..config import settings

logger = logging.getLogger(__name__)

# 不需要鉴权的路径前缀
_PUBLIC_PATHS = (
    "/api/v1/health",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/static",
    "/favicon.ico",
)


class APIKeyMiddleware(BaseHTTPMiddleware):
    """Bearer Token 鉴权中间件。

    在 settings.api_key 为空时自动放行所有请求。
    请求头: Authorization: Bearer <token>
    """

    def __init__(self, app, api_key: str | None = None):
        super().__init__(app)
        self._api_key = api_key if api_key is not None else settings.api_key

    async def dispatch(self, request: Request, call_next: Callable):
        # 未配置 API key → 放行
        if not self._api_key:
            return await call_next(request)

        # 公开路径 → 放行
        path = request.url.path
        if any(path.startswith(p) for p in _PUBLIC_PATHS):
            return await call_next(request)

        # OPTIONS 预检 → 放行
        if request.method == "OPTIONS":
            return await call_next(request)

        # 验证 Bearer token
        auth_header = request.headers.get("Authorization", "")
        token = ""
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]

        if token != self._api_key:
            logger.warning(f"鉴权失败: {request.method} {path} (IP: {request.client.host if request.client else 'unknown'})")
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid or missing API key. Use Authorization: Bearer <token>"},
            )

        return await call_next(request)

"""
速率限制中间件 —— 基于滑动窗口的每 IP 限流。
"""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..config import settings

logger = logging.getLogger(__name__)

# 不限制速率的路径前缀
_UNLIMITED_PATHS = (
    "/api/v1/health",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/static",
    "/favicon.ico",
)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """基于滑动窗口的 IP 速率限制。

    每个 IP 独立计数，每分钟窗口过期自动清理。
    """

    def __init__(self, app, max_per_minute: int | None = None):
        super().__init__(app)
        self._max_per_minute = max_per_minute if max_per_minute is not None else settings.rate_limit_per_minute
        self._hits: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()
        self._last_cleanup = time.monotonic()

    async def dispatch(self, request: Request, call_next: Callable):
        # 未启用限流 → 放行
        if self._max_per_minute <= 0:
            return await call_next(request)

        # 不限流路径
        path = request.url.path
        if any(path.startswith(p) for p in _UNLIMITED_PATHS):
            return await call_next(request)

        # 获取客户端 IP：优先用直连 IP，仅当请求来自本机 Nginx 时才采信 X-Forwarded-For
        remote_ip = request.client.host if request.client else "unknown"
        client_ip = remote_ip
        if remote_ip == "127.0.0.1":
            forwarded = request.headers.get("X-Forwarded-For", "")
            if forwarded:
                client_ip = forwarded.split(",")[0].strip()

        now = time.monotonic()
        window_start = now - 60.0  # 1 分钟滑动窗口

        with self._lock:
            # 定期清理过期记录（每 60 秒一次）
            if now - self._last_cleanup > 60:
                for ip in list(self._hits.keys()):
                    self._hits[ip] = [t for t in self._hits[ip] if t > window_start]
                    if not self._hits[ip]:
                        del self._hits[ip]
                self._last_cleanup = now

            # 清理当前 IP 的过期记录
            self._hits[client_ip] = [t for t in self._hits.get(client_ip, []) if t > window_start]

            # 检查速率
            if len(self._hits[client_ip]) >= self._max_per_minute:
                retry_after = int(60 - (now - self._hits[client_ip][0]))
                logger.warning(f"速率限制触发: IP={client_ip}, {len(self._hits[client_ip])}/{self._max_per_minute}")
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": f"Rate limit exceeded. Try again in {retry_after}s.",
                        "retry_after": retry_after,
                    },
                    headers={"Retry-After": str(retry_after)},
                )

            # 记录本次请求
            self._hits[client_ip].append(now)

        response = await call_next(request)
        return response

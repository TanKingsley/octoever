"""
速率限制中间件 —— 基于滑动窗口的每 IP 限流。
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..config import settings

logger = logging.getLogger(__name__)

# 不限制速率的路径前缀
_UNLIMITED_PATHS = (
    "/api/v1/health",
    "/docs", "/api/docs",
    "/openapi.json",
    "/redoc",
    "/static",
    "/favicon.ico",
)

# 可信反向代理 IP：仅当直连对端是这些 IP 时才采信 X-Forwarded-For 的客户端地址。
# 默认只信任本机回环，避免直连暴露时客户端伪造 XFF 绕过限流。
_TRUSTED_PROXIES = {"127.0.0.1", "::1", "testclient"}
for _p in settings.rate_limit_trusted_proxies.split(","):
    _p = _p.strip()
    if _p:
        _TRUSTED_PROXIES.add(_p)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """基于滑动窗口的 IP 速率限制。

    每个 IP 独立计数，每分钟窗口过期自动清理。
    使用 OrderedDict + LRU 淘汰，防止恶意 IP 伪造导致内存泄漏。
    """

    # 最多追踪的 IP 数量（超出则淘汰最久未访问的）
    _MAX_IPS = 10000

    def __init__(self, app, max_per_minute: int | None = None):
        super().__init__(app)
        self._max_per_minute = max_per_minute if max_per_minute is not None else settings.rate_limit_per_minute
        self._hits: OrderedDict[str, list[float]] = OrderedDict()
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

        # 获取客户端 IP：仅当直连对端是可信代理时才采信 X-Forwarded-For
        remote_ip = request.client.host if request.client else "unknown"
        client_ip = remote_ip
        if remote_ip in _TRUSTED_PROXIES:
            forwarded = request.headers.get("X-Forwarded-For", "")
            if forwarded:
                # 取最右侧第一个非可信代理 IP（XFF 由近到远追加，可被中间代理伪造左侧项）
                for _ip in reversed([x.strip() for x in forwarded.split(",")]):
                    if _ip and _ip not in _TRUSTED_PROXIES:
                        client_ip = _ip
                        break
                else:
                    client_ip = forwarded.split(",")[0].strip()

        # 本地回环、测试客户端不限流
        if client_ip in ("127.0.0.1", "::1", "localhost", "testclient"):
            return await call_next(request)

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
            if client_ip in self._hits:
                self._hits[client_ip] = [t for t in self._hits[client_ip] if t > window_start]
                if not self._hits[client_ip]:
                    del self._hits[client_ip]

            # 检查速率
            if client_ip in self._hits and len(self._hits[client_ip]) >= self._max_per_minute:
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
            if client_ip not in self._hits:
                self._hits[client_ip] = []
            self._hits[client_ip].append(now)
            # 标记为最近访问（LRU）
            self._hits.move_to_end(client_ip)

            # LRU 淘汰：超过上限删除最久未访问的 IP
            while len(self._hits) > self._MAX_IPS:
                evicted_ip, _ = self._hits.popitem(last=False)
                logger.warning(f"限流器 LRU 淘汰: IP={evicted_ip}, total_ips={len(self._hits)}")

        response = await call_next(request)
        return response

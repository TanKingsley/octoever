"""
速率限制中间件 —— 基于滑动窗口的限流，**两个维度、两层**。

| 类 | 维度 | 注册位置 | 作用 |
|---|---|---|---|
| `RateLimitMiddleware` | 客户端 IP | 外层（`TenantMiddleware` **之外**） | 兜底：防未认证洪水 |
| `KeyRateLimitMiddleware` | API Key | 内层（`TenantMiddleware` **之内**） | 归因：每个集成方独立配额 |

🔴 **两者是「两层」而不是「一个挪位」**。`add_middleware` 是前插（后注册的在外层），
所以内层的那个要**先注册**。详见 `KeyRateLimitMiddleware` 的 docstring。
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

# 不限制速率的路径前缀（两层共用）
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

# 本地回环、测试客户端的对端 IP —— 两层一律豁免（理由各自见其 dispatch 注释）。
_LOOPBACK_EXEMPT = ("127.0.0.1", "::1", "localhost", "testclient")


def _peer_ip(request: Request) -> str:
    """直连对端的 IP（**不解析 X-Forwarded-For**）。

    key 层用它判回环豁免：外部客户端不可能以 `127.0.0.1` 为对端，所以这里不需要
    IP 层那套「仅在可信代理后才采信 XFF」的防伪造逻辑 —— 少一层可被伪造的输入。
    """
    return request.client.host if request.client else ""


def _rate_limited_response(retry_after: int, label: str = "") -> JSONResponse:
    """429 响应。`label` 为空时与② P1 之前的文案**逐字相同**（IP 层不改文案）。"""
    where = f" ({label})" if label else ""
    return JSONResponse(
        status_code=429,
        content={
            "detail": f"Rate limit exceeded{where}. Try again in {retry_after}s.",
            "retry_after": retry_after,
        },
        headers={"Retry-After": str(retry_after)},
    )


class _SlidingWindow:
    """固定 60 秒滑动窗口计数器 —— **IP 层与 key 层共用同一份实现**。

    从 `RateLimitMiddleware` 原样抽出来：两层的计数语义必须一致，各写一份迟早走散
    （走散的形态是「key 层的窗口边界和 IP 层差几秒」，只有压力测试才看得出来）。

    用 `OrderedDict` + LRU 淘汰，防止恶意 key/IP 伪造导致内存泄漏。
    """

    #: 最多追踪的桶数量（超出则淘汰最久未访问的）
    _MAX_KEYS = 10000

    def __init__(self, max_per_minute: int, label: str) -> None:
        self.max_per_minute = max_per_minute
        self.label = label
        self._hits: OrderedDict[str, list[float]] = OrderedDict()
        self._lock = threading.Lock()
        self._last_cleanup = time.monotonic()

    def check_and_record(self, key: str, now: float) -> int | None:
        """记一次并判是否超限。

        返回剩余等待秒数表示**已超限**（调用方应回 429），返回 `None` 表示放行。
        """
        window_start = now - 60.0  # 1 分钟滑动窗口

        with self._lock:
            # 定期清理过期记录（每 60 秒一次）
            if now - self._last_cleanup > 60:
                for k in list(self._hits.keys()):
                    self._hits[k] = [t for t in self._hits[k] if t > window_start]
                    if not self._hits[k]:
                        del self._hits[k]
                self._last_cleanup = now

            # 清理当前桶的过期记录
            if key in self._hits:
                self._hits[key] = [t for t in self._hits[key] if t > window_start]
                if not self._hits[key]:
                    del self._hits[key]

            # 检查速率
            if key in self._hits and len(self._hits[key]) >= self.max_per_minute:
                retry_after = int(60 - (now - self._hits[key][0]))
                logger.warning(
                    f"速率限制触发: {self.label}={key}, "
                    f"{len(self._hits[key])}/{self.max_per_minute}"
                )
                return retry_after

            # 记录本次请求
            if key not in self._hits:
                self._hits[key] = []
            self._hits[key].append(now)
            # 标记为最近访问（LRU）
            self._hits.move_to_end(key)

            # LRU 淘汰：超过上限删除最久未访问的桶
            while len(self._hits) > self._MAX_KEYS:
                evicted, _ = self._hits.popitem(last=False)
                logger.warning(
                    f"限流器 LRU 淘汰: {self.label}={evicted}, total={len(self._hits)}"
                )

        return None


class RateLimitMiddleware(BaseHTTPMiddleware):
    """基于滑动窗口的 **IP** 速率限制（最外层，兜底防未认证洪水）。

    每个 IP 独立计数，每分钟窗口过期自动清理。
    """

    def __init__(self, app, max_per_minute: int | None = None):
        super().__init__(app)
        self._max_per_minute = max_per_minute if max_per_minute is not None else settings.rate_limit_per_minute
        self._window = _SlidingWindow(self._max_per_minute, "IP")

    async def dispatch(self, request: Request, call_next: Callable):
        # 未启用限流 → 放行
        if self._max_per_minute <= 0:
            return await call_next(request)

        # 不限流路径
        path = request.url.path
        if any(path.startswith(p) for p in _UNLIMITED_PATHS):
            return await call_next(request)

        # 获取客户端 IP：仅当直连对端是可信代理时才采信 X-Forwarded-For
        remote_ip = _peer_ip(request) or "unknown"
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
        if client_ip in _LOOPBACK_EXEMPT:
            return await call_next(request)

        retry_after = self._window.check_and_record(client_ip, time.monotonic())
        if retry_after is not None:
            return _rate_limited_response(retry_after)
        return await call_next(request)


class KeyRateLimitMiddleware(BaseHTTPMiddleware):
    """基于滑动窗口的 **API Key** 速率限制（② P1）。

    🔴 **必须注册在 `TenantMiddleware` 之前**（Starlette 后注册的在外层 ⇒ 执行在它**之后**）。
    本中间件读 `scope["api_key_id"]`，那个键由 `TenantMiddleware` 在解析 key 后写入
    （`middleware/tenant.py` 的 API Key 分支）。**注册顺序反了不会报错，只会永远读不到**
    ⇒ 这层静默失效，故有一条顺序结构测试钉死它。

    🔴 **为什么不是「把 IP 那层挪到 Tenant 内层」**：`TenantMiddleware` 对无 token 请求
    **直接 401 短路**（不调 `call_next`），内层限流器永远看不到那些请求 ⇒「防未认证洪水」
    那层就丢了。所以是**两层**：IP 层在外兜底，本层在内做归因。

    **存在意义**：MCP 网关把多个外部客户聚合成一个源 IP（客户机 → 网关 → 我们），
    只有 IP 维度时所有客户共享同一个配额，**一个客户打满则全体遭殃**。按 key 分桶后
    各集成方互不影响。

    ⚠️ **已知残留**：JWT 客户端不写 `api_key_id`，因此仍只受 IP 层管 —— 同一网关后
    走 JWT 的客户依旧共享 IP 桶。这是 P1 范围内可接受的边界，不是 bug。
    """

    def __init__(self, app, max_per_minute: int | None = None, label: str = "API Key"):
        super().__init__(app)
        self._max_per_minute = (
            max_per_minute if max_per_minute is not None else settings.rate_limit_per_key_per_minute
        )
        self._label = label
        self._window = _SlidingWindow(self._max_per_minute, label)

    async def dispatch(self, request: Request, call_next: Callable):
        if self._max_per_minute <= 0:
            return await call_next(request)

        path = request.url.path
        if any(path.startswith(p) for p in _UNLIMITED_PATHS):
            return await call_next(request)

        api_key_id = request.scope.get("api_key_id")
        if not api_key_id:
            # 没有归因主体 ⇒ 不归这层管，交给外层的 IP 层。
            #
            # 🔴 这里同时覆盖了**公开路径**，而那是**有意的安全边界、不是遗漏**：
            # `TenantMiddleware` 对公开路径根本不解析 token（_is_public 分支直接放行），
            # 所以那些请求里的 `oct_...` 是**未经校验的字符串**。若拿它分桶，任何匿名者
            # 都能随手填一个假 key id 去**占别人的桶**（投毒面）。代价是：持有 key 的
            # 客户端在公开路径上的上限 = 匿名者的上限（IP 层），它没得到任何特权。
            return await call_next(request)

        # 回环 / 测试客户端豁免，与 IP 层同一份判断。
        #
        # 必要性：一次 MCP 工具调用 = 外部 `/mcp` 请求 + 内部回环请求**两次 HTTP**，
        # 且回环带的是**同一个 key**（`mcp/client.py` 的 caller_token 原样透传）
        # ⇒ 不豁免的话一次逻辑调用计 2 次，「120/min」实际只有 60 次，配额口径对不上。
        # 归因本身不受影响：计数落在 `/mcp` 那一次，仍是该客户自己的桶。
        #
        # ⚠️ 前提是 `MCP_LOOPBACK_BASE_URL` 仍是回环地址（见 config.py 该键的注释）：
        # 若被配成容器桥接 IP 或域名，回环请求不再命中这里 ⇒ 又变回一次调用计 2 次。
        if _peer_ip(request) in _LOOPBACK_EXEMPT:
            return await call_next(request)

        retry_after = self._window.check_and_record(f"key:{api_key_id}", time.monotonic())
        if retry_after is not None:
            return _rate_limited_response(retry_after, self._label)
        return await call_next(request)

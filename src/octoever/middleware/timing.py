"""请求耗时中间件 —— 让「这个页面为什么慢」有据可查。

两件事，都不改响应体：

1. 每个响应加 `Server-Timing: app;dur=<毫秒>`。**同源请求**下浏览器
   `PerformanceResourceTiming.serverTiming` 能直接读到它，DevTools 的 Timing 面板也会显示
   ⇒ 「慢在服务端还是慢在传」一眼分开。
2. 超过 `SLOW_REQUEST_MS` 的 **`/api/`** 请求打一条 warning：
   `慢请求 GET /api/v1/stats/bigscreen 1832ms → 200`

🔴🔴 **必须是纯 ASGI，⛔ 不能用 `BaseHTTPMiddleware`**。本仓有 4 条
`text/event-stream`（问答流 / 通知流 / 任务链进度）——`BaseHTTPMiddleware` 会把响应体
包成一层异步迭代，SSE 的逐条推送会被它改成「攒着」或干脆卡住，而**测试里未必看得出来**
（TestClient 会一次性读完，恰好是 SSE 最不敏感的路径）。
纯 ASGI 只在 `http.response.start` 那一刻插一个头，body 一个字节都不碰。

⚠️ 量的是 **TTFB**（到 `http.response.start` 的时间），不是整条流的总时长：
SSE 连接可以活几分钟，按总时长算会把每一个流都记成「慢请求」。对普通接口 TTFB 就是总时长。

`SLOW_REQUEST_MS` 是模块常量而不是 `Settings` 字段：它只影响日志噪声，不影响任何功能，
不值得占一个界面上的旋钮（占一个就要进 `settings_registry` 的板块与 desc 闸门）。
"""

from __future__ import annotations

import logging
import time

from starlette.datastructures import MutableHeaders

logger = logging.getLogger(__name__)

#: 超过这个毫秒数的 `/api/` 请求记一条 warning。1000 = 人已经能感觉到卡。
SLOW_REQUEST_MS = 1000.0


class RequestTimingMiddleware:
    """纯 ASGI 中间件：加 `Server-Timing` 头 + 慢请求日志。"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":  # lifespan / websocket 原样放行
            await self.app(scope, receive, send)
            return

        t0 = time.perf_counter()
        applied = False

        async def _send(message):
            nonlocal applied
            if message["type"] == "http.response.start" and not applied:
                applied = True
                dur_ms = (time.perf_counter() - t0) * 1000.0
                # ⚠️ 一定用 append：别的中间件/端点可能已经写过 Server-Timing。
                MutableHeaders(scope=message).append(
                    "Server-Timing", f"app;dur={dur_ms:.1f}")
                path = scope.get("path", "")
                if dur_ms >= SLOW_REQUEST_MS and path.startswith("/api/"):
                    logger.warning(
                        "慢请求 %s %s %.0fms → %s",
                        scope.get("method", ""), path, dur_ms,
                        message.get("status", ""))
            await send(message)

        await self.app(scope, receive, _send)

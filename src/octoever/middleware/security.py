"""安全响应头中间件（B3）——CSP + nosniff + Referrer-Policy。

基线取值对全站零破坏的论证：
  - 脚本/样式全 self-hosted（/js /css /img /crawl-dist /extraction-dist /agent-dist，无 CDN）→ default/script/style 收 self 无损；
    智能调度页的 SSE 走 `fetch` + `ReadableStream` 而不是 `EventSource`（GET-only 塞不进请求体），
    仍是同源请求 → `connect-src 'self'` 覆盖，**不需要为它开任何新指令**；
  - 8 个经典 html + crawl-dist 含「内联启动脚本」，**门户** SPA 用 vue.global.prod.js（运行时含编译器，
    模板字符串运行时编译走 new Function）→ script-src 需 'unsafe-inline' + 'unsafe-eval'；
    换 runtime-only 预编译构建后可摘 'unsafe-eval'（见 crawl-production-cutover-checklist 演进项）。
    🔴 这里的 'unsafe-eval' **只**能靠预编译**门户**来摘：`static/js/app.js` 与 `docs-page.js`
    里有几十处字符串 `template:` 选项。三个 vite 前端（agent / crawl / extraction）走的是
    runtime-only 构建、**本来就不需要**它 —— 改它们**换不来**这条指令的收窄。
    （extraction 曾误挂 `vue/dist/vue.esm-bundler.js` 别名并自称需要运行时编译，2026-09-26 已删；
    它那条别名与**本条指令**无关，别再把它当成摘 'unsafe-eval' 的前置项。）
  - Vue scoped 样式注入 <style> → style-src 'unsafe-inline'；
  - 头像/图标 data: URL、图表快照 blob: URL → img/font/media 放行 data:/blob:；
  - frame-ancestors 'none' + X-Frame-Options DENY 双保险（页面禁被 iframe 嵌）。
不变量价值：硬拦外链脚本/外链 img/非 self 的 connect（XSS 注入的外链与数据外泄被 CSP 掐断）；
token 收敛 httpOnly cookie 后，即便 XSS 注入内联脚本也拿不到会话凭证。
"""

from __future__ import annotations

from collections.abc import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

# text/html 页（含 Vue SPA 壳）专属的完整 CSP；其余响应只加下面两个通用头。
_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "media-src 'self' data: blob:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """给每个响应补安全头：通用两条所有响应都有；CSP 仅落在 HTML 页面上。"""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        # 判 HTML 看 content-type 头而非 response.media_type：BaseHTTPMiddleware 的 call_next
        # 可能返回流式包装响应，media_type 属性会丢；头一定在（StreamingResponse 也保留响应头）。
        content_type = (response.headers.get("content-type") or "").split(";")[0].strip()
        if content_type == "text/html":
            response.headers.setdefault("Content-Security-Policy", _CSP)
            response.headers.setdefault("X-Frame-Options", "DENY")
        return response

"""B3 安全响应头回归 —— SecurityHeadersMiddleware 独立验证。

- 所有响应带 X-Content-Type-Options: nosniff + Referrer-Policy；
- 仅 text/html 响应追加 CSP + X-Frame-Options（含 object-src 'none' / frame-ancestors 'none'）。
独立小 app 挂中间件即可，无需整站（与 test_middleware.py 的隔离风格一致）。
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.testclient import TestClient

from octoever.middleware.security import SecurityHeadersMiddleware


def _build_app() -> TestClient:
    app = FastAPI()

    @app.get("/html")
    async def html():
        return HTMLResponse("<!DOCTYPE html><html><head></head><body>ok</body></html>")

    @app.get("/json")
    async def json():
        return JSONResponse({"ok": True})

    @app.get("/plain")
    async def plain():
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse("hello")

    app.add_middleware(SecurityHeadersMiddleware)
    return TestClient(app)


class TestSecurityHeaders:
    def test_common_headers_on_all_responses(self):
        """nosniff + referrer-policy 在所有响应（JSON/HTML/纯文本）上都存在。"""
        client = _build_app()
        for path in ("/json", "/html", "/plain"):
            resp = client.get(path)
            assert resp.status_code == 200
            assert resp.headers.get("x-content-type-options") == "nosniff"
            assert resp.headers.get("referrer-policy") == "strict-origin-when-cross-origin"

    def test_no_csp_on_non_html(self):
        """非 HTML（JSON/纯文本）响应不带 CSP / X-Frame-Options。"""
        client = _build_app()
        for path in ("/json", "/plain"):
            resp = client.get(path)
            assert "content-security-policy" not in resp.headers
            assert "x-frame-options" not in resp.headers

    def test_html_response_carries_full_csp(self):
        """HTML 响应带 CSP：含 object-src 'none' / frame-ancestors 'none' / default-src 'self'。"""
        client = _build_app()
        resp = client.get("/html")
        assert resp.status_code == 200
        csp = resp.headers.get("content-security-policy", "")
        assert "default-src 'self'" in csp
        assert "script-src 'self'" in csp
        assert "object-src 'none'" in csp
        assert "frame-ancestors 'none'" in csp
        assert "base-uri 'self'" in csp
        assert resp.headers.get("x-frame-options") == "DENY"

    def test_csp_blocks_external_script_sources(self):
        """CSP 收紧证据：不出现 http:// 或 https:// 外链脚本放行（'self' 之外无裸外源）。"""
        client = _build_app()
        csp = client.get("/html").headers.get("content-security-policy", "")
        # script-src 段只允许 self / inline / eval —— 外链域必须显式列出，当前基线没有
        assert "https://" not in csp
        assert "http://" not in csp

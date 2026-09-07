"""B3 会话 httpOnly cookie 回归 —— cookie 通道 / header 兼容 / ?token= 移除 / logout。

设计约束（拍板）：
  - 仅 token 收敛进 httpOnly cookie，登录响应 body 仍回 token（自动化/脚本/旧测试不走 cookie 通道）；
  - TenantMiddleware 保留 Authorization: Bearer header 优先；?token= query 兜底已整体移除。
本文件用真实 app + 真实 UserStore（meta DB 由 conftest 隔离清空），逐用例 monkeypatch jwt_secret。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

_PW = "CookieP@ss123"
_SECRET = "cookie-test-secret"


@pytest.fixture
def auth_env(monkeypatch):
    """隔离 jwt_secret + 预置真实用户（meta DB 每用例已被 conftest 清空）。"""
    import octoever.config as _cfg
    monkeypatch.setattr(_cfg.settings, "jwt_secret", _SECRET)
    monkeypatch.setattr(_cfg.settings, "test_auth_bypass", "")
    from octoever.auth.user_store import UserStore
    UserStore().create("alice", _PW, "default", role="admin")
    return _cfg.settings


@pytest.fixture
def app_client(auth_env):
    """无 header 的裸 TestClient（cookie 由 httpx 客户端自动保存/回传）。"""
    from octoever.main import app
    return TestClient(app)


def _login_ok(client: TestClient) -> str:
    """登录并断言成功，返回 body token（供 header 复用）。"""
    resp = client.post("/api/v1/auth/login", json={"username": "alice", "password": _PW})
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("token"), "登录响应应仍带 token（header 自动化兼容保真）"
    return body["token"]


class TestLoginCookie:
    def test_login_sets_http_only_cookie(self, app_client):
        resp = app_client.post("/api/v1/auth/login", json={"username": "alice", "password": _PW})
        assert resp.status_code == 200
        sc = resp.headers.get("set-cookie", "").lower()
        assert "octoever_session" in sc
        assert "httponly" in sc
        assert "samesite=lax" in sc
        assert "max-age=" in sc
        # body 仍回 token（header 通道客户端照旧可用）
        assert resp.json()["token"]

    def test_cookie_channel_authenticates_protected_endpoint(self, app_client):
        """仅凭 cookie（无 Authorization header）访问受保护端点应 200。"""
        _login_ok(app_client)  # 登录后 httpx 客户端自动保存 cookie
        resp = app_client.get("/api/v1/auth/profile")
        assert resp.status_code == 200
        assert resp.json()["username"] == "alice"

    def test_header_channel_independent_of_cookie(self, app_client):
        """header 兼容保真：全新无 cookie 客户端仅带 Authorization header 也应 200。"""
        body_token = _login_ok(app_client)
        from octoever.main import app
        anon = TestClient(app)
        r = anon.get("/api/v1/auth/profile", headers={"Authorization": "Bearer " + body_token})
        assert r.status_code == 200
        assert r.json()["username"] == "alice"

    def test_query_token_fallback_removed(self, app_client):
        """?token= 兜底已移除：无 header 无 cookie、仅 URL 带 token → 401。"""
        body_token = _login_ok(app_client)
        from octoever.main import app
        anon = TestClient(app)  # 不带 cookie
        resp = anon.get("/api/v1/auth/profile", params={"token": body_token})
        assert resp.status_code == 401

    def test_logout_clears_cookie(self, app_client):
        """POST /auth/logout 后 cookie 被服务端清空 → 再次访问 401。"""
        _login_ok(app_client)
        out = app_client.post("/api/v1/auth/logout")
        assert out.status_code == 200
        sc = out.headers.get("set-cookie", "").lower()
        assert "max-age=0" in sc
        resp = app_client.get("/api/v1/auth/profile")
        assert resp.status_code == 401

    def test_logout_requires_auth(self):
        """未登录调 logout 应 401（httpOnly cookie 前端清不了，登出须走已鉴权端点）。"""
        from octoever.main import app
        anon = TestClient(app)
        resp = anon.post("/api/v1/auth/logout")
        assert resp.status_code == 401

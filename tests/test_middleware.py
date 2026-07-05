"""
中间件测试 —— API Key 鉴权 + 速率限制。
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from octoever.middleware.auth import APIKeyMiddleware
from octoever.middleware.rate_limit import RateLimitMiddleware


class TestAPIKeyMiddleware:
    """测试 API Key 鉴权中间件。"""

    @pytest.fixture
    def client_with_auth(self):
        app = FastAPI()

        @app.get("/api/v1/health")
        async def health():
            return {"status": "ok"}

        @app.get("/api/v1/protected")
        async def protected():
            return {"data": "secret"}

        @app.post("/api/v1/protected")
        async def protected_post():
            return {"data": "created"}

        app.add_middleware(APIKeyMiddleware, api_key="test-key-123")
        return TestClient(app)

    @pytest.fixture
    def client_no_auth(self):
        app = FastAPI()

        @app.get("/protected")
        async def protected():
            return {"data": "secret"}

        app.add_middleware(APIKeyMiddleware, api_key="")
        return TestClient(app)

    def test_health_bypasses_auth(self, client_with_auth):
        resp = client_with_auth.get("/api/v1/health")
        assert resp.status_code == 200

    def test_no_key_rejected(self, client_with_auth):
        resp = client_with_auth.get("/api/v1/protected")
        assert resp.status_code == 401

    def test_invalid_key_rejected(self, client_with_auth):
        resp = client_with_auth.get(
            "/api/v1/protected",
            headers={"Authorization": "Bearer wrong-key"},
        )
        assert resp.status_code == 401

    def test_valid_key_accepted(self, client_with_auth):
        resp = client_with_auth.get(
            "/api/v1/protected",
            headers={"Authorization": "Bearer test-key-123"},
        )
        assert resp.status_code == 200
        assert resp.json() == {"data": "secret"}

    def test_valid_key_post(self, client_with_auth):
        resp = client_with_auth.post(
            "/api/v1/protected",
            headers={"Authorization": "Bearer test-key-123"},
        )
        assert resp.status_code == 200

    def test_empty_api_key_disables_auth(self, client_no_auth):
        resp = client_no_auth.get("/protected")
        assert resp.status_code == 200

    def test_docs_bypasses_auth(self, client_with_auth):
        resp = client_with_auth.get("/docs")
        assert resp.status_code == 200


class TestRateLimitMiddleware:
    """测试速率限制中间件。"""

    def test_rate_limit_enforced(self):
        """快速连续请求应触发 429。"""
        app = FastAPI()

        @app.get("/protected")
        async def protected():
            return {"data": "ok"}

        app.add_middleware(RateLimitMiddleware, max_per_minute=3)
        client = TestClient(app)

        # 前 3 个请求应该通过
        for _ in range(3):
            resp = client.get("/protected")
            assert resp.status_code == 200

        # 第 4 个应被限流
        resp = client.get("/protected")
        assert resp.status_code == 429
        data = resp.json()
        assert "retry_after" in data

    def test_rate_limit_disabled(self):
        """max_per_minute=0 应禁用限流。"""
        app = FastAPI()

        @app.get("/protected")
        async def protected():
            return {"data": "ok"}

        app.add_middleware(RateLimitMiddleware, max_per_minute=0)
        client = TestClient(app)

        for _ in range(10):
            resp = client.get("/protected")
            assert resp.status_code == 200

    def test_health_bypasses_rate_limit(self):
        """health 端不应受限流影响。"""
        app = FastAPI()

        @app.get("/api/v1/health")
        async def health():
            return {"status": "ok"}

        app.add_middleware(RateLimitMiddleware, max_per_minute=1)
        client = TestClient(app)

        for _ in range(5):
            resp = client.get("/api/v1/health")
            assert resp.status_code == 200

    def test_different_ips_independent(self):
        """不同 IP 的限流应独立计数。"""
        app = FastAPI()

        @app.get("/protected")
        async def protected():
            return {"data": "ok"}

        app.add_middleware(RateLimitMiddleware, max_per_minute=1)
        client = TestClient(app)

        # IP A 第一个请求通过
        resp = client.get("/protected", headers={"X-Forwarded-For": "10.0.0.1"})
        assert resp.status_code == 200

        # IP A 第二个被限流
        resp = client.get("/protected", headers={"X-Forwarded-For": "10.0.0.1"})
        assert resp.status_code == 429

        # IP B 第一个通过
        resp = client.get("/protected", headers={"X-Forwarded-For": "10.0.0.2"})
        assert resp.status_code == 200


class TestCombinedMiddleware:
    """测试鉴权 + 限流组合。"""

    def test_auth_before_rate_limit(self):
        """未授权请求应在限流检查前被拒绝（返回 401 而非 429）。

        FastAPI 中间件是反向执行：后注册的先运行。
        要让 Auth 先于 Rate Limit 运行，需先注册 Rate Limit，再注册 Auth。
        """
        app = FastAPI()

        @app.get("/api/v1/protected")
        async def protected():
            return {"data": "ok"}

        # 注册顺序：Rate Limit 先，Auth 后 → 执行顺序：Auth 先，Rate Limit 后
        app.add_middleware(RateLimitMiddleware, max_per_minute=1)
        app.add_middleware(APIKeyMiddleware, api_key="secret")
        client = TestClient(app)

        # 无 token：应返回 401 而不是 429
        for _ in range(5):
            resp = client.get("/api/v1/protected")
            assert resp.status_code == 401

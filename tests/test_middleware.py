"""
中间件测试 —— 租户鉴权（JWT + API Key）+ 速率限制。

注：旧的 `APIKeyMiddleware`（单一静态 key 的全局鉴权）已随 ② API Key 落地删除
（用户 2026-09-22 拍板）。它测的「静态共享 key」语义已被 `TenantMiddleware` 里
按行校验的 `oct_` key 取代，新闸门用例见 `tests/test_api_key_middleware.py`。
"""

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from octoever.middleware.rate_limit import RateLimitMiddleware
from octoever.middleware.tenant import TenantMiddleware


class TestRateLimitMiddleware:
    """测试速率限制中间件。"""

    def test_rate_limit_enforced(self):
        """快速连续请求应触发 429。"""
        app = FastAPI()

        @app.get("/protected")
        async def protected():
            return {"data": "ok"}

        app.add_middleware(RateLimitMiddleware, max_per_minute=3)
        # TestClient 默认 client IP 是 testclient（被中间件放行），需指定真实 IP 触发限流
        client = TestClient(app, client=("203.0.113.7", 50000))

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

    def test_xff_spoof_cannot_bypass_from_untrusted_peer(self):
        """直连对端非可信代理时，伪造 X-Forwarded-For 不能绕过限流。

        回归背景：uvicorn 曾以 forwarded_allow_ips="*" 信任任意 XFF 并改写
        request.client，攻击者发 X-Forwarded-For: 127.0.0.1 即可命中回环豁免
        使每 IP 限流完全失效。修复后限流只按真实对端 IP 计数。
        """
        app = FastAPI()

        @app.get("/protected")
        async def protected():
            return {"data": "ok"}

        app.add_middleware(RateLimitMiddleware, max_per_minute=2)
        # 真实对端 203.0.113.7 不在可信代理集内 → XFF 一律忽略
        client = TestClient(app, client=("203.0.113.7", 50000))

        # 三次请求换不同伪造 XFF（含回环），都应按同一真实 IP 计数
        assert client.get("/protected", headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 200
        assert client.get("/protected", headers={"X-Forwarded-For": "1.2.3.4"}).status_code == 200
        resp = client.get("/protected", headers={"X-Forwarded-For": "10.9.9.9"})
        assert resp.status_code == 429, "伪造 XFF 不应重置限流计数"


class TestTenantMiddlewareSecurity:
    """TenantMiddleware 安全回归测试 —— 扩展名鉴权绕过。

    回归背景：中间件曾对"任意路径以 .js/.json/.html 等结尾"放行，而 FastAPI
    路径参数天然匹配带点号段（如 /api/v1/docs/{doc_id}），导致攻击者给 API 路径
    加 .json 后缀即可绕过 JWT 校验读取租户数据。修复后扩展名豁免仅对非 /api/ 路径生效。
    """

    def _build_app(self):
        app = FastAPI()

        @app.get("/api/v1/docs/{doc_id}")
        async def get_doc(doc_id: str):
            return {"doc_id": doc_id, "content": "secret"}

        @app.get("/{path:path}")
        async def catch_all(path: str):
            return {"path": path}

        app.add_middleware(TenantMiddleware)
        return TestClient(app)

    @pytest.fixture
    def _sec(self, monkeypatch):
        """关闭测试旁路，使用固定 JWT 密钥。"""
        monkeypatch.setattr("octoever.config.settings.jwt_secret", "test-secret-mw")
        monkeypatch.setattr("octoever.config.settings.test_auth_bypass", "")

    def test_api_extension_path_requires_auth(self, _sec):
        """API 路径带 .json 后缀不再绕过 JWT（回归：此前返回 200）。"""
        client = self._build_app()
        assert client.get("/api/v1/docs/abc.json").status_code == 401

    def test_api_extension_path_html_requires_auth(self, _sec):
        """API 路径带 .html 等其它扩展名同样需要鉴权。"""
        client = self._build_app()
        assert client.get("/api/v1/docs/abc.html").status_code == 401

    def test_api_plain_path_requires_auth(self, _sec):
        """无扩展名的 API 路径仍需鉴权（不回归）。"""
        client = self._build_app()
        assert client.get("/api/v1/docs/abc").status_code == 401

    def test_valid_token_allows_extension_path(self, _sec):
        """携带有效 JWT 时，扩展名 API 路径正常放行（不过度拦截）。"""
        from octoever.auth.user_store import UserStore
        UserStore().create("alice", "Passw0rd!", "default", role="analyst")
        from octoever.auth.jwt_handler import create_token
        token = create_token("alice", "default", "analyst")
        client = self._build_app()
        resp = client.get("/api/v1/docs/abc.json", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        assert resp.json()["doc_id"] == "abc.json"

    def test_static_assets_still_public(self, _sec):
        """静态资源前缀与公开接口保持放行（不回归）。"""
        client = self._build_app()
        assert client.get("/js/app.js").status_code == 200
        assert client.get("/api/v1/health").status_code == 200

    def test_non_api_extension_path_still_exempt(self, _sec):
        """非 API 路径的扩展名豁免保持原行为（不影响既有静态资源兜底）。"""
        client = self._build_app()
        assert client.get("/foo/bar.html").status_code == 200

    def test_healthz_public_without_token(self, _sec):
        """根路径 /healthz 存活探针匿名可探（编排 liveness，不查 DB）。"""
        app = FastAPI()

        @app.get("/healthz")
        async def healthz():
            return {"status": "ok"}

        app.add_middleware(TenantMiddleware)
        client = TestClient(app)
        resp = client.get("/healthz")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}

    def test_healthz_public_with_token(self, _sec):
        """携带有效 JWT 时 /healthz 同样正常返回（不过度拦截）。"""
        from octoever.auth.user_store import UserStore
        UserStore().create("bob", "Passw0rd!", "default", role="analyst")
        from octoever.auth.jwt_handler import create_token
        token = create_token("bob", "default", "analyst")
        app = FastAPI()

        @app.get("/healthz")
        async def healthz():
            return {"status": "ok"}

        app.add_middleware(TenantMiddleware)
        client = TestClient(app)
        resp = client.get("/healthz", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}


class TestCostUserContextInjection:
    """🔴 成本记账的「算谁的」由**中间件**注入 —— 这一行是 13 个轻量角色的全部依据。

    背景（v0.114）：那 13 个角色（`precheck`/`context`/`dbprofile`/…）经
    `_get_light_llm(role)` 构造，`tenant_id` 停在构造期默认值 `"default"`、
    `username` 停在 `""`。逐个调用点 `set_context` 是改不过来的（几十处、漏改静默），
    所以归属统一走请求级 contextvar，而**唯一**的写入点就是这里。
    删掉那一行 ⇒ 账继续落 default 且无归属，且**没有任何东西会报错**。

    ⚠️ 只在**请求内**断言。`TestClient` 每次请求走独立 portal/线程 ⇒ 请求外读
    contextvar 得到的是测试自己的上下文，断言「有没有重置」是恒绿的假用例。
    """

    @pytest.fixture
    def _sec(self, monkeypatch):
        monkeypatch.setattr("octoever.config.settings.jwt_secret", "test-secret-cost")
        monkeypatch.setattr("octoever.config.settings.test_auth_bypass", "")

    def _client(self):
        from octoever.utils.audit_log import current_tenant
        from octoever.utils.cost_context import current_cost_user

        app = FastAPI()

        @app.get("/api/v1/whoami")
        async def whoami():
            # 端点与中间件同处一个上下文 ⇒ 中间件注入了这里就读得到
            return {"tenant": current_tenant(), "user": current_cost_user()}

        app.add_middleware(TenantMiddleware)
        return TestClient(app)

    def test_request_identity_is_injected(self, _sec):
        """请求里的空间 + 用户名 == JWT 里的那两个值（不是空串、不是 default）。"""
        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore
        UserStore().create("carol", "Passw0rd!", "t_acme", role="analyst")
        token = create_token("carol", "t_acme", "analyst")

        resp = self._client().get("/api/v1/whoami",
                                  headers={"Authorization": f"Bearer {token}"})

        assert resp.status_code == 200
        assert resp.json() == {"tenant": "t_acme", "user": "carol"}

    def test_api_key_identity_is_injected_too(self, _sec):
        """**机器调用方**（API Key / MCP）的账也要算到绑定用户名下。

        两条鉴权分支最后汇到同一个注入点，但 `scope["username"]` 是**各自**写的
        （JWT 分支 :227、API-Key 分支 :158）—— 少写一处，那一类请求的账就静默无归属。
        ⚠️ 本用例只在真 `jwt_secret` 下有意义：test-bypass 分支在 API-Key 分支
        **之上**，bypass 打开时任何 `oct_` key 都被绕过（见 test_api_key_middleware.py）。
        """
        from octoever.auth.api_key_store import get_api_key_store
        from octoever.auth.user_store import UserStore
        UserStore().create("machine", "Passw0rd!", "t_robot", role="analyst")
        _row, plaintext = get_api_key_store().generate(
            username="machine", tenant_id="t_robot", name="成本归属用例")

        resp = self._client().get("/api/v1/whoami",
                                  headers={"Authorization": f"Bearer {plaintext}"})

        assert resp.status_code == 200, resp.text
        assert resp.json() == {"tenant": "t_robot", "user": "machine"}


class TestSlidingTokenRefresh:
    """滑动续期：token 接近过期时，中间件随响应头 X-Refresh-Token 签发新 token，前端静默替换。

    回归背景：token 固定 24h 无续期，活跃使用中一旦跨过 exp 那一刻，下一次 /api 请求 401，
    前端全局 fetch 拦截 `localStorage.clear() + 跳 /login` → 表现为「运行中闪退登出」。"""

    def _build_app(self):
        app = FastAPI()

        @app.get("/api/v1/protected")
        async def protected():
            return {"ok": True}

        app.add_middleware(TenantMiddleware)
        return TestClient(app)

    @pytest.fixture
    def _sec(self, monkeypatch):
        """关闭测试旁路，使用固定 JWT 密钥 + 阈值 6h；创建可鉴权用户。"""
        monkeypatch.setattr("octoever.config.settings.jwt_secret", "test-secret-mw")
        monkeypatch.setattr("octoever.config.settings.test_auth_bypass", "")
        monkeypatch.setattr("octoever.config.settings.jwt_refresh_hours", 6)
        from octoever.auth.user_store import UserStore
        UserStore().create("alice", "Passw0rd!", "default", role="analyst")

    def _make_token(self, exp_offset_hours: float) -> str:
        """手工编码一个 exp 距今 offset 小时的 JWT（绕过 create_token 固定 24h）。"""
        import time

        import jwt as pyjwt

        from octoever.config import settings
        now = int(time.time())
        return pyjwt.encode(
            {"sub": "alice", "tenant": "default", "role": "analyst", "tv": 1,
             "iat": now - 3600, "exp": now + int(exp_offset_hours * 3600)},
            settings.jwt_secret, algorithm="HS256")

    def test_fresh_token_no_refresh(self, _sec):
        """token 剩余 12h（> 阈值 6h）→ 不签发新 token，响应头无 X-Refresh-Token。"""
        client = self._build_app()
        resp = client.get("/api/v1/protected",
                          headers={"Authorization": f"Bearer {self._make_token(12)}"})
        assert resp.status_code == 200
        assert "x-refresh-token" not in {k.lower() for k in resp.headers.keys()}

    def test_near_expiry_token_gets_refreshed(self, _sec):
        """token 剩余 1h（< 阈值 6h）→ 响应头带回新 token，claims 一致且 exp 续到 ~24h 后。"""
        import time

        import jwt as pyjwt

        from octoever.config import settings
        client = self._build_app()
        resp = client.get("/api/v1/protected",
                          headers={"Authorization": f"Bearer {self._make_token(1)}"})
        assert resp.status_code == 200
        new_token = resp.headers.get("X-Refresh-Token")
        assert new_token, "接近过期时应签发新 token"
        payload = pyjwt.decode(new_token, settings.jwt_secret, algorithms=["HS256"])
        assert payload["sub"] == "alice"
        assert payload["tenant"] == "default"
        assert payload["role"] == "analyst"
        assert payload["tv"] == 1
        # 新 token 续到默认 24h，剩余应远大于原 1h
        assert payload["exp"] - int(time.time()) > 20 * 3600

    def test_refresh_also_on_streaming_response(self, _sec):
        """流式响应（SSE 长连接）同样携带 X-Refresh-Token，续期不因流式丢失。"""
        app = FastAPI()

        @app.get("/api/v1/stream")
        async def stream():
            async def gen():
                yield b"data: hi\n\n"
            return StreamingResponse(gen(), media_type="text/event-stream")

        app.add_middleware(TenantMiddleware)
        client = TestClient(app)
        resp = client.get("/api/v1/stream",
                          headers={"Authorization": f"Bearer {self._make_token(1)}"})
        assert resp.status_code == 200
        assert resp.headers.get("X-Refresh-Token")

    def test_maybe_reissue_token_unit(self, _sec):
        """maybe_reissue_token：近过期返回新 token；远过期 / 无 exp 返回 None。"""
        import time

        from octoever.auth.jwt_handler import TokenPayload, maybe_reissue_token
        now = int(time.time())
        near = maybe_reissue_token(
            TokenPayload("alice", "default", "analyst", 1, exp=now + 3600))
        assert near, "剩余 1h < 阈值 6h → 应签发新 token"
        far = maybe_reissue_token(
            TokenPayload("alice", "default", "analyst", 1, exp=now + 12 * 3600))
        assert far is None, "剩余 12h > 阈值 6h → 不应续期"
        noexp = maybe_reissue_token(TokenPayload("alice", "default", "analyst", 1))
        assert noexp is None, "无 exp → 不应续期"


class TestSharePublicRead:
    """分享链接匿名可读（sid 即访问凭证，uuid hex 不可猜），列表与创建仍需登录。"""

    def _build_app(self):
        app = FastAPI()

        @app.get("/api/v1/shares/list")
        async def list_shares():
            return {"items": []}

        @app.post("/api/v1/shares")
        async def create_share():
            return {"id": "x"}

        @app.get("/api/v1/shares/{sid}")
        async def get_share(sid: str):
            return {"id": sid}

        app.add_middleware(TenantMiddleware)
        return TestClient(app)

    @pytest.fixture
    def _sec(self, monkeypatch):
        """关闭测试旁路，使用固定 JWT 密钥。"""
        monkeypatch.setattr("octoever.config.settings.jwt_secret", "test-secret-mw")
        monkeypatch.setattr("octoever.config.settings.test_auth_bypass", "")

    def test_anon_get_share_public(self, _sec):
        """匿名 GET /api/v1/shares/{sid} 放行（分享页无需登录取数）。"""
        client = self._build_app()
        assert client.get("/api/v1/shares/abc123").status_code == 200
        assert client.get("/api/v1/shares/abc123").json()["id"] == "abc123"

    def test_anon_share_page_public(self, _sec):
        """匿名 GET /share/{sid} 页面放行（回归：页面路径此前 401，导致分享链接整体打不开）。"""
        app = FastAPI()

        @app.get("/share/{sid}")
        async def share_page(sid: str):
            return {"sid": sid}

        @app.get("/api/v1/shares/{sid}")
        async def get_share(sid: str):
            return {"id": sid}

        app.add_middleware(TenantMiddleware)
        client = TestClient(app)
        assert client.get("/share/abc123").status_code == 200
        assert client.get("/share/abc123").json()["sid"] == "abc123"
        assert client.get("/api/v1/shares/abc123").status_code == 200

    def test_share_list_requires_auth(self, _sec):
        """GET /api/v1/shares/list 仍需登录（不漏分享列表）。"""
        client = self._build_app()
        assert client.get("/api/v1/shares/list").status_code == 401

    def test_create_share_requires_auth(self, _sec):
        """POST /api/v1/shares 仍需登录（匿名不可创建分享）。"""
        client = self._build_app()
        assert client.post("/api/v1/shares").status_code == 401


class TestCombinedMiddleware:
    """测试鉴权 + 限流组合。"""

    @pytest.fixture
    def _sec(self, monkeypatch):
        """关闭测试旁路，使用固定 JWT 密钥。"""
        monkeypatch.setattr("octoever.config.settings.jwt_secret", "test-secret-mw")
        monkeypatch.setattr("octoever.config.settings.test_auth_bypass", "")

    def test_auth_before_rate_limit(self, _sec):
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
        app.add_middleware(TenantMiddleware)
        client = TestClient(app)

        # 无 token：应返回 401 而不是 429
        for _ in range(5):
            resp = client.get("/api/v1/protected")
            assert resp.status_code == 401

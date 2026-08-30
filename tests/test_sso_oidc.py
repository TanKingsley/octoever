"""SSO/OIDC 单点登录测试。

双模式：generic（discovery + id_token JWKS 验签）与 feishu/lark（显式端点 + userinfo 信封）。
真实 IdP 无法在本地联调 → 用 cryptography 生成 RSA 测试钥 + 手拼 JWKS + 签名 id_token，
monkeypatch oidc.discover/exchange_code/fetch_jwks/fetch_userinfo 阻断网络。

安全断言重点：
- state 防 CSRF（未知/过期/重放都拒绝）、ticket 一次性（重复兑换拒绝）
- id_token 拒 alg=none / HS256（对称混淆）/ 错 aud / 错 iss / 错 nonce
- 供给规则：email 关联本地账号保留角色；email 被别 sub 占用拒绝；auto_create=False 拒绝；
  username 冲突确定性加后缀；飞书信封 {code, data:{...}} 解析
- 三端点无 Bearer 可直达（匿名 SSO 流程）
"""

import base64
import time

import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

import octoever.config as _config
from octoever.auth import oidc
from octoever.auth.sso_flows import SsoFlowStore
from octoever.auth.user_store import UserStore
from octoever.main import app


# ── helpers ──

def _b64u(num: int) -> str:
    raw = num.to_bytes((num.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class _FakeResp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        return self._payload


class _FakeHttp:
    """按序返回 canned 响应的假 httpx.Client（让生产 exchange_code/fetch_userinfo 真跑）。"""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def get(self, url, **kw):
        self.calls.append(("GET", url))
        return _FakeResp(self._responses.pop(0))

    def post(self, url, **kw):
        self.calls.append(("POST", url))
        return _FakeResp(self._responses.pop(0))


def _monkeypatch_http(monkeypatch, responses):
    fake = _FakeHttp(responses)
    monkeypatch.setattr(oidc, "_http", lambda: fake)
    return fake


def _make_keypair():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = priv.public_key()
    jwk = {
        "kty": "RSA", "use": "sig", "kid": "testkid", "alg": "RS256",
        "n": _b64u(pub.public_numbers().n),
        "e": _b64u(pub.public_numbers().e),
    }
    return priv, pub, jwk


def _q(url: str, key: str) -> str:
    from urllib.parse import parse_qs, urlsplit
    return parse_qs(urlsplit(url).query).get(key, [""])[0]


def _enable_sso(**over) -> None:
    s = _config.settings
    s.sso_enabled = over.get("enabled", True)
    s.sso_provider = over.get("provider", "generic")
    s.sso_oidc_issuer = "https://idp.example.com"
    s.sso_client_id = "test-client"
    s.sso_client_secret = "test-secret"
    s.sso_redirect_uri = ""
    s.sso_scope = "openid profile email"
    s.sso_auto_create_user = over.get("auto_create", True)
    s.sso_default_role = over.get("role", "viewer")
    s.sso_default_tenant = over.get("tenant", "default")
    s.sso_email_domain = over.get("email_domain", "")
    s.sso_label = "企业 SSO"


@pytest.fixture
def client():
    return TestClient(app)


def _monkeypatch_generic(monkeypatch, userinfo=None):
    """monkeypatch 协议函数；返回 (disc, priv, jwk, holder)。
    holder["tokens"]/["userinfo"] 由测试在 start 后填（需拿到 flow 的 nonce 签名）。"""
    priv, pub, jwk = _make_keypair()
    disc = {
        "issuer": "https://idp.example.com",
        "authorization_endpoint": "https://idp.example.com/authorize",
        "token_endpoint": "https://idp.example.com/token",
        "userinfo_endpoint": "https://idp.example.com/userinfo",
        "jwks_uri": "https://idp.example.com/jwks",
    }
    holder: dict = {"tokens": {}, "userinfo": userinfo if userinfo is not None else {}}
    monkeypatch.setattr(oidc, "discover", lambda issuer: disc)
    monkeypatch.setattr(oidc, "fetch_jwks", lambda uri: {"keys": [jwk]})
    monkeypatch.setattr(oidc, "exchange_code",
                        lambda cfg, endpoints, code: holder["tokens"])
    monkeypatch.setattr(oidc, "fetch_userinfo",
                        lambda endpoints, access_token: holder["userinfo"])
    return disc, priv, holder


def _sign_id_token(priv, disc, nonce, **over) -> str:
    payload = {
        "sub": "sso-user-123",
        "iss": disc["issuer"],
        "aud": "test-client",
        "email": "sso@example.com",
        "email_verified": True,
        "name": "张三",
        "preferred_username": "zhangsan",
        "nonce": nonce,
        "iat": int(time.time()),
        "exp": int(time.time()) + 3600,
    }
    payload.update(over or {})
    return pyjwt.encode(payload, priv, algorithm="RS256", headers={"kid": "testkid"})


def _start(client) -> tuple[str, str]:
    """发起 SSO → 返回 (state, nonce)。"""
    r = client.get("/api/v1/auth/sso", follow_redirects=False)
    assert r.status_code == 302
    state = _q(r.headers["location"], "state")
    flow = SsoFlowStore().get_by_state(state)
    return state, flow["nonce"]


def _callback(client, state, code="code123", **params):
    qs = {"state": state, "code": code}
    qs.update(params)
    return client.get("/api/v1/auth/sso/callback", params=qs, follow_redirects=False)


def _exchange(client, ticket):
    return client.post("/api/v1/auth/sso/exchange", json={"ticket": ticket})


def _decode_jwt(token):
    return pyjwt.decode(token, _config.settings.jwt_secret, algorithms=["HS256"])


def _assert_fail(redirect_resp, err_code):
    assert redirect_resp.status_code == 302
    assert f"sso_error={err_code}" in redirect_resp.headers["location"]


# ── status / start ──

class TestStatusAndStart:
    def test_status_disabled(self, client):
        _enable_sso(enabled=False)
        assert client.get("/api/v1/auth/sso/status").json() == {"enabled": False, "label": ""}

    def test_status_enabled_requires_full_config(self, client):
        _enable_sso()
        body = client.get("/api/v1/auth/sso/status").json()
        assert body["enabled"] is True and body["label"] == "企业 SSO"

    def test_status_disabled_when_issuer_missing(self, client):
        _enable_sso()
        _config.settings.sso_oidc_issuer = ""  # generic 缺 issuer → 不算完整配置
        assert client.get("/api/v1/auth/sso/status").json()["enabled"] is False

    def test_start_redirects_and_creates_flow(self, client, monkeypatch):
        _enable_sso()
        disc, _, _ = _monkeypatch_generic(monkeypatch)
        r = client.get("/api/v1/auth/sso", follow_redirects=False)
        assert r.status_code == 302
        assert r.headers["location"].startswith(disc["authorization_endpoint"])
        state = _q(r.headers["location"], "state")
        flow = SsoFlowStore().get_by_state(state)
        assert flow is not None and not flow["used"]
        assert flow["nonce"]
        # 两跳一致：redirect_uri 落库
        assert flow["redirect_uri"].endswith("/api/v1/auth/sso/callback")

    def test_start_404_when_not_configured(self, client):
        _enable_sso(enabled=False)
        assert client.get("/api/v1/auth/sso", follow_redirects=False).status_code == 404


# ── happy path 全链 ──

class TestFullChain:
    def test_happy_path_auto_creates_viewer(self, client, monkeypatch):
        _enable_sso()
        disc, priv, holder = _monkeypatch_generic(monkeypatch)
        state, nonce = _start(client)
        holder["tokens"] = {"access_token": "acc", "id_token": _sign_id_token(priv, disc, nonce)}
        holder["userinfo"] = {"email_verified": True}

        cb = _callback(client, state)
        assert cb.status_code == 302
        ticket = _q(cb.headers["location"], "exchange")

        ex = _exchange(client, ticket)
        assert ex.status_code == 200
        data = ex.json()
        assert data["token"] and data["username"] == "zhangsan"
        assert data["role"] == "viewer"
        payload = _decode_jwt(data["token"])
        assert payload["sub"] == "zhangsan"
        user = UserStore().get(payload["sub"])
        assert user.external_id == "sso-user-123"
        assert user.identity_provider == "generic"
        assert user.must_change_password is False

    def test_ticket_is_single_use(self, client, monkeypatch):
        _enable_sso()
        disc, priv, holder = _monkeypatch_generic(monkeypatch)
        state, nonce = _start(client)
        holder["tokens"] = {"access_token": "acc", "id_token": _sign_id_token(priv, disc, nonce)}
        ticket = _q(_callback(client, state).headers["location"], "exchange")
        assert _exchange(client, ticket).status_code == 200
        assert _exchange(client, ticket).status_code == 400

    def test_default_role_tenant_override(self, client, monkeypatch):
        _enable_sso(role="analyst", tenant="default")
        disc, priv, holder = _monkeypatch_generic(monkeypatch)
        state, nonce = _start(client)
        holder["tokens"] = {"access_token": "acc", "id_token": _sign_id_token(priv, disc, nonce)}
        ticket = _q(_callback(client, state).headers["location"], "exchange")
        data = _exchange(client, ticket).json()
        assert data["role"] == "analyst"
        assert UserStore().get(data["username"]).role == "analyst"


# ── callback 状态校验 ──

class TestCallbackState:
    def test_unknown_state_rejected(self, client, monkeypatch):
        _enable_sso()
        _monkeypatch_generic(monkeypatch)
        _assert_fail(_callback(client, "no-such-state"), "sso_state_invalid")

    def test_expired_state_rejected(self, client, monkeypatch):
        _enable_sso()
        _monkeypatch_generic(monkeypatch)
        _insert_flow("stale-state", "nonce", created_ago=9000)  # 超 TTL 600s
        _assert_fail(_callback(client, "stale-state"), "sso_state_invalid")

    def test_replayed_state_rejected(self, client, monkeypatch):
        _enable_sso()
        disc, priv, holder = _monkeypatch_generic(monkeypatch)
        state, nonce = _start(client)
        holder["tokens"] = {"access_token": "acc", "id_token": _sign_id_token(priv, disc, nonce)}
        _callback(client, state)  # 首次成功 → ticket 已占
        _assert_fail(_callback(client, state, code="code2"), "sso_state_used")

    def test_denied_callback(self, client):
        _enable_sso()
        r = client.get("/api/v1/auth/sso/callback", params={"error": "access_denied"},
                       follow_redirects=False)
        _assert_fail(r, "sso_denied")


# ── exchange 校验 ──

class TestExchange:
    def test_unknown_ticket_rejected(self, client):
        _enable_sso()
        assert _exchange(client, "no-such-ticket").status_code == 400

    def test_expired_ticket_rejected(self, client):
        _enable_sso()
        _insert_flow("flow-expired", "nonce", created_ago=9000, ticket="ticket-expired",
                     username="u1")
        assert _exchange(client, "ticket-expired").status_code == 400

    def test_used_ticket_rejected(self, client):
        _enable_sso()
        _insert_flow("flow-used", "nonce", created_ago=1, ticket="ticket-used",
                     username="u1", used=True)
        assert _exchange(client, "ticket-used").status_code == 400

    def test_deleted_user_rejected(self, client, monkeypatch):
        _enable_sso()
        disc, priv, holder = _monkeypatch_generic(monkeypatch)
        state, nonce = _start(client)
        holder["tokens"] = {"access_token": "acc", "id_token": _sign_id_token(priv, disc, nonce)}
        ticket = _q(_callback(client, state).headers["location"], "exchange")
        UserStore().delete("zhangsan")  # exchange 前用户被删
        assert _exchange(client, ticket).status_code == 400


# ── id_token 验签（纯函数） ──

class TestVerifyIdToken:
    @pytest.fixture(autouse=True)
    def _cfg(self):
        return oidc.SSOConfig(enabled=True, provider="generic", client_id="test-client",
                              issuer="https://idp.example.com")

    def _claims(self, priv, nonce="right-nonce", **over):
        return {
            "sub": "sso-user-123", "iss": "https://idp.example.com", "aud": "test-client",
            "nonce": nonce, "iat": int(time.time()), "exp": int(time.time()) + 3600,
            **over,
        }

    def test_accepts_valid(self, _cfg):
        priv, _, jwk = _make_keypair()
        token = pyjwt.encode(self._claims(priv), priv, algorithm="RS256",
                             headers={"kid": "testkid"})
        claims = oidc.verify_id_token(token, {"keys": [jwk]}, _cfg, "right-nonce",
                                      "https://idp.example.com")
        assert claims["sub"] == "sso-user-123"

    def test_rejects_alg_none(self, _cfg):
        _, _, jwk = _make_keypair()
        token = pyjwt.encode(self._claims(None), None, algorithm="none")
        with pytest.raises(oidc.SSOError) as e:
            oidc.verify_id_token(token, {"keys": [jwk]}, _cfg, "right-nonce",
                                 "https://idp.example.com")
        assert e.value.code == "oidc_alg"

    def test_rejects_hs256_symmetric(self, _cfg):
        _, _, jwk = _make_keypair()
        token = pyjwt.encode(self._claims(None), "shared-secret", algorithm="HS256")
        with pytest.raises(oidc.SSOError) as e:
            oidc.verify_id_token(token, {"keys": [jwk]}, _cfg, "right-nonce",
                                 "https://idp.example.com")
        assert e.value.code == "oidc_alg"  # HS* 一律拒绝（堵对称混淆）

    def test_rejects_wrong_aud(self, _cfg):
        priv, _, jwk = _make_keypair()
        token = pyjwt.encode(self._claims(priv, aud="other-app"), priv, algorithm="RS256",
                             headers={"kid": "testkid"})
        with pytest.raises(oidc.SSOError) as e:
            oidc.verify_id_token(token, {"keys": [jwk]}, _cfg, "right-nonce",
                                 "https://idp.example.com")
        assert e.value.code == "oidc_verify"

    def test_rejects_wrong_issuer(self, _cfg):
        priv, _, jwk = _make_keypair()
        token = pyjwt.encode(self._claims(priv, iss="https://evil.example.com"), priv,
                             algorithm="RS256", headers={"kid": "testkid"})
        with pytest.raises(oidc.SSOError) as e:
            oidc.verify_id_token(token, {"keys": [jwk]}, _cfg, "right-nonce",
                                 "https://idp.example.com")
        assert e.value.code == "oidc_verify"

    def test_rejects_wrong_nonce(self, _cfg):
        priv, _, jwk = _make_keypair()
        token = pyjwt.encode(self._claims(priv, nonce="attacker-nonce"), priv,
                             algorithm="RS256", headers={"kid": "testkid"})
        with pytest.raises(oidc.SSOError) as e:
            oidc.verify_id_token(token, {"keys": [jwk]}, _cfg, "right-nonce",
                                 "https://idp.example.com")
        assert e.value.code == "oidc_nonce"

    def test_rejects_unknown_kid(self, _cfg):
        priv, _, _ = _make_keypair()
        token = pyjwt.encode(self._claims(priv), priv, algorithm="RS256",
                             headers={"kid": "nope"})
        _, _, jwk2 = _make_keypair()
        with pytest.raises(oidc.SSOError) as e:
            oidc.verify_id_token(token, {"keys": [jwk2]}, _cfg, "right-nonce",
                                 "https://idp.example.com")
        assert e.value.code == "oidc_jwks"

    def test_rejects_oct_jwk(self, _cfg):
        priv, _, jwk = _make_keypair()
        token = pyjwt.encode(self._claims(priv), priv, algorithm="RS256",
                             headers={"kid": "testkid"})
        # JWKS 里只有对称密钥（kty=oct）→ 无可用验签钥
        oct_jwks = {"keys": [{"kty": "oct", "kid": "testkid", "k": "abc123"}]}
        with pytest.raises(oidc.SSOError) as e:
            oidc.verify_id_token(token, oct_jwks, _cfg, "right-nonce",
                                 "https://idp.example.com")
        assert e.value.code == "oidc_jwks"


# ── 供给规则 ──

class TestProvisioning:
    def test_email_link_keeps_local_role(self, client, monkeypatch):
        _enable_sso()
        UserStore().create("editor1", "Aa123456", "default", role="editor")
        u = UserStore().get("editor1")
        u.email = "sso@example.com"
        UserStore()._save(u)

        disc, priv, holder = _monkeypatch_generic(monkeypatch)
        state, nonce = _start(client)
        holder["tokens"] = {"access_token": "acc", "id_token": _sign_id_token(priv, disc, nonce)}
        holder["userinfo"] = {"email_verified": True}
        ticket = _q(_callback(client, state).headers["location"], "exchange")
        data = _exchange(client, ticket).json()
        assert data["username"] == "editor1"          # 关联本地账号，不新建
        assert data["role"] == "editor"               # 保留本地角色
        user = UserStore().get("editor1")
        assert user.external_id == "sso-user-123"     # 补绑 identity
        assert user.identity_provider == "generic"

    def test_email_claimed_by_other_sub_rejected(self, client, monkeypatch):
        _enable_sso()
        UserStore().create("alice", "Aa123456", "default", role="viewer")
        u = UserStore().get("alice")
        u.email = "sso@example.com"
        u.external_id = "other-sub-999"
        u.identity_provider = "generic"
        UserStore()._save(u)

        disc, priv, holder = _monkeypatch_generic(monkeypatch)
        state, nonce = _start(client)
        holder["tokens"] = {"access_token": "acc", "id_token": _sign_id_token(priv, disc, nonce)}
        _assert_fail(_callback(client, state), "identity_conflict")

    def test_email_unverified_skips_link_creates_new(self, client, monkeypatch):
        _enable_sso()
        UserStore().create("editor1", "Aa123456", "default", role="editor")
        u = UserStore().get("editor1")
        u.email = "sso@example.com"
        UserStore()._save(u)

        disc, priv, holder = _monkeypatch_generic(monkeypatch)
        state, nonce = _start(client)
        holder["tokens"] = {"access_token": "acc",
                            "id_token": _sign_id_token(priv, disc, nonce,
                                                       email_verified=False)}
        ticket = _q(_callback(client, state).headers["location"], "exchange")
        data = _exchange(client, ticket).json()
        assert data["username"] != "editor1"  # 未验证邮箱不关联，走建号

    def test_auto_create_false_rejects(self, client, monkeypatch):
        _enable_sso(auto_create=False)
        disc, priv, holder = _monkeypatch_generic(monkeypatch)
        state, nonce = _start(client)
        holder["tokens"] = {"access_token": "acc", "id_token": _sign_id_token(priv, disc, nonce)}
        _assert_fail(_callback(client, state), "not_provisioned")

    def test_email_domain_whitelist_rejects(self, client, monkeypatch):
        _enable_sso(email_domain="@company.com")
        disc, priv, holder = _monkeypatch_generic(monkeypatch)
        state, nonce = _start(client)
        holder["tokens"] = {"access_token": "acc", "id_token": _sign_id_token(priv, disc, nonce)}
        _assert_fail(_callback(client, state), "email_domain_denied")

    def test_username_conflict_gets_suffix(self, client, monkeypatch):
        _enable_sso()
        UserStore().create("zhangsan", "Aa123456", "default", role="viewer")  # 同用户名、无邮箱

        disc, priv, holder = _monkeypatch_generic(monkeypatch)
        state, nonce = _start(client)
        holder["tokens"] = {"access_token": "acc", "id_token": _sign_id_token(priv, disc, nonce)}
        ticket = _q(_callback(client, state).headers["location"], "exchange")
        data = _exchange(client, ticket).json()
        assert data["username"].startswith("zhangsan_") and data["username"] != "zhangsan"

    def test_feishu_envelope_identity(self, client, monkeypatch):
        # 真跑生产 exchange_code / fetch_userinfo，验证飞书信封 {code, data:{...}} 解析
        _enable_sso(provider="feishu")
        _monkeypatch_http(monkeypatch, [
            {"code": 0, "data": {"access_token": "user-token", "expires_in": 7200}},
            {"code": 0, "data": {"name": "张三", "open_id": "ou_123",
                                 "email": "zhang@feishu.cn", "avatar_url": "https://..."}},
        ])
        state, _ = _start(client)
        ticket = _q(_callback(client, state).headers["location"], "exchange")
        data = _exchange(client, ticket).json()
        assert data["username"] == "张三"
        user = UserStore().get_by_identity("feishu", "ou_123")
        assert user is not None and user.nickname == "张三"

    def test_feishu_business_error_rejected(self, client, monkeypatch):
        _enable_sso(provider="feishu")
        _monkeypatch_http(monkeypatch, [
            {"code": 0, "data": {"access_token": "user-token", "expires_in": 7200}},
            {"code": 99999, "msg": "token invalid", "data": {}},
        ])
        state, _ = _start(client)
        _assert_fail(_callback(client, state), "oidc_userinfo")


# ── 匿名可达 ──

class TestAnonymous:
    def test_three_endpoints_public(self, client):
        # 无 Authorization 头即可访问（_PUBLIC_PREFIXES 已放行 /api/v1/auth/sso）
        assert client.get("/api/v1/auth/sso/status").status_code == 200
        assert client.post("/api/v1/auth/sso/exchange",
                           json={"ticket": "nope"}).status_code == 400
        assert client.get("/api/v1/auth/sso", follow_redirects=False).status_code in (302, 404)


def _insert_flow(state, nonce, created_ago=1, ticket=None, username=None, used=False):
    """直接落一行 sso_flows（模拟旧流程 / 过期场景）。"""
    from datetime import datetime, timedelta
    from octoever.models.base import get_meta_session
    from octoever.models.core import SsoFlow
    session = get_meta_session()
    session.add(SsoFlow(
        state=state, nonce=nonce, provider="generic", ticket=ticket, username=username,
        created_at=datetime.now() - timedelta(seconds=created_ago), used=used,
    ))
    session.commit()
    session.close()

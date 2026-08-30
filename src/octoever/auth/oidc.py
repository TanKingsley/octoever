"""
OIDC / SSO 协议层 —— 手动实现（无 authlib），httpx + PyJWT。

双模式 provider preset：
- generic：标准 OIDC（discovery → 授权码 → id_token 验签（JWKS）+ userinfo）
- feishu/lark：飞书式 OAuth2（显式端点，无 discovery / 无 id_token，
  userinfo 拉身份，响应是 {code, data:{...}} 信封）

全部为模块级函数 + 懒 httpx 连接池，便于测试 monkeypatch discover/exchange_code/
fetch_jwks/fetch_userinfo —— 真实 IdP 联调由用户在配置后自行完成。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

logger = logging.getLogger(__name__)

# 飞书 / Lark 授权流预设（显式端点；飞书无标准 OIDC discovery/JWKS）
_FEISHU_PRESETS: dict[str, str] = {
    "feishu": "https://open.feishu.cn/open-apis/authen/v1",
    "lark": "https://open.larksuite.com/open-apis/authen/v1",
}

_HTTP_TIMEOUT = 10.0


class SSOError(Exception):
    """SSO 流程错误。code 用于前端 sso_error 展示（不泄密细节）。"""

    def __init__(self, message: str, code: str = "sso_error"):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class SSOConfig:
    enabled: bool = False
    provider: str = "generic"
    issuer: str = ""                  # generic 模式必填
    client_id: str = ""
    client_secret: str = ""
    redirect_uri: str = ""
    scope: str = "openid profile email"
    label: str = "企业 SSO"
    auto_create_user: bool = True
    default_role: str = "viewer"
    default_tenant: str = "default"
    email_domain: str = ""


@dataclass
class Identity:
    """解析出的 IdP 身份（sub=权威标识，username/email/nickname 为展示/建号素材）。"""
    provider: str
    sub: str
    username: str = ""
    email: str = ""
    nickname: str = ""
    email_verified: bool | None = None


# ── HTTP 连接池（懒建单例，测试 monkeypatch 协议函数即可） ──

_client: httpx.Client | None = None
_discovery_cache: dict[str, dict[str, Any]] = {}
_jwks_cache: dict[str, dict[str, Any]] = {}


def _http() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(timeout=_HTTP_TIMEOUT, follow_redirects=False)
    return _client


def reset_caches() -> None:
    """清空连接池与 discovery/JWKS 缓存（测试隔离用）。"""
    global _client, _discovery_cache, _jwks_cache
    if _client is not None:
        try:
            _client.close()
        except Exception:
            pass
        _client = None
    _discovery_cache.clear()
    _jwks_cache.clear()


# ── 端点解析 ──

def resolve_endpoints(cfg: SSOConfig) -> dict[str, Any]:
    """返回 {authorize, token, userinfo, issuer, jwks_uri} 端点集合。

    feishu/lark → 内置预设（无需网络）；generic → discovery 拉取。
    """
    base = _FEISHU_PRESETS.get(cfg.provider)
    if base:
        return {
            "authorize": f"{base}/authorize",
            "token": f"{base}/oidc/access_token",
            "userinfo": f"{base}/user_info",
            "issuer": None,
            "jwks_uri": None,
        }
    disc = discover(cfg.issuer)
    return {
        "authorize": disc.get("authorization_endpoint", ""),
        "token": disc.get("token_endpoint", ""),
        "userinfo": disc.get("userinfo_endpoint", ""),
        "issuer": disc.get("issuer", cfg.issuer),
        "jwks_uri": disc.get("jwks_uri", ""),
    }


def discover(issuer: str) -> dict[str, Any]:
    """拉取 OpenID 配置文档（带缓存）。"""
    issuer = (issuer or "").strip().rstrip("/")
    if not issuer:
        raise SSOError("未配置 SSO issuer", code="sso_misconfig")
    if issuer in _discovery_cache:
        return _discovery_cache[issuer]
    url = f"{issuer}/.well-known/openid-configuration"
    data = _get_json(url, what="discovery")
    _discovery_cache[issuer] = data
    return data


def fetch_jwks(jwks_uri: str) -> dict[str, Any]:
    """拉取 JWKS（带缓存）。"""
    if jwks_uri in _jwks_cache:
        return _jwks_cache[jwks_uri]
    data = _get_json(jwks_uri, what="jwks")
    _jwks_cache[jwks_uri] = data
    return data


def _get_json(url: str, what: str) -> Any:
    try:
        resp = _http().get(url)
    except httpx.HTTPError as e:
        raise SSOError(f"{what} 请求网络错误", code="oidc_network") from e
    if resp.status_code >= 300:
        raise SSOError(f"{what} 请求失败 HTTP {resp.status_code}", code="oidc_http")
    try:
        return resp.json()
    except ValueError as e:
        raise SSOError(f"{what} 响应非 JSON", code="oidc_bad_response") from e


# ── 授权 URL ──

def build_auth_url(cfg: SSOConfig, endpoints: dict[str, Any], state: str,
                   nonce: str) -> str:
    """构造 authorize URL。state 防 CSRF；generic 附 nonce（feishu 无 id_token 不传）。"""
    base = _FEISHU_PRESETS.get(cfg.provider)
    if base:
        # 飞书 authorize 用 app_id；不传 scope（用户信息接口无需额外 scope，未知 scope 反会报错）
        from urllib.parse import urlencode
        params = {
            "app_id": cfg.client_id,
            "redirect_uri": cfg.redirect_uri,
            "state": state,
        }
        return f"{endpoints['authorize']}?{urlencode(params)}"
    from urllib.parse import urlencode
    params = {
        "client_id": cfg.client_id,
        "response_type": "code",
        "redirect_uri": cfg.redirect_uri,
        "scope": cfg.scope,
        "state": state,
        "nonce": nonce,
    }
    return f"{endpoints['authorize']}?{urlencode(params)}"


# ── 换 token ──

def exchange_code(cfg: SSOConfig, endpoints: dict[str, Any], code: str) -> dict[str, Any]:
    """授权码换 token。返回 {access_token, id_token}。"""
    base = _FEISHU_PRESETS.get(cfg.provider)
    try:
        if base:
            resp = _http().post(
                endpoints["token"],
                json={
                    "grant_type": "authorization_code",
                    "code": code,
                    "client_id": cfg.client_id,
                    "client_secret": cfg.client_secret,
                },
            )
        else:
            resp = _http().post(
                endpoints["token"],
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": cfg.redirect_uri,
                    "client_id": cfg.client_id,
                    "client_secret": cfg.client_secret,
                },
            )
    except httpx.HTTPError as e:
        raise SSOError("token 请求网络错误", code="oidc_network") from e
    if resp.status_code >= 300:
        raise SSOError(f"token 请求失败 HTTP {resp.status_code}", code="oidc_http")
    try:
        data = resp.json()
    except ValueError as e:
        raise SSOError("token 响应非 JSON", code="oidc_bad_response") from e
    if base:
        # 飞书信封 {code, data:{access_token, ...}}；业务错误码非 0 视为失败
        if isinstance(data, dict) and "data" in data and isinstance(data["data"], dict):
            if data.get("code", 0) not in (0, None):
                raise SSOError("token 业务错误", code="oidc_token")
            data = data["data"]
        access_token = (data.get("access_token") or "").strip()
        if not access_token:
            raise SSOError("token 响应缺少 access_token", code="oidc_token")
        return {"access_token": access_token, "id_token": None}
    id_token = (data.get("id_token") or "").strip()
    access_token = (data.get("access_token") or "").strip()
    if not id_token and not access_token:
        raise SSOError("token 响应缺少 id_token/access_token", code="oidc_token")
    return {"access_token": access_token, "id_token": id_token}


# ── id_token 验签（generic 模式） ──

_ASYM_ALG_RE = re.compile(r"^(RS|ES|PS)\d{3}$")


def verify_id_token(id_token: str, jwks: dict[str, Any], cfg: SSOConfig,
                    nonce: str | None, issuer: str | None) -> dict[str, Any]:
    """验签并返回 id_token claims。纯函数，无网络。

    安全要点：拒绝 alg=none 及一切非 RS/ES/PS 算法（堵 HS 混淆）；
    按 kid 从 JWKS 选钥（拒 kty=oct）；aud=client_id、iss=issuer、
    exp/nbf/iat 校验；手工校验 nonce 与多 aud 时的 azp。
    """
    header = jwt.get_unverified_header(id_token)
    alg = header.get("alg") or ""
    if not _ASYM_ALG_RE.match(alg):
        raise SSOError(f"拒绝 id_token 算法 {alg!r}", code="oidc_alg")
    key = _select_key(jwks, header.get("kid"))
    require = ["exp", "iat", "aud", "sub"]
    if issuer:
        require.append("iss")
    options = {
        "verify_signature": True, "verify_exp": True, "verify_nbf": True,
        "verify_iat": True, "verify_aud": True, "verify_iss": True,
        "require": require,  # PyJWT 2.13：require 是 options 子键
    }
    try:
        claims = jwt.decode(
            id_token,
            key,
            algorithms=[alg],
            audience=cfg.client_id,
            issuer=issuer if issuer else None,
            options=options,
            leeway=60,
        )
    except jwt.ExpiredSignatureError as e:
        raise SSOError("id_token 已过期", code="oidc_verify") from e
    except jwt.InvalidTokenError as e:
        raise SSOError("id_token 验签失败", code="oidc_verify") from e
    if nonce and claims.get("nonce") != nonce:
        raise SSOError("nonce 不匹配", code="oidc_nonce")
    aud = claims.get("aud")
    if isinstance(aud, list) and cfg.client_id in aud and claims.get("azp") != cfg.client_id:
        raise SSOError("azp 与 client_id 不匹配", code="oidc_azp")
    return claims


def _select_key(jwks: dict[str, Any], kid: str | None) -> Any:
    """从 JWKS 选验签公钥：拒 kty=oct；无 kid 时取首个签名用非对称钥。"""
    if not jwks or not isinstance(jwks.get("keys"), list):
        raise SSOError("JWKS 为空", code="oidc_jwks")
    signing = [k for k in jwks["keys"]
               if isinstance(k, dict) and k.get("kty") not in ("oct",)]
    if not signing:
        raise SSOError("JWKS 无可用验签密钥", code="oidc_jwks")
    if kid:
        for k in signing:
            if k.get("kid") == kid:
                return jwt.PyJWK.from_dict(k).key  # PyJWT 2.13: .key 即非对称公钥
        raise SSOError("未找到匹配 kid 的验签密钥", code="oidc_jwks")
    return jwt.PyJWK.from_dict(signing[0]).key


# ── userinfo 拉身份 ──

def fetch_userinfo(endpoints: dict[str, Any], access_token: str) -> dict[str, Any]:
    """GET userinfo。容忍飞书 {code, data:{...}} 信封；无 userinfo 端点返回空。"""
    url = endpoints.get("userinfo")
    if not url or not access_token:
        return {}
    try:
        resp = _http().get(url, headers={"Authorization": f"Bearer {access_token}"})
    except httpx.HTTPError as e:
        raise SSOError("userinfo 请求网络错误", code="oidc_network") from e
    if resp.status_code >= 300:
        raise SSOError(f"userinfo 请求失败 HTTP {resp.status_code}", code="oidc_http")
    try:
        data = resp.json()
    except ValueError as e:
        raise SSOError("userinfo 响应非 JSON", code="oidc_bad_response") from e
    if isinstance(data, dict) and "data" in data and isinstance(data["data"], dict):
        if data.get("code", 0) not in (0, None):
            raise SSOError("userinfo 业务错误", code="oidc_userinfo")
        return data["data"]
    return data if isinstance(data, dict) else {}


# ── 身份解析 ──

def extract_identity(cfg: SSOConfig, claims: dict[str, Any] | None,
                     userinfo: dict[str, Any] | None) -> Identity:
    """从 id_token claims / userinfo 解析出 Identity（sub 为权威标识）。"""
    c = claims or {}
    u = userinfo or {}
    if cfg.provider in ("feishu", "lark"):
        sub = (u.get("open_id") or u.get("union_id") or "").strip()
        email = (u.get("email") or "").strip()
        nickname = (u.get("name") or u.get("en_name") or "").strip()
        username = (nickname or email.split("@")[0] or sub).strip()
        verified: bool | None = None
    else:
        sub = (c.get("sub") or u.get("sub") or "").strip()
        email = (c.get("email") or u.get("email") or "").strip()
        nickname = (c.get("name") or u.get("name") or "").strip()
        username = (c.get("preferred_username") or u.get("preferred_username")
                    or email.split("@")[0] or sub).strip()
        verified = c.get("email_verified", None)
    if not sub:
        raise SSOError("IdP 未返回唯一标识 sub", code="oidc_no_sub")
    if isinstance(verified, bool):
        pass
    elif verified is not None:
        verified = str(verified).lower() in ("1", "true", "yes")
    return Identity(
        provider=cfg.provider, sub=sub, username=username,
        email=email, nickname=nickname, email_verified=verified,
    )


def sso_config_from_settings() -> SSOConfig:
    """从全局 settings 构建 SSOConfig（路由层用它，免 import settings 到协议层）。"""
    from ..config import settings
    return SSOConfig(
        enabled=settings.sso_enabled,
        provider=settings.sso_provider,
        issuer=settings.sso_oidc_issuer,
        client_id=settings.sso_client_id,
        client_secret=settings.sso_client_secret,
        redirect_uri=settings.sso_redirect_uri,
        scope=settings.sso_scope,
        label=settings.sso_label,
        auto_create_user=settings.sso_auto_create_user,
        default_role=settings.sso_default_role,
        default_tenant=settings.sso_default_tenant,
        email_domain=settings.sso_email_domain,
    )

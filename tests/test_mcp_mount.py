"""③ `/mcp` 的接入检查项 —— 设计稿 §4 那三条「挂上去也调不通」的坑的回归网。

三个坑的共同点是**都不报错、只是不好用**，所以每条都要有断言：

* **E1 路径翻倍**：SDK 的 `streamable_http_app()` 内部已经把自己的端点挂在 `/mcp`，
  照设计稿 `app.mount("/mcp", ...)` 写，真实端点变成 `/mcp/mcp` ⇒ 我们这里
  `streamable_http_path="/"` + ASGI shim ⇒ 断言 `/mcp` **不是 404**。
* **E2 lifespan 不跑**：`Mount` 只匹配 http/websocket，子应用的 lifespan 永远不会执行
  ⇒ `session_manager.run()` 必须在 `main.py` 自己的 lifespan 里进 ⇒ 用 `mcp_client`
  夹具（它进的是同一个 session manager，只是换了个新实例，见 conftest 里的说明）。
* **E3 DNS-rebinding 保护**：SDK 默认开保护且只允许 localhost，`allowed_hosts` **没有
  通配**（`"*"` 不匹配任何 host）⇒ 生产带真实 Host 的请求一律 421 ⇒ 断言一个**陌生
  Host 确实 421**（正向对照：证明这项保护真的生效了，而不是碰巧没触发）。

🔴 还有一条不属于 SDK 但同样致命的：`/mcp` **必须仍然被 `TenantMiddleware` 盖住**
（R2 那个静默失败风险）—— 未带凭据的请求必须 401，而不是被 MCP 层自己处理。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.auth.api_key_store import get_api_key_store
from octoever.auth.user_store import UserStore
from octoever.main import app
from octoever.middleware.tenant import _PUBLIC_EXACT, _PUBLIC_PREFIXES

JWT_SECRET = "test-secret-for-mcp-mount-tests-0123456789"

#: 🔴 域名必须是 `allowed_hosts` 里的**精确串**之一，否则连 401 都拿不到。
_ALLOWED_BASE = "http://127.0.0.1:8000"

#: 一个**形状合法但内容为空**的 JSON-RPC 请求（用来探路，不关心结果）。
_JUNK = {"this": "is not a jsonrpc request"}


@pytest.fixture(autouse=True)
def _real_jwt(monkeypatch):
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "jwt_secret", JWT_SECRET, raising=False)
    monkeypatch.setattr(_config.settings, "test_auth_bypass", "", raising=False)


def _issue(username: str, tenant_id: str = "default") -> str:
    u = UserStore().get(username)
    if u is None:
        UserStore().create(username, "Dummy@12345", tenant_id, role="admin")
    _row, plain = get_api_key_store().generate(
        username=username, tenant_id=tenant_id, name="MCP 挂载用例"
    )
    return plain


def _auth(username: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {_issue(username)}"}


# ══ 1. 挂在正确的路径上 + 被中间件盖住 ═══════════════════════════════

def test_mcp_routes_are_registered():
    paths = {getattr(r, "path", None) for r in app.router.routes}
    assert "/mcp" in paths and "/mcp/{rest:path}" in paths, (
        f"/mcp 未注册：{sorted(p for p in paths if p and 'mcp' in p)}"
    )


def test_real_mcp_app_mounts_at_root_not_at_mcp():
    """🔴 E1 直接钉在**真的那个** `_mcp_app` 上。

    `streamable_http_path` 漏写时，SDK 会把端点挂在子应用内部的 `/mcp`；再叠上外面
    的 `/mcp` 前缀，真实 URL 就成了 `/mcp/mcp` —— 表现为 404，且看代码完全看不出。
    """
    from octoever.main import _mcp_app
    inner = {getattr(r, "path", None) for r in _mcp_app.routes}
    assert "/" in inner, f"MCP 子应用没有挂在根路径上（E1 回归）：{sorted(inner)}"


def test_mcp_is_not_public():
    """🔴 绝不把 `/mcp` 加进公开面 —— 它默认受保护正是我们要的。"""
    assert "/mcp" not in _PUBLIC_EXACT
    assert "/mcp/" not in _PUBLIC_EXACT
    assert not any("/mcp".startswith(p) for p in _PUBLIC_PREFIXES), "有公开前缀把 /mcp 盖进去了"


def test_mcp_without_token_is_401_not_200():
    """R2：子应用必须落在 `TenantMiddleware` 后面。没有凭据 ⇒ 401，不是 MCP 层自己回。

    ⚠️ 这里**故意不用** `with TestClient(...)`：401 是中间件在 MCP 子应用之前就发出的，
    根本进不到 session manager，所以不需要 lifespan；而 `with` 会跑**完整**的应用
    lifespan（拉调度器），既慢又和 `mcp_client` 抢那个进程单例。"""
    r = TestClient(app, base_url=_ALLOWED_BASE).post("/mcp", json=_JUNK)
    assert r.status_code == 401, f"/mcp 绕过了租户中间件：{r.status_code} {r.text[:200]}"


def test_401_does_not_advertise_www_authenticate():
    """§5.3：我们只支持 static token，就不该发 `WWW-Authenticate` 把客户端引向 OAuth。"""
    r = TestClient(app, base_url=_ALLOWED_BASE).post("/mcp", json=_JUNK)
    assert r.status_code == 401
    assert "www-authenticate" not in {k.lower() for k in r.headers}


# ══ 2. 带凭据时确实走到了 MCP 子应用（E1 路径翻倍 / E3 host 保护）════

def test_authenticated_request_actually_reaches_mcp_subapp(mcp_client):
    """带真 key + 畸形 body ⇒ 状态码**既不是 401（没被中间件吞）、也不是 404（路径没翻倍）、
    也不是 421（host 保护已配）**。畸形请求本身该得什么码是 SDK 的事，这里只要证明
    「请求抵达了 MCP 层」。
    """
    with mcp_client(headers=_auth("mcp_probe")) as c:
        r = c.post("/mcp", json=_JUNK)
    assert r.status_code not in (401, 404, 421), (
        f"请求没有抵达 MCP 子应用（{r.status_code}）：路径翻倍 / 未配 host / 被中间件拦了"
    )


def test_mcp_trailing_slash_also_served(mcp_client):
    """`/mcp` 与 `/mcp/` 都要能进。

    E16：Starlette 的 `Mount` 只匹配带斜杠的形式，裸 `/mcp` 会回 307；而 httpx 默认
    `follow_redirects=False` ⇒ 客户端直接失败。我们改用 Route + shim 就是为了消掉跳转。
    """
    with mcp_client(headers=_auth("mcp_probe_slash")) as c:
        r = c.post("/mcp/", json=_JUNK)
    assert r.status_code not in (401, 404, 421), f"/mcp/ 不通：{r.status_code}"


def test_unknown_host_is_421_positive_control(mcp_client):
    """正向对照：**陌生 Host 必须 421**。

    没有这条，上面「不是 421」可能只是因为这项保护**根本没生效** —— 那反而更糟，
    等于任何 Host 都能打进来（DNS rebinding）。
    """
    with mcp_client(base_url="http://evil.example.com", headers=_auth("mcp_probe_host")) as c:
        r = c.post("/mcp", json=_JUNK)
    assert r.status_code == 421, (
        f"陌生 Host 没有被 DNS-rebinding 保护挡下（{r.status_code}）—— allowed_hosts 形同虚设"
    )


def test_allowed_hosts_has_no_wildcard():
    """🔴 `allowed_hosts` **没有通配**：写 `*` 一个 host 都匹配不上（E15）。

    这条防的是「想省事写个星号」的改动 —— 它会让配置看着更宽松，实际是**全部 421**。
    """
    from octoever.config import settings
    hosts = settings.mcp_allowed_hosts_list
    assert hosts, "allowed_hosts 为空 ⇒ 所有请求都会 421"
    assert "*" not in hosts, "allowed_hosts 里出现了 *，而 SDK 不支持通配"

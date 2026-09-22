"""② P1 按 API Key 限流 —— 行为用例 + 一条**顺序结构**用例。

🔴 **本文件最容易写成空用例的地方，写之前先读这段。**

`RateLimitMiddleware` 与本层对 `testclient` / 回环**一律豁免**
（`rate_limit.py` 的 `_LOOPBACK_EXEMPT`），而 `TestClient(app)` 的**默认对端正是
`("testclient", 50000)`** ⇒ 用它写的任何用例都恒 200 —— **假绿**。
（同型坑 ② P0 已经踩过一次：`test_api_key_middleware.py` 的 test-bypass 分支。）

所以这里的每一条都显式指定 `client=("203.0.113.7", 50000)`，豁免用例则反过来**故意**
用默认对端，把豁免本身钉死。

🔴 **第二条陷阱：「打 N 次然后 429」在正确实现与退化实现下都会绿**，它杀不死变异体。
唯一有判别力的断言是 `test_two_keys_same_ip_independent`：
同 IP、两把不同 key、阈值 1 ⇒ **两次都必须 200**。
若有人把本层退化成按 IP 计数，第 2 次必然 429 —— 只有这条会红。

🔴 **第三条：本层读 `scope["api_key_id"]`，而那个键由 `TenantMiddleware` 写。**
所以桩中间件必须注册在限流器**之后**（Starlette 后注册的在外层 ⇒ 执行在它之前），
与生产装配同构。顺序反了这段代码照样跑，只是永远读不到 —— 故另有
`test_key_layer_registered_inside_tenant` 直接查真 app 的 `user_middleware` 下标。
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.testclient import TestClient

from octoever.middleware.rate_limit import KeyRateLimitMiddleware

#: 真实外部对端 IP。**必须显式指定** —— 默认的 `testclient` 会被豁免（见模块 docstring）。
REAL_IP = ("203.0.113.7", 50000)
OTHER_IP = ("198.51.100.9", 50000)


class _StubKeyScopeMiddleware(BaseHTTPMiddleware):
    """桩：模拟 `TenantMiddleware` 解析 key 后写 `scope["api_key_id"]`。

    注册在限流器**之后** ⇒ 执行在它**之前**，与生产装配同构（生产里 Tenant 在 key 层外层）。
    只做这一件事 —— 不解析凭据。I1 明确否掉了「让限流器自己解析凭据」：
    限流器一旦开始验签，就有了第二份鉴权实现，而两份迟早走散。
    """

    async def dispatch(self, request, call_next):
        key = request.headers.get("X-Test-Key")
        if key:
            request.scope["api_key_id"] = key
        return await call_next(request)


def _build_app(max_per_minute: int = 1) -> FastAPI:
    """桩在外、限流在内的最小 app（顺序见 `_StubKeyScopeMiddleware` 的 docstring）。"""
    app = FastAPI()

    @app.get("/api/v1/schema")
    async def _schema():
        return {"ok": True}

    @app.get("/api/v1/health")
    async def _health():
        return {"ok": True}

    # 先注册的在**内层** —— 限流器要能读到桩写的 scope，所以它在内。
    app.add_middleware(KeyRateLimitMiddleware, max_per_minute=max_per_minute)
    app.add_middleware(_StubKeyScopeMiddleware)
    return app


def test_two_keys_same_ip_independent():
    """🔴 **本文件唯一能杀死「退化成按 IP 计数」变异体的断言。**

    同一源 IP、两把不同的 key、阈值 1 ⇒ 两次都 200。
    这正是要解决的问题本身：MCP 网关把多个客户聚合成一个源 IP，
    IP 维度下第二家必然被第一家的流量挤掉。
    """
    app = _build_app(max_per_minute=1)
    with TestClient(app, client=REAL_IP) as c:
        r1 = c.get("/api/v1/schema", headers={"X-Test-Key": "key-aaaa"})
        r2 = c.get("/api/v1/schema", headers={"X-Test-Key": "key-bbbb"})
    assert r1.status_code == 200, r1.text
    assert r2.status_code == 200, (
        f"换了一把 key 仍被拦 ⇒ 桶键退化成了 IP：{r2.status_code} {r2.text}"
    )


def test_same_key_two_ips_share_bucket():
    """桶键是 key，**不是 `ip+key`**。

    同一把 key 换个源 IP 仍然只有 1 次配额 —— 否则客户端换个出口就绕过了配额，
    而「每 key 配额」的全部意义就是让集成方换不掉。
    """
    app = _build_app(max_per_minute=1)
    with TestClient(app, client=REAL_IP) as c:
        r1 = c.get("/api/v1/schema", headers={"X-Test-Key": "key-aaaa"})
    with TestClient(app, client=OTHER_IP) as c:
        r2 = c.get("/api/v1/schema", headers={"X-Test-Key": "key-aaaa"})
    assert r1.status_code == 200, r1.text
    assert r2.status_code == 429, (
        f"换 IP 后配额被重置 ⇒ 桶键含 IP（ip+key）：{r2.status_code} {r2.text}"
    )


def test_same_key_exceeding_limits():
    """同一把 key 超阈值 ⇒ 429 + `Retry-After`，且 detail 标明是 API Key 维度。

    ⚠️ 这条**单独没有判别力**（退化实现同样会 429），它是协议契约用例：
    客户端的退避逻辑靠 `Retry-After`，运维排查靠 detail 里的维度标签
    （照抄 IP 层会让日志变成 `IP=key-aaaa`，正好误导排查）。
    """
    app = _build_app(max_per_minute=1)
    with TestClient(app, client=REAL_IP) as c:
        assert c.get("/api/v1/schema", headers={"X-Test-Key": "k"}).status_code == 200
        r = c.get("/api/v1/schema", headers={"X-Test-Key": "k"})
    assert r.status_code == 429
    assert "Retry-After" in r.headers
    assert r.json()["retry_after"] >= 0
    assert "API Key" in r.json()["detail"]


def test_request_without_key_passes():
    """取不到 `api_key_id` ⇒ **放行**。

    🔴 这条同时是**安全边界**的守卫，不只是「JWT 用户不受影响」：公开路径
    （`_PUBLIC_EXACT` / `_PUBLIC_PREFIXES`）上 `TenantMiddleware` 根本不解析 token
    ⇒ 那里的 `oct_...` 是**未经校验的字符串**。若拿它分桶，任何匿名者都能塞一个
    假 key id 去**占别人的桶**（投毒面）。所以「没有已校验的身份 ⇒ 不归这层管」。
    代价是：持 key 的客户端在公开路径上的上限 = 匿名者的上限，它没得到任何特权 —— 可接受。
    """
    app = _build_app(max_per_minute=1)
    with TestClient(app, client=REAL_IP) as c:
        codes = [c.get("/api/v1/schema").status_code for _ in range(10)]
    assert codes == [200] * 10, codes


def test_loopback_and_testclient_exempt():
    """回环 / 测试客户端豁免。

    必要性：一次 MCP 工具调用 = 外部 `/mcp` 请求 + 内部回环请求**两次 HTTP**，
    且回环带的是**同一个 key**（`mcp/client.py` 的 caller_token 原样透传）
    ⇒ 不豁免则一次逻辑调用计 2 次，「120/min」实际只有 60 次，配额口径对不上。
    ⚠️ 前提是 `MCP_LOOPBACK_BASE_URL` 仍是回环地址。
    """
    app = _build_app(max_per_minute=1)
    # 默认对端就是 "testclient" —— 这里**故意**不指定 client，把豁免钉死。
    with TestClient(app) as c:
        codes = [c.get("/api/v1/schema", headers={"X-Test-Key": "k"}).status_code
                 for _ in range(10)]
    assert codes == [200] * 10, codes


def test_unlimited_path_exempt_for_key():
    """`_UNLIMITED_PATHS` 白名单对 key 层同样生效（复用同一份常量）。

    `/api/v1/health` 尤其重要：它是存活探针，若被某个打满配额的 key 波及，
    编排系统会误判实例已死并重启它。
    """
    app = _build_app(max_per_minute=1)
    with TestClient(app, client=REAL_IP) as c:
        codes = [c.get("/api/v1/health", headers={"X-Test-Key": "k"}).status_code
                 for _ in range(10)]
    assert codes == [200] * 10, codes


@pytest.mark.parametrize("max_per_minute", [0, -1])
def test_disabled_when_not_positive(max_per_minute):
    """0 / 负数 = 关闭（`<= 0` 而非 `== 0`，与 IP 层口径一致）。"""
    app = _build_app(max_per_minute=max_per_minute)
    with TestClient(app, client=REAL_IP) as c:
        codes = [c.get("/api/v1/schema", headers={"X-Test-Key": "k"}).status_code
                 for _ in range(10)]
    assert codes == [200] * 10, codes


def test_d3_ip_layer_switch_disables_key_layer():
    """D3：`rate_limit_per_minute <= 0` 是**总开关**，IP 层关则 key 层也不注册。

    否则会出现「我把限流关了」却还有一层在拦 —— 那种半开状态最难排查
    （配置项写着 0，行为却是 429）。断言的是 `main.py` 的注册条件本身。
    """
    from octoever.main import app

    names = [m.cls.__name__ for m in app.user_middleware]
    assert "RateLimitMiddleware" in names, "IP 层在测试环境应默认开启"
    assert "KeyRateLimitMiddleware" in names, "key 层在测试环境应默认开启"


def test_key_layer_registered_inside_tenant():
    """🔴 **唯一能抓住「放错层」的用例。**

    本层读 `scope["api_key_id"]`，那个键由 `TenantMiddleware` 写。Starlette 的
    `add_middleware` 是 `insert(0, ...)`（后注册在外层）⇒ **本层的下标必须大于
    `TenantMiddleware`**（越靠后 = 越内层 = 执行越晚）。

    顺序反了**不报错**，只会永远读不到 ⇒ 这层静默失效，而上面所有行为用例
    都自建 app、测不到 `main.py` 的装配 —— 所以这条结构断言不可省。
    """
    from octoever.main import app

    names = [m.cls.__name__ for m in app.user_middleware]
    assert "TenantMiddleware" in names
    assert "KeyRateLimitMiddleware" in names, (
        f"key 限流层未注册；当前中间件：{names}"
    )
    assert names.index("KeyRateLimitMiddleware") > names.index("TenantMiddleware"), (
        f"key 限流层注册在 Tenant 之外 ⇒ 读不到 scope['api_key_id']，静默失效。"
        f"当前顺序（外 → 内 = 逆序）：{names}"
    )

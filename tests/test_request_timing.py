"""`middleware/timing.py` 的判据（慢请求可见性）。

钉四件事：
  ① `Server-Timing` 头真的发出去了，且**是 append 不是覆盖**（别的层可能已经写过）；
  ② 慢请求只记 `/api/` —— 静态资源/健康检查不刷屏；
  ③ 阈值可调，且记的是**服务端耗时**（毫秒级，不是 0 也不是秒）；
  ④ 🔴 **纯 ASGI，不缓冲响应体**：SSE 那四条流必须一条一条地出去。
     `BaseHTTPMiddleware` 会在这里把流包成一层异步迭代 —— 这是本仓最容易被"测试全绿"
     掩盖的破坏（TestClient 一次性读完，恰好最不敏感）。
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from octoever.middleware import timing


def _scope(path: str = "/api/v1/x", type_: str = "http") -> dict:
    return {"type": type_, "method": "GET", "path": path, "headers": []}


async def _call(app, scope=None, *messages):
    """跑一遍 ASGI 中间件，返回 (收到的消息列表, send 调用次数)。"""
    scope = scope or _scope()
    got = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(m):
        got.append(m)

    await app(scope, receive, send)
    return got


def _app(*messages):
    async def app(scope, receive, send):
        for m in messages:
            await send(m)

    return app


START = {"type": "http.response.start", "status": 200, "headers": []}
BODY_1 = {"type": "http.response.body", "body": b"a", "more_body": True}
BODY_2 = {"type": "http.response.body", "body": b"b", "more_body": False}


def test_server_timing_header_is_added():
    got = asyncio.run(_call(timing.RequestTimingMiddleware(_app(START, BODY_2))))
    headers = dict(got[0]["headers"])
    val = headers[b"server-timing"].decode()
    assert val.startswith("app;dur=")
    assert float(val.split("=", 1)[1]) >= 0.0


def test_existing_server_timing_is_appended_not_overwritten():
    """别的层（例如未来的 LLM 计时）写了 `Server-Timing` 时不能把它吃掉。"""
    start = {"type": "http.response.start", "status": 200,
             "headers": [(b"server-timing", b"llm;dur=5")]}
    got = asyncio.run(_call(timing.RequestTimingMiddleware(_app(start, BODY_2))))
    vals = [v for k, v in got[0]["headers"] if k == b"server-timing"]
    assert len(vals) == 2, vals
    assert b"llm;dur=5" in vals
    assert any(v.startswith(b"app;dur=") for v in vals)


def test_streaming_body_is_not_buffered():
    """🔴 每条 body 消息必须**原样逐条**穿过（同一对象），且次序不变。"""
    got = asyncio.run(_call(
        timing.RequestTimingMiddleware(_app(START, BODY_1, BODY_2))))
    assert [m["type"] for m in got] == [
        "http.response.start", "http.response.body", "http.response.body"]
    assert got[1] is BODY_1 and got[2] is BODY_2, "body 被复制/重组了 ⇒ SSE 会被攒着"


def test_lifespan_scope_passes_through_untouched():
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["type"])

    asyncio.run(timing.RequestTimingMiddleware(app)(
        {"type": "lifespan"}, None, None))
    assert seen == ["lifespan"]


def test_slow_api_request_logs_a_warning(monkeypatch, caplog):
    monkeypatch.setattr(timing, "SLOW_REQUEST_MS", 0.0)
    with caplog.at_level(logging.WARNING, logger=timing.__name__):
        asyncio.run(_call(timing.RequestTimingMiddleware(_app(START, BODY_2)),
                          _scope("/api/v1/stats/bigscreen")))
    hits = [r for r in caplog.records if "慢请求" in r.getMessage()]
    assert hits, "超过阈值却没有任何日志 —— 这一批就等于没做"
    assert "/api/v1/stats/bigscreen" in hits[0].getMessage()


def test_non_api_paths_stay_quiet(monkeypatch, caplog):
    """静态资源与 `/healthz` 慢不慢没人关心，别把日志刷成噪声。"""
    monkeypatch.setattr(timing, "SLOW_REQUEST_MS", 0.0)
    with caplog.at_level(logging.WARNING, logger=timing.__name__):
        asyncio.run(_call(timing.RequestTimingMiddleware(_app(START, BODY_2)),
                          _scope("/healthz")))
    assert not [r for r in caplog.records if "慢请求" in r.getMessage()]


def test_threshold_is_respected(monkeypatch, caplog):
    """远高于阈值的正常工作不能被记成慢请求（否则恒定刷屏）。"""
    monkeypatch.setattr(timing, "SLOW_REQUEST_MS", 1e9)
    with caplog.at_level(logging.WARNING, logger=timing.__name__):
        asyncio.run(_call(timing.RequestTimingMiddleware(_app(START, BODY_2))))
    assert not [r for r in caplog.records if "慢请求" in r.getMessage()]


@pytest.mark.parametrize("path", ["/healthz", "/api/v1/auth/me"])
def test_real_app_exposes_the_header(path):
    """走真实路由（含 Tenant 鉴权与外层中间件）也得有这条头。

    ⛔ 不开 lifespan（不用 `with TestClient(...)`）：这里只量中间件，不需要起库。
    `/api/v1/auth/me` 无 token ⇒ 401，**照样要有头** —— 鉴权失败那一段同样耗时间。
    """
    from fastapi.testclient import TestClient

    from octoever.main import app

    r = TestClient(app).get(path)
    assert "server-timing" in r.headers
    assert r.headers["server-timing"].startswith("app;dur=")

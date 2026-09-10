"""P2-② 反爬测试 —— 代理池 / 登录态(Cookie+表单会话) / 无头浏览器(懒加载降级)。

- fetcher 级：monkeypatch `httpx.AsyncClient` 为 FakeClient（记录构造 kwargs 与调用序），
  验证代理池构建/轮询/故障切换、Cookie 头注入、表单登录一次+会话 Cookie、渲染降级；
- 引擎接线：monkeypatch `octoever.crawl.engine.CrawlFetcher` 捕获 kwargs，断言反爬配置透传 + 结尾 close；
- source_store / routes：meta 库临时 SQLite + TestClient，验证新字段持久化与读回；
- compliance：探测带 proxy + Cookie（同一 FakeClient 通道）。
"""

import asyncio
from types import SimpleNamespace

import pytest

from octoever.crawl.compliance import run_auto_check
from octoever.crawl.engine import run_crawl
from octoever.crawl.fetcher import CrawlFetcher


# ───────────────────────── 桩：httpx.AsyncClient 替身 ─────────────────────────

class FakeClient:
    """httpx.AsyncClient 替身：记录构造 kwargs + 调用序；可配置故障/登录响应。"""

    instances: list = []
    login_status = 200
    login_cookies: dict = {"session": "sess123"}

    def __init__(self, **kw):
        self.kw = kw
        self.calls: list = []  # (method, url, kwargs)
        self.fail_urls: set = set()
        FakeClient.instances.append(self)

    async def get(self, url, **kw):
        self.calls.append(("GET", url, kw))
        if self.fail_urls and url in self.fail_urls:
            raise ConnectionError("conn refused")
        return SimpleNamespace(status_code=200,
                               headers={"content-type": "text/html; charset=utf-8"},
                               content=b"<html><body>ok</body></html>",
                               text="<html><body>ok</body></html>")

    async def post(self, url, **kw):
        self.calls.append(("POST", url, kw))
        return SimpleNamespace(status_code=FakeClient.login_status,
                               cookies=dict(FakeClient.login_cookies))

    async def aclose(self):
        self.closed = True

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


@pytest.fixture
def fake_http(monkeypatch):
    """把全局 httpx.AsyncClient 换成 FakeClient（fetcher 内部 `import httpx` 拿到的同一模块）。"""
    FakeClient.instances = []
    FakeClient.login_status = 200
    FakeClient.login_cookies = {"session": "sess123"}
    monkeypatch.setattr("httpx.AsyncClient", FakeClient)
    return FakeClient


async def _noop(*a, **k):
    pass


# ───────────────────────── 代理池 ─────────────────────────

class TestProxyPool:
    def test_builds_one_client_per_proxy(self, fake_http):
        f = CrawlFetcher(proxies=["http://p1", "http://p2"], retries=0)
        assert [c.kw.get("proxy") for c in FakeClient.instances] == ["http://p1", "http://p2"]
        asyncio.run(f.close())

    def test_legacy_single_proxy_merged(self, fake_http):
        CrawlFetcher(proxy="http://p0", retries=0)
        assert [c.kw.get("proxy") for c in FakeClient.instances] == ["http://p0"]

    def test_round_robin_rotation(self, fake_http):
        f = CrawlFetcher(proxies=["http://p1", "http://p2"], retries=0)
        asyncio.run(f.fetch("https://x.com/a"))
        asyncio.run(f.fetch("https://x.com/b"))
        getters = [c for c in FakeClient.instances if c.calls and c.calls[0][0] == "GET"]
        assert [g.calls[0][1] for g in getters] == ["https://x.com/a", "https://x.com/b"]
        asyncio.run(f.close())

    def test_failover_to_next_proxy(self, fake_http, monkeypatch):
        monkeypatch.setattr("octoever.crawl.fetcher.asyncio.sleep", _noop)
        f = CrawlFetcher(proxies=["http://p1", "http://p2"], retries=1)
        first, second = FakeClient.instances[0], FakeClient.instances[1]
        first.fail_urls = {"https://x.com/a"}
        status, _ = asyncio.run(f.fetch("https://x.com/a"))
        assert status == 200
        assert second.calls[0][1] == "https://x.com/a"  # 故障切换到下一代理
        assert first.calls[0][1] == "https://x.com/a"   # 首个代理确实先试了
        asyncio.run(f.close())

    def test_engine_passes_proxy_config(self, tmp_path, monkeypatch):
        from octoever.crawl import engine as _engine

        class RecFetcher:
            last_kw = {}
            closed = False

            def __init__(self, **kw):
                RecFetcher.last_kw = kw
                RecFetcher.closed = False

            async def fetch(self, url):
                return 200, "<html><head><title>t</title></head><body>ok</body></html>"

            async def close(self):
                RecFetcher.closed = True

        monkeypatch.setattr(_engine, "CrawlFetcher", RecFetcher)
        src = {
            "id": "cs_anti", "name": "反爬源", "status": "approved", "enabled": True,
            "type": "single_page", "seeds": ["https://example.com/page"],
            "allowed_domains": ["example.com"], "respect_robots": False,
            "user_agent": "Bot/1.0",
            "fetch": {"rate_per_min": 0, "timeout": 5, "retry": 1, "proxy": "",
                      "proxies": ["http://p1", "http://p2"],
                      "cookies": {"sid": "abc"}, "login": {"url": "https://example.com/l", "form": {"u": "x"}},
                      "render": "playwright"},
            "parse": {"selector": "", "content_selector": "", "pagination": ""},
            "raw_retention_days": 7,
        }
        items = asyncio.run(run_crawl(src, raw_root=str(tmp_path), rate_per_min=0, tenant_id="default"))
        assert len(items) == 1
        kw = RecFetcher.last_kw
        assert kw["proxies"] == ["http://p1", "http://p2"]
        assert kw["cookies"] == {"sid": "abc"}
        assert kw["login"] == {"url": "https://example.com/l", "form": {"u": "x"}}
        assert kw["render"] == "playwright"
        assert RecFetcher.closed  # run_crawl 自建 fetcher 结尾关闭

    def test_engine_legacy_single_proxy(self, tmp_path, monkeypatch):
        from octoever.crawl import engine as _engine

        class RecFetcher:
            last_kw = {}

            def __init__(self, **kw):
                RecFetcher.last_kw = kw

            async def fetch(self, url):
                return 200, "<html><body>ok</body></html>"

            async def close(self):
                pass

        monkeypatch.setattr(_engine, "CrawlFetcher", RecFetcher)
        src = {
            "id": "cs_anti2", "name": "反爬源2", "status": "approved", "enabled": True,
            "type": "single_page", "seeds": ["https://example.com/page"],
            "allowed_domains": ["example.com"], "respect_robots": False,
            "user_agent": "Bot/1.0",
            "fetch": {"rate_per_min": 0, "proxy": "http://legacy:1"},
            "parse": {}, "raw_retention_days": 7,
        }
        asyncio.run(run_crawl(src, raw_root=str(tmp_path), rate_per_min=0, tenant_id="default"))
        assert RecFetcher.last_kw["proxies"] == ["http://legacy:1"]


# ───────────────────────── 登录态：静态 Cookie + 表单自动登录 ─────────────────────────

class TestCookiesAndLogin:
    def test_static_cookies_sent_as_header(self, fake_http):
        f = CrawlFetcher(cookies={"sessionid": "abc"}, retries=0)
        asyncio.run(f.fetch("https://x.com/"))
        get = FakeClient.instances[0].calls[0]
        assert get[2]["headers"]["Cookie"] == "sessionid=abc"
        asyncio.run(f.close())

    def test_login_posts_once_and_session_cookie_attached(self, fake_http):
        f = CrawlFetcher(login={"url": "https://x.com/login", "form": {"user": "u", "pass": "p"}}, retries=0)
        asyncio.run(f.fetch("https://x.com/a"))
        asyncio.run(f.fetch("https://x.com/b"))
        posts = [c for c in FakeClient.instances if c.calls and c.calls[0][0] == "POST"]
        assert len(posts) == 1  # 登录只发生一次
        assert posts[0].calls[0][1] == "https://x.com/login"
        assert posts[0].calls[0][2]["data"] == {"user": "u", "pass": "p"}
        gets = [c for c in FakeClient.instances if c.calls and c.calls[0][0] == "GET"]
        assert gets[0].calls[0][2]["headers"]["Cookie"] == "session=sess123"
        asyncio.run(f.close())

    def test_login_failure_continues_without_session(self, fake_http):
        fake_http.login_status = 401
        f = CrawlFetcher(login={"url": "https://x.com/login", "form": {}}, retries=0)
        status, _ = asyncio.run(f.fetch("https://x.com/"))
        assert status == 200  # 登录失败不打断抓取
        gets = [c for c in FakeClient.instances if c.calls and c.calls[0][0] == "GET"]
        assert gets, "应有一次 GET 抓取"
        assert "Cookie" not in gets[0].calls[0][2]["headers"]
        asyncio.run(f.close())

    def test_static_cookies_plus_login_combined(self, fake_http):
        f = CrawlFetcher(cookies={"pre": "1"},
                         login={"url": "https://x.com/login", "form": {"user": "u"}}, retries=0)
        asyncio.run(f.fetch("https://x.com/"))
        get = [c for c in FakeClient.instances if c.calls and c.calls[0][0] == "GET"][0]
        cookie = get.calls[0][2]["headers"]["Cookie"]
        assert "pre=1" in cookie and "session=sess123" in cookie
        asyncio.run(f.close())


# ───────────────────────── 无头浏览器：懒加载 + 降级 ─────────────────────────

class FakeRenderer:
    instances = []

    def __init__(self):
        self.closed = False
        self.fetched = []
        FakeRenderer.instances.append(self)

    async def fetch(self, url, *, timeout, render_wait=0.0):
        self.fetched.append((url, timeout))
        return 200, "<html>rendered</html>"

    async def close(self):
        self.closed = True


class RaisingRenderer:
    """playwright 未安装 → fetch 抛 ImportError，触发降级。"""

    async def fetch(self, url, *, timeout, render_wait=0.0):
        raise ImportError("No module named 'playwright'")


class TestRender:
    def test_default_no_render_uses_httpx(self, fake_http):
        f = CrawlFetcher(render="", retries=0)
        status, _ = asyncio.run(f.fetch("https://x.com/"))
        assert status == 200
        assert FakeClient.instances[0].calls[0][0] == "GET"
        asyncio.run(f.close())

    def test_render_routes_to_renderer(self, fake_http, monkeypatch):
        monkeypatch.setattr("octoever.crawl.renderer.PlaywrightRenderer", FakeRenderer)
        f = CrawlFetcher(render="playwright", retries=0)
        status, body = asyncio.run(f.fetch("https://x.com/"))
        assert (status, body) == (200, "<html>rendered</html>")
        assert FakeRenderer.instances[0].fetched == [("https://x.com/", 15.0)]
        assert not FakeClient.instances[0].calls  # 没走 httpx GET
        asyncio.run(f.close())

    def test_render_missing_degrades_to_httpx(self, fake_http, monkeypatch):
        monkeypatch.setattr("octoever.crawl.renderer.PlaywrightRenderer", RaisingRenderer)
        f = CrawlFetcher(render="playwright", retries=0)
        status, _ = asyncio.run(f.fetch("https://x.com/"))
        assert status == 200
        assert f._render == ""  # 永久降级，后续不再走渲染
        assert FakeClient.instances[0].calls[0][0] == "GET"
        asyncio.run(f.close())

    def test_close_closes_renderer(self, monkeypatch):
        monkeypatch.setattr("octoever.crawl.renderer.PlaywrightRenderer", FakeRenderer)
        f = CrawlFetcher(render="playwright", retries=0)
        asyncio.run(f.fetch("https://x.com/"))
        asyncio.run(f.close())
        assert FakeRenderer.instances[0].closed


# ───────────────────────── compliance 探测同通道 ─────────────────────────

class TestComplianceProbe:
    def test_probe_honors_proxy_and_cookies(self, fake_http):
        source = {
            "name": "反爬合规源", "type": "single_page",
            "seeds": ["https://example.com/page"], "allowed_domains": ["example.com"],
            "user_agent": "Bot/1.0",
            "fetch": {"proxy": "", "proxies": ["http://p1"], "cookies": {"sid": "x"},
                      "timeout": 5},
            "parse": {},
        }
        result = asyncio.run(run_auto_check(source))
        assert result["ok"] is True
        assert any(c.kw.get("proxy") == "http://p1" for c in FakeClient.instances)
        assert any(
            c.calls and "Cookie" in c.calls[0][2].get("headers", {}) and c.calls[0][2]["headers"]["Cookie"] == "sid=x"
            for c in FakeClient.instances
        )


# ───────────────────────── source_store / routes 持久化 ─────────────────────────

@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()


_ANTI_FETCH = {
    "rate_per_min": 10, "timeout": 9, "proxy": "", "retry": 2,
    "proxies": ["http://p1:1", "http://p2:2"],
    "cookies": {"sid": "abc"}, "login": {"url": "https://x.com/login", "form": {"user": "u"}},
    "render": "playwright",
}


class TestSourceStore:
    def test_create_persists_anticrawl_fetch_fields(self):
        from octoever.crawl.source_store import get_crawl_source_store
        store = get_crawl_source_store()
        created = store.create("default", {
            "name": "反爬源", "type": "single_page",
            "seeds": ["https://example.com/page"], "allowed_domains": ["example.com"],
            "fetch": dict(_ANTI_FETCH),
        }, "tester")
        got = store.get("default", created["id"])
        assert got["fetch"]["proxies"] == _ANTI_FETCH["proxies"]
        assert got["fetch"]["cookies"] == _ANTI_FETCH["cookies"]
        assert got["fetch"]["login"] == _ANTI_FETCH["login"]
        assert got["fetch"]["render"] == "playwright"

    def test_update_merges_anticrawl_fetch_fields(self):
        from octoever.crawl.source_store import get_crawl_source_store
        store = get_crawl_source_store()
        created = store.create("default", {
            "name": "反爬源", "type": "single_page",
            "seeds": ["https://example.com/page"], "allowed_domains": ["example.com"],
        }, "tester")
        store.update("default", created["id"], {"fetch": {"proxies": ["http://p3"], "cookies": {"sid": "z"}, "render": "playwright"}})
        got = store.get("default", created["id"])
        assert got["fetch"]["proxies"] == ["http://p3"]
        assert got["fetch"]["cookies"] == {"sid": "z"}
        assert got["fetch"]["render"] == "playwright"
        assert got["fetch"]["rate_per_min"] == 120  # 旧字段保留（默认档 = config 键 120）


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-anticrawl"


class TestRoutes:
    def _users(self):
        from octoever.auth.user_store import UserStore
        UserStore().create("anti_sa", "AntiSa@12345", "default", role="super_admin")

    def _token(self):
        from octoever.auth.jwt_handler import create_token
        return create_token("anti_sa", "default", "super_admin")

    def _client(self):
        from octoever.main import app
        from fastapi.testclient import TestClient
        return TestClient(app)

    def test_create_and_readback_anticrawl_fields(self, _jwt_secret):
        self._users()
        token = self._token()
        c = self._client()
        r = c.post("/api/v1/crawl/sources",
                   headers={"Authorization": f"Bearer {token}"},
                   json={"name": "反爬路由源", "type": "single_page",
                         "seeds": ["https://example.com/page"], "allowed_domains": ["example.com"],
                         "fetch": dict(_ANTI_FETCH)})
        assert r.status_code == 200, r.text
        body = r.json()
        # A1 起 API 响应脱敏：凭据类字段回显空值，非凭据（render）保留
        assert body["fetch"]["proxies"] == []
        assert body["fetch"]["cookies"] == {}
        assert body["fetch"]["login"] == {}
        assert body["fetch"]["render"] == "playwright"
        # 存量仍含完整凭据（引擎链路照常可用）
        from octoever.crawl.source_store import get_crawl_source_store
        stored = get_crawl_source_store().get("default", body["id"])
        assert stored["fetch"]["proxies"] == _ANTI_FETCH["proxies"]
        assert stored["fetch"]["cookies"] == _ANTI_FETCH["cookies"]
        assert stored["fetch"]["login"] == _ANTI_FETCH["login"]
        # GET 读回同样脱敏
        r2 = c.get(f"/api/v1/crawl/sources/{body['id']}", headers={"Authorization": f"Bearer {token}"})
        assert r2.status_code == 200
        assert r2.json()["fetch"]["proxies"] == []

    def test_update_anticrawl_fields(self, _jwt_secret):
        self._users()
        token = self._token()
        c = self._client()
        r = c.post("/api/v1/crawl/sources",
                   headers={"Authorization": f"Bearer {token}"},
                   json={"name": "反爬路由源2", "type": "single_page",
                         "seeds": ["https://example.com/page"], "allowed_domains": ["example.com"]})
        sid = r.json()["id"]
        r2 = c.put(f"/api/v1/crawl/sources/{sid}",
                   headers={"Authorization": f"Bearer {token}"},
                   json={"name": "反爬路由源2", "type": "single_page",
                         "seeds": ["https://example.com/page"], "allowed_domains": ["example.com"],
                         "fetch": {"proxies": ["http://p9"], "render": "playwright"}})
        assert r2.status_code == 200, r2.text
        assert r2.json()["fetch"]["proxies"] == []  # 脱敏回显
        # 存量更新生效（非空值覆盖，A1 写侧保留语义不丢凭据）
        from octoever.crawl.source_store import get_crawl_source_store
        stored = get_crawl_source_store().get("default", sid)
        assert stored["fetch"]["proxies"] == ["http://p9"]
        assert r2.json()["fetch"]["render"] == "playwright"

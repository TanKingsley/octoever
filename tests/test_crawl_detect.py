"""URL 自动识别测试（E3 / gaps doc A+B）—— detect.analyze / recommend_template 单元 + /crawl/detect 路由。

- 单元层：类型判定（list_page / single_page / sitemap / api）、标题提取、模板推荐；
- 路由层：SSRF / 黑名单 400、editor+ 鉴权、抓取成功/失败两分支（monkeypatch CrawlFetcher，不真联网）。
"""

import pytest

from octoever.crawl.detect import analyze, recommend_template


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()


def _list_html(n=10, host="example.com"):
    links = "".join(f'<a href="https://{host}/item/{i}">{i}</a>' for i in range(n))
    return f"<html><head><title>测试站公告列表</title></head><body>{links}</body></html>"


# ───────────────────────── 类型判定 + 标题（单元） ─────────────────────────

class TestAnalyze:
    def test_list_page(self):
        info = analyze("https://example.com/list", 200, _list_html())
        assert info["type"] == "list_page"
        assert info["title"] == "测试站公告列表"
        assert info["stats"]["links"] == 10

    def test_single_page_few_links(self):
        html = "<html><head><title>关于我们</title></head><body>" \
               '<a href="https://example.com/a">a</a><a href="https://example.com/b">b</a>' \
               "</body></html>"
        info = analyze("https://example.com/about", 200, html)
        assert info["type"] == "single_page"

    def test_same_host_only_and_dedup(self):
        html = "<html><head><title>X</title></head><body>" \
               '<a href="/i/1">1</a><a href="https://example.com/i/1">1 again</a>' \
               '<a href="https://other.com/x">外链</a><a href="#top">锚点</a></body></html>'
        info = analyze("https://example.com/list", 200, html)
        assert info["type"] == "single_page"
        assert info["stats"]["links"] == 1  # 相对+绝对同 URL 去重，外链/锚点剔除

    def test_json_api(self):
        info = analyze("https://example.com/api/list", 200, '{"data": [1, 2]}')
        assert info["type"] == "api"
        assert info["stats"]["format"] == "json"

    def test_sitemap(self):
        xml = '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' \
              "<url><loc>https://example.com/a</loc></url></urlset>"
        info = analyze("https://example.com/sitemap.xml", 200, xml)
        assert info["type"] == "sitemap"
        assert info["stats"]["format"] == "xml"


# ───────────────────────── 模板推荐（单元） ─────────────────────────

class TestRecommendTemplate:
    def test_gov_domain(self):
        assert recommend_template("www.xxx.gov.cn", "list_page", "通知公告") == "gov_notice"
        assert recommend_template("www.some.gov", "single_page", "") == "gov_notice"

    def test_news_keyword_list_page(self):
        assert recommend_template("news.example.com", "list_page", "新闻中心") == "news"
        assert recommend_template("example.com", "list_page", "部门动态") == "news"

    def test_no_match(self):
        assert recommend_template("example.com", "single_page", "关于我们") is None
        assert recommend_template("example.com", "api", "") is None
        assert recommend_template("example.com", "list_page", "产品目录") is None


# ───────────────────────── 路由（/crawl/detect） ─────────────────────────

class TestDetectRoute:
    @pytest.fixture(autouse=True)
    def _jwt_secret(self, monkeypatch):
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "jwt_secret", "test-secret-detect")

    def _client(self, role="editor"):
        from fastapi.testclient import TestClient

        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore
        from octoever.main import app
        UserStore().create(f"dt_{role}", "Det12345@!", "default", role=role)
        token = create_token(f"dt_{role}", "default", role)
        return TestClient(app), {"Authorization": f"Bearer {token}"}

    def test_requires_editor(self):
        c, h = self._client("viewer")
        r = c.post("/api/v1/crawl/detect", json={"url": "https://example.com/x"}, headers=h)
        assert r.status_code == 403

    def test_empty_and_non_http_url_400(self):
        c, h = self._client()
        assert c.post("/api/v1/crawl/detect", json={"url": ""}, headers=h).status_code == 400
        assert c.post("/api/v1/crawl/detect", json={"url": "ftp://example.com/x"}, headers=h).status_code == 400

    def test_ssrf_blocked_400(self):
        c, h = self._client()
        r = c.post("/api/v1/crawl/detect", json={"url": "http://127.0.0.1/secret"}, headers=h)
        assert r.status_code == 400
        assert "内网" in r.json()["detail"]

    def test_blacklist_blocked_400(self, monkeypatch):
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "crawl_domain_blacklist", "evil.com")
        c, h = self._client()
        r = c.post("/api/v1/crawl/detect", json={"url": "https://evil.com/x"}, headers=h)
        assert r.status_code == 400
        assert "黑名单" in r.json()["detail"]

    def test_ok_list_page_with_template(self, monkeypatch):
        """抓取成功 → 识别出列表页；gov 域名 → 推荐政务模板。"""
        c, h = self._client()  # 先导入 octoever.main（避免直接 import crawl.routes 触发 api 包循环）
        import octoever.crawl.routes as routes_mod

        class FakeFetcher:
            def __init__(self, *a, **kw): pass
            async def fetch(self, url): return 200, _list_html(host="www.xxx.gov.cn")
            async def close(self): pass

        monkeypatch.setattr(routes_mod, "CrawlFetcher", FakeFetcher)
        r = c.post("/api/v1/crawl/detect",
                   json={"url": "https://www.xxx.gov.cn/list"}, headers=h)
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True
        assert body["type"] == "list_page"
        assert body["template_id"] == "gov_notice"
        assert body["domain"] == "www.xxx.gov.cn"
        assert body["title"] == "测试站公告列表"
        assert body["stats"]["links"] == 10

    def test_http_error_returns_ok_false(self, monkeypatch):
        c, h = self._client()  # 先导入 octoever.main（避免直接 import crawl.routes 触发 api 包循环）
        import octoever.crawl.routes as routes_mod

        class FakeFetcher:
            def __init__(self, *a, **kw): pass
            async def fetch(self, url): return 503, "Service Unavailable"
            async def close(self): pass

        monkeypatch.setattr(routes_mod, "CrawlFetcher", FakeFetcher)
        r = c.post("/api/v1/crawl/detect", json={"url": "https://example.com/x"}, headers=h)
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is False
        assert "HTTP 503" in body["message"]

    def test_fetch_exception_returns_ok_false(self, monkeypatch):
        c, h = self._client()  # 先导入 octoever.main（避免直接 import crawl.routes 触发 api 包循环）
        import octoever.crawl.routes as routes_mod

        class FakeFetcher:
            def __init__(self, *a, **kw): pass
            async def fetch(self, url): raise OSError("connection refused")
            async def close(self): pass

        monkeypatch.setattr(routes_mod, "CrawlFetcher", FakeFetcher)
        r = c.post("/api/v1/crawl/detect", json={"url": "https://example.com/x"}, headers=h)
        assert r.status_code == 200
        assert r.json()["ok"] is False
        assert "connection refused" in r.json()["message"]

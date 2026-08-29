"""配置补全测试（PRD 1.1）—— 请求头 fetch.headers 持久化/透传/快照脱敏 + cron 可视化。"""

import asyncio

import pytest

from octoever.crawl.cronviz import describe_cron, next_cron_times, preview_cron
from octoever.crawl.source_store import get_crawl_source_store
from octoever.crawl.versioning import get_version, record_snapshot


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每个测试先清空 meta 库，此处补回 default 租户行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()


# ───────────────────────── 请求头：持久化 ─────────────────────────

class TestHeadersPersist:
    def test_create_and_get_headers(self):
        store = get_crawl_source_store()
        src = store.create("default", {
            "name": "头测试源", "type": "list_page",
            "seeds": ["https://example.gov.cn/list"],
            "allowed_domains": ["example.gov.cn"],
            "fetch": {"headers": {"X-Custom": "abc", "X-Token": "t1"}},
        }, "tester")
        got = store.get("default", src["id"])
        assert got["fetch"]["headers"] == {"X-Custom": "abc", "X-Token": "t1"}
        # 未提供 → 默认空 dict
        src2 = store.create("default", {
            "name": "无头源", "type": "list_page",
            "seeds": ["https://example.gov.cn/list"],
            "allowed_domains": ["example.gov.cn"],
        }, "tester")
        assert store.get("default", src2["id"])["fetch"]["headers"] == {}


# ───────────────────────── 请求头：引擎透传 ─────────────────────────

LIST_HTML = ('<html><body><ul>'
             '<li class="item"><a href="/a">甲</a></li>'
             '<li class="item"><a href="/b">乙</a></li></ul></body></html>')


class TestHeadersPassThrough:
    def test_engine_passes_headers_to_fetcher(self, tmp_path, monkeypatch):
        """run_crawl 把 fetch.headers 原样传给 CrawlFetcher（脱敏发生在快照层，不在此）。"""
        import octoever.crawl.engine as engine_mod

        captured = {}

        class RecordingFetcher:
            def __init__(self, **kw):
                captured.update(kw)

            async def fetch(self, url):
                return 200, LIST_HTML

            async def close(self):
                pass

        monkeypatch.setattr(engine_mod, "CrawlFetcher", RecordingFetcher)
        src = {
            "id": "cs_hdr", "name": "头测试源", "status": "approved", "enabled": True,
            "type": "list_page", "seeds": ["https://example.com/list"],
            "allowed_domains": ["example.com"], "respect_robots": False,
            "user_agent": "TestBot", "raw_retention_days": 7,
            "fetch": {"rate_per_min": 0, "timeout": 5, "retry": 0,
                      "headers": {"X-Custom": "abc", "Authorization": "Bearer sekrit"}},
            "parse": {"selector": "li.item a", "content_selector": "", "pagination": ""},
        }
        items = asyncio.run(engine_mod.run_crawl(
            src, tenant_id="default", raw_root=tmp_path, rate_per_min=0, fetch_limit=5))
        assert captured["headers"] == {"X-Custom": "abc", "Authorization": "Bearer sekrit"}
        assert items  # 抓取确实执行并产出条目


# ───────────────────────── 请求头：快照脱敏 ─────────────────────────

class TestHeadersSanitize:
    def test_snapshot_strips_sensitive_headers(self):
        """配置快照：fetch.headers 剥离 Authorization/Cookie/API Key，保留普通头。"""
        cfg = {
            "name": "头源", "type": "list_page",
            "fetch": {"headers": {
                "Authorization": "Bearer sekrit", "X-Api-Key": "k1",
                "Cookie": "a=b", "X-Custom": "abc",
            }, "rate_per_min": 30},
            "parse": {"selector": ".item"},
        }
        vid = record_snapshot("default", "cs_h", "头源", "t_h", "", "42",
                              [{"source_ref": "a"}], config=cfg)
        conf = get_version("default", vid)["config"]
        hdrs = conf["fetch"]["headers"]
        assert hdrs == {"X-Custom": "abc"}
        assert "Authorization" not in hdrs and "Cookie" not in hdrs and "X-Api-Key" not in hdrs

    def test_snapshot_keeps_non_sensitive(self):
        cfg = {"name": "源", "type": "list_page",
               "fetch": {"headers": {"X-Custom": "abc"}}}
        vid = record_snapshot("default", "cs_h2", "源", "t_h2", "", "43",
                              [{"source_ref": "a"}], config=cfg)
        assert get_version("default", vid)["config"]["fetch"]["headers"] == {"X-Custom": "abc"}


# ───────────────────────── cron 可视化 ─────────────────────────

class TestCronViz:
    def test_describe_common_cases(self):
        assert describe_cron("* * * * *") == "每分钟"
        assert describe_cron("*/5 * * * *") == "每 5 分钟"
        assert describe_cron("0 */2 * * *") == "每 2 小时（整点）"
        assert describe_cron("0 8 * * *") == "每天 8:00"
        assert describe_cron("0 9 * * 1") == "每周 周一 9:00"
        assert describe_cron("0 3 15 * *") == "每月 15 日 3:00"
        assert describe_cron("0 0 1 1 *") == "每年 1 月 1 日 0:00"
        assert describe_cron("bad") == "无效 cron（需 5 个字段）"

    def test_next_cron_times(self):
        times = next_cron_times("*/5 * * * *", n=3)
        assert len(times) == 3
        # 相邻两次相差 5 分钟
        from datetime import datetime
        t0 = datetime.strptime(times[0], "%Y-%m-%d %H:%M")
        t1 = datetime.strptime(times[1], "%Y-%m-%d %H:%M")
        assert (t1 - t0).total_seconds() == 300
        # 非法 → []
        assert next_cron_times("not-a-cron") == []

    def test_preview_cron_payload(self):
        p = preview_cron("0 8 * * *")
        assert p["ok"] and p["description"] == "每天 8:00" and len(p["next"]) == 3
        bad = preview_cron("")
        assert not bad["ok"] and bad["next"] == []


class TestCronRoute:
    @pytest.fixture
    def _jwt_secret(self):
        import octoever.config as _config
        _config.settings.jwt_secret = "test-secret-crawlcfg"

    def _token(self):
        from octoever.auth.user_store import UserStore
        from octoever.auth.jwt_handler import create_token
        UserStore().create("cfg_vw", "CfgVw@12345", "default", role="viewer")
        return create_token("cfg_vw", "default", "viewer")

    def _client(self):
        from octoever.main import app
        from fastapi.testclient import TestClient
        return TestClient(app)

    def test_describe_route(self, _jwt_secret):
        c = self._client()
        h = {"Authorization": f"Bearer {self._token()}"}
        r = c.get("/api/v1/crawl/cron/describe", params={"expr": "0 8 * * *"}, headers=h)
        assert r.status_code == 200
        j = r.json()
        assert j["ok"] and j["description"] == "每天 8:00" and len(j["next"]) == 3
        bad = c.get("/api/v1/crawl/cron/describe", params={"expr": "junk"}, headers=h).json()
        assert not bad["ok"]
        assert c.get("/api/v1/crawl/cron/describe").status_code == 401

"""租户级每日抓取配额测试（PRD 进阶项）—— 计数/预算 / engine 预算截断 / runner 拒接 / routes 429 + /crawl/quota。"""

import asyncio

import pytest

from octoever.crawl.quota import QuotaExceeded, budget, daily_pages, remaining, used_today
from octoever.crawl.runs_store import finish_run, get_run, start_run
from octoever.crawl.source_store import get_crawl_source_store


def _approved_source(**overrides):
    """建草稿源 → 提交 → 自动检查通过 → 批准（approved + enabled）。"""
    store = get_crawl_source_store()
    item = {
        "name": "配额测试源", "type": "list_page",
        "seeds": ["https://example.gov.cn/list"],
        "allowed_domains": ["example.gov.cn"],
        "schedule": {"type": "manual"},
        "output": {"target_table": "crawl_landing", "datasource_id": "", "conflict_strategy": "skip"},
    }
    item.update(overrides)
    src = store.create("default", item, "tester")
    store.submit("default", src["id"])
    store.finish_check("default", src["id"], {"ok": True, "items": [], "reject_reason": ""})
    store.approve("default", src["id"], "super")
    return store.get("default", src["id"])


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()


@pytest.fixture
def _quota(monkeypatch):
    from octoever.config import settings
    monkeypatch.setattr(settings, "crawl_quota_daily_pages", 10)
    yield 10
    monkeypatch.setattr(settings, "crawl_quota_daily_pages", 0)


def _seed_usage(fetched_list):
    """写若干「今天已完成」任务行，模拟当日已用抓取量。"""
    for i, f in enumerate(fetched_list):
        rid = start_run("default", f"cs_qu{i}", f"源{i}", "manual")
        finish_run(rid, status="success", fetched=f, produced=f)


# ───────────────────────── 计数 / 预算 ─────────────────────────

class TestQuotaUnit:
    def test_daily_pages_from_config(self, _quota):
        assert daily_pages() == 10

    def test_used_today_sums_fetched(self):
        _seed_usage([5, 3])
        assert used_today("default") == 8
        assert used_today("other_tenant") == 0  # 租户隔离

    def test_budget_none_when_unlimited(self):
        assert budget("default") is None
        assert remaining("default") is None

    def test_budget_counts_against_used(self, _quota):
        _seed_usage([8])
        assert remaining("default") == 2
        assert budget("default") == 2
        assert used_today("default") == 8

    def test_budget_floor_zero(self, _quota):
        _seed_usage([12])  # 已超配额
        assert remaining("default") == 0
        assert budget("default") == 0


# ───────────────────────── engine 预算截断 ─────────────────────────

LIST_HTML = ('<html><body><ul>'
             '<li class="item"><a href="/a">甲</a></li>'
             '<li class="item"><a href="/b">乙</a></li></ul></body></html>')


class _Stub:
    def __init__(self, **kw): pass

    async def fetch(self, url):
        if "/list" in url:
            return 200, LIST_HTML
        return 200, f'<html><body><article class="main">{url}</article></body></html>'

    async def close(self): pass


class TestEngineBudget:
    def _src(self):
        return {
            "id": "cs_q", "name": "配额源", "status": "approved", "enabled": True,
            "type": "list_page", "seeds": ["https://example.com/list"],
            "allowed_domains": ["example.com"], "respect_robots": False,
            "user_agent": "TestBot", "raw_retention_days": 7,
            "fetch": {"rate_per_min": 0, "timeout": 5, "retry": 0},
            "parse": {"selector": "li.item a", "content_selector": "", "pagination": ""},
        }

    def _run(self, tmp_path, monkeypatch, fetch_budget=None):
        import octoever.crawl.engine as engine_mod
        monkeypatch.setattr(engine_mod, "CrawlFetcher", _Stub)
        stats = {}
        items = asyncio.run(engine_mod.run_crawl(
            self._src(), tenant_id="default", raw_root=tmp_path, rate_per_min=0,
            fetch_limit=5, stats=stats, fetch_budget=fetch_budget))
        return items, stats

    def test_budget_truncates_mid_run(self, tmp_path, monkeypatch):
        """预算 2：列表页 + 1 详情页，第二个详情在预算边界停止（已抓部分照常产出）。"""
        items, stats = self._run(tmp_path, monkeypatch, fetch_budget=2)
        assert stats["fetched"] == 2
        assert len(items) == 1
        assert stats.get("quota_hit") is True

    def test_budget_less_than_list_page(self, tmp_path, monkeypatch):
        """预算 1：只够列表页，详情全停 → 产出 0，标记 quota_hit。"""
        items, stats = self._run(tmp_path, monkeypatch, fetch_budget=1)
        assert stats["fetched"] == 1
        assert items == []
        assert stats.get("quota_hit") is True

    def test_no_budget_unlimited(self, tmp_path, monkeypatch):
        """不传预算（None）→ 完整抓取：列表页 + 2 详情 = 3 次。"""
        items, stats = self._run(tmp_path, monkeypatch, fetch_budget=None)
        assert stats["fetched"] == 3
        assert len(items) == 2
        assert stats.get("quota_hit") is None


# ───────────────────────── runner 启动前拒接 ─────────────────────────

class TestRunnerRefuse:
    def test_launch_refused_when_exhausted(self, _quota):
        _seed_usage([10])  # 已用满配额
        src = _approved_source()
        with pytest.raises(QuotaExceeded):
            asyncio.run(__import__("octoever.crawl.runner", fromlist=["launch_run"]).launch_run(
                src, "default", trigger="manual"))

    def test_launch_ok_with_budget(self, _quota, monkeypatch, tmp_path):
        """配额未用满 → 正常启动（不抛；后台任务用假 run_crawl 立即完成）。"""
        import octoever.crawl.engine as crawl_engine
        async def _fake(source, **kw):
            kw.get("stats")["fetched"] = 2
            return []
        monkeypatch.setattr(crawl_engine, "run_crawl", _fake)
        from octoever.crawl import runner
        src = _approved_source()
        result = asyncio.run(runner.launch_run(src, "default", trigger="manual"))
        assert result["run_id"]
        # 等后台任务收尾，任务行 status=success（预算生效但未触发截断）
        for _ in range(60):
            r = get_run("default", result["run_id"])
            if r and r["status"] != "running":
                break
        assert r and r["status"] == "success"


# ───────────────────────── routes：429 + /crawl/quota ─────────────────────────

class TestRoutes:
    @pytest.fixture(autouse=True)
    def _jwt_secret(self, monkeypatch):
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "jwt_secret", "test-secret-quota")

    def _client(self, role="editor"):
        from octoever.main import app
        from fastapi.testclient import TestClient
        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore
        UserStore().create(f"qt_{role}", "Qt12345@!", "default", role=role)
        token = create_token(f"qt_{role}", "default", role)
        return TestClient(app), {"Authorization": f"Bearer {token}"}

    def test_quota_route(self, _quota):
        _seed_usage([4])
        c, h = self._client("viewer")
        r = c.get("/api/v1/crawl/quota", headers=h)
        assert r.status_code == 200
        j = r.json()
        assert j["daily_pages"] == 10 and j["used_today"] == 4 and j["remaining"] == 6 and j["enabled"]

    def test_quota_route_disabled(self):
        c, h = self._client("viewer")
        j = c.get("/api/v1/crawl/quota", headers=h).json()
        assert j["enabled"] is False and j["remaining"] is None

    def test_run_429_when_exhausted(self, _quota):
        _seed_usage([10])
        src = _approved_source()
        c, h = self._client()
        r = c.post(f"/api/v1/crawl/sources/{src['id']}/run", headers=h)
        assert r.status_code == 429
        assert "配额已用尽" in r.json()["detail"]

    def test_run_started_when_quota_ok(self, _quota, monkeypatch, tmp_path):
        """配额未用满 → 启动成功（后台任务假 run_crawl 返回空，任务行落 success）。"""
        import octoever.crawl.engine as crawl_engine
        async def _fake(source, **kw):
            kw.get("stats")["fetched"] = 1
            return []
        monkeypatch.setattr(crawl_engine, "run_crawl", _fake)
        from octoever.models.base import get_meta_session
        session = get_meta_session()
        src = _approved_source(output={"target_table": "crawl_landing", "conflict_strategy": "skip"})
        c, h = self._client()
        r = c.post(f"/api/v1/crawl/sources/{src['id']}/run", headers=h)
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "started" and body["run_id"]
        for _ in range(60):
            run = get_run("default", body["run_id"])
            if run and run["status"] != "running":
                break
        assert run and run["status"] == "success"

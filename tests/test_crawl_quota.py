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

    def test_network_error_does_not_consume_budget(self, tmp_path, monkeypatch):
        """B7：网络异常不扣预算（与 stats.fetched 同口径）——预算 3 内失败 1 次仍抓到 3 个成功页。

        旧实现「发起前先扣预算」→ 列表(3→2)/a(2→1)/b 失败(1→0) → c 被误停，只抓到 2。
        新实现「仅成功响应扣预算」→ 列表(3→2)/a(2→1)/b 失败不扣/c(1→0) → 3 个成功页。
        """
        import octoever.crawl.engine as engine_mod

        LIST4 = ('<html><body><ul>'
                 '<li class="item"><a href="/a">甲</a></li>'
                 '<li class="item"><a href="/b">乙</a></li>'
                 '<li class="item"><a href="/c">丙</a></li>'
                 '<li class="item"><a href="/d">丁</a></li></ul></body></html>')

        class _StubFail:
            def __init__(self, **kw): pass

            async def fetch(self, url):
                if url == "https://example.com/b":
                    raise ConnectionError("conn refused")
                if "/list" in url:
                    return 200, LIST4
                return 200, f'<html><body><article class="main">{url}</article></body></html>'

            async def close(self): pass

        monkeypatch.setattr(engine_mod, "CrawlFetcher", lambda **kw: _StubFail())
        stats = {}
        items = asyncio.run(engine_mod.run_crawl(
            self._src(), tenant_id="default", raw_root=tmp_path, rate_per_min=0,
            fetch_limit=5, stats=stats, fetch_budget=3))
        assert stats["fetched"] == 3          # 列表 + a + c；b 网络失败不耗预算
        assert len(items) == 2                # a、c 产出，b 失败无产出
        assert stats.get("quota_hit") is True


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
        # 等后台任务收尾：假引擎零产出 → 终局 empty（预算生效但未触发截断；本用例只看配额）
        for _ in range(60):
            r = get_run("default", result["run_id"])
            if r and r["status"] != "running":
                break
        assert r and r["status"] == "empty"


# ───────────────────────── 配额原子预留（B7 防双花） ─────────────────────────

class TestQuotaReservation:
    def test_reserve_visible_then_released(self, _quota):
        """B7：启动预留预写进 fetched（运行期占坑），finish_run 按实际回写释放差额。"""
        assert used_today("default") == 0
        rid = start_run("default", "cs_q_res1", "源A", "manual", reserve_fetched=6)
        # 运行中：预留计入当日用量（并发启动看到剩余被占）
        assert get_run("default", rid)["fetched"] == 6
        assert used_today("default") == 6
        assert remaining("default") == 4
        # 结束回写实际抓取 2 → 预留差额 4 释放
        finish_run(rid, status="success", fetched=2, produced=2)
        assert used_today("default") == 2
        assert remaining("default") == 8

    def test_running_reservation_blocks_new_launch(self, _quota):
        """B7：源 A 运行中（预留占坑 10），源 B 并发启动被拒 —— 配额不被双花。"""
        start_run("default", "cs_q_res_a", "源A", "manual", reserve_fetched=10)
        src_b = _approved_source(name="源B")
        with pytest.raises(QuotaExceeded):
            asyncio.run(__import__("octoever.crawl.runner", fromlist=["launch_run"]).launch_run(
                src_b, "default", trigger="manual"))

    def test_concurrent_launch_second_blocked(self, _quota, monkeypatch):
        """B7 端到端：同一事件循环内 A 先启动（预留 10、后台 sleep），B 启动被拒；A 结束后差额释放。

        真实并发时序：A 的 launch_run 在分布式锁内同步完成「查余额 → 建行预留」，
        B 的预算检查必然读到 A 的预留 → 剩余 0 → 拒绝（旧实现两源各读同一余额 → 双双放行）。
        """
        import octoever.crawl.engine as crawl_engine

        async def _slow(source, **kw):
            await asyncio.sleep(0.3)  # 模拟 A 仍在抓取
            kw.get("stats")["fetched"] = 3
            return []

        monkeypatch.setattr(crawl_engine, "run_crawl", _slow)
        from octoever.crawl import runner
        src_a = _approved_source(name="源A")
        src_b = _approved_source(name="源B")
        out: dict = {}

        async def _main():
            a_run = await runner.launch_run(src_a, "default", trigger="manual")
            out["a_run"] = a_run
            try:
                await runner.launch_run(src_b, "default", trigger="manual")
            except QuotaExceeded:
                out["blocked"] = True
            for _ in range(60):  # 等 A 后台任务收尾回写
                if get_run("default", a_run["run_id"])["status"] != "running":
                    break
                await asyncio.sleep(0.02)

        asyncio.run(_main())
        assert out["blocked"] is True                    # B 被 A 的预留挡下
        assert get_run("default", out["a_run"]["run_id"])["status"] == "empty"  # 假引擎零产出
        assert used_today("default") == 3                # A 实际抓 3 → 预留差额 7 释放
        assert remaining("default") == 7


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
        """配额未用满 → 启动成功（后台任务假 run_crawl 返回空 → 终局 empty）。"""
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
        assert run and run["status"] == "empty"  # 假引擎零产出 → 终局 empty

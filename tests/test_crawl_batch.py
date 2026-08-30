"""多采集源并发批量编排测试 —— orchestrator + engine_sources 接入 + 快照分组 + routes 透传。

- orchestrator：并发上限 / 跨源 ref 去重 / 单源失败隔离 / 逐源漂移评估；
- engine_sources：_read_crawl 多源合并 + _count_source 求和，单源旧 shape 回归；
- engine_persist：多源快照按域名归属各源，单源全量不回归；
- routes：create_task 带 crawl_source_ids + concurrency 透传。
"""

import asyncio
from types import SimpleNamespace

import pytest

from octoever.crawl.orchestrator import run_crawl_batch


# ───────────────────────── 工具 ─────────────────────────

class StubFetcher:
    """按 URL 返回 (status, body) 的抓取器桩；记录调用序列。"""

    def __init__(self, mapping=None, fail=None):
        self.mapping = mapping or {}
        self.fail = set(fail or [])
        self.calls = []

    async def fetch(self, url):
        self.calls.append(url)
        if url in self.fail:
            raise ConnectionError("conn refused")
        return self.mapping.get(url, (404, ""))


class CountingFetcher:
    """记录最大同时在飞请求数，用于断言并发上限。"""

    def __init__(self, mapping=None):
        self.mapping = mapping or {}
        self.in_flight = 0
        self.max_in_flight = 0

    async def fetch(self, url):
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        await asyncio.sleep(0.05)
        self.in_flight -= 1
        return self.mapping.get(url, (404, ""))


def _src(sid, seeds, domains, **over):
    src = {
        "id": sid, "name": f"源{sid}", "status": "approved", "enabled": True,
        "type": "single_page", "seeds": seeds, "allowed_domains": domains,
        "respect_robots": False, "user_agent": "OctoEverDataBot/1.0",
        "fetch": {"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1},
        "parse": {"selector": "", "content_selector": "", "pagination": ""},
        "raw_retention_days": 7,
    }
    src.update(over)
    return src


# ───────────────────────── orchestrator ─────────────────────────

class TestOrchestrator:
    def test_batch_merges_and_dedups_across_sources(self):
        f = StubFetcher({
            "https://example.com/one": (200, "<html><body>one</body></html>"),
            "https://example.com/two": (200, "<html><body>two</body></html>"),
        })
        logs = []
        items = asyncio.run(run_crawl_batch(
            [_src("cs_a", ["https://example.com/one"], ["example.com"]),
             _src("cs_b", ["https://example.com/one", "https://example.com/two"], ["example.com"])],
            concurrency=2, emit_log=lambda l, m: logs.append((l, m)), tenant_id="default", fetcher=f))
        # 跨源按 ref 去重：example.com/one 两源命中只留一次
        assert len(items) == 2
        assert {it["ref"] for it in items} == {
            "crawl:https://example.com/one", "crawl:https://example.com/two"}
        assert any("跨源去重跳过" in m for _, m in logs)

    def test_failure_isolation_keeps_other_sources(self):
        f = StubFetcher({"https://example.com/one": (200, "<html>ok</html>")})
        logs = []
        items = asyncio.run(run_crawl_batch(
            [_src("cs_a", ["https://example.com/one"], ["example.com"]),
             _src("cs_b", ["https://example.com/two"], ["example.com"], status="pending_approval")],
            concurrency=2, emit_log=lambda l, m: logs.append((l, m)), tenant_id="default", fetcher=f))
        assert len(items) == 1
        assert items[0]["ref"] == "crawl:https://example.com/one"
        assert any("采集源失败（跳过）" in m for _, m in logs)

    def test_concurrency_cap_2_overlaps(self):
        f = CountingFetcher({"https://example.com/one": (200, "<html>1</html>")})
        asyncio.run(run_crawl_batch(
            [_src("cs_a", ["https://example.com/one"], ["example.com"]),
             _src("cs_b", ["https://example.com/one"], ["example.com"])],
            concurrency=2, tenant_id="default", fetcher=f))
        assert f.max_in_flight >= 2

    def test_concurrency_1_is_sequential(self):
        f = CountingFetcher({"https://example.com/one": (200, "<html>1</html>")})
        asyncio.run(run_crawl_batch(
            [_src("cs_a", ["https://example.com/one"], ["example.com"]),
             _src("cs_b", ["https://example.com/one"], ["example.com"])],
            concurrency=1, tenant_id="default", fetcher=f))
        assert f.max_in_flight == 1

    def test_drift_recorded_per_source(self, monkeypatch):
        called = []

        async def fake_record(source, stats, emit_log=None, tenant_id="default"):
            called.append(source["id"])
            return None

        monkeypatch.setattr("octoever.crawl.drift.record_run", fake_record)
        f = StubFetcher({"https://example.com/one": (200, "<html>ok</html>")})
        asyncio.run(run_crawl_batch(
            [_src("cs_a", ["https://example.com/one"], ["example.com"]),
             _src("cs_b", ["https://example.com/one"], ["example.com"])],
            concurrency=2, tenant_id="default", fetcher=f))
        assert called == ["cs_a", "cs_b"]


# ───────────────────────── engine_sources 接入 ─────────────────────────

@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()


def _count(source):
    from octoever.extraction.engine_sources import _count_source
    return asyncio.run(_count_source(source, lambda l, m: None, "default"))


class TestCountSource:
    def test_multi_source_sums_fetch_limit(self):
        assert _count({"type": "crawl", "crawl_source_ids": ["a", "b", "c"], "fetch_limit": 50}) == 150

    def test_single_source_backward_compat(self):
        assert _count({"type": "crawl", "crawl_source_id": "a", "fetch_limit": 50}) == 50

    def test_no_source_zero(self):
        assert _count({"type": "crawl", "fetch_limit": 50}) == 0


class TestReadCrawlMulti:
    def test_multi_source_runs_batch_path(self, monkeypatch):
        from octoever.crawl.source_store import get_crawl_source_store
        from octoever.extraction.engine_sources import _read_source

        store = get_crawl_source_store()
        a = store.create("default", {"name": "批量A", "type": "single_page",
                                     "seeds": ["https://example.com/a"], "allowed_domains": ["example.com"]}, "creator")
        b = store.create("default", {"name": "批量B", "type": "single_page",
                                     "seeds": ["https://example.com/b"], "allowed_domains": ["example.com"]}, "creator")

        async def fake_run(source, *, fetcher=None, emit_log=None, tenant_id="default",
                           raw_root=None, fetch_limit=None, rate_per_min=None, stats=None,
                           preview=False, cancel_event=None, fetch_budget=None):
            return [{"ref": f"crawl:https://{source['id']}.com/x", "content": "x",
                     "_url": f"https://{source['id']}.com/x"}]

        monkeypatch.setattr("octoever.crawl.engine.run_crawl", fake_run)
        recorded = []

        async def fake_record(source, stats, emit_log=None, tenant_id="default"):
            recorded.append(source["id"])
            return None

        monkeypatch.setattr("octoever.crawl.drift.record_run", fake_record)

        logs = []
        items = asyncio.run(_read_source(
            {"type": "crawl", "crawl_source_ids": [a["id"], b["id"]], "concurrency": 2, "fetch_limit": 5},
            store=None, current_model=None, emit_log=lambda l, m: logs.append((l, m)), tenant_id="default"))
        assert len(items) == 2
        assert any("[批量爬取] 源数=2" in m for _, m in logs)
        assert recorded == [a["id"], b["id"]]

    def test_single_source_backward_path_unchanged(self, monkeypatch):
        from octoever.crawl.source_store import get_crawl_source_store
        from octoever.extraction.engine_sources import _read_source

        store = get_crawl_source_store()
        a = store.create("default", {"name": "单源", "type": "single_page",
                                     "seeds": ["https://example.com/a"], "allowed_domains": ["example.com"]}, "creator")

        async def fake_run(source, *, fetcher=None, emit_log=None, tenant_id="default",
                           raw_root=None, fetch_limit=None, rate_per_min=None, stats=None,
                           preview=False, cancel_event=None, fetch_budget=None):
            return [{"ref": f"crawl:https://example.com/a", "content": "x"}]

        monkeypatch.setattr("octoever.crawl.engine.run_crawl", fake_run)
        logs = []
        items = asyncio.run(_read_source(
            {"type": "crawl", "crawl_source_id": a["id"], "fetch_limit": 5},
            store=None, current_model=None, emit_log=lambda l, m: logs.append((l, m)), tenant_id="default"))
        assert len(items) == 1
        assert any("[爬取] 采集源" in m for _, m in logs)

    def test_missing_source_raises(self):
        from octoever.extraction.engine_sources import _read_source
        with pytest.raises(ValueError):
            asyncio.run(_read_source(
                {"type": "crawl", "crawl_source_ids": ["cs_notexist"]},
                store=None, current_model=None, emit_log=lambda l, m: None, tenant_id="default"))


# ───────────────────────── 快照分组（engine_persist） ─────────────────────────

def _emit(*a):
    pass


def _stub_store(results):
    return SimpleNamespace(
        get_config=lambda cid: None,
        get_results=lambda task_id, status="", limit=50: list(results),
        update_result=lambda *a, **k: True,
        update_task=lambda *a, **k: None,
    )


_BASE_RESULT = {
    "id": "r", "index": 0, "source_content": "内容", "extracted": {"title": "标题"},
    "confidence": {}, "model_name": "m", "duration_ms": 1,
    "status": "success", "error": "", "created_at": "2026-08-29 10:00:00",
}


def _crawl_task(**exec_over):
    exec_s = {"target_table": "crawl_batch", "conflict_strategy": "overwrite", **exec_over}
    return SimpleNamespace(id="t_batch_1", config_id="", source={}, exec_settings=exec_s)


class FakeCrawlStore:
    def __init__(self, sources):
        self.sources = {s["id"]: s for s in sources}

    def get(self, tenant_id, source_id):
        return self.sources.get(source_id)


class TestSnapshotGrouping:
    def _persist(self, tmp_path, task, results, sources, monkeypatch):
        from octoever.extraction import engine_persist
        engine = SimpleNamespace()
        from sqlalchemy import create_engine
        engine.engine = create_engine(f"sqlite:///{tmp_path}/snap.db")

        def fake_connector(tid, datasource_id=None):
            return engine

        async def fake_landing(tid, datasource_id, target_table, emit_log):
            pass

        calls = []

        def fake_snapshot(tenant, source_id, source_name, table, ds, task_id, rows):
            calls.append({"source_id": source_id,
                          "refs": sorted(r["source_ref"] for r in rows)})

        monkeypatch.setattr("octoever.db.tenant_connector.get_connector", fake_connector)
        monkeypatch.setattr(engine_persist, "_ensure_crawl_landing_queryable", fake_landing)
        monkeypatch.setattr("octoever.crawl.source_store.get_crawl_source_store",
                            lambda: FakeCrawlStore(sources))
        monkeypatch.setattr("octoever.crawl.versioning.record_snapshot", fake_snapshot)
        from octoever.extraction.engine_persist import _save_results_to_db
        asyncio.run(_save_results_to_db(task, _stub_store(results), _emit, tenant_id="default"))
        return calls

    def test_multi_source_snapshot_grouped_by_domain(self, tmp_path, monkeypatch):
        results = [
            {**_BASE_RESULT, "id": "r1", "source_ref": "crawl:https://example.com/a"},
            {**_BASE_RESULT, "id": "r2", "source_ref": "crawl:https://example.com/b"},
            {**_BASE_RESULT, "id": "r3", "source_ref": "crawl:https://example.org/c"},
        ]
        sources = [
            {"id": "cs_a", "name": "A源", "allowed_domains": ["example.com"]},
            {"id": "cs_b", "name": "B源", "allowed_domains": ["example.org"]},
        ]
        task = _crawl_task()
        task.source = {"type": "crawl", "crawl_source_ids": ["cs_a", "cs_b"]}
        calls = self._persist(tmp_path, task, results, sources, monkeypatch)
        assert calls == [
            {"source_id": "cs_a", "refs": ["crawl:https://example.com/a", "crawl:https://example.com/b"]},
            {"source_id": "cs_b", "refs": ["crawl:https://example.org/c"]},
        ]

    def test_single_source_snapshot_all_rows(self, tmp_path, monkeypatch):
        results = [
            {**_BASE_RESULT, "id": "r1", "source_ref": "crawl:https://example.com/a"},
            {**_BASE_RESULT, "id": "r2", "source_ref": "crawl:https://example.org/c"},
        ]
        sources = [{"id": "cs_1", "name": "单源", "allowed_domains": ["example.com"]}]
        task = _crawl_task()
        task.source = {"type": "crawl", "crawl_source_id": "cs_1"}
        calls = self._persist(tmp_path, task, results, sources, monkeypatch)
        assert calls == [{"source_id": "cs_1",
                          "refs": ["crawl:https://example.com/a", "crawl:https://example.org/c"]}]

    def test_unclaimed_rows_no_snapshot(self, tmp_path, monkeypatch):
        results = [
            {**_BASE_RESULT, "id": "r1", "source_ref": "crawl:https://example.net/x"},
        ]
        # 两个源都没配置 allowed_domains → 无法归属 → 不产快照
        sources = [
            {"id": "cs_a", "name": "A源", "allowed_domains": []},
            {"id": "cs_b", "name": "B源", "allowed_domains": []},
        ]
        task = _crawl_task()
        task.source = {"type": "crawl", "crawl_source_ids": ["cs_a", "cs_b"]}
        calls = self._persist(tmp_path, task, results, sources, monkeypatch)
        assert calls == []


# ───────────────────────── routes 透传 ─────────────────────────

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-batch"


class TestRoutes:
    def test_create_task_multi_source_passthrough(self, _jwt_secret):
        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore
        from octoever.main import app
        from fastapi.testclient import TestClient

        UserStore().create("batch_analyst", "Analyst@12345", "default", role="analyst")
        token = create_token("batch_analyst", "default", "analyst")
        c = TestClient(app, headers={"Authorization": f"Bearer {token}"})
        r = c.post("/api/v1/extraction/tasks", json={
            "name": "多源批量任务", "config_id": "", "model_id": "",
            "source": {"type": "crawl", "crawl_source_ids": ["cs_a", "cs_b"],
                       "concurrency": 2, "fetch_limit": 50},
            "exec_settings": {"schedule_type": "hourly"},
        })
        assert r.status_code == 200, r.text
        tid = r.json()["id"]
        r2 = c.get(f"/api/v1/extraction/tasks/{tid}")
        assert r2.status_code == 200
        src = r2.json()["source"]
        assert src["crawl_source_ids"] == ["cs_a", "cs_b"]
        assert src["concurrency"] == 2
        assert r2.json()["total_count"] == 100  # 2 × 50 预估

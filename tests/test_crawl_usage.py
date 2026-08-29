"""爬虫资源大盘测试 —— compute_usage 聚合口径 + GET /crawl/usage 路由。"""

from datetime import datetime, timedelta

import pytest

from octoever.crawl.runs_store import finish_run, start_run
from octoever.crawl.usage import compute_usage, _raw_bytes


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()


def _seed_run(fetched, produced, *, source_id="cs_a", source_name="源A", status="success",
              days_ago=0, trigger="manual"):
    rid = start_run("default", source_id, source_name, trigger)
    finish_run(rid, status=status, fetched=fetched, produced=produced)
    # 把 started_at 拨回指定天数前（默认今天），验证按天聚合
    if days_ago:
        from octoever.models.base import get_meta_session
        from octoever.models.crawl import CrawlRun
        session = get_meta_session()
        row = session.query(CrawlRun).filter(CrawlRun.id == rid).first()
        row.started_at = datetime.now() - timedelta(days=days_ago)
        row.finished_at = row.started_at + timedelta(minutes=1)
        session.commit()
        session.close()
    return rid


class TestComputeUsage:
    def test_empty_tenant(self):
        u = compute_usage("default")
        assert u["totals"]["runs"] == 0 and u["totals"]["fetched"] == 0
        assert len(u["daily"]) == 14  # 近 14 天全 0
        assert u["by_source"] == []

    def test_totals_aggregate(self):
        _seed_run(10, 5)
        _seed_run(3, 1, source_id="cs_b", source_name="源B")
        u = compute_usage("default")
        assert u["totals"]["runs"] == 2
        assert u["totals"]["fetched"] == 13
        assert u["totals"]["produced"] == 6

    def test_by_source_ranked(self):
        _seed_run(10, 5, source_id="cs_a", source_name="源A")
        _seed_run(30, 8, source_id="cs_b", source_name="源B")
        u = compute_usage("default")
        assert [s["source_id"] for s in u["by_source"]] == ["cs_b", "cs_a"]
        assert u["by_source"][0]["fetched"] == 30
        assert u["by_source"][1]["runs"] == 1

    def test_daily_window_and_today(self):
        _seed_run(10, 5, days_ago=0)
        _seed_run(4, 2, days_ago=2)
        u = compute_usage("default")
        assert len(u["daily"]) == 14
        today_key = datetime.now().date().isoformat()
        yesterday_key = (datetime.now() - timedelta(days=1)).date().isoformat()
        old_key = (datetime.now() - timedelta(days=2)).date().isoformat()
        by = {d["date"]: d for d in u["daily"]}
        assert by[today_key]["fetched"] == 10
        assert by[old_key]["fetched"] == 4
        assert by[yesterday_key]["fetched"] == 0  # 空天补 0

    def test_snapshots_counted(self):
        from octoever.models.base import get_meta_session
        from octoever.models.crawl import CrawlVersion
        session = get_meta_session()
        session.add(CrawlVersion(tenant_id="default", source_id="cs_a", source_name="源A",
                                 target_table="t", snapshot_at=datetime.now(), row_count=2, data=[], config={}))
        session.add(CrawlVersion(tenant_id="default", source_id="cs_b", source_name="源B",
                                 target_table="t2", snapshot_at=datetime.now(), row_count=1, data=[], config={}))
        session.commit()
        session.close()
        u = compute_usage("default")
        assert u["totals"]["snapshots"] == 2

    def test_tenant_isolation(self):
        _seed_run(10, 5)
        u = compute_usage("other")
        assert u["totals"]["fetched"] == 0 and u["by_source"] == []


class TestRawBytes:
    def test_counts_crawl_raw(self, tmp_path, monkeypatch):
        import octoever.crawl.usage as usage_mod
        raw = tmp_path / "data" / "default" / "crawl_raw" / "cs_a" / "2026-08-29"
        raw.mkdir(parents=True)
        (raw / "abc.html").write_text("x" * 100)
        (raw / "def.html").write_text("y" * 50)
        monkeypatch.setattr(usage_mod, "_raw_root", lambda tenant: raw.parent.parent if tenant == "default" else tmp_path / "nope")
        assert usage_mod._raw_bytes("default") == 150

    def test_missing_dir_zero(self, tmp_path, monkeypatch):
        import octoever.crawl.usage as usage_mod
        monkeypatch.setattr(usage_mod, "_raw_root", lambda tenant: tmp_path / "no_such_dir")
        assert usage_mod._raw_bytes("default") == 0


# ── 路由 ──

class TestRoutes:
    @pytest.fixture(autouse=True)
    def _jwt_secret(self, monkeypatch):
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "jwt_secret", "test-secret-usage")

    def _client(self, role="viewer"):
        from octoever.main import app
        from fastapi.testclient import TestClient
        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore
        UserStore().create(f"us_{role}", "Us12345@!", "default", role=role)
        token = create_token(f"us_{role}", "default", role)
        return TestClient(app), {"Authorization": f"Bearer {token}"}

    def test_usage_route(self):
        _seed_run(10, 5)
        c, h = self._client()
        r = c.get("/api/v1/crawl/usage", headers=h)
        assert r.status_code == 200
        j = r.json()
        assert j["totals"]["runs"] == 1 and j["totals"]["fetched"] == 10
        assert len(j["daily"]) == 14
        assert j["by_source"][0]["source_id"] == "cs_a"

    def test_usage_route_requires_auth(self):
        from octoever.main import app
        from fastapi.testclient import TestClient
        c = TestClient(app)
        assert c.get("/api/v1/crawl/usage").status_code == 401

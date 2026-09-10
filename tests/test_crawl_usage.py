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
              days_ago=0, trigger="manual", target_table=""):
    rid = start_run("default", source_id, source_name, trigger)
    finish_run(rid, status=status, fetched=fetched, produced=produced, target_table=target_table)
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

    def test_rename_keeps_single_row(self):
        """源改名后 run 行留旧名快照 → 排行按 source_id 归并成一行、显示最新名（不裂两行）。"""
        _seed_run(10, 5, source_id="cs_a", source_name="旧名", days_ago=1)
        _seed_run(20, 8, source_id="cs_a", source_name="新名")
        u = compute_usage("default")
        rows = [s for s in u["by_source"] if s["source_id"] == "cs_a"]
        assert len(rows) == 1
        assert rows[0]["source_name"] == "新名"      # 最近一次执行的名称
        assert rows[0]["fetched"] == 30 and rows[0]["runs"] == 2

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

    def test_daily_success_error_cancelled(self):
        _seed_run(10, 5)                          # success 今天
        _seed_run(4, 0, status="error")           # error 今天
        _seed_run(7, 0, status="cancelled")       # cancelled 今天
        _seed_run(2, 1, status="paused")          # 任务暂停今天（独立成桶，不折进 cancelled）
        _seed_run(9, 6, status="partial")         # 部分采集今天（独立成桶，不折进 success）
        _seed_run(5, 0, status="empty")           # 未采集到今天（独立成桶，不折进 success）
        _seed_run(3, 1, status="error", days_ago=1)  # error 昨天
        u = compute_usage("default")
        by = {d["date"]: d for d in u["daily"]}
        today_key = datetime.now().date().isoformat()
        yesterday_key = (datetime.now() - timedelta(days=1)).date().isoformat()
        assert by[today_key]["runs"] == 6
        assert by[today_key]["success"] == 1
        assert by[today_key]["partial"] == 1
        assert by[today_key]["empty"] == 1
        assert by[today_key]["error"] == 1
        assert by[today_key]["cancelled"] == 1
        assert by[today_key]["paused"] == 1
        assert by[yesterday_key]["error"] == 1
        assert by[yesterday_key]["paused"] == 0     # 空天补 0
        assert by[yesterday_key]["partial"] == 0 and by[yesterday_key]["empty"] == 0
        # 已完成 = 六态之和（running 不在内）——不变式两层含义：
        # ① 暂停独立计数（折进 cancelled 会把用户主动暂停谎报成「终止」）；
        # ② partial/empty 独立计数（折进 success 会把「没抓全/没抓到」谎报成「正常」，
        #    正是「成功率怎么都是 100%」的根因）。
        assert (by[today_key]["success"] + by[today_key]["partial"] + by[today_key]["empty"]
                + by[today_key]["error"] + by[today_key]["cancelled"]
                + by[today_key]["paused"]) == by[today_key]["runs"]

    def test_distinct_tables_counted(self):
        _seed_run(10, 5, target_table="t_a")
        _seed_run(3, 1, target_table="t_a")      # 同表去重
        _seed_run(2, 0, target_table="t_b")
        _seed_run(1, 0, status="error")           # 失败未落库，不计
        u = compute_usage("default")
        assert u["totals"]["distinct_tables"] == 2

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


class TestUsagePagination:
    """D3：by_source 分页 + 总数，不再 `[:50]` 静默截断。"""

    def _seed_n(self, n):
        for i in range(n):
            _seed_run(i + 1, i, source_id=f"cs_{i}", source_name=f"源{i}")

    def test_by_source_paged(self):
        self._seed_n(3)  # fetched: cs_2=3 > cs_1=2 > cs_0=1
        u1 = compute_usage("default", page=1, page_size=2)
        assert u1["by_source_total"] == 3
        assert [s["source_id"] for s in u1["by_source"]] == ["cs_2", "cs_1"]
        u2 = compute_usage("default", page=2, page_size=2)
        assert [s["source_id"] for s in u2["by_source"]] == ["cs_0"]
        # 两页合起来 = 全集（无遗漏）
        ids = [s["source_id"] for s in u1["by_source"] + u2["by_source"]]
        assert sorted(ids) == ["cs_0", "cs_1", "cs_2"]

    def test_page_size_clamped(self):
        self._seed_n(2)
        u = compute_usage("default", page=0, page_size=99999)  # 越界钳制
        assert u["by_source_total"] == 2 and len(u["by_source"]) == 2
        u_small = compute_usage("default", page=1, page_size=0)  # page_size 至少 1
        assert len(u_small["by_source"]) == 1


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

    def test_scan_cached_within_ttl(self, tmp_path, monkeypatch):
        """D3：目录扫描按路径缓存 60s，TTL 内新增文件不立即反映；清缓存后重扫。"""
        import octoever.crawl.usage as usage_mod
        raw = tmp_path / "data" / "default" / "crawl_raw" / "cs_a" / "2026-08-29"
        raw.mkdir(parents=True)
        (raw / "a.html").write_text("x" * 100)
        monkeypatch.setattr(usage_mod, "_raw_root", lambda tenant: raw.parent.parent if tenant == "default" else tmp_path / "nope")
        try:
            assert usage_mod._raw_bytes("default") == 100
            (raw / "b.html").write_text("y" * 50)
            assert usage_mod._raw_bytes("default") == 100  # 缓存未过期
            usage_mod._SCAN_CACHE.clear()
            assert usage_mod._raw_bytes("default") == 150  # 重扫得新值
        finally:
            usage_mod._SCAN_CACHE.clear()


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
        _seed_run(10, 5, target_table="t_a")
        c, h = self._client()
        r = c.get("/api/v1/crawl/usage", headers=h)
        assert r.status_code == 200
        j = r.json()
        assert j["totals"]["runs"] == 1 and j["totals"]["fetched"] == 10
        assert j["totals"]["distinct_tables"] == 1
        assert len(j["daily"]) == 14
        today = next(d for d in j["daily"] if d["date"] == datetime.now().date().isoformat())
        assert today["success"] == 1 and today["error"] == 0 and today["cancelled"] == 0
        assert today["paused"] == 0
        # 采集成效两态也下发（前端 dayTip/今日概览按六桶渲染，缺键会算出 undefined）
        assert today["partial"] == 0 and today["empty"] == 0
        assert j["by_source"][0]["source_id"] == "cs_a"

    def test_usage_route_paged(self):
        _seed_run(10, 5)
        _seed_run(3, 1, source_id="cs_b", source_name="源B")
        c, h = self._client()
        r = c.get("/api/v1/crawl/usage?page=1&page_size=1", headers=h)
        assert r.status_code == 200
        j = r.json()
        assert j["by_source_total"] == 2
        assert len(j["by_source"]) == 1
        assert j["by_source"][0]["source_id"] == "cs_a"  # fetched 10 > 3，排第一

    def test_usage_route_requires_auth(self):
        from octoever.main import app
        from fastapi.testclient import TestClient
        c = TestClient(app)
        assert c.get("/api/v1/crawl/usage").status_code == 401

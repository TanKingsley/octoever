"""爬虫观测指标测试 —— engine 埋点 → prometheus_client 计数 → /metrics 暴露。

- 每测试用唯一 source_id：计数器按标签系列隔离（prometheus_client 全局 REGISTRY），
  跨测试零污染；_val() 读未触碰过的系列返回 0。
- run_crawl 不落库，无需租户 fixture。
"""

import asyncio

import pytest

from octoever.crawl import metrics
from octoever.crawl.engine import run_crawl


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-metrics-tests"


@pytest.fixture
def _metrics_user(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("metrics_sa", "MetricsSa@12345", "default", role="super_admin")


class StubFetcher:
    """按 URL 返回 (status, body)；fail 集合里的 URL 抛 ConnectionError。"""

    def __init__(self, mapping=None, fail=None):
        self.mapping = mapping or {}
        self.fail = set(fail or [])

    async def fetch(self, url):
        if url in self.fail:
            raise ConnectionError("conn refused")
        return self.mapping.get(url, (404, ""))


def _approved_source(**over):
    src = {
        "id": "cs_m_metrics",
        "name": "观测指标测试源",
        "status": "approved",
        "enabled": True,
        "type": "single_page",
        "seeds": ["https://example.com/page"],
        "allowed_domains": ["example.com"],
        "respect_robots": True,
        "user_agent": "OctoEverDataBot/1.0",
        "fetch": {"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1},
        "parse": {"selector": "", "content_selector": "", "pagination": ""},
        "raw_retention_days": 7,
    }
    src.update(over)
    return src


def _val(metric, *labels):
    return metric.labels(*labels)._value.get()


def _run(src, fetcher, tmp_path, **kw):
    return asyncio.run(run_crawl(src, fetcher=fetcher, raw_root=tmp_path, tenant_id="default", **kw))


ROBOTS = {"https://example.com/robots.txt": (404, "")}
LIST_HTML = '<html><body><ul><li class="item"><a href="/a">甲</a></li></ul></body></html>'
DETAIL = '<html><body><div class="detail">正文内容。</div></body></html>'


# ───────────────────────── 抓取分桶（成功率） ─────────────────────────

class TestFetchBuckets:
    def test_ok(self, tmp_path):
        sid = "cs_m_fetch_ok"
        f = StubFetcher({**ROBOTS, "https://example.com/page": (200, "<html><body>内容</body></html>")})
        _run(_approved_source(id=sid), f, tmp_path)
        assert _val(metrics.CRAWL_FETCHES, "default", sid, "ok") == 1
        assert _val(metrics.CRAWL_FETCHES, "default", sid, "http_5xx") == 0
        assert _val(metrics.CRAWL_FETCHES, "default", sid, "error") == 0

    def test_http_error_buckets(self, tmp_path):
        sid = "cs_m_fetch_err"
        f = StubFetcher({**ROBOTS, "https://example.com/a": (500, ""), "https://example.com/b": (403, "")})
        src = _approved_source(id=sid, seeds=["https://example.com/a", "https://example.com/b"])
        items = _run(src, f, tmp_path)
        assert items == []  # HTTP ≥400 的详情页被跳过
        assert _val(metrics.CRAWL_FETCHES, "default", sid, "http_5xx") == 1
        assert _val(metrics.CRAWL_FETCHES, "default", sid, "http_4xx") == 1
        assert _val(metrics.CRAWL_FETCHES, "default", sid, "ok") == 0

    def test_exception_detail_caught(self, tmp_path):
        sid = "cs_m_fetch_exc"
        f = StubFetcher({**ROBOTS, "https://example.com/page": (200, "<html><body>内容</body></html>")},
                        fail={"https://example.com/page"})
        _run(_approved_source(id=sid), f, tmp_path)
        assert _val(metrics.CRAWL_FETCHES, "default", sid, "error") == 1
        assert _val(metrics.CRAWL_ITEMS, "default", sid) == 0

    def test_exception_list_continues_and_counts(self, tmp_path):
        sid = "cs_m_fetch_abort"
        f = StubFetcher({**ROBOTS}, fail={"https://example.com/list"})
        src = _approved_source(id=sid, type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "a", "content_selector": "", "pagination": ""})
        # B6：列表页单页异常不再中断整轮（单 URL 失败不中断），产出为空但爬取完成
        items = _run(src, f, tmp_path)
        assert items == []
        assert _val(metrics.CRAWL_FETCHES, "default", sid, "error") == 1


# ───────────────────────── 解析失败率 ─────────────────────────

class TestParseFail:
    def test_detail_selector_miss(self, tmp_path):
        sid = "cs_m_parse_detail"
        f = StubFetcher({**ROBOTS, "https://example.com/page": (200, "<html><body>无正文选择器命中</body></html>")})
        src = _approved_source(id=sid, parse={"selector": "", "content_selector": ".no-such", "pagination": ""})
        items = _run(src, f, tmp_path)
        assert items == []
        assert _val(metrics.CRAWL_PARSE_FAIL, "default", sid, "detail") == 1

    def test_list_first_page_miss(self, tmp_path):
        sid = "cs_m_parse_list"
        f = StubFetcher({**ROBOTS, "https://example.com/list": (200, "<html><body>无链接</body></html>")})
        src = _approved_source(id=sid, type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail", "pagination": ""})
        items = _run(src, f, tmp_path)
        assert items == []
        assert _val(metrics.CRAWL_PARSE_FAIL, "default", sid, "list") == 1

    def test_list_pagination_terminator_not_counted(self, tmp_path):
        """分页末尾的「无新链接→停」是正常终止，不记为解析失败。"""
        sid = "cs_m_parse_pagend"
        f = StubFetcher({**ROBOTS,
                         "https://example.com/list": (200, LIST_HTML),
                         "https://example.com/list?page=2": (200, "<html><body>空页</body></html>"),
                         "https://example.com/a": (200, DETAIL)})
        src = _approved_source(id=sid, type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail", "pagination": "?page={n}"})
        items = _run(src, f, tmp_path)
        assert len(items) == 1
        assert _val(metrics.CRAWL_PARSE_FAIL, "default", sid, "list") == 0
        assert _val(metrics.CRAWL_PARSE_FAIL, "default", sid, "detail") == 0

    def test_sitemap_empty(self, tmp_path):
        sid = "cs_m_parse_sm"
        f = StubFetcher({**ROBOTS, "https://example.com/sitemap.xml": (200, "<?xml version='1.0'?><urlset></urlset>")})
        src = _approved_source(id=sid, type="sitemap", seeds=["https://example.com/sitemap.xml"])
        items = _run(src, f, tmp_path)
        assert items == []
        assert _val(metrics.CRAWL_PARSE_FAIL, "default", sid, "sitemap") == 1

    def test_no_content_signal_not_counted(self, tmp_path):
        """空 content_selector 的 list_page：整页兜底恒非空 → 详情不记解析失败（与漂移掩蔽同口径）。"""
        sid = "cs_m_parse_nosig"
        f = StubFetcher({**ROBOTS,
                         "https://example.com/list": (200, LIST_HTML),
                         "https://example.com/a": (200, "<html><body>无正文</body></html>")})
        src = _approved_source(id=sid, type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": "", "pagination": ""})
        items = _run(src, f, tmp_path)
        assert len(items) == 1
        assert _val(metrics.CRAWL_PARSE_FAIL, "default", sid, "list") == 0
        assert _val(metrics.CRAWL_PARSE_FAIL, "default", sid, "detail") == 0


# ───────────────────────── 去重率 + 产出 ─────────────────────────

class TestDedupAndItems:
    def test_content_dedup(self, tmp_path):
        sid = "cs_m_dedup_content"
        SAME = '<html><body><div class="detail">相同内容</div></body></html>'
        f = StubFetcher({**ROBOTS, "https://example.com/a": (200, SAME), "https://example.com/b": (200, SAME)})
        src = _approved_source(id=sid, seeds=["https://example.com/a", "https://example.com/b"])
        items = _run(src, f, tmp_path)
        assert len(items) == 1
        assert _val(metrics.CRAWL_DEDUP_SKIP, "default", sid, "content") == 1
        assert _val(metrics.CRAWL_ITEMS, "default", sid) == 1

    def test_url_dedup(self, tmp_path):
        sid = "cs_m_dedup_url"
        f = StubFetcher({**ROBOTS, "https://example.com/a": (200, "<html><body>内容甲</body></html>")})
        src = _approved_source(id=sid, seeds=["https://example.com/a", "https://example.com/a"])
        items = _run(src, f, tmp_path)
        assert len(items) == 1
        assert _val(metrics.CRAWL_DEDUP_SKIP, "default", sid, "url") == 1
        assert _val(metrics.CRAWL_ITEMS, "default", sid) == 1

    def test_items_produced(self, tmp_path):
        sid = "cs_m_items"
        f = StubFetcher({**ROBOTS,
                         "https://example.com/a": (200, "<html><body>甲</body></html>"),
                         "https://example.com/b": (200, "<html><body>乙</body></html>")})
        src = _approved_source(id=sid, seeds=["https://example.com/a", "https://example.com/b"])
        items = _run(src, f, tmp_path)
        assert len(items) == 2
        assert _val(metrics.CRAWL_ITEMS, "default", sid) == 2
        assert _val(metrics.CRAWL_DEDUP_SKIP, "default", sid, "content") == 0


# ───────────────────────── 数据新鲜度 ─────────────────────────

class TestFreshness:
    def test_last_success_set_when_items(self, tmp_path):
        sid = "cs_m_fresh_ok"
        f = StubFetcher({**ROBOTS, "https://example.com/page": (200, "<html><body>内容</body></html>")})
        _run(_approved_source(id=sid), f, tmp_path)
        assert _val(metrics.CRAWL_LAST_SUCCESS, "default", sid) > 0

    def test_last_success_not_set_when_no_items(self, tmp_path):
        """产出 0 条（选择器坏了）→ 时间戳不刷新 → 新鲜度持续变大反映数据变旧。"""
        sid = "cs_m_fresh_empty"
        f = StubFetcher({**ROBOTS, "https://example.com/page": (200, "<html><body>无正文</body></html>")})
        src = _approved_source(id=sid, parse={"selector": "", "content_selector": ".no-such", "pagination": ""})
        items = _run(src, f, tmp_path)
        assert items == []
        assert _val(metrics.CRAWL_LAST_SUCCESS, "default", sid) == 0


# ───────────────────────── 任务收尾分桶（crawl_runs_total） ─────────────────────────

class TestRunOutcomes:
    def test_paused_is_its_own_bucket(self):
        """任务暂停独立成桶：runner 把 status 原值直接作 label，paused 不折进 cancelled
        （折进去等于把用户主动暂停谎报成「终止」）。"""
        sid = "cs_m_runs_paused"
        metrics.run_finished(sid, "default", "paused", 1.5)
        assert _val(metrics.CRAWL_RUNS, "default", sid, "paused") == 1
        assert _val(metrics.CRAWL_RUNS, "default", sid, "cancelled") == 0

    def test_status_labels_are_distinct(self):
        """六态各自独立计数（success/partial/empty/error/cancelled/paused 互不串）。"""
        sid = "cs_m_runs_six"
        for st in ("success", "partial", "empty", "error", "cancelled", "paused"):
            metrics.run_finished(sid, "default", st, 0.1)
        for st in ("success", "partial", "empty", "error", "cancelled", "paused"):
            assert _val(metrics.CRAWL_RUNS, "default", sid, st) == 1

    def test_partial_empty_not_folded_into_success(self):
        """采集成效两态独立成桶：折进 success 会让「没抓全/没抓到」在监控面冒充正常
        （run status 已是 partial/empty，label 必须如实透传）。"""
        sid = "cs_m_runs_effect"
        metrics.run_finished(sid, "default", "partial", 0.5)
        metrics.run_finished(sid, "default", "empty", 0.2)
        assert _val(metrics.CRAWL_RUNS, "default", sid, "partial") == 1
        assert _val(metrics.CRAWL_RUNS, "default", sid, "empty") == 1
        assert _val(metrics.CRAWL_RUNS, "default", sid, "success") == 0


# ───────────────────────── /metrics 暴露 ─────────────────────────

def test_metrics_endpoint_exposes_crawl_metrics(_metrics_user):
    """/metrics 走 JWT 鉴权（不在公开白名单），带 token 后可读且含 crawl_* 指标。"""
    from octoever.auth.jwt_handler import create_token
    from octoever.main import app
    from fastapi.testclient import TestClient

    token = create_token("metrics_sa", "default", "super_admin")
    resp = TestClient(app, headers={"Authorization": f"Bearer {token}"}).get("/metrics")
    assert resp.status_code == 200
    assert "crawl_fetches_total" in resp.text
    assert "crawl_parse_fail_total" in resp.text
    assert "crawl_dedup_skipped_total" in resp.text
    assert "crawl_items_produced_total" in resp.text
    assert "crawl_last_success_unixtime_seconds" in resp.text

    # 无 token → 401（指标不匿名泄露）
    assert TestClient(app).get("/metrics").status_code == 401

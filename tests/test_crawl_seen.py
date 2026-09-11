"""持续增量抓取（v0.34）测试 —— crawl_seen 基线 + engine 增量 diff + quality 豁免 + API。

覆盖：
- engine：list_page 双轮增量（第二轮不重抓已见、seen_skipped/seen_new 计数）、sitemap
  前段全已见仍取到后续新条目、preview 不套基线；
- quality：增量空轮 all_seen 豁免（不判 empty/bad），真失效空轮仍 bad；
- seen_store：增/读/计/清 + skip 去重 + 租户隔离；
- API：重置基线权限（editor 200 / viewer 403 / 404）、GET source seen_count 挂载、
  删源连带清基线。
"""

import asyncio

import pytest
from fastapi.testclient import TestClient

from octoever.config import settings
from octoever.crawl.quality import evaluate_quality
from octoever.crawl.source_store import get_crawl_source_store
from octoever.main import app

STORE = "default"

# ───────────────────────── 引擎测试工具（仿 test_crawl_engine） ─────────────────────────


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


def _approved_source(**over):
    src = {
        "id": "cs_seentest",
        "name": "增量测试源",
        "status": "approved",
        "enabled": True,
        "type": "list_page",
        "seeds": ["https://example.com/list"],
        "allowed_domains": ["example.com"],
        "respect_robots": True,
        "user_agent": "OctoEverDataBot/1.0",
        "fetch": {"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1},
        "parse": {"selector": "li.item a", "content_selector": ".detail", "pagination": ""},
        "raw_retention_days": 7,
        "incremental": False,
    }
    src.update(over)
    return src


LIST_HTML = ('<html><head><title>列表页</title></head><body>'
             '<ul><li class="item"><a href="/a">甲</a></li>'
             '<li class="item"><a href="/b">乙</a></li></ul></body></html>')
# 第二轮出现新条目 /c（增量下只该抓 /c）
LIST_HTML_C = ('<html><head><title>列表页</title></head><body>'
               '<ul><li class="item"><a href="/a">甲</a></li>'
               '<li class="item"><a href="/b">乙</a></li>'
               '<li class="item"><a href="/c">丙</a></li></ul></body></html>')

DETAIL_A = '<html><head><title>甲</title></head><body><div class="detail">正文甲</div></body></html>'
DETAIL_B = '<html><head><title>乙</title></head><body><div class="detail">正文乙</div></body></html>'
DETAIL_C = '<html><head><title>丙</title></head><body><div class="detail">正文丙</div></body></html>'


# ───────────────────────── engine 增量 ─────────────────────────


class TestEngineIncremental:
    def test_list_page_two_round_incremental(self, tmp_path):
        """双轮增量：首轮全量（seen_new=2），第二轮只抓新条目 /c（跳过已见 /a /b）。"""
        from octoever.crawl.engine import run_crawl

        src = _approved_source(incremental=True)

        # 首轮：空基线 → 全量抓 a、b
        f1 = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, LIST_HTML),
            "https://example.com/a": (200, DETAIL_A),
            "https://example.com/b": (200, DETAIL_B),
        })
        stats1: dict = {}
        out1: list[str] = []
        items1 = asyncio.run(run_crawl(src, fetcher=f1, raw_root=tmp_path, tenant_id=STORE,
                                       stats=stats1, seen_out=out1))
        assert {i["ref"] for i in items1} == {"crawl:https://example.com/a",
                                              "crawl:https://example.com/b"}
        assert stats1["seen_new"] == 2
        assert stats1["seen_skipped"] == 0
        assert out1 == ["https://example.com/a", "https://example.com/b"]

        # 第二轮：baseline 含 a/b；列表出现新 /c，但 a/b 的映射故意缺（若被重抓则 404）
        baseline = set(out1)
        f2 = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, LIST_HTML_C),
            "https://example.com/c": (200, DETAIL_C),
        })
        stats2: dict = {}
        out2: list[str] = []
        items2 = asyncio.run(run_crawl(src, fetcher=f2, raw_root=tmp_path, tenant_id=STORE,
                                       stats=stats2, seen_baseline=baseline, seen_out=out2))
        assert {i["ref"] for i in items2} == {"crawl:https://example.com/c"}
        assert stats2["seen_skipped"] == 2   # a、b 已在基线
        assert stats2["seen_new"] == 1       # 只新抓 c
        assert out2 == ["https://example.com/c"]
        assert "https://example.com/a" not in f2.calls
        assert "https://example.com/b" not in f2.calls

    def test_extract_miss_url_not_written_to_baseline(self, tmp_path):
        """正文选择器 0 命中（抓到页但产出 0 条）的 URL **不入基线** —— 下轮重抓而非被永久跳过。

        回归 2026-09-10：此前 HTTP<400 即入基线，于是一旦内容选择器写坏，整批 URL 会被永久
        跳过且永不自愈（任务只显示 partial/empty，用户无从知道这些 URL 已被判死刑）。
        """
        from octoever.crawl.engine import run_crawl

        src = _approved_source(incremental=True)
        src["parse"]["content_selector"] = ".no-such-class"   # 抓得到页、正文提取 0 命中
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, LIST_HTML),
            "https://example.com/a": (200, DETAIL_A),
            "https://example.com/b": (200, DETAIL_B),
        })
        stats: dict = {}
        out: list[str] = []
        items = asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id=STORE,
                                      stats=stats, seen_out=out))
        assert items == []                                # 正文空 → 整行丢弃、产出 0 条
        assert out == []                                  # 关键：不入基线 → 下轮仍会重抓
        assert stats["seen_new"] == 0
        assert "https://example.com/a" in f.calls         # 本轮确实抓了（不是没抓）
        assert any(x.get("extract") for x in stats["failed_urls"])   # 提取层失败仍进样本

    def test_list_page_all_seen_round_fetches_no_details(self, tmp_path):
        """第二轮全已见：列表照抓（便宜），但不发任何详情请求（produced=0）。"""
        from octoever.crawl.engine import run_crawl

        src = _approved_source(incremental=True)
        mapping = {
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, LIST_HTML),
        }
        f = StubFetcher(mapping)
        stats: dict = {}
        items = asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id=STORE,
                                      stats=stats, seen_baseline={"https://example.com/a",
                                                                  "https://example.com/b"},
                                      seen_out=[]))
        assert items == []
        assert stats["seen_skipped"] == 2
        assert stats["seen_new"] == 0
        assert "https://example.com/list" in f.calls      # 发现页照抓
        assert "https://example.com/a" not in f.calls     # 详情一律不抓
        assert "https://example.com/b" not in f.calls

    def test_sitemap_skips_ahead_past_all_seen_head(self, tmp_path):
        """sitemap 前段全已见：边迭代边过滤，仍能取到后续新条目（旧 islice 截断会够不到）。"""
        from octoever.crawl.engine import run_crawl

        sm = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
              '<url><loc>https://example.com/a</loc></url>'
              '<url><loc>https://example.com/b</loc></url>'
              '<url><loc>https://example.com/c</loc></url>'
              '<url><loc>https://example.com/d</loc></url></urlset>')
        src = _approved_source(type="sitemap", seeds=["https://example.com/sitemap.xml"],
                               incremental=True)
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/sitemap.xml": (200, sm),
            "https://example.com/d": (200, DETAIL_C),
        })
        stats: dict = {}
        items = asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id=STORE,
                                      stats=stats, fetch_limit=2,   # limit=2 < 前段已见 3 条
                                      seen_baseline={"https://example.com/a",
                                                     "https://example.com/b",
                                                     "https://example.com/c"},
                                      seen_out=[]))
        assert {i["ref"] for i in items} == {"crawl:https://example.com/d"}
        assert stats["seen_skipped"] == 3
        assert "https://example.com/d" in f.calls
        assert not any(u in f.calls for u in ("https://example.com/a", "https://example.com/b",
                                              "https://example.com/c"))

    def test_non_incremental_still_fetches_seen_head(self, tmp_path):
        """incremental=False（默认）：即使传了 seen_baseline 也不套——行为与旧版一致。"""
        from octoever.crawl.engine import run_crawl

        src = _approved_source(type="sitemap", seeds=["https://example.com/sitemap.xml"])
        sm = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
              '<url><loc>https://example.com/a</loc></url></urlset>')
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/sitemap.xml": (200, sm),
            "https://example.com/a": (200, DETAIL_A),
        })
        stats: dict = {}
        items = asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id=STORE,
                                      stats=stats, seen_baseline={"https://example.com/a"},
                                      seen_out=[]))
        assert len(items) == 1          # 非增量：仍重抓
        assert stats["seen_skipped"] == 0
        assert "https://example.com/a" in f.calls

    def test_preview_does_not_apply_baseline(self, tmp_path):
        """preview=True 不套基线：展示的是当前页面形态而非增量 diff。"""
        from octoever.crawl.engine import run_crawl

        src = _approved_source(status="draft", enabled=False, incremental=True)
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, LIST_HTML),
            "https://example.com/a": (200, DETAIL_A),
            "https://example.com/b": (200, DETAIL_B),
        })
        stats: dict = {}
        items = asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id=STORE,
                                      stats=stats, preview=True,
                                      seen_baseline={"https://example.com/a",
                                                     "https://example.com/b"},
                                      seen_out=[]))
        assert len(items) == 2          # 已见 URL 也全量重抓
        assert stats["seen_skipped"] == 0
        assert "https://example.com/a" in f.calls


# ───────────────────────── quality：all_seen 豁免 ─────────────────────────


class TestQualityIncremental:
    def test_incremental_idle_round_all_seen_not_bad(self):
        """增量空轮（全 URL 已见被跳过、0 产出）→ all_seen 豁免，不判 empty/bad。"""
        q = evaluate_quality({"fetched": 3, "seen_skipped": 3}, [], {"incremental": True})
        assert q["all_seen"] is True
        assert q["empty"] is False
        assert q["bad"] is False
        assert q["produced"] == 0

    def test_list_failure_empty_still_bad(self):
        """非增量空轮（0 链接/全失败、seen_skipped==0）仍判 empty → bad（真失效告警不豁免）。"""
        q = evaluate_quality({"fetched": 3, "seen_skipped": 0}, [], {})
        assert q["all_seen"] is False
        assert q["empty"] is True
        assert q["bad"] is True

    def test_incremental_empty_no_skips_is_bad(self):
        """增量源但本轮无已见可跳过（真失效：0 链接/全失败）→ 不豁免，照常告警。"""
        q = evaluate_quality({"fetched": 3, "seen_skipped": 0}, [], {"incremental": True})
        assert q["all_seen"] is False
        assert q["empty"] is True
        assert q["bad"] is True


# ───────────────────────── seen_store ─────────────────────────


class TestSeenStore:
    def test_add_load_count_clear(self):
        from octoever.crawl.seen_store import (add_seen_urls, clear_seen_urls,
                                               count_seen_urls, load_seen_urls)
        assert add_seen_urls(STORE, "cs_1", ["https://x/a", "https://x/b"]) == 2
        assert add_seen_urls(STORE, "cs_1", ["https://x/a", "https://x/c"]) == 1  # /a 重复不入
        assert load_seen_urls(STORE, "cs_1") == {"https://x/a", "https://x/b", "https://x/c"}
        assert count_seen_urls(STORE, "cs_1") == 3
        assert clear_seen_urls(STORE, "cs_1") == 3
        assert count_seen_urls(STORE, "cs_1") == 0

    def test_add_skip_param_diff_avoids_duplicate(self):
        """runner 已装载基线时传 skip 直接 diff：已见 URL 不再重复插。"""
        from octoever.crawl.seen_store import (add_seen_urls, count_seen_urls,
                                               load_seen_urls)
        add_seen_urls(STORE, "cs_2", ["https://x/a"])
        baseline = load_seen_urls(STORE, "cs_2")          # {"https://x/a"}
        added = add_seen_urls(STORE, "cs_2", ["https://x/a", "https://x/b"], skip=baseline)
        assert added == 1
        assert count_seen_urls(STORE, "cs_2") == 2

    def test_tenant_isolation(self):
        from octoever.crawl.seen_store import (add_seen_urls, clear_seen_urls,
                                               count_seen_urls, load_seen_urls)
        add_seen_urls("tenant_a", "cs_3", ["https://x/a"])
        add_seen_urls("tenant_b", "cs_3", ["https://x/a", "https://x/b"])
        assert load_seen_urls("tenant_a", "cs_3") == {"https://x/a"}
        assert count_seen_urls("tenant_a", "cs_3") == 1
        assert count_seen_urls("tenant_b", "cs_3") == 2
        assert clear_seen_urls("tenant_a", "cs_3") == 1   # 只清本租户
        assert count_seen_urls("tenant_b", "cs_3") == 2

    def test_add_empty_returns_zero(self):
        from octoever.crawl.seen_store import add_seen_urls, count_seen_urls
        assert add_seen_urls(STORE, "cs_4", []) == 0
        assert add_seen_urls(STORE, "cs_4", ["  ", None]) == 0
        assert count_seen_urls(STORE, "cs_4") == 0


# ───────────────────────── API ─────────────────────────


@pytest.fixture
def _jwt_secret():
    settings.jwt_secret = "test-secret-for-seen-tests"


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("seen_editor", "Editor@12345", STORE, role="editor")
    UserStore().create("seen_viewer", "Viewer@12345", STORE, role="viewer")


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每测试先清空 meta 库（autouse），此处补回 default 租户行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=STORE, name=STORE, database_url=""))
        session.commit()
    finally:
        session.close()


_ROLE_OF_USER = {"seen_editor": "editor", "seen_viewer": "viewer"}


def _tok(user: str):
    from octoever.auth.jwt_handler import create_token
    return create_token(user, STORE, _ROLE_OF_USER[user])


def _client(user: str):
    return TestClient(app, headers={"Authorization": f"Bearer {_tok(user)}"})


def _new_source(**over):
    """直接 store 层建 list_page 增量源（API 需跑审批，store 层快且稳）。"""
    item = {
        "name": "增量源",
        "type": "list_page",
        "seeds": ["https://example.com/list"],
        "allowed_domains": ["example.com"],
        "parse": {"selector": "li.item a", "content_selector": "", "pagination": ""},
        "incremental": True,
    }
    item.update(over)
    return get_crawl_source_store().create(STORE, item, "creator")


class TestSeenAPI:
    def test_reset_seen_editor_ok_viewer_forbidden(self, _users):
        src = _new_source()
        from octoever.crawl.seen_store import add_seen_urls
        add_seen_urls(STORE, src["id"], ["https://x/a", "https://x/b"])
        # viewer → 403
        assert _client("seen_viewer").delete(f"/api/v1/crawl/sources/{src['id']}/seen").status_code == 403
        # editor → 200，返回删除条数
        r = _client("seen_editor").delete(f"/api/v1/crawl/sources/{src['id']}/seen")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "reset"
        assert body["deleted"] == 2

    def test_reset_seen_missing_source_404(self, _users):
        r = _client("seen_editor").delete("/api/v1/crawl/sources/cs_nonexist/seen")
        assert r.status_code == 404

    def test_get_source_mounts_seen_count(self, _users):
        src = _new_source()
        from octoever.crawl.seen_store import add_seen_urls
        add_seen_urls(STORE, src["id"], ["https://x/a", "https://x/b", "https://x/c"])
        r = _client("seen_editor").get(f"/api/v1/crawl/sources/{src['id']}")
        assert r.status_code == 200
        assert r.json()["seen_count"] == 3

    def test_get_source_non_incremental_no_seen_count(self, _users):
        src = _new_source(incremental=False)
        r = _client("seen_editor").get(f"/api/v1/crawl/sources/{src['id']}")
        assert r.status_code == 200
        assert "seen_count" not in r.json()          # 非增量源不挂

    def test_delete_source_clears_baseline(self, _users):
        src = _new_source()
        from octoever.crawl.seen_store import (add_seen_urls, count_seen_urls)
        add_seen_urls(STORE, src["id"], ["https://x/a"])
        # draft 源 editor 可删（approved 才需超管）；删源应连带清基线，不留孤儿
        r = _client("seen_editor").delete(f"/api/v1/crawl/sources/{src['id']}")
        assert r.status_code == 200
        assert count_seen_urls(STORE, src["id"]) == 0

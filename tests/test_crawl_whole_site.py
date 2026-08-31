"""整站递归（whole_site）测试 —— BFS 覆盖 / max_depth / max_pages / 域名越界 / 资源过滤 / min_content_len / 配置钳制。

robots.txt 404 约定与 test_crawl_engine 一致：RobotsChecker 对 404 放行。
"""

import asyncio

import pytest

from octoever.crawl.drift import hit_rate
from octoever.crawl.engine import run_crawl
from octoever.crawl.source_store import (
    _normalize_crawl,
    get_crawl_source_store,
)

ROBOTS = "https://example.com/robots.txt"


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


def _ws_source(**over):
    src = {
        "id": "cs_wstest",
        "name": "整站递归测试",
        "status": "approved",
        "enabled": True,
        "type": "whole_site",
        "seeds": ["https://example.com/"],
        "allowed_domains": ["example.com"],
        "respect_robots": True,
        "user_agent": "OctoEverDataBot/1.0",
        "fetch": {"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1},
        "parse": {"selector": "", "content_selector": "", "pagination": ""},
        "crawl": {"max_depth": 4, "max_pages": 500, "min_content_len": 300},
        "raw_retention_days": 7,
    }
    src.update(over)
    return src


def _page(*links, text="正文内容" * 80, title="页"):
    """构造含若干站内链接的页面。默认正文 320 字符 > 300 阈值（min_content_len）。"""
    lis = "".join(f'<a href="{u}">l</a>' for u in links)
    return f'<html><head><title>{title}</title></head><body>{lis}<p>{text}</p></body></html>'


def _run(source, fetcher, tmp_path):
    return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=tmp_path, tenant_id="default"))


# ───────────────────────── 引擎：BFS 递归 ─────────────────────────

class TestWholeSiteEngine:
    def test_bfs_covers_all_subpages(self, tmp_path):
        f = StubFetcher({
            ROBOTS: (404, ""),
            "https://example.com/": (200, _page("/a", "/b", title="首页")),
            "https://example.com/a": (200, _page("/c", title="甲")),
            "https://example.com/b": (200, _page(title="乙")),
            "https://example.com/c": (200, _page(title="丙")),
        })
        items = _run(_ws_source(), f, tmp_path)
        refs = {i["ref"] for i in items}
        assert refs == {
            "crawl:https://example.com/",
            "crawl:https://example.com/a",
            "crawl:https://example.com/b",
            "crawl:https://example.com/c",
        }
        # BFS 广度优先：/a /b（depth1）先于 /c（depth2）被抓
        assert f.calls.index("https://example.com/a") < f.calls.index("https://example.com/c")

    def test_single_page_network_error_does_not_abort_bfs(self, tmp_path):
        # B6：整站 BFS 单页连接错误 → 不中断整轮，其余分支照常产出 + 失败 URL 进样本
        f = StubFetcher({
            ROBOTS: (404, ""),
            "https://example.com/": (200, _page("/a", "/b", title="首页")),
            "https://example.com/a": (200, _page(title="甲")),
            "https://example.com/b": (200, _page(title="乙")),
        }, fail=["https://example.com/a"])
        stats = {}
        items = asyncio.run(run_crawl(_ws_source(), fetcher=f, raw_root=tmp_path,
                                      tenant_id="default", stats=stats))
        refs = {i["ref"] for i in items}
        assert "crawl:https://example.com/a" not in refs  # 失败页不产出
        assert "crawl:https://example.com/b" in refs       # 其余分支照常
        assert any(x["url"] == "https://example.com/a" for x in stats["failed_urls"])

    def test_max_depth_stops_expansion(self, tmp_path):
        f = StubFetcher({
            ROBOTS: (404, ""),
            "https://example.com/": (200, _page("/a", title="首页")),
            "https://example.com/a": (200, _page("/a/deep", title="甲")),
            "https://example.com/a/deep": (200, _page(title="深")),
        })
        src = _ws_source(crawl={"max_depth": 1, "max_pages": 500, "min_content_len": 1})
        items = _run(src, f, tmp_path)
        refs = {i["ref"] for i in items}
        assert refs == {"crawl:https://example.com/", "crawl:https://example.com/a"}
        assert "https://example.com/a/deep" not in f.calls  # 深度越界页不抓

    def test_max_pages_truncates(self, tmp_path):
        f = StubFetcher({
            ROBOTS: (404, ""),
            "https://example.com/": (200, _page("/a", "/b", "/c", title="首页")),
            "https://example.com/a": (200, _page(title="甲")),
            "https://example.com/b": (200, _page(title="乙")),
            "https://example.com/c": (200, _page(title="丙")),
        })
        src = _ws_source(crawl={"max_depth": 8, "max_pages": 2, "min_content_len": 1})
        items = _run(src, f, tmp_path)
        assert len(items) == 2  # 仅种子 + /a 抓到页数上限
        assert "https://example.com/b" not in f.calls
        assert "https://example.com/c" not in f.calls

    def test_outside_domain_not_followed(self, tmp_path):
        f = StubFetcher({
            ROBOTS: (404, ""),
            "https://example.com/": (200, _page("https://evil.com/x", "/ok", title="首页")),
            "https://example.com/ok": (200, _page(title="站内")),
        })
        items = _run(_ws_source(), f, tmp_path)
        assert "https://evil.com/x" not in f.calls  # 外站链接不跟随
        refs = {i["ref"] for i in items}
        assert "crawl:https://evil.com/x" not in refs
        assert "crawl:https://example.com/ok" in refs

    def test_empty_allowed_domains_unrestricted(self, tmp_path):
        """授权域名留空 = 不限域名：BFS 会跟随外站链接（引擎 _allowed 空数组全放行）。"""
        f = StubFetcher({
            ROBOTS: (404, ""),
            "https://evil.com/robots.txt": (404, ""),
            "https://example.com/": (200, _page("/a", "https://evil.com/x", title="首页")),
            "https://example.com/a": (200, _page(title="甲")),
            "https://evil.com/x": (200, _page(title="外站")),
        })
        src = _ws_source(allowed_domains=[])  # 空授权 = 不限制
        items = _run(src, f, tmp_path)
        assert "https://evil.com/x" in f.calls  # 外站被跟随
        refs = {i["ref"] for i in items}
        assert "crawl:https://evil.com/x" in refs

    def test_asset_links_skipped(self, tmp_path):
        f = StubFetcher({
            ROBOTS: (404, ""),
            "https://example.com/": (200, _page("/a", "/img/logo.png", "/static/app.js", "/doc.pdf", title="首页")),
            "https://example.com/a": (200, _page(title="甲")),
        })
        items = _run(_ws_source(), f, tmp_path)
        for asset in ("/img/logo.png", "/static/app.js", "/doc.pdf"):
            assert f"https://example.com{asset}" not in f.calls  # 资源链接不抓
        refs = {i["ref"] for i in items}
        assert refs == {"crawl:https://example.com/", "crawl:https://example.com/a"}

    def test_hit_rate_never_exceeds_100(self, tmp_path):
        """P2-A1：整站命中率互斥——正文页只计 content_hit、不再同时计 list_hit，命中率 ≤100%。

        回归场景：种子页既是正文（≥min_content_len）又带站内出链，旧逻辑一页「list_total+1 且
        content_hit+1 且 list_hit+1」会拉出 >100% 命中率（3 页计出 4 次命中）。
        """
        f = StubFetcher({
            ROBOTS: (404, ""),
            "https://example.com/": (200, _page("/a", "/b", title="首页")),  # 正文 + 2 出链
            "https://example.com/a": (200, _page(title="甲")),                 # 正文、无出链
            "https://example.com/b": (200, _page(title="乙")),                 # 正文、无出链
        })
        src = _ws_source(crawl={"max_depth": 4, "max_pages": 500, "min_content_len": 300})
        stats: dict = {}
        asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id="default", stats=stats))
        assert stats["list_total"] == 3
        assert stats["content_hit"] == 3   # 三页全是正文 → 全计 content_hit
        assert stats["list_hit"] == 0      # 正文页不再计 list_hit
        assert 0 <= hit_rate(stats) <= 100.0

    def test_min_content_len_gates_emit_but_still_follows(self, tmp_path):
        f = StubFetcher({
            ROBOTS: (404, ""),
            "https://example.com/": (200, _page("/thin", title="首页")),
            "https://example.com/thin": (200, "<html><head><title>薄</title></head><body>短</body></html>"),
        })
        src = _ws_source(crawl={"max_depth": 4, "max_pages": 500, "min_content_len": 300})
        items = _run(src, f, tmp_path)
        refs = {i["ref"] for i in items}
        assert "crawl:https://example.com/thin" not in refs  # 薄页不产出
        assert "crawl:https://example.com/" in refs
        assert "https://example.com/thin" in f.calls  # 但仍跟随其链接


# ───────────────────────── store：配置块与钳制 ─────────────────────────

STORE = "default"


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=STORE, name=STORE, database_url=""))
        session.commit()
    finally:
        session.close()


class TestWholeSiteStore:
    def test_create_whole_site_default_crawl_block(self):
        it = get_crawl_source_store().create(STORE, {
            "name": "整站源",
            "type": "whole_site",
            "seeds": ["https://example.com/"],
            "allowed_domains": ["example.com"],
        }, "creator")
        assert it["type"] == "whole_site"
        assert it["crawl"] == {"max_depth": 4, "max_pages": 500, "min_content_len": 300}

    def test_normalize_crawl_clamps_hard_ceiling(self):
        assert _normalize_crawl({"max_depth": 99, "max_pages": 99999, "min_content_len": 0}) == {
            "max_depth": 8,   # 钳到硬顶 _WS_MAX_DEPTH_CEIL
            "max_pages": 2000,  # 钳到硬顶 _WS_MAX_PAGES_CEIL
            "min_content_len": 1,  # 至少 1
        }

    def test_update_crawl_block_merged_and_clamped(self):
        store = get_crawl_source_store()
        it = store.create(STORE, {
            "name": "整站源",
            "type": "whole_site",
            "seeds": ["https://example.com/"],
            "allowed_domains": ["example.com"],
        }, "creator")
        upd = store.update(STORE, it["id"], {"crawl": {"max_depth": 6}})  # 只改深度，其余保留默认
        assert upd["crawl"]["max_depth"] == 6
        assert upd["crawl"]["max_pages"] == 500
        assert upd["crawl"]["min_content_len"] == 300

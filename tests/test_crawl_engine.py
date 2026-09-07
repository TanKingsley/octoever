"""爬取引擎测试 —— robots/parser/fetcher/engine/_read_source 接线。"""

import asyncio
import time

import pytest

from octoever.crawl.engine import cleanup_expired_raw, run_crawl
from octoever.crawl.parser import (
    api_to_text,
    decode_html,
    extract_field,
    extract_links,
    extract_text,
    extract_title,
    parse_sitemap,
)
from octoever.crawl.source_store import _normalize_fields, _normalize_parse
from octoever.crawl.robots import RobotsChecker, parse_robots, robots_allows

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


def _approved_source(**over):
    src = {
        "id": "cs_enginetest",
        "name": "引擎测试源",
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


# ───────────────────────── robots.py ─────────────────────────

class TestRobots:
    def test_parse_robots_groups(self):
        rules = parse_robots("User-agent: *\nDisallow: /a\nUser-agent: Bot\nAllow: /b\n# 注释\n\n")
        assert rules["*"] == [("disallow", "/a")]
        assert rules["bot"] == [("allow", "/b")]

    def test_robots_allows_longest_prefix_allow_wins(self):
        # 最长前缀优先，Allow 覆盖同级 Disallow
        rules = [("disallow", "/"), ("allow", "/public")]
        assert robots_allows("/", rules) is False
        assert robots_allows("/public/x", rules) is True
        # 无匹配 → 允许
        assert robots_allows("/other", [("disallow", "/private")]) is True

    async def _check(self, mapping, urls):
        f = StubFetcher(mapping)
        c = RobotsChecker(fetcher=f)
        return [(u, await c.allow(u)) for u in urls]

    def test_checker_disallow_and_allow(self):
        res = asyncio.run(self._check(
            {"https://example.com/robots.txt": (200, "User-agent: *\nDisallow: /secret")},
            ["https://example.com/secret/x", "https://example.com/public"],
        ))
        assert res == [("https://example.com/secret/x", False), ("https://example.com/public", True)]

    def test_checker_404_allows(self):
        res = asyncio.run(self._check({"https://example.com/robots.txt": (404, "")},
                                      ["https://example.com/anything"]))
        assert res == [("https://example.com/anything", True)]

    def test_checker_403_denies(self):
        res = asyncio.run(self._check({"https://example.com/robots.txt": (403, "")},
                                      ["https://example.com/x"]))
        assert res == [("https://example.com/x", False)]

    def test_checker_network_error_denies(self):
        # B3：网络失败 → 保守拒绝（不再对空规则误判为放行；与 compliance 同口径）
        f = StubFetcher({}, fail=["https://example.com/robots.txt"])
        c = RobotsChecker(fetcher=f)
        assert asyncio.run(c.allow("https://example.com/x")) is False

    def test_checker_network_error_cached_conservative(self):
        # B3：失败 origin 缓存「拒绝」标记（非旧的 {} 空规则），同 origin 后续判定持续拒绝
        f = StubFetcher({}, fail=["https://example.com/robots.txt"])
        c = RobotsChecker(fetcher=f)
        assert asyncio.run(c.allow("https://example.com/a")) is False
        assert f.calls == ["https://example.com/robots.txt"]  # 只抓一次
        assert asyncio.run(c.allow("https://example.com/b")) is False
        assert len(f.calls) == 1  # 后续走缓存，不重复抓取


# ───────────────────────── parser.py ─────────────────────────

LIST_HTML = ('<html><head><title>列表页</title></head><body>'
             '<nav><a href="/nav">导航</a></nav>'
             '<ul><li class="item"><a href="/a">甲</a></li>'
             '<li class="item"><a href="/b">乙</a></li></ul></body></html>')

DETAIL_HTML = ('<html><head><title>甲详情</title></head><body>'
               '<script>bad();</script><div class="detail"><h1>标题甲</h1>'
               '<p>正文一。</p></div></body></html>')


class TestParser:
    def test_extract_links_with_selector(self):
        urls = extract_links(LIST_HTML, "li.item a", "https://example.com/list")
        assert urls == ["https://example.com/a", "https://example.com/b"]
        # 相对链接解析 + 无 selector 返回空
        assert extract_links(LIST_HTML, "", "https://example.com/") == []

    def test_extract_text_content_selector(self):
        text = extract_text(DETAIL_HTML, content_selector=".detail")
        assert "标题甲" in text
        assert "正文一" in text
        assert "bad" not in text  # script 已剔除

    def test_extract_text_whole_page(self):
        text = extract_text(DETAIL_HTML)
        assert "标题甲" in text and "正文一" in text

    def test_extract_title(self):
        assert extract_title(DETAIL_HTML) == "甲详情"

    def test_api_to_text_json(self):
        body = '{"items": [{"id": 1, "name": "x"}]}'
        text = api_to_text(body, content_type="application/json")
        assert '"name": "x"' in text
        # 非 JSON 原样
        assert api_to_text("hello", "text/plain") == "hello"

    def test_parse_sitemap(self):
        sm = ('<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
              '<url><loc>https://example.com/a</loc></url>'
              '<url><loc>https://example.com/b</loc></url></urlset>')
        # parse_sitemap 是惰性生成器（P2-A3）：不物化完整 DOM/URL 列表，用 list() 落盘断言
        assert list(parse_sitemap(sm)) == ["https://example.com/a", "https://example.com/b"]

    def test_decode_html_gb18030(self):
        raw = "<title>中文</title>".encode("gb18030")
        assert "中文" in decode_html(raw)


# ───────────────────────── engine.py ─────────────────────────

class TestEngine:
    def _run(self, source, fetcher, raw_root, **kw):
        return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=raw_root, tenant_id="default", **kw))

    def test_single_page_produces_item(self, tmp_path):
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/page": (200, DETAIL_HTML),
        })
        src = _approved_source(type="single_page", parse={"selector": "", "content_selector": ".detail", "pagination": ""})
        items = self._run(src, f, tmp_path)
        assert len(items) == 1
        assert items[0]["ref"] == "crawl:https://example.com/page"
        assert items[0]["_url"] == "https://example.com/page"
        assert items[0]["_title"] == "甲详情"
        assert "正文一" in items[0]["content"]

    def test_list_page_extracts_links_and_details(self, tmp_path):
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, LIST_HTML),
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (200, '<html><head><title>乙</title></head><body><div class="detail">正文乙</div></body></html>'),
        })
        src = _approved_source(type="list_page",
                               seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail", "pagination": ""})
        items = self._run(src, f, tmp_path)
        refs = {i["ref"] for i in items}
        assert refs == {"crawl:https://example.com/a", "crawl:https://example.com/b"}
        assert items[0]["_title"] == "甲详情"

    def test_list_page_pagination(self, tmp_path):
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, LIST_HTML),
            "https://example.com/list?page=2": (200, '<html><body><ul><li class="item"><a href="/c">丙</a></li></ul></body></html>'),
            "https://example.com/list?page=3": (200, "<html><body></body></html>"),  # 空页 → 停止分页
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (200, '<html><body><div class="detail">乙</div></body></html>'),
            "https://example.com/c": (200, '<html><body><div class="detail">丙</div></body></html>'),
        })
        # 种子即首页，分页模板 ?page={n} 后缀生成 ?page=2..5
        src = _approved_source(type="list_page",
                               seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail",
                                      "pagination": "?page={n}"})
        items = self._run(src, f, tmp_path)
        refs = {i["ref"] for i in items}
        assert "crawl:https://example.com/c" in refs
        assert "crawl:https://example.com/a" in refs

    def test_url_outcomes_tallied_by_result(self, tmp_path):
        # 成功率持久化（2026-09-07）：engine._get 把每页结果记入 stats.outcomes
        # （ok/http_4xx/http_5xx/error，与 crawl_fetches 标签同口径）。metrics 进程内计数
        # 重启清零；此计数随 quality_flags 落库，前端从 occurrences 聚合 → 成功率可 <100% 且重启不丢。
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, '<html><body><ul><li class="item"><a href="/a">甲</a></li>'
                                              '<li class="item"><a href="/b">乙</a></li>'
                                              '<li class="item"><a href="/c">丙</a></li></ul></body></html>'),
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (404, ""),
        }, fail=["https://example.com/c"])
        src = _approved_source(type="list_page",
                               seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail",
                                      "pagination": ""})
        stats = {}
        items = asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id="default", stats=stats))
        # list+a 成功 → ok；b 404 → http_4xx；c 连接失败 → error（run 继续，仅 a 产出）
        assert stats["outcomes"] == {"ok": 2, "http_4xx": 1, "error": 1}
        assert stats["fetched"] == 3  # 4xx 也算 HTTP 响应一页；连接失败不计 fetched
        assert len(items) == 1

    def test_list_page_pagination_single_failure_continues(self, tmp_path):
        # B6：分页中单页连接错误 → 跳过继续下一页，不中断整轮
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, LIST_HTML),
            "https://example.com/list?page=2": (200, ""),
            "https://example.com/list?page=3": (200, '<html><body><ul><li class="item"><a href="/c">丙</a></li></ul></body></html>'),
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (200, '<html><body><div class="detail">乙</div></body></html>'),
            "https://example.com/c": (200, '<html><body><div class="detail">丙</div></body></html>'),
        }, fail=["https://example.com/list?page=2"])
        src = _approved_source(type="list_page",
                               seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail",
                                      "pagination": "?page={n}"})
        stats = {}
        items = asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id="default", stats=stats))
        refs = {i["ref"] for i in items}
        assert "crawl:https://example.com/c" in refs  # 失败页之后的分页照常抓
        assert any(x["url"] == "https://example.com/list?page=2" for x in stats["failed_urls"])

    def test_api_type_content(self, tmp_path):
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/api": (200, '{"rows":[{"id":1,"title":"x"}]}',),
        })
        src = _approved_source(type="api", seeds=["https://example.com/api"])
        items = self._run(src, f, tmp_path)
        assert len(items) == 1
        assert '"title": "x"' in items[0]["content"]

    def test_sitemap_type(self, tmp_path):
        sm = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
              '<url><loc>https://example.com/a</loc></url>'
              '<url><loc>https://example.com/b</loc></url></urlset>')
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/sitemap.xml": (200, sm),
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (200, '<html><body><div class="detail">乙</div></body></html>'),
        })
        src = _approved_source(type="sitemap", seeds=["https://example.com/sitemap.xml"])
        items = self._run(src, f, tmp_path)
        assert {i["ref"] for i in items} == {"crawl:https://example.com/a", "crawl:https://example.com/b"}

    def test_sitemap_first_seed_failure_falls_through(self, tmp_path):
        # B6：sitemap 首个种子连接错误 → 落到下一个有 URL 的种子，不中断整轮
        sm = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
              '<url><loc>https://example.com/c</loc></url></urlset>')
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/sitemap.xml": (200, sm),
            "https://example.com/bad-sitemap.xml": (200, ""),
            "https://example.com/c": (200, DETAIL_HTML),
        }, fail=["https://example.com/bad-sitemap.xml"])
        src = _approved_source(type="sitemap", seeds=["https://example.com/bad-sitemap.xml",
                                                      "https://example.com/sitemap.xml"])
        stats = {}
        items = asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id="default", stats=stats))
        assert {i["ref"] for i in items} == {"crawl:https://example.com/c"}
        assert any(x["url"] == "https://example.com/bad-sitemap.xml" for x in stats["failed_urls"])

    def test_allowed_domains_runtime_filter(self, tmp_path):
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, '<html><body><a class="item" href="https://evil.com/x">恶</a></body></html>'),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "a.item", "content_selector": "", "pagination": ""})
        items = self._run(src, f, tmp_path)
        assert items == []  # 链接在授权域外 → 抓取阶段全被拦
        assert "https://evil.com/x" not in f.calls

    def test_robots_disallow_skips_detail(self, tmp_path):
        f = StubFetcher({
            "https://example.com/robots.txt": (200, "User-agent: *\nDisallow: /a"),
            "https://example.com/list": (200, LIST_HTML),
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (200, '<html><body><div class="detail">乙</div></body></html>'),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail", "pagination": ""})
        items = self._run(src, f, tmp_path)
        assert {i["ref"] for i in items} == {"crawl:https://example.com/b"}
        assert "https://example.com/a" not in f.calls  # robots 拦截后根本没抓

    def test_respect_robots_false_skips_robots_fetch(self, tmp_path):
        f = StubFetcher({
            "https://example.com/page": (200, DETAIL_HTML),
        })
        src = _approved_source(respect_robots=False)
        items = self._run(src, f, tmp_path)
        assert len(items) == 1
        assert all("robots.txt" not in u for u in f.calls)

    def test_fetch_limit_caps_details(self, tmp_path):
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, LIST_HTML),
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (200, '<html><body><div class="detail">乙</div></body></html>'),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail", "pagination": ""})
        items = self._run(src, f, tmp_path, fetch_limit=1)
        assert len(items) == 1
        assert items[0]["ref"] == "crawl:https://example.com/a"

    def test_content_dedup(self, tmp_path):
        dup = '<html><body><div class="detail">同样内容</div></body></html>'
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/a": (200, dup),
            "https://example.com/b": (200, dup),
        })
        src = _approved_source(type="single_page", seeds=["https://example.com/a", "https://example.com/b"])
        items = self._run(src, f, tmp_path)
        assert len(items) == 1  # 内容相同只留一条

    def test_content_off_emits_rows_no_content_dedup(self, tmp_path):
        # 默认抓取开关：include_content=False → 每抓一页仍产出一条（同正文不再按内容去重）、content 留空
        body = '<html><head><title>同页</title></head><body><div class="detail">同样正文内容足够长</div></body></html>'
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/a": (200, body),
            "https://example.com/b": (200, body),
        })
        src = _approved_source(type="single_page", seeds=["https://example.com/a", "https://example.com/b"],
                               parse={"selector": "", "content_selector": ".detail", "pagination": "",
                                      "include_title": True, "include_content": False})
        items = self._run(src, f, tmp_path)
        assert {i["ref"] for i in items} == {"crawl:https://example.com/a", "crawl:https://example.com/b"}  # 2 条：内容去重被跳过
        assert all(i["content"] == "" for i in items)  # 正文不保存
        assert all(i["_title"] == "同页" for i in items)  # 标题开关独立生效

    def test_title_off_leaves_title_empty_content_intact(self, tmp_path):
        # include_title=False → 标题留空，正文照常
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/page": (200, DETAIL_HTML),
        })
        src = _approved_source(type="single_page",
                               parse={"selector": "", "content_selector": ".detail", "pagination": "",
                                      "include_title": False, "include_content": True})
        items = self._run(src, f, tmp_path)
        assert len(items) == 1
        assert items[0]["_title"] == ""
        assert "正文一" in items[0]["content"]

    def test_missing_include_flags_default_on(self, tmp_path):
        # 旧配置缺两个开关键 → 默认仍抓标题+正文（向后兼容回归，见 _approved_source 默认 parse）
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/page": (200, DETAIL_HTML),
        })
        src = _approved_source(type="single_page",
                               parse={"selector": "", "content_selector": ".detail", "pagination": ""})
        items = self._run(src, f, tmp_path)
        assert len(items) == 1
        assert items[0]["_title"] == "甲详情"
        assert "正文一" in items[0]["content"]

    def test_whole_site_content_off_emits_every_page(self, tmp_path):
        # 整站 + include_content=False：不再按正文长度甄别内容页——首页/子页（含导航薄页）各产出一条
        home = ('<html><head><title>首页</title></head><body><a href="https://example.com/a">A</a>'
                '<a href="https://example.com/b">B</a><nav>导航薄内容</nav></body></html>')
        thin = '<html><body><div>甲短内容</div></body></html>'
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/home": (200, home),
            "https://example.com/a": (200, thin),
            "https://example.com/b": (200, thin),
        })
        src = _approved_source(type="whole_site", seeds=["https://example.com/home"],
                               crawl={"max_depth": 1, "max_pages": 20},
                               parse={"include_content": False})
        items = self._run(src, f, tmp_path)
        assert {i["ref"] for i in items} == {"crawl:https://example.com/home",
                                             "crawl:https://example.com/a",
                                             "crawl:https://example.com/b"}  # 每页一条
        assert all(i["content"] == "" for i in items)

    def test_raw_html_saved_and_cleanup(self, tmp_path):
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/page": (200, DETAIL_HTML),
        })
        src = _approved_source()
        items = self._run(src, f, tmp_path)
        assert len(items) == 1
        raw_dir = tmp_path / "cs_enginetest"
        htmls = list(raw_dir.glob("*/*.html"))
        assert len(htmls) == 1
        assert "正文一" in htmls[0].read_text(encoding="utf-8")
        # 清理：老目录（mtime 设为过去）被移除
        old = tmp_path / "cs_enginetest" / "2000-01-01"
        old.mkdir(parents=True)
        os_utime_old(old)
        asyncio.run(cleanup_expired_raw(raw_dir, retention_days=7))
        assert not old.exists()
        assert len(list(raw_dir.glob("*"))) >= 1  # 今天的目录仍在

    def test_rejects_unapproved_or_disabled(self, tmp_path):
        f = StubFetcher({"https://example.com/robots.txt": (404, ""),
                         "https://example.com/page": (200, DETAIL_HTML)})
        for patch in ({"status": "draft"}, {"enabled": False}):
            with pytest.raises(ValueError):
                self._run(_approved_source(**patch), f, tmp_path)

    def test_unsupported_type_raises(self, tmp_path):
        f = StubFetcher({"https://example.com/robots.txt": (404, "")})
        with pytest.raises(ValueError):
            self._run(_approved_source(type="weird"), f, tmp_path)


def os_utime_old(path):
    """把目录 mtime 改到 30 天前（触发清理）。"""
    past = time.time() - 30 * 86400
    import os
    os.utime(path, (past, past))


def test_normalize_parse_include_flags_default_and_off():
    """默认抓取开关归一：缺键/True → 存 True；字面 False → 存 False；返回恒真布尔。"""
    assert _normalize_parse({})["include_title"] is True
    assert _normalize_parse({})["include_content"] is True
    assert _normalize_parse({"include_title": True, "include_content": True})["include_title"] is True
    assert _normalize_parse({"include_title": True, "include_content": True})["include_content"] is True
    assert _normalize_parse({"include_title": False, "include_content": False})["include_title"] is False
    assert _normalize_parse({"include_title": False, "include_content": False})["include_content"] is False
    # 其余解析键不受影响（白名单仍在）
    p = _normalize_parse({"selector": "li.item a", "include_content": False})
    assert p["selector"] == "li.item a" and p["include_content"] is False and p["include_title"] is True


# ───────────────────────── engine_sources 接线 ─────────────────────────

def test_count_source_crawl_returns_fetch_limit(monkeypatch):
    from octoever.extraction.engine_sources import _count_source
    count = asyncio.run(_count_source({"type": "crawl", "crawl_source_id": "cs_x", "fetch_limit": 123},
                                      lambda l, m: None, tenant_id="default"))
    assert count == 123


def test_read_source_crawl_branch(tmp_path, monkeypatch):
    """_read_crawl 加载 store 里的 approved 采集源 → 调 run_crawl（monkeypatch 掉网络）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()
    from octoever.crawl.source_store import get_crawl_source_store
    created = get_crawl_source_store().create("default", {
        "name": "接线源", "type": "single_page",
        "seeds": ["https://example.com/page"], "allowed_domains": ["example.com"],
    }, "tester")

    from octoever.extraction.engine_sources import _read_source

    async def fake_run(source, *, fetcher=None, emit_log=None, tenant_id="default",
                       raw_root=None, fetch_limit=None, rate_per_min=None, stats=None,
                       fetch_budget=None):
        assert source["id"] == created["id"]
        assert source["name"] == "接线源"
        assert fetch_limit == 500
        if stats is not None:
            stats.setdefault("list_total", 0)
            stats.setdefault("list_hit", 0)
            stats.setdefault("detail_total", 0)
            stats.setdefault("content_hit", 0)
        return [{"ref": f"crawl:{created['id']}", "content": "内容"}]

    monkeypatch.setattr("octoever.crawl.engine.run_crawl", fake_run)
    items = asyncio.run(_read_source(
        {"type": "crawl", "crawl_source_id": created["id"], "fetch_limit": 500},
        store=None, current_model=None, emit_log=lambda l, m: None, tenant_id="default",
    ))
    assert items[0]["content"] == "内容"


def test_read_source_crawl_missing_source_raises(monkeypatch):
    from octoever.extraction.engine_sources import _read_source
    with pytest.raises(ValueError):
        asyncio.run(_read_source(
            {"type": "crawl", "crawl_source_id": "cs_nonexist"},
            store=None, current_model=None, emit_log=lambda l, m: None, tenant_id="default",
        ))

# ───────────────────────── 试抓预览（preview=True） ─────────────────────────

class TestPreview:
    """preview=True：跳过「已批准且启用」门槛、不写原始 HTML，抓取/解析照常。"""

    def test_preview_skips_approval_gate(self):
        # draft + 停用 的草稿源也能预览（正式采集会被拒）
        src = _approved_source(status="draft", enabled=False,
                               seeds=["https://example.com/page"])
        f = StubFetcher({
            "https://example.com/page": (200, "<html><body><h1>标题A</h1><p>正文内容甲</p></body></html>"),
        })
        items = asyncio.run(run_crawl(src, fetcher=f, tenant_id="default",
                                      fetch_limit=1, rate_per_min=0, preview=True))
        assert len(items) == 1
        assert "正文内容甲" in items[0]["content"]
        assert items[0]["_url"] == "https://example.com/page"

    def test_preview_skips_raw_save(self, tmp_path):
        src = _approved_source(status="draft", enabled=False,
                               seeds=["https://example.com/page"])
        f = StubFetcher({
            "https://example.com/page": (200, "<html><body><p>正文</p></body></html>"),
        })
        asyncio.run(run_crawl(src, fetcher=f, tenant_id="default", fetch_limit=1,
                              rate_per_min=0, raw_root=tmp_path, preview=True))
        assert not list(tmp_path.rglob("*.html")), "预览不应写原始 HTML"

    def test_preview_captures_first_html_into_stats(self, tmp_path):
        """preview 首页 HTML 仅捕获进 stats（内存、不落盘），供调试面板高亮。"""
        src = _approved_source(status="draft", enabled=False,
                               seeds=["https://example.com/page"])
        f = StubFetcher({
            "https://example.com/page": (200, "<html><body><p>正文丙</p></body></html>"),
        })
        stats = {}
        asyncio.run(run_crawl(src, fetcher=f, tenant_id="default", fetch_limit=1,
                              rate_per_min=0, stats=stats, raw_root=tmp_path, preview=True))
        assert "正文丙" in stats.get("first_html", ""), "应捕获首个成功抓取页 HTML 进 stats"
        assert stats.get("first_url") == "https://example.com/page"
        assert not list(tmp_path.rglob("*.html")), "捕获仅内存，不落盘"

    def test_non_preview_requires_approved(self):
        src = _approved_source(status="draft", enabled=False)
        with pytest.raises(ValueError):
            asyncio.run(run_crawl(src, tenant_id="default", rate_per_min=0))


class TestCancelAndFailures:
    """手动终止（cancel_event → CrawlCancelled）+ 失败 URL 样本收集。"""

    def test_cancel_event_set_raises_crawl_cancelled(self):
        """cancel_event 置位 → run_crawl 抛 CrawlCancelled（区别于普通抓取失败）。"""
        from octoever.crawl.engine import CrawlCancelled
        src = _approved_source(seeds=["https://example.com/page"])
        f = StubFetcher({"https://example.com/page": (200, "<html>正文</html>")})
        evt = asyncio.Event()
        evt.set()
        with pytest.raises(CrawlCancelled):
            asyncio.run(run_crawl(src, fetcher=f, tenant_id="default",
                                  rate_per_min=0, cancel_event=evt))

    def test_cancel_event_unset_runs_normally(self):
        src = _approved_source(seeds=["https://example.com/page"])
        f = StubFetcher({"https://example.com/page": (200, "<html><body><p>正文甲</p></body></html>")})
        evt = asyncio.Event()
        items = asyncio.run(run_crawl(src, fetcher=f, tenant_id="default",
                                      rate_per_min=0, cancel_event=evt))
        assert len(items) == 1

    def test_failed_urls_collected(self):
        """连接错误 + HTTP 4xx/5xx → 进 stats.failed_urls；成功 URL 不进。"""
        src = _approved_source(
            type="single_page",
            seeds=["https://example.com/bad", "https://example.com/http404",
                   "https://example.com/http500", "https://example.com/good"],
            allowed_domains=["example.com"],
            respect_robots=False,
        )
        f = StubFetcher(
            {"https://example.com/good": (200, "<html>好内容</html>"),
             "https://example.com/http500": (500, "")},
            fail=["https://example.com/bad"],
        )
        stats: dict = {}
        items = asyncio.run(run_crawl(src, fetcher=f, tenant_id="default",
                                      rate_per_min=0, stats=stats))
        assert len(items) == 1
        fails = {x["url"]: x["reason"] for x in stats["failed_urls"]}
        assert "https://example.com/bad" in fails
        assert "ConnectionError" in fails["https://example.com/bad"]
        assert fails["https://example.com/http404"] == "HTTP 404"
        assert fails["https://example.com/http500"] == "HTTP 500"
        assert "https://example.com/good" not in fails
        # 上限 ≤20 条
        assert len(stats["failed_urls"]) <= 20


# ───────────────────────── 自定义字段 + 标题可选源/回退 ─────────────────────────

NO_TITLE_HTML = ('<html><head></head><body>'
                 '<div class="article"><h1>无 title 页标题</h1><p>正文二。</p>'
                 '<span class="time">2026-09-05</span></div></body></html>')


class TestCustomFields:
    def test_extract_field_xpath_and_css(self):
        assert extract_field(DETAIL_HTML, "//h1") == "标题甲"
        assert extract_field(DETAIL_HTML, "h1") == "标题甲"
        assert extract_field(DETAIL_HTML, "//div[@class='detail']/p") == "正文一。"
        assert extract_field(DETAIL_HTML, "span.time") == ""  # 无命中 → 空
        assert extract_field("", "//h1") == ""
        assert extract_field(DETAIL_HTML, "") == ""

    def test_extract_field_attribute(self):
        # XPath @href / text() 命中返回字符串 → 直接取（首枚 a 是 nav 链接，故用 item 内锚点）
        assert extract_field(LIST_HTML, "(//li[@class='item']/a/@href)[1]") == "/a"
        assert extract_field(LIST_HTML, "(//li[@class='item']/a/text())[1]") == "甲"

    def test_title_fallback_no_title_tag(self):
        # 无 <title>：回退首个 h1
        assert extract_title(NO_TITLE_HTML) == "无 title 页标题"
        # 无 <title> 也无 h1 → 空
        assert extract_title("<html><body><p>x</p></body></html>") == ""

    def test_title_selector_override(self):
        # selector 命中优先于 <title>
        assert extract_title(DETAIL_HTML, selector="//div[@class='detail']/p") == "正文一。"
        # selector 无命中 → 回退 <title>，再 h1
        assert extract_title(DETAIL_HTML, selector="//span[@nope]") == "甲详情"
        assert extract_title(NO_TITLE_HTML, selector="//span[@nope]") == "无 title 页标题"

    def test_normalize_fields(self):
        raw = [
            {"name": "作者", "selector": "//span[@class='author']", "type": "int"},
            {"name": "作者", "selector": "//span[@class='author2']"},  # 重名 → 去重
            {"name": "", "selector": "//x"},                            # 缺名 → 丢
            {"name": "时间", "selector": ""},                            # 缺选择器 → 丢
            {"name": "url", "selector": "//x"},                          # 保留名 → 丢
            "not-a-dict",                                                # 非法条目 → 丢
            {"name": "正文首句", "selector": ".detail p"},
            {"name": "数量", "selector": ".cnt", "type": "float"},
            {"name": "非法型", "selector": ".bad", "type": "blob"},      # 非法类型 → 回退 text
            # v0.42：常用 SQL 类型放开 —— 规范串 / bare kind+参数键 / 参数钳制
            {"name": "备注", "selector": ".note", "type": "varchar(100)"},
            {"name": "价", "selector": ".pr", "type": "decimal(10,2)"},
            {"name": "浏览", "selector": ".pv", "type": "bigint"},
            {"name": "日期", "selector": ".dt", "type": "date"},
            {"name": "摘要", "selector": ".abs", "type": "varchar", "length": 50},
            {"name": "超长", "selector": ".long", "type": "varchar(2000)"},   # 越界 → 钳到上限 1000
            {"name": "小数越界", "selector": ".ds", "type": "decimal(5,8)"},  # scale>precision → scale=precision
        ]
        out = _normalize_fields(raw)
        assert out == [{"name": "作者", "selector": "//span[@class='author']", "type": "int"},
                       {"name": "正文首句", "selector": ".detail p", "type": "text"},
                       {"name": "数量", "selector": ".cnt", "type": "float"},
                       {"name": "非法型", "selector": ".bad", "type": "text"},
                       {"name": "备注", "selector": ".note", "type": "varchar(100)"},
                       {"name": "价", "selector": ".pr", "type": "decimal(10,2)"},
                       {"name": "浏览", "selector": ".pv", "type": "bigint"},
                       {"name": "日期", "selector": ".dt", "type": "date"},
                       {"name": "摘要", "selector": ".abs", "type": "varchar(50)"},
                       {"name": "超长", "selector": ".long", "type": "varchar(1000)"},
                       {"name": "小数越界", "selector": ".ds", "type": "decimal(5,5)"}]
        # 缺 type 键 → 默认 text（旧配置兼容）；旧四 token 原样保留（无参合法形式）
        assert _normalize_fields([{"name": "a", "selector": ".x"}]) == \
            [{"name": "a", "selector": ".x", "type": "text"}]
        assert _normalize_fields([{"name": "t", "selector": ".t", "type": "datetime"}]) == \
            [{"name": "t", "selector": ".t", "type": "datetime"}]
        assert _normalize_fields("bad") == []
        assert _normalize_fields(None) == []


class TestEngineCustomFields:
    def _run(self, source, fetcher, raw_root, **kw):
        return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=raw_root, tenant_id="default", **kw))

    def test_single_page_custom_fields_land_in_item(self, tmp_path):
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/page": (200, DETAIL_HTML),
        })
        src = _approved_source(type="single_page", parse={
            "selector": "", "content_selector": ".detail", "pagination": "",
            "title_selector": "",  # 走默认 <title>
            # 裸 dict 直灌（preview 未归一形态）；含保留名 ref 应被守卫丢弃
            "fields": [{"name": "题", "selector": "//h1"},
                       {"name": "首句", "selector": ".detail p"},
                       {"name": "ref", "selector": ".detail"}],
        })
        items = self._run(src, f, tmp_path)
        assert len(items) == 1
        it = items[0]
        assert it["题"] == "标题甲"
        assert it["首句"] == "正文一。"
        assert it["ref"] == "crawl:https://example.com/page"  # 保留名未被字段覆盖
        assert it["_title"] == "甲详情"

    def test_title_selector_and_fallback_in_engine(self, tmp_path):
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/page": (200, NO_TITLE_HTML),
        })
        # 无 <title> + 指定标题选择器 → 标题 = h1
        src = _approved_source(type="single_page", parse={
            "selector": "", "content_selector": ".article", "pagination": "",
            "title_selector": "//h1", "fields": [
                {"name": "时间", "selector": "//span[@class='time']"},
                {"name": "残留", "selector": "//div[@nope]"},  # 无命中 → 不带该键
            ]})
        items = self._run(src, f, tmp_path)
        assert len(items) == 1
        it = items[0]
        assert it["_title"] == "无 title 页标题"
        assert it["时间"] == "2026-09-05"
        assert "残留" not in it


# ───────────────────────── 单轮抓取条数（resolve_fetch_limit） ─────────────────────────

def test_resolve_fetch_limit_precedence(monkeypatch):
    """优先级：显式 override > 源级 source.fetch_limit > 全局默认（settings 可改）。"""
    from octoever.config import settings
    from octoever.crawl.engine import resolve_fetch_limit
    monkeypatch.setattr(settings, "crawl_fetch_limit_default", 1500)
    monkeypatch.setattr(settings, "crawl_fetch_limit_ceiling", 3000)
    # 无源级/无 override → 全局默认
    assert resolve_fetch_limit({}, None) == 1500
    # 源级配置覆盖全局默认
    assert resolve_fetch_limit({"fetch_limit": 500}, None) == 500
    # 显式 override 最高优先级
    assert resolve_fetch_limit({"fetch_limit": 500}, 777) == 777
    # 源级/override 均钳到配置上限
    assert resolve_fetch_limit({"fetch_limit": 9999}, None) == 3000
    assert resolve_fetch_limit({}, 9999) == 3000


def test_resolve_fetch_limit_fallback_and_floor(monkeypatch):
    """非法输入回退默认；结果 ≥1（防 0 把单轮抓取打成 0）。"""
    from octoever.crawl.engine import resolve_fetch_limit
    assert resolve_fetch_limit({"fetch_limit": "abc"}, None) >= 1
    assert resolve_fetch_limit({"fetch_limit": -5}, None) >= 1
    assert resolve_fetch_limit({}, None) >= 1


def test_fetch_limit_store_normalize(monkeypatch):
    """create/update 落库前同源钳制（source_store._fetch_limit_value）：默认/上限读 settings。"""
    from octoever.config import settings
    from octoever.crawl.source_store import _fetch_limit_value
    monkeypatch.setattr(settings, "crawl_fetch_limit_default", 1000)
    monkeypatch.setattr(settings, "crawl_fetch_limit_ceiling", 2000)
    assert _fetch_limit_value(None) == 1000      # 缺省 → 默认
    assert _fetch_limit_value("") == 1000
    assert _fetch_limit_value(123) == 123        # 合法值原样
    assert _fetch_limit_value(5000) == 2000      # 越上限 → 钳到 ceiling
    assert _fetch_limit_value("junk") == 1000    # 非法 → 默认

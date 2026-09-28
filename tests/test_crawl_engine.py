"""爬取引擎测试 —— robots/parser/fetcher/engine/_read_source 接线。"""

import asyncio
import json
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

import pytest

from octoever.crawl.engine import (
    _expand_page_url,
    _has_page_placeholder,
    _is_paramjson_pagination,
    _paramjson_page_url,
    _render_body_page,
    _render_page,
    _resolve_parse_for,
    _rules_of,
    resolve_post_request,
    attachment_candidates,
    attachment_ext_effective,
    attachment_merge_text,
    cleanup_expired_raw,
    extract_embedded_media,
    parse_attachment_text,
    resolve_list_pages,
    run_crawl,
)
from octoever.crawl.parser import (
    api_to_text,
    decode_html,
    extract_field,
    extract_link_entries,
    extract_links,
    extract_text,
    extract_title,
    parse_sitemap,
)
from octoever.crawl.source_store import _normalize_fields, _normalize_parse
from octoever.crawl.robots import RobotsChecker, parse_robots, robots_allows

# ───────────────────────── 工具 ─────────────────────────

def _unit_body(html: str, **meta) -> str:
    """把 HTML 片段包成「异步 CMS 列表接口」JSON 响应（{code, data:{html, ...}}）。"""
    data = {"html": html}
    data.update(meta)
    return json.dumps({"code": "200", "data": data}, ensure_ascii=False)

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


class PostListFetcher(StubFetcher):
    """POST 直连列表接口的桩：**同一 URL 靠请求体区分页**（与实站一致，不能按 URL 建映射）。

    额外记录请求三元组 `(url, method, body)` —— 「请求体有没有随页号变化」正是本功能的核心
    断言，旧的单参 `fetch(url)` 桩量不到。详情页照常按 URL 走 mapping。
    """

    def __init__(self, pages=None, details=None, fail=None):
        super().__init__(details, fail)
        self.pages = pages or {}   # pageNo(int) → 该页条目 URL 列表
        self.reqs = []

    async def fetch(self, url, **kw):
        method = kw.get("method", "GET")
        body = kw.get("body")
        self.calls.append(url)
        self.reqs.append((url, method, body))
        if url in self.fail:
            raise ConnectionError("conn refused")
        if method == "POST":
            n = json.loads(body)["pageNo"]
            rows = [{"doc_pub_url": u} for u in self.pages.get(n, [])]
            return 200, json.dumps({"code": 200, "data": {"list": rows}}, ensure_ascii=False)
        return self.mapping.get(url, (404, ""))

    def post_reqs(self):
        return [r for r in self.reqs if r[1] == "POST"]


_POST_PARSE = {
    "selector": "", "content_selector": ".detail", "pagination": "",
    "data_path": "data.list", "url_field": "doc_pub_url",
    "request_method": "POST", "request_body": '{"pageNo":{n},"pageSize":20}',
}


class OverlapFetcher(StubFetcher):
    """带 per-URL 延迟的抓取桩：验证源内并发（v0.49 引擎源内并发专项）。

    StubFetcher.fetch 无内部 await → 并发任务都到 await 才真正开跑、按序完成，量不出并发。
    本桩给指定 URL 加 asyncio.sleep，让后发起者先完成 → 能断言真并发峰值 + 乱序完成下
    仍按发起序消费（consume 是唯一副作用写者）。
    """

    def __init__(self, mapping=None, fail=None, delays=None):
        super().__init__(mapping, fail)
        self.delays = delays or {}
        self._active = 0
        self.peak = 0
        self.done = []  # 完成顺序（fetch 返回时记录）

    async def fetch(self, url):
        self.calls.append(url)
        self._active += 1
        self.peak = max(self.peak, self._active)
        d = self.delays.get(url, 0)
        if d > 0:
            await asyncio.sleep(d)
        self._active -= 1
        self.done.append(url)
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

# Jpage 政务模板：列表数据在 <script type="text/xml"> 的内嵌 XML 里（原始 HTML 无列表 DOM）
_XML_LIST = ('<recordset>'
             '<record><![CDATA[<li class="item"><a href="/a">甲</a></li>]]></record>'
             '<record><![CDATA[<li class="item"><a href="/b">乙</a></li>]]></record>'
             '</recordset>')


def _jpage(xml: str, *, extra: str = "") -> str:
    """包一个 Jpage 栏目页：空的 .list 容器 + 内嵌 XML script（+ 可选的原始 HTML 静态分页链）。"""
    return ('<html><head><title>Jpage 栏目</title></head><body>'
            '<div class="list"></div>'
            f'<script type="text/xml">{xml}</script>'
            f'{extra}</body></html>')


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

    def test_on_progress_carries_the_detail_denominator(self, tmp_path):
        """🆕 2026-09-28：`on_progress` 的载荷里带上**详情阶段的分母**，界面那条百分比才有得算。

        ⚠️ 这是 `on_progress` 的**第一个**用例 —— 在此之前它只在 `runner` 里被接、从没被断言过，
        「载荷里到底有什么」一直是没被钉住的（本次要往里加两个键才踩到这一点）。

        三条判据各守一件事：
        1. 🔴 **列表页那一次报告的 `detail_total` 必须是 0**（枚举还没完 ⇒ 还没有分母）。
           这是「枚举期不许报百分比」唯一的机械判据：少了它，「枚举期就拿 `len(detail_urls)`
           当分母」的实现会全绿 —— 而它在真实站点上会让百分比**倒退**（分母边跑边长）。
        2. 🔴 **最后一次必须是 `started == total == 2`**。分母是**详情链接数**，⛔ 不是
           `stats["detail_total"]` —— 那个键**同名不同物**（= 详情解析命中的条数，
           `miss_detail = detail_total - content_hit`，`engine.py:2642`）。拿它当分母的实现在这里红。
        3. `started` 任何时刻都不许 **> `total`**（界面上就是一条超过 100% 的进度条）。
        """
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, LIST_HTML),
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (200, ('<html><head><title>乙</title></head>'
                                            '<body><div class="detail">正文乙</div></body></html>')),
        })
        src = _approved_source(type="list_page",
                               seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail",
                                      "pagination": ""})
        seen: list[dict] = []

        async def _on_progress(p):
            seen.append(dict(p))

        # `progress_interval=0.0` 关掉节流：本条要的是**每一次**回调，不是抽样。
        self._run(src, f, tmp_path, on_progress=_on_progress, progress_interval=0.0)

        assert seen, "on_progress 一次都没被调用 —— 这条判据会因此变成空用例"
        assert all("detail_total" in p and "detail_started" in p for p in seen), (
            f"载荷缺键（界面拿不到分母）：{seen[0]!r}")
        assert all(p["detail_started"] <= p["detail_total"] for p in seen), (
            f"报出过 >100% 的进度：{seen}")
        assert seen[0]["detail_total"] == 0, (
            f"第一次（列表页）就报出了分母：{seen[0]!r} —— 枚举阶段分母还在长，"
            "那一刻的百分比会倒退")
        assert (seen[-1]["detail_total"], seen[-1]["detail_started"]) == (2, 2), (
            f"终值不是 2/2：{seen[-1]!r} —— 分母必须是详情链接数（⛔ 不是 stats['detail_total']）")

    def test_list_page_json_html_field_extracts_details(self, tmp_path):
        """JSON 壳裹 HTML（html_under_json）：data_path 落点是 HTML 字符串 → 条目选择器二次抽详情链。"""
        html1 = ('<style>.cf{}</style><div class="page-content"><ul>'
                 '<li class="cf"><a class="fl" href="/art/a.html">甲</a></li>'
                 '<li class="cf"><a class="fl" href="/art/b.html">乙</a></li></ul></div>')
        unit_url = "https://example.com/api/unit?webId=1&pageNo=1"
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            unit_url: (200, _unit_body(html1, total=2)),
            "https://example.com/art/a.html": (200, DETAIL_HTML),
            "https://example.com/art/b.html": (200, '<html><body><div class="detail">乙正文</div></body></html>'),
        })
        src = _approved_source(type="list_page", seeds=[unit_url],
                               parse={"selector": ".page-content li a.fl", "content_selector": ".detail",
                                      "data_path": "data.html", "url_field": "url",
                                      "html_under_json": True, "pagination": ""})
        items = self._run(src, f, tmp_path)
        refs = {i["ref"] for i in items}
        assert refs == {"crawl:https://example.com/art/a.html", "crawl:https://example.com/art/b.html"}

    def test_list_page_json_html_without_flag_is_zero_hit(self, tmp_path):
        """同响应但不勾 html_under_json → 数组契约落空返回 []（改版/漏配的自然信号，parse_fail 兜底）。"""
        html1 = ('<div class="page-content"><ul><li class="cf"><a class="fl" href="/art/a.html">甲</a></li></ul></div>')
        unit_url = "https://example.com/api/unit?webId=1&pageNo=1"
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            unit_url: (200, _unit_body(html1, total=1)),
        })
        src = _approved_source(type="list_page", seeds=[unit_url],
                               parse={"selector": ".page-content li a.fl", "content_selector": ".detail",
                                      "data_path": "data.html", "url_field": "url", "pagination": ""})
        items = self._run(src, f, tmp_path)
        assert items == []

    def test_list_page_json_html_pagination_n(self, tmp_path):
        """{n} URL 编号翻页打到 JSON 接口：pageNo 每页自增，末页空 data.html → added==0 断链不空打。"""
        unit_tpl = "https://example.com/api/unit?webId=1&pageNo={n}"
        page1 = _unit_body('<div class="page-content"><ul>'
                           '<li class="cf"><a class="fl" href="/art/a.html">甲</a></li>'
                           '<li class="cf"><a class="fl" href="/art/b.html">乙</a></li></ul></div>', total=20)
        page2 = _unit_body('<div class="page-content"><ul>'
                           '<li class="cf"><a class="fl" href="/art/c.html">丙</a></li></ul></div>', total=20)
        page3 = _unit_body('<style></style><div class="page-content"></div>', total=20)  # 末页：200 + 空列表
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/api/unit?webId=1&pageNo=1": (200, page1),
            "https://example.com/api/unit?webId=1&pageNo=2": (200, page2),
            "https://example.com/api/unit?webId=1&pageNo=3": (200, page3),
            "https://example.com/art/a.html": (200, DETAIL_HTML),
            "https://example.com/art/b.html": (200, '<html><body><div class="detail">乙正文</div></body></html>'),
            "https://example.com/art/c.html": (200, '<html><body><div class="detail">丙正文</div></body></html>'),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/api/unit?webId=1&pageNo=1"],
                               parse={"selector": ".page-content li a.fl", "content_selector": ".detail",
                                      "data_path": "data.html", "url_field": "url",
                                      "html_under_json": True, "pagination": unit_tpl, "max_pages": 3})
        items = self._run(src, f, tmp_path)
        refs = {i["ref"] for i in items}
        assert {"crawl:https://example.com/art/a.html", "crawl:https://example.com/art/b.html",
                "crawl:https://example.com/art/c.html"} <= refs
        # pageNo=3 空列表页被抓（触发 added==0 断链），pageNo=4 绝不空打
        assert "https://example.com/api/unit?webId=1&pageNo=3" in f.calls
        assert not any("pageNo=4" in c for c in f.calls)

    # ── POST 直连列表接口（v0.67）：种子即接口，页码在**请求体**里 ──

    def test_post_list_api_extracts_details(self, tmp_path):
        """列表只由 POST 接口给（页面上零 <a href>，任何选择器都无用）→ 请求体带页码、静态取回条目。"""
        api = "https://example.com/irs/front/list"
        f = PostListFetcher(
            pages={1: ["https://example.com/art/a.html", "https://example.com/art/b.html"], 2: []},
            details={"https://example.com/robots.txt": (404, ""),
                     "https://example.com/art/a.html": (200, DETAIL_HTML),
                     "https://example.com/art/b.html": (200, '<html><body><div class="detail">乙正文</div></body></html>')})
        src = _approved_source(type="list_page", seeds=[api], parse=dict(_POST_PARSE))
        logs: list[tuple[str, str]] = []
        # preview=True 才产出「每页一次请求结果」那条过程日志（正是本断言的对象）
        items = self._run(src, f, tmp_path, preview=True,
                          emit_log=lambda l, m: logs.append((l, m)))
        assert {i["ref"] for i in items} == {"crawl:https://example.com/art/a.html",
                                             "crawl:https://example.com/art/b.html"}
        # 首页请求就是 POST，且请求体里的页码被渲染成 1（不是模板原样发出去）
        assert f.post_reqs()[0] == (api, "POST", '{"pageNo":1,"pageSize":20}')
        # 过程日志必须报**实际用的方法**：写死 "GET" 时用户照日志去浏览器手敲 GET，
        # 只会拿到「Request method 'GET' not supported」——排错时最有误导性的一类信号。
        # 先证日志确实产出了，否则下面那条否定断言是空转（emit_log 一次没被调也会「通过」）。
        assert [m for _, m in logs if m.startswith(f"POST {api}")], f"应有一条 POST 过程日志，实得 {logs}"
        assert not [m for _, m in logs if m.startswith(f"GET {api}")], "POST 种子的日志不能写成 GET"

    def test_post_list_api_paginates_by_body_until_empty(self, tmp_path):
        """请求体翻页：同 URL 不同 body 逐页自增，末页条数 0 → 断链不空打。"""
        api = "https://example.com/irs/front/list"
        f = PostListFetcher(
            pages={1: ["https://example.com/art/a.html"], 2: ["https://example.com/art/b.html"], 3: []},
            details={"https://example.com/robots.txt": (404, ""),
                     "https://example.com/art/a.html": (200, DETAIL_HTML),
                     "https://example.com/art/b.html": (200, '<html><body><div class="detail">乙正文</div></body></html>')})
        src = _approved_source(type="list_page", seeds=[api], parse=dict(_POST_PARSE, max_pages=10))
        items = self._run(src, f, tmp_path)
        assert len(items) == 2
        pages = [json.loads(b)["pageNo"] for _, _, b in f.post_reqs()]
        assert pages == [1, 2, 3], "页码必须逐页自增，且第 3 页（空）也要抓过才断链"
        # 页码只由 body 承载 → 同一个 URL 反复请求，这是本形态的正常现象（不是死循环）
        assert {u for u, _, _ in f.post_reqs()} == {api}

    def test_post_list_api_zero_based_body_keeps_first_page(self, tmp_path):
        """`{n-1}` 的 0 基页码：第 1 页必须渲染成 `0` 而不是被判空。

        `_render_page`（URL 模板用）的守卫是「值 < 1 → 返回空串」—— 对 URL 正确（第 0 页不存在），
        对请求体却会把第 1 页整页作废（静默 0 产出）。本档必须走 `_render_body_page`。
        """
        api = "https://example.com/irs/front/list"
        f = PostListFetcher(
            pages={0: ["https://example.com/art/a.html"], 1: []},
            details={"https://example.com/robots.txt": (404, ""),
                     "https://example.com/art/a.html": (200, DETAIL_HTML)})
        src = _approved_source(type="list_page", seeds=[api],
                               parse=dict(_POST_PARSE, request_body='{"pageNo":{n-1},"pageSize":20}'))
        items = self._run(src, f, tmp_path)
        assert len(items) == 1
        assert f.post_reqs()[0][2] == '{"pageNo":0,"pageSize":20}'

    def test_post_half_declaration_is_not_posted(self, tmp_path):
        """半声明 = 不声明：只填方法不填体 / 只填体不填方法，都不能擅自改请求形态。"""
        assert resolve_post_request({}) is None
        assert resolve_post_request({"request_method": "POST"}) is None
        assert resolve_post_request({"request_body": '{"a":1}'}) is None
        assert resolve_post_request({"request_method": "post", "request_body": '{"a":1}'}) == ("POST", '{"a":1}')
        # 声明了 POST 却没声明体 → 走原样的 GET 单参调用（桩签名 `fetch(url)` 不会被打挂）
        f = PostListFetcher(pages={1: []},
                            details={"https://example.com/robots.txt": (404, ""),
                                     "https://example.com/api": (200, LIST_HTML),
                                     "https://example.com/a": (200, DETAIL_HTML),
                                     "https://example.com/b": (200, DETAIL_HTML)})
        src = _approved_source(type="list_page", seeds=["https://example.com/api"],
                               parse={"selector": "li.item a", "content_selector": ".detail",
                                      "pagination": "", "request_method": "POST"})
        assert self._run(src, f, tmp_path)
        assert f.post_reqs() == [], "半声明绝不能发出 POST"

    def test_post_on_render_source_forces_static(self, tmp_path):
        """声明 POST 的种子 + 站点开着渲染 → 强制静态（renderer 只会 GET，带渲染必然抓回空壳）。

        站点的 `render` 是浏览器渲染开关，POST 种子与它天然互斥；这里**不报错**（否则广西那种整站
        开着渲染的站点永远配不出这一列），而是静默让位 + 一条 WARN。
        """
        api = "https://example.com/irs/front/list"
        f = PostListFetcher(
            pages={1: ["https://example.com/art/a.html"], 2: []},
            details={"https://example.com/robots.txt": (404, ""),
                     "https://example.com/art/a.html": (200, DETAIL_HTML)})
        f._render = "playwright"      # 桩上挂实例级 render 标志（CrawlFetcher 用同名属性）
        src = _approved_source(type="list_page", seeds=[api], parse=dict(_POST_PARSE))
        stats, logs = {}, []
        items = self._run(src, f, tmp_path, stats=stats, emit_log=lambda l, m: logs.append((l, m)))
        assert len(items) == 1
        _, method, _ = f.post_reqs()[0]
        assert method == "POST"
        assert any("渲染对其无效" in str(x) for x in logs)

    # ── Jpage 政务模板：内嵌 XML 列表（静态模式下派生虚拟列表文档再交给条目选择器）──

    def test_jpage_static_list_from_embedded_xml(self, tmp_path):
        """列表数据只在内嵌 XML 里、原始 HTML 没有列表 DOM → 派生后条目选择器才命中。"""
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, _jpage(_XML_LIST)),
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (200, '<html><body><div class="detail">乙正文</div></body></html>'),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail", "pagination": ""})
        items = self._run(src, f, tmp_path)
        assert {i["ref"] for i in items} == {"crawl:https://example.com/a", "crawl:https://example.com/b"}

    def test_jpage_pagination_still_uses_raw_body(self, tmp_path):
        """**本设计最关键的回归**：列表体在 XML 里、但「下一页」是原始 HTML 的静态 <a>。

        若把整份 body 换成派生文档，翻页选择器在派生文档上恒 0 命中 → 只抓第一页且不报错。
        """
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, _jpage(_XML_LIST, extra='<a class="next" href="/list2">下一页</a>')),
            "https://example.com/list2": (200, _jpage('<recordset><record><![CDATA[<li class="item">'
                                                     '<a href="/c">丙</a></li>]]></record></recordset>')),
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (200, '<html><body><div class="detail">乙正文</div></body></html>'),
            "https://example.com/c": (200, '<html><body><div class="detail">丙正文</div></body></html>'),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail",
                                      "pagination": "a.next"})
        items = self._run(src, f, tmp_path)
        assert "crawl:https://example.com/c" in {i["ref"] for i in items}, "第二页必须靠原始 HTML 的静态翻页链抓到"

    def test_jpage_off_flag_restores_old_behaviour(self, tmp_path):
        """`embedded_list: "off"` = 用户对自动识别的自救开关 → 完全不派生，回到原始 HTML 口径。"""
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, _jpage(_XML_LIST)),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail", "pagination": "",
                                      "embedded_list": "off"})
        assert self._run(src, f, tmp_path) == []

    def test_jpage_skipped_when_rendering(self, tmp_path):
        """渲染源（playwright）不做派生：那种页面根本不该走静态预处理这条路。"""
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, _jpage(_XML_LIST)),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/list"],
                               fetch={"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1,
                                      "render": "playwright"},
                               parse={"selector": "li.item a", "content_selector": ".detail", "pagination": ""})
        assert self._run(src, f, tmp_path) == []

    def test_jpage_normal_page_unaffected(self, tmp_path):
        """回归：没有 text/xml script 的普通列表页逐字节走原路径（派生是零副作用的旁路）。"""
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, LIST_HTML),
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (200, '<html><body><div class="detail">乙正文</div></body></html>'),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail", "pagination": ""})
        assert len(self._run(src, f, tmp_path)) == 2

    def test_jpage_preview_captures_derived_sample(self, tmp_path):
        """试抓预览：条目选择器的命中数必须数在**派生文档**上（数原始页会显示 0 命中而引擎实抽 2 条）。"""
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, _jpage(_XML_LIST)),
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (200, '<html><body><div class="detail">乙正文</div></body></html>'),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail", "pagination": ""})
        stats = {}
        self._run(src, f, tmp_path, preview=True, stats=stats)
        assert 'class="item"' in stats["list_parse_html"]
        assert stats["list_parse_records"] == 2
        assert stats["first_html"] != stats["list_parse_html"], "原始快照必须仍是原始 HTML（归档不失真）"

    def test_jpage_bad_xml_degrades_silently(self, tmp_path):
        """有 text/xml 但解不出 → 原样退回原始 HTML，不影响本轮产出（fail-open）。"""
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, _jpage("<recordset><item>x</item></recordset>")),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail", "pagination": ""})
        assert self._run(src, f, tmp_path) == []

    def test_paramjson_page_url_rewrites_only_page_no(self):
        """paramJson 片段翻页：原位改写种子 query 的 paramJson.pageNo，其余参数与 JSON 键保留。"""
        pjson1 = '{"pageNo":1,"pageSize":15,"flag":1}'
        seed = ("https://gov.example/api-gateway/jpaas-publish-server/front/page/build/unit"
                "?parseType=bulidstatic&webId=3233&pageId=1229098252&paramJson="
                + urllib.parse.quote(pjson1))
        assert not _is_paramjson_pagination("a.next")
        assert not _is_paramjson_pagination("page/{n}")
        assert _is_paramjson_pagination('{"pageNo":{n},"pageSize":15}')
        assert _is_paramjson_pagination('"paramJson":{"pageNo":{n}}')
        u2 = _paramjson_page_url(seed, '"paramJson":{"pageNo":{n},"pageSize":15}', 2)
        parts = urllib.parse.urlsplit(u2)
        q = dict(urllib.parse.parse_qsl(parts.query))
        assert q["parseType"] == "bulidstatic" and q["webId"] == "3233"  # 顶层参数原样保留
        assert json.loads(urllib.parse.unquote(q["paramJson"])) == \
            {"pageNo": 2, "pageSize": 15, "flag": 1}  # 键合并且 pageNo/pageSize 覆盖
        assert u2 != seed and "pageNo=1" not in u2
        # 裸 n 占位（不带花括号）同样改写 pageNo —— 用户原始配置形态
        ub = _paramjson_page_url(seed, '{"pageNo":n,"pageSize":15}', 3)
        qb = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(ub).query))
        assert json.loads(urllib.parse.unquote(qb["paramJson"])) == {"pageNo": 3, "pageSize": 15, "flag": 1}
        # 非法片段 → None（该页跳过不误抓）；suffix 形态不属本 helper 范围同样不产 URL
        assert _paramjson_page_url(seed, "page/{n}", 2) is None
        assert _paramjson_page_url(seed, '{"pageNo":notjson', 2) is None
        assert _paramjson_page_url(seed, '"paramJson":["a"]', 2) is None  # 补丁非 dict

    def test_expand_page_url_shapes_and_offset(self):
        """分页模板展开单一实现：`{n-K}` 偏移 + 相对模板**替换种子文件名**（河南「第 N 页 = index_{N-1}.html」）。"""
        seed = "https://hnga.example/zfxxgk/zc/index.html"
        # ① 判据：`{n-1}` 必须被认成编号翻页 —— 老写法 `"{n}" in pag` 为假 → 会掉进 CSS 选择器分支静默 0 命中
        assert _has_page_placeholder("index_{n-1}.html")
        assert _has_page_placeholder("page/{n}")
        assert not _has_page_placeholder("a.next") and not _has_page_placeholder("#next")
        assert _render_page("index_{n-1}.html", 2) == "index_1.html"
        assert _render_page("index_{n-1}.html", 40) == "index_39.html"
        assert _render_page("page/{n}.html", 3) == "page/3.html"
        assert _render_page("index_{n+1}.html", 2) == "index_3.html"
        # 求值 <=0 → 空串（该页不存在），调用方跳过
        assert _render_page("index_{n-5}.html", 2) == ""
        assert _render_page("index_{n-5}.html", 8) == "index_3.html"
        # ② 相对模板替换种子文件名（**不是追加** —— 追加会得到 index.html_1）
        assert _expand_page_url(seed, "index_{n-1}.html", 2) == "https://hnga.example/zfxxgk/zc/index_1.html"
        assert _expand_page_url(seed, "index_{n-1}.html", 3) == "https://hnga.example/zfxxgk/zc/index_2.html"
        # ③ 回归护栏：`&page={n}` 必须仍是**追加**（本次刻意不用 urljoin，正是为保住存量 query 片段形态）
        assert _expand_page_url("https://a.example/l?num=20", "&page={n}", 2) == "https://a.example/l?num=20&page=2"
        # 目录种子 → 仍是追加；绝对模板 → 整条替换；`/` 开头 → 根相对
        assert _expand_page_url("https://a.example/col/", "page/{n}.html", 3) == "https://a.example/col/page/3.html"
        assert _expand_page_url(seed, "https://b.example/p/{n}.html", 2) == "https://b.example/p/2.html"
        assert _expand_page_url(seed, "/list/p{n}.html", 2) == "https://hnga.example/list/p2.html"
        # 裸域名种子（path 空）不炸，按追加处理
        u_bare = _expand_page_url("https://a.example", "p{n}.html", 2)
        assert u_bare and u_bare.endswith("p2.html")
        # 替换路径时丢弃种子的 query / fragment（模板即完整新路径）
        assert _expand_page_url("https://a.example/a/index.html?x=1#f", "index_{n}.html", 2) \
            == "https://a.example/a/index_2.html"
        # paramJson 形态（含偏移）：仍是原位改写种子 query 的 paramJson 值
        pj = urllib.parse.quote('{"pageNo":1,"pageSize":15}')
        u_pj = _expand_page_url(f"https://a.example/u?paramJson={pj}", '{"pageNo":{n-1},"pageSize":15}', 3)
        q_pj = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(u_pj).query))
        assert json.loads(urllib.parse.unquote(q_pj["paramJson"])) == {"pageNo": 2, "pageSize": 15}
        # 不含页码占位 → 不是 URL 模板（`#next` / `a.next` 这类选择器绝不能被吞）
        assert _expand_page_url(seed, "#next", 2) is None
        assert _expand_page_url(seed, "a.next", 2) is None

    def test_render_body_page_keeps_zero(self):
        """请求体模板求值 **0 合法**（0 基页码的第一页），只有负数才是「这页不存在」。

        与 `_render_page` 的差别只在这一处守卫：URL 里第 0 页不存在（故 `< 1`），而请求体里
        `pageNo:0` 是合法的第一页 —— 混用会让第一页整页作废且**不报错**（静默 0 产出）。
        """
        assert _render_page('{"pageNo":{n-1},"pageSize":20}', 1) == ""          # URL 语义下就是空
        assert _render_body_page('{"pageNo":{n-1},"pageSize":20}', 1) == '{"pageNo":0,"pageSize":20}'
        assert _render_body_page('{"pageNo":{n},"pageSize":20}', 3) == '{"pageNo":3,"pageSize":20}'
        assert _render_body_page('{"pageNo":{n-2},"pageSize":20}', 1) == ""    # 负数 → 该页不存在
        assert _render_body_page('{"pageNo":{n-2},"pageSize":20}', 5) == '{"pageNo":3,"pageSize":20}'

    def test_bare_placeholder_is_silently_dead(self):
        """**钉住现状**：模板只有一个页码占位（无落点）→ 静默不翻页、零报错。

        `_is_paramjson_pagination` 判据是「以 `{` 开头」，`{n}` / `{n-1}` 因此被当成 JSON 片段，
        `_paramjson_page_url` 解析失败返回 None。运行时**行为不变**（用户已定：只在配置期预览里给诊断）；
        本用例是那次决定的守卫 —— 谁要改分派，先看懂 `pagination_lint` 的留档：
        光收紧分类器会让 `{n}` 落进 branch 6 展开成 `…/a/2` 垃圾 URL 并**真的去抓**，必须同时加前置护栏。
        """
        seed = "https://hnga.example/zfxxgk/zc/index.html"
        assert _is_paramjson_pagination("{n}") is True   # 分类器「认错」是现状根因
        assert _is_paramjson_pagination("{n-1}") is True
        assert _is_paramjson_pagination("{n-2}") is True
        assert _expand_page_url(seed, "{n}", 2) is None
        assert _expand_page_url(seed, "{n-1}", 2) is None
        assert _expand_page_url(seed, "{n}", 40) is None

    def test_list_page_paramjson_pagination(self, tmp_path):
        """{n} 片段翻页到 Jpaas unit 接口：引擎把种子 query 的 paramJson.pageNo 逐页改写并续抓。"""
        pjson1 = '{"pageNo":1,"pageSize":15}'
        seed = ("https://example.com/api-gateway/front/page/build/unit?parseType=bulidstatic&pageId=1229098252"
                "&paramJson=" + urllib.parse.quote(pjson1))
        page_tpl = '"paramJson":{"pageNo":{n},"pageSize":15}'
        page2 = _paramjson_page_url(seed, page_tpl, 2)
        page3 = _paramjson_page_url(seed, page_tpl, 3)
        assert page2 and page3 and page2 != page3
        b1 = _unit_body('<div class="page-content"><ul><li class="cf"><a class="fl" href="/art/a.html">甲</a></li>'
                        '<li class="cf"><a class="fl" href="/art/b.html">乙</a></li></ul></div>', total=30)
        b2 = _unit_body('<div class="page-content"><ul><li class="cf"><a class="fl" href="/art/c.html">丙</a></li></ul></div>', total=30)
        b3 = _unit_body('<style></style><div class="page-content"></div>', total=30)  # 末页空 → 断链
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            seed: (200, b1),
            page2: (200, b2),
            page3: (200, b3),
            "https://example.com/art/a.html": (200, DETAIL_HTML),
            "https://example.com/art/b.html": (200, '<html><body><div class="detail">乙正文</div></body></html>'),
            "https://example.com/art/c.html": (200, '<html><body><div class="detail">丙正文</div></body></html>'),
        })
        src = _approved_source(type="list_page", seeds=[seed],
                               parse={"selector": ".page-content li a.fl", "content_selector": ".detail",
                                      "data_path": "data.html", "url_field": "url",
                                      "html_under_json": True, "pagination": page_tpl, "max_pages": 3})
        items = self._run(src, f, tmp_path)
        refs = {i["ref"] for i in items}
        assert {"crawl:https://example.com/art/a.html", "crawl:https://example.com/art/b.html",
                "crawl:https://example.com/art/c.html"} <= refs
        # 第 2、3 页（paramJson.pageNo=2/3）确实被请求 → 翻页真生效；pageNo=4 不空打
        assert page2 in f.calls and page3 in f.calls
        assert not any("pageNo\":4" in c for c in f.calls)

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

    # ── 最大抓取列表页（v0.48）：parse.max_pages 预算 + {n} 展开 / 「下一页」CSS 跟随 ──

    def test_resolve_list_pages_defaults_and_clamp(self, monkeypatch):
        from octoever import config as _cfg
        monkeypatch.setattr(_cfg.settings, "crawl_list_pages_default", 50)
        monkeypatch.setattr(_cfg.settings, "crawl_list_pages_ceiling", 200)
        assert resolve_list_pages(None) == 50
        assert resolve_list_pages({}) == 50  # 存量 parse 无 max_pages → 回全局默认
        assert resolve_list_pages({"pagination": "a.next"}) == 50
        assert resolve_list_pages({"max_pages": 0}) == 50  # 0 = 未设 → 回默认
        assert resolve_list_pages({"max_pages": -5}) == 50
        assert resolve_list_pages({"max_pages": "abc"}) == 50  # 非法 → 回默认
        assert resolve_list_pages({"max_pages": 5}) == 5  # 合法透传
        assert resolve_list_pages({"max_pages": 500}) == 200  # 超上限 → 钳 ceiling

    def _css_list_html(self, detail_nos, next_url):
        """生成一页列表：detail_nos 的条目链接 + 可选「下一页」(class=next)。"""
        lis = ''.join(f'<li class="item"><a href="/d{i}">项{i}</a></li>' for i in detail_nos)
        nxt = f'<a class="next" href="{next_url}">下一页</a>' if next_url else ''
        return f'<html><body><ul>{lis}</ul>{nxt}</body></html>'

    def _detail(self, i):
        return f'<html><body><div class="detail">列表翻页详情{i}</div></body></html>'

    def test_css_next_follow_respects_max_pages(self, tmp_path):
        # 模板预置的「下一页」CSS 翻页从此真生效：逐页跟 next，受 parse.max_pages 预算截断
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/cat": (200, self._css_list_html([1], "https://example.com/cat?page=2")),
            "https://example.com/cat?page=2": (200, self._css_list_html([2], "https://example.com/cat?page=3")),
            # 第 3 页是末页：无 next → 链自然到底（即便预算还有）
            "https://example.com/cat?page=3": (200, self._css_list_html([3], None)),
            "https://example.com/d1": (200, self._detail(1)),
            "https://example.com/d2": (200, self._detail(2)),
            "https://example.com/d3": (200, self._detail(3)),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/cat"],
                               parse={"selector": "li.item a", "content_selector": ".detail",
                                      "pagination": ".next", "max_pages": 3})
        items = self._run(src, f, tmp_path)
        assert {i["ref"] for i in items} == {"crawl:https://example.com/d1", "crawl:https://example.com/d2",
                                             "crawl:https://example.com/d3"}
        assert "https://example.com/cat?page=4" not in f.calls  # 第 3 页已无 next，不越界抓第 4 页

    def test_css_next_chain_ends_no_loop(self, tmp_path):
        # next 回指已抓页（成环）→ seen_pages 拦下不再重抓；无 next → 链到底
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/cat": (200, self._css_list_html([1], "https://example.com/cat?page=2")),
            # page2 的「下一页」回指首页 → 已在 seen_pages，应拦下
            "https://example.com/cat?page=2": (200, self._css_list_html([2], "https://example.com/cat")),
            "https://example.com/d1": (200, self._detail(1)),
            "https://example.com/d2": (200, self._detail(2)),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/cat"],
                               parse={"selector": "li.item a", "content_selector": ".detail",
                                      "pagination": ".next", "max_pages": 50})
        items = self._run(src, f, tmp_path)
        assert {i["ref"] for i in items} == {"crawl:https://example.com/d1", "crawl:https://example.com/d2"}
        assert f.calls.count("https://example.com/cat") == 1  # 成环指向已抓首页 → 不重复抓

    def test_url_template_max_pages_bounds(self, tmp_path):
        # max_pages=2 → 种子 + ?page=2 即到预算，不再生成/试探第 3 页
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, LIST_HTML),
            "https://example.com/list?page=2": (200, '<html><body><ul><li class="item"><a href="/c">丙</a></li></ul></body></html>'),
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (200, '<html><body><div class="detail">乙</div></body></html>'),
            "https://example.com/c": (200, '<html><body><div class="detail">丙</div></body></html>'),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail",
                                      "pagination": "?page={n}", "max_pages": 2})
        items = self._run(src, f, tmp_path)
        assert "crawl:https://example.com/c" in {i["ref"] for i in items}
        assert "https://example.com/list?page=3" not in f.calls  # 预算到顶：第 3 页从未生成

    def test_url_expansion_404_natural_end_not_failure(self, tmp_path):
        # 无 max_pages → 默认展开 2..50；实际只有 1 页，?page=2 越界 404 → 视为列表到底：
        # 不计失败、不再试探 page3..50（默认大预算也不会空打 ~49 个 404）
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, '<html><body><ul><li class="item"><a href="/a">甲</a></li></ul></body></html>'),
            # ?page=2 未打桩 → StubFetcher 默认 (404, "")：越界页
            "https://example.com/a": (200, DETAIL_HTML),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail",
                                      "pagination": "?page={n}"})
        stats = {}
        items = asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id="default", stats=stats))
        assert {i["ref"] for i in items} == {"crawl:https://example.com/a"}
        assert "https://example.com/list?page=2" in f.calls  # 抓到了越界页（判断到列表到底）
        assert "https://example.com/list?page=3" not in f.calls  # 到 404 即断，不再试探 3..50
        assert not any("page=2" in (x["url"] or "") for x in stats["failed_urls"])  # 自然到底不算失败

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

    # ── 源内并发（v0.49）：detail / list_page(非{n}) / whole_site 三阶段共享有序 in-flight 窗口 ──

    def test_detail_concurrent_peak_and_ordered_items(self, tmp_path, monkeypatch):
        # 三个详情页并发在飞（d1 最慢后完成）→ 峰值>1、完成序乱序，但 items 仍按种子发起序
        from octoever.config import settings as _cfg
        monkeypatch.setattr(_cfg, "crawl_concurrency", 4)
        bodies = {
            "https://example.com/d1": (200, '<html><body><div class="detail">详情甲足长</div></body></html>'),
            "https://example.com/d2": (200, '<html><body><div class="detail">详情乙足长</div></body></html>'),
            "https://example.com/d3": (200, '<html><body><div class="detail">详情丙足长</div></body></html>'),
        }
        f = OverlapFetcher(bodies, delays={"https://example.com/d1": 0.2})  # d1 最后完成
        src = _approved_source(type="single_page", respect_robots=False,
                               seeds=["https://example.com/d1", "https://example.com/d2", "https://example.com/d3"],
                               parse={"selector": "", "content_selector": ".detail", "pagination": ""})
        items = self._run(src, f, tmp_path)
        assert f.peak >= 2  # 真并发（窗口开了 ≥2 在飞）
        assert f.done == ["https://example.com/d2", "https://example.com/d3", "https://example.com/d1"]  # 乱序完成
        assert [i["_url"] for i in items] == ["https://example.com/d1", "https://example.com/d2",
                                              "https://example.com/d3"]  # 消费仍按发起序

    def test_render_config_forces_serial(self, tmp_path, monkeypatch):
        # fetch.render（playwright）配置 → 引擎强制串行（renderer 惰性初始化竞态 + 全局并发 cap5）
        from octoever.config import settings as _cfg
        monkeypatch.setattr(_cfg, "crawl_concurrency", 4)
        bodies = {
            "https://example.com/d1": (200, '<html><body><div class="detail">详情甲足长</div></body></html>'),
            "https://example.com/d2": (200, '<html><body><div class="detail">详情乙足长</div></body></html>'),
        }
        f = OverlapFetcher(bodies, delays={"https://example.com/d1": 0.05, "https://example.com/d2": 0.05})
        src = _approved_source(type="single_page", respect_robots=False,
                               seeds=["https://example.com/d1", "https://example.com/d2"],
                               fetch={"rate_per_min": 0, "render": "playwright"},
                               parse={"selector": "", "content_selector": ".detail", "pagination": ""})
        items = self._run(src, f, tmp_path)
        assert f.peak == 1  # render → window_n=1
        assert len(items) == 2

    @pytest.mark.parametrize("conc", [0, 1])
    def test_concurrency_off_is_serial(self, tmp_path, monkeypatch, conc):
        # crawl_concurrency 0/1 → 串行
        from octoever.config import settings as _cfg
        monkeypatch.setattr(_cfg, "crawl_concurrency", conc)
        bodies = {
            "https://example.com/d1": (200, '<html><body><div class="detail">详情甲足长</div></body></html>'),
            "https://example.com/d2": (200, '<html><body><div class="detail">详情乙足长</div></body></html>'),
            "https://example.com/d3": (200, '<html><body><div class="detail">详情丙足长</div></body></html>'),
        }
        f = OverlapFetcher(bodies, delays={"https://example.com/d1": 0.03, "https://example.com/d2": 0.03,
                                           "https://example.com/d3": 0.03})
        src = _approved_source(type="single_page", respect_robots=False,
                               seeds=["https://example.com/d1", "https://example.com/d2", "https://example.com/d3"],
                               parse={"selector": "", "content_selector": ".detail", "pagination": ""})
        items = self._run(src, f, tmp_path)
        assert f.peak == 1
        assert len(items) == 3

    def test_fetch_budget_prevents_concurrent_overshoot(self, tmp_path, monkeypatch):
        # 并发窗口内 fetch_budget=3：预算门（pending<budget）→ 零配额超抓，d4..d6 从不发起
        from octoever.config import settings as _cfg
        monkeypatch.setattr(_cfg, "crawl_concurrency", 8)
        bodies = {f"https://example.com/d{i}": (200, f'<html><body><div class="detail">详情{i}足够长</div></body></html>')
                  for i in range(1, 7)}
        f = StubFetcher(bodies)
        src = _approved_source(type="single_page", respect_robots=False,
                               seeds=[f"https://example.com/d{i}" for i in range(1, 7)],
                               parse={"selector": "", "content_selector": ".detail", "pagination": ""})
        stats = {}
        items = self._run(src, f, tmp_path, fetch_budget=3, stats=stats)
        assert stats["fetched"] == 3
        assert len(items) == 3
        assert all(f"https://example.com/d{i}" not in f.calls for i in (4, 5, 6))  # 预算门零超抓

    def test_whole_site_concurrent_no_dup(self, tmp_path, monkeypatch):
        # 整站 BFS：子链并发在飞（a 慢）→ 峰值≥2、无 URL 重复抓、产出完整
        from octoever.config import settings as _cfg
        monkeypatch.setattr(_cfg, "crawl_concurrency", 4)
        home = ('<html><head><title>首页</title></head><body><a href="https://example.com/a">A</a>'
                '<a href="https://example.com/b">B</a></body></html>')
        bodies = {
            "https://example.com/home": (200, home),
            "https://example.com/a": (200, '<html><body><div>甲站内内容足长</div></body></html>'),
            "https://example.com/b": (200, '<html><body><div>乙站内内容足长</div></body></html>'),
        }
        f = OverlapFetcher(bodies, delays={"https://example.com/a": 0.1})
        src = _approved_source(type="whole_site", respect_robots=False, seeds=["https://example.com/home"],
                               crawl={"max_depth": 1, "max_pages": 20},
                               parse={"include_content": False})  # 每页都产出（含薄页），无内容阈值干扰
        items = self._run(src, f, tmp_path)
        assert f.peak >= 2  # a/b 并发在飞
        assert len(f.calls) == len(set(f.calls))  # 无 URL 被抓两次
        assert {i["_url"] for i in items} == {"https://example.com/home", "https://example.com/a",
                                              "https://example.com/b"}

    def test_list_multi_seed_concurrent(self, tmp_path, monkeypatch):
        # list_page 静态多种子（非 {n}）：两个列表页并发在飞 → 峰值≥2、各抓一次、详情集不变
        from octoever.config import settings as _cfg
        monkeypatch.setattr(_cfg, "crawl_concurrency", 4)
        cat1 = '<html><body><ul><li class="item"><a href="https://example.com/d1">一</a></li></ul></body></html>'
        cat2 = '<html><body><ul><li class="item"><a href="https://example.com/d2">二</a></li></ul></body></html>'
        bodies = {
            "https://example.com/cat1": (200, cat1),
            "https://example.com/cat2": (200, cat2),
            "https://example.com/d1": (200, '<html><body><div class="detail">详情一足长</div></body></html>'),
            "https://example.com/d2": (200, '<html><body><div class="detail">详情二足长</div></body></html>'),
        }
        f = OverlapFetcher(bodies, delays={"https://example.com/cat1": 0.1})
        src = _approved_source(type="list_page", respect_robots=False,
                               seeds=["https://example.com/cat1", "https://example.com/cat2"],
                               parse={"selector": "li.item a", "content_selector": ".detail", "pagination": ""})
        items = self._run(src, f, tmp_path)
        assert f.peak >= 2
        assert f.calls.count("https://example.com/cat1") == 1 and f.calls.count("https://example.com/cat2") == 1
        assert {i["_url"] for i in items} == {"https://example.com/d1", "https://example.com/d2"}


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


def test_normalize_parse_html_under_json_persists():
    """html_under_json 进白名单归一：字面 True 才存 True（缺键/False/字符串 → False），不丢该键。"""
    assert _normalize_parse({})["html_under_json"] is False
    assert _normalize_parse({"html_under_json": True})["html_under_json"] is True
    assert _normalize_parse({"html_under_json": False})["html_under_json"] is False
    # 字符串 true（JSON 若直传非布尔）不误判为开 —— 与 data_path/url_field 等字符串键并存
    assert _normalize_parse({"data_path": "data.html", "html_under_json": "true"})["html_under_json"] is False
    assert _normalize_parse({"data_path": "data.html", "html_under_json": True})["data_path"] == "data.html"


def test_normalize_parse_embedded_list_default_auto():
    """embedded_list（Jpage 内嵌列表）：缺键/垃圾值 → auto（默认开），**只有显式 off 才关**。

    "off 是唯一非默认"这一点必须钉住：它同时决定前端落库形态（auto 不写回）与台账覆盖 diff 的
    噪声行取舍，放宽成"任意非 auto 值都算关"会让存量配置在回填时被判成关闭。
    """
    assert _normalize_parse({})["embedded_list"] == "auto"
    assert _normalize_parse({"embedded_list": "auto"})["embedded_list"] == "auto"
    assert _normalize_parse({"embedded_list": "off"})["embedded_list"] == "off"
    for junk in ("", "OFF ", "False", True, False, None, "on", 1):
        assert _normalize_parse({"embedded_list": junk})["embedded_list"] == "auto", junk
    # 与兄弟键并存不互相吞
    p = _normalize_parse({"selector": "li.item a", "embedded_list": "off"})
    assert p["selector"] == "li.item a" and p["embedded_list"] == "off"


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

class TestListPageLinkUrlRegex:
    """`link_url_regex` + `link_url_template`（v0.85）**端到端**：引擎两个抽取位点都要传进去。

    原型 = 上海市公安局政策解读：条目锚点只挂 `javascript:toXxs('<hex>')`，`_push` 把整条丢弃
    （`extract_links` → `[]`），而合规只看 `_select` 命中数 → 通过。症状「审批通过、实跑产出 0」。
    """

    LIST = ('<html><body><ul id="NewsListUL">'
            '<li><a class="ppk" href="javascript:toXxs(\'aabbcc\')">甲解读</a></li>'
            '<li><a class="ppk" href="javascript:toXxs(\'ddeeff\')">乙解读</a></li>'
            '</ul></body></html>')
    PARSE = {"selector": "ul#NewsListUL li a", "content_selector": ".detail",
             "link_url_regex": r"toXxs\('([0-9a-f]+)'\)",
             "link_url_template": "/shga/wzXxfbGj/detail?pa={1}"}

    def _src(self, **parse_over):
        parse = dict(self.PARSE)
        parse.update(parse_over)
        return _approved_source(type="list_page", seeds=["https://example.com/list"], parse=parse)

    def _fetcher(self):
        return StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, self.LIST),
            "https://example.com/shga/wzXxfbGj/detail?pa=aabbcc":
                (200, '<html><body><div class="detail">正文甲</div></body></html>'),
            "https://example.com/shga/wzXxfbGj/detail?pa=ddeeff":
                (200, '<html><body><div class="detail">正文乙</div></body></html>'),
        })

    def test_regex_rescues_js_links_end_to_end(self, tmp_path):
        items = asyncio.run(run_crawl(self._src(), fetcher=self._fetcher(), raw_root=tmp_path,
                                      tenant_id="default"))
        assert {i["_url"] for i in items} == {
            "https://example.com/shga/wzXxfbGj/detail?pa=aabbcc",
            "https://example.com/shga/wzXxfbGj/detail?pa=ddeeff",
        }
        # 正则拼出的 URL **真的被当作详情页去抓了**（内容来自那两个桩页，不是列表页自己）
        assert sorted(i["content"] for i in items) == ["正文乙", "正文甲"]

    def test_without_the_regex_the_source_produces_nothing(self, tmp_path):
        """病灶本身：不配正则，同一份页面、同一个选择器 → 一条都出不来。"""
        items = asyncio.run(run_crawl(self._src(link_url_regex="", link_url_template=""),
                                      fetcher=self._fetcher(), raw_root=tmp_path,
                                      tenant_id="default"))
        assert items == []

    def test_half_pair_changes_nothing(self, tmp_path):
        """只填一个 = 没配（引擎不启用）—— 保存闸会拦，这里是给接口直调/历史数据的兜底。"""
        items = asyncio.run(run_crawl(self._src(link_url_template=""),
                                      fetcher=self._fetcher(), raw_root=tmp_path,
                                      tenant_id="default"))
        assert items == []

    def test_preview_reports_link_url_stats(self, tmp_path):
        """试抓预览回传正则落地情况；没配正则的源该键缺席（前端零感知）。"""
        stats: dict = {}
        asyncio.run(run_crawl(self._src(status="draft", enabled=False),
                              fetcher=self._fetcher(), tenant_id="default", rate_per_min=0,
                              fetch_limit=5, stats=stats, raw_root=tmp_path, preview=True))
        assert stats.get("link_url_stats") == {"configured": True, "matched": 2,
                                               "by_regex": 2, "by_fallback": 0}

        stats2: dict = {}
        asyncio.run(run_crawl(self._src(status="draft", enabled=False,
                                        link_url_regex="", link_url_template=""),
                              fetcher=self._fetcher(), tenant_id="default", rate_per_min=0,
                              fetch_limit=5, stats=stats2, raw_root=tmp_path, preview=True))
        assert "link_url_stats" not in stats2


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

    def test_preview_captures_detail_sample_into_stats(self, tmp_path):
        """preview 另留**首个详情页**样本（v0.52）——routes 拿它数 title/content 选择器的真实命中数。

        ⚠️ 必须与 `first_html`（列表页）分开：标题/正文选择器作用在**详情页**上，拿列表页数恒 0。
        这正是 2026-09-11 湖北事故"本地看着没问题、服务端 0 命中"的一半原因。
        """
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, LIST_HTML),
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (200, '<html><body><div class="detail">乙</div></body></html>'),
        })
        src = _approved_source(type="list_page", status="draft", enabled=False,
                               seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail",
                                      "pagination": ""})
        stats = {}
        asyncio.run(run_crawl(src, fetcher=f, tenant_id="default", rate_per_min=0,
                              stats=stats, raw_root=tmp_path, preview=True))
        assert "标题甲" in stats.get("detail_html", ""), "应捕获首个详情页 HTML"
        assert stats.get("detail_url") == "https://example.com/a"
        assert "列表页" not in stats["detail_html"], "详情样本不能被列表页污染"

    def test_detail_sample_not_captured_on_real_run(self, tmp_path):
        """正式运行逐字节不变：`detail_html` 是预览专属（runner 会把 stats 落 quality_flags，不能混诊断字段）。"""
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, LIST_HTML),
            "https://example.com/a": (200, DETAIL_HTML),
            "https://example.com/b": (200, '<html><body><div class="detail">乙</div></body></html>'),
        })
        src = _approved_source(type="list_page", seeds=["https://example.com/list"],
                               parse={"selector": "li.item a", "content_selector": ".detail",
                                      "pagination": ""})
        stats = {}
        asyncio.run(run_crawl(src, fetcher=f, tenant_id="default", rate_per_min=0,
                              stats=stats, raw_root=tmp_path))
        assert "detail_html" not in stats and "detail_url" not in stats
        assert "first_html" not in stats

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

    def test_cancel_midrun_attaches_partial_items(self, monkeypatch):
        """中途置位 cancel → CrawlCancelled 异常携带已抓部分 e.items（runner 据此落库「已成功的部分」）；
        未及抓取的种子不产出。"""
        from octoever.crawl.engine import CrawlCancelled
        monkeypatch.setattr("octoever.config.settings.crawl_concurrency", 1)  # 窗口=1：逐页发起，取消在下次发起前触发
        urls = [f"https://example.com/p{i}" for i in range(3)]
        src = _approved_source(seeds=urls)
        evt = asyncio.Event()

        class _SelfCancelFetcher(StubFetcher):
            def __init__(self):
                # 每 URL 不同正文：内容去重不把多页坍缩成 1 条（同正文会被 _emit 内容去重跳过）
                super().__init__({u: (200, f"<html><body><p>正文{i}</p></body></html>")
                                  for i, u in enumerate(urls)})
            async def fetch(self, url):
                if url == urls[1]:
                    evt.set()  # 第 2 页抓完即置位 → 第 3 页发起前取消
                return await super().fetch(url)

        with pytest.raises(CrawlCancelled) as ei:
            asyncio.run(run_crawl(src, fetcher=_SelfCancelFetcher(), tenant_id="default",
                                  rate_per_min=0, cancel_event=evt))
        partial = ei.value.items
        assert [it["_url"] for it in partial] == urls[:2]   # 已抓前 2 条保留、按序
        assert len(partial) == 2                            # 未抓的第 3 条不产出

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
        # 状态码翻成人话（fetcher._STATUS_TABLE）：失败样本不再只印三位数字
        assert fails["https://example.com/http404"] == "HTTP 404 · 页面不存在"
        assert fails["https://example.com/http500"] == "HTTP 500 · 源站内部错误"
        assert "https://example.com/good" not in fails
        # 上限 ≤20 条
        assert len(stats["failed_urls"]) <= 20

    def test_content_miss_url_recorded_as_extract_sample(self):
        """正文选择器 0 命中 → 该 URL 进 failed_urls 且带 extract 标记。

        此前空正文只递增 `metrics.parse_fail` 与 `miss_detail` 计数、**不记 URL** —— 于是
        「部分采集 / 部分页面未提取到内容」在 UI 上只有数字没有清单，用户无从知道是哪几条。
        """
        src = _approved_source(
            type="single_page", seeds=["https://example.com/miss"],
            allowed_domains=["example.com"], respect_robots=False,
            parse={"selector": "", "content_selector": ".nope", "pagination": ""},
        )
        f = StubFetcher({"https://example.com/miss":
                         (200, '<html><body><div class="other">不匹配</div></body></html>')})
        stats: dict = {}
        items = asyncio.run(run_crawl(src, fetcher=f, tenant_id="default",
                                      rate_per_min=0, stats=stats))
        assert items == []                     # 空正文页不产出（既有语义不变）
        ex = [x for x in stats["failed_urls"] if x.get("extract")]
        assert [x["url"] for x in ex] == ["https://example.com/miss"]
        assert ex[0]["reason"].startswith("正文未提取到")

    def test_title_miss_url_recorded_as_extract_sample(self):
        """标题选择器配了却没命中（已回退 <title>）→ 同样进样本：它比正文 miss 更难自查。"""
        src = _approved_source(
            type="single_page", seeds=["https://example.com/page"],
            allowed_domains=["example.com"], respect_robots=False,
            parse={"selector": "", "content_selector": ".detail", "pagination": "",
                   "title_selector": ".nope-title"},
        )
        f = StubFetcher({"https://example.com/page": (200, DETAIL_HTML)})
        stats: dict = {}
        asyncio.run(run_crawl(src, fetcher=f, tenant_id="default", rate_per_min=0, stats=stats))
        assert stats["title_selector_miss"] == 1
        ex = [x for x in stats["failed_urls"] if x.get("extract")]
        assert [x["url"] for x in ex] == ["https://example.com/page"]
        assert ex[0]["reason"].startswith("标题选择器未命中")

    def test_failed_urls_fair_split_between_fetch_and_extract(self):
        """抓取失败与提取失败**分槽**各 ≤10 条。

        否则「正文未提取到」这种同因高频会在前 20 页内一次占满整列，把 HTTP 失败样本整批
        挤掉 —— 而两类排查方向完全不同（改选择器 vs 查站点可用性），样本里缺哪一类都误导。
        """
        miss = [f"https://example.com/m{i}" for i in range(15)]
        bad = [f"https://example.com/e{i}" for i in range(15)]
        html = '<html><body><div class="other">x</div></body></html>'
        f = StubFetcher({u: (200, html) for u in miss} | {u: (500, "") for u in bad})
        src = _approved_source(
            type="single_page", seeds=miss + bad,
            allowed_domains=["example.com"], respect_robots=False,
            parse={"selector": "", "content_selector": ".nope", "pagination": ""},
        )
        stats: dict = {}
        asyncio.run(run_crawl(src, fetcher=f, tenant_id="default", rate_per_min=0, stats=stats))
        arr = stats["failed_urls"]
        n_ex = sum(1 for x in arr if x.get("extract"))
        assert n_ex == 10 and len(arr) - n_ex == 10   # 两类各占满自己的 10 格（与完成顺序无关）
        assert len(arr) == 20


class TestConsumeExceptionIsPageScoped:
    """消费侧（解析/提取）异常**只让这一页失败**，不再把整轮 run 打成 error。

    病根：`_fetch_window` 的 try 只包 `await task`（抓取本身），紧随其后的 `consume(...)` 不在其中
    —— 于是解析层任何异常都顺着消费链冒出去终止整轮（2026-09-11 `extract_text` 空体 ParserError
    即此）。修法：消费调用单独包一层，异常 → 记一条 extract 失败样本 + 跳过本页。串行 `{n}` 列表
    路径与 `_lp_consume` 的条目抽取同样是「一页的事」，一并按此口径兜底。

    这几条测的就是「不再终止整轮」——异常在任何一层被放过，run 都会直接抛出去、用例红。
    """

    @staticmethod
    def _boom_on(marker: str, real):
        """桩掉一个解析函数：body 含 marker 就抛，否则走原实现（其余页行为不变）。"""
        def _fn(body, *a, **kw):
            if marker in (body or ""):
                raise RuntimeError("模拟解析器内部错误")
            return real(body, *a, **kw)
        return _fn

    def test_detail_parse_exception_fails_only_that_page(self, tmp_path, monkeypatch):
        import octoever.crawl.engine as _eng
        monkeypatch.setattr(_eng, "extract_text",
                            self._boom_on("BOOM", extract_text))
        seeds = [f"https://example.com/p{i}" for i in range(3)]
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            **{u: (200, f'<html><body><div class="detail">正文{i}</div></body></html>')
               for i, u in enumerate(seeds)},
            # 第 2 页正文里埋爆点 —— 只有它该失败
            seeds[1]: (200, '<html><body><div class="detail">BOOM</div></body></html>'),
        })
        src = _approved_source(seeds=seeds, respect_robots=False,
                               parse={"selector": "", "content_selector": ".detail", "pagination": ""})
        stats: dict = {}
        items = asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id="default",
                                      rate_per_min=0, stats=stats))
        # 关键：整轮跑完（没往外抛），其余两页照常产出
        assert {i["_url"] for i in items} == {seeds[0], seeds[2]}
        ex = {x["url"]: x for x in stats["failed_urls"] if x.get("extract")}
        assert set(ex) == {seeds[1]}
        assert ex[seeds[1]]["reason"].startswith("页面解析失败: RuntimeError")

    def test_list_page_parse_exception_fails_only_that_page(self, tmp_path, monkeypatch):
        """列表页条目抽取抛错 → 记失败样本 + 本页跳过，详情阶段照常跑其它页。

        桩的是 `extract_link_entries`（v0.71 起列表条目抽取的真实现；`extract_links` 已降级成它的
        薄派生封装、不再在这条路径上 —— 若继续桩后者，本用例会**静默失去桩效果**：爆点不触发、
        `failed_urls` 为空，断言以「失败样本少了」的形式报错，看起来像被测行为坏了）。
        """
        import octoever.crawl.engine as _eng
        monkeypatch.setattr(_eng, "extract_link_entries",
                            self._boom_on("BOOM-LIST", extract_link_entries))
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/ok": (200, '<html><body><ul>'
                                            '<li class="item"><a href="/d1">甲</a></li></ul></body></html>'),
            "https://example.com/boom": (200, '<html><body><ul>BOOM-LIST</ul></body></html>'),
            "https://example.com/d1": (200, '<html><body><div class="detail">详情甲</div></body></html>'),
        })
        src = _approved_source(type="list_page",
                               seeds=["https://example.com/ok", "https://example.com/boom"],
                               respect_robots=False,
                               parse={"selector": "li.item a", "content_selector": ".detail",
                                      "pagination": ""})
        stats: dict = {}
        items = asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id="default",
                                      rate_per_min=0, stats=stats))
        assert {i["_url"] for i in items} == {"https://example.com/d1"}
        ex = {x["url"]: x for x in stats["failed_urls"] if x.get("extract")}
        assert set(ex) == {"https://example.com/boom"}
        assert ex["https://example.com/boom"]["reason"].startswith("页面解析失败: RuntimeError")

    def test_cancel_still_propagates_through_consume_guard(self, monkeypatch):
        """兜底不得吞掉控制流：`CrawlCancelled` 仍穿透（否则「暂停」永远不生效）。"""
        from octoever.crawl.engine import CrawlCancelled
        monkeypatch.setattr("octoever.config.settings.crawl_concurrency", 1)
        urls = [f"https://example.com/p{i}" for i in range(3)]
        evt = asyncio.Event()

        class _SelfCancelFetcher(StubFetcher):
            def __init__(self):
                super().__init__({u: (200, f"<html><body><p>正文{i}</p></body></html>")
                                  for i, u in enumerate(urls)})
            async def fetch(self, url):
                if url == urls[1]:
                    evt.set()
                return await super().fetch(url)

        src = _approved_source(seeds=urls, respect_robots=False)
        with pytest.raises(CrawlCancelled):
            asyncio.run(run_crawl(src, fetcher=_SelfCancelFetcher(), tenant_id="default",
                                  rate_per_min=0, cancel_event=evt))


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


# ───────────────────────── 标题选择器 0 命中信号 ─────────────────────────
# 配了 title_selector 却 0 命中时，标题会静默回退 <title>/h1 —— 用户只看到「抽不出来」而毫无提示
# （绝对路径 XPath 被误判 CSS 的老 bug 就是靠这个隐藏了整轮）。现补 stats 计数 + 整轮一次 WARN。

class TestTitleSelectorMissSignal:
    """配了标题选择器却 0 命中 → stats["title_selector_miss"] 计数 + 整轮只 WARN 一次。"""

    def _run(self, source, fetcher, raw_root, **kw):
        return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=raw_root, tenant_id="default", **kw))

    @staticmethod
    def _src(selector, seeds=None):
        return _approved_source(
            type="single_page",
            seeds=seeds or ["https://example.com/page"],
            parse={"selector": "", "content_selector": ".detail", "pagination": "",
                   "title_selector": selector})

    def _fetcher(self, *urls):
        m = {"https://example.com/robots.txt": (404, "")}
        m.update({u: (200, DETAIL_HTML) for u in urls})
        return StubFetcher(m)

    def test_miss_counts_and_falls_back_with_warn(self, tmp_path):
        logs, stats = [], {}
        items = self._run(self._src("//span[@nope]"), self._fetcher("https://example.com/page"),
                          tmp_path, stats=stats, emit_log=lambda l, m: logs.append((l, m)))
        # 回退行为不变：仍给 <title> 兜底值，只是不再「伪装成功」
        assert items[0]["_title"] == "甲详情"
        assert stats["title_selector_miss"] == 1
        warns = [m for l, m in logs if l == "WARN" and "标题选择器未命中" in m]
        assert len(warns) == 1
        assert "https://example.com/page" in warns[0]  # 首个未命中页可定位

    def test_multi_page_miss_warns_only_once(self, tmp_path):
        seeds = ["https://example.com/p1", "https://example.com/p2"]
        logs, stats = [], {}
        self._run(self._src("//span[@nope]", seeds=seeds), self._fetcher(*seeds),
                  tmp_path, stats=stats, emit_log=lambda l, m: logs.append((l, m)))
        assert stats["title_selector_miss"] == 2  # 逐页计数
        assert len([m for l, m in logs if "标题选择器未命中" in m]) == 1  # 告警去重

    def test_selector_hit_no_signal(self, tmp_path):
        logs, stats = [], {}
        items = self._run(self._src("//h1"), self._fetcher("https://example.com/page"),
                          tmp_path, stats=stats, emit_log=lambda l, m: logs.append((l, m)))
        assert items[0]["_title"] == "标题甲"
        assert "title_selector_miss" not in stats
        assert not [m for l, m in logs if "标题选择器未命中" in m]

    def test_absolute_xpath_selector_now_hits(self, tmp_path):
        """回归：DevTools「Copy full XPath」产物此前被误判成 CSS → 静默回退；现应真命中、不告警。"""
        logs, stats = [], {}
        items = self._run(self._src("/html/body/div[1]/h1"), self._fetcher("https://example.com/page"),
                          tmp_path, stats=stats, emit_log=lambda l, m: logs.append((l, m)))
        assert items[0]["_title"] == "标题甲"
        assert "title_selector_miss" not in stats

    def test_no_selector_configured_is_silent(self, tmp_path):
        """未配选择器 = 本就该走 <title> 兜底，不该有任何 miss 信号。"""
        logs, stats = [], {}
        self._run(self._src(""), self._fetcher("https://example.com/page"),
                  tmp_path, stats=stats, emit_log=lambda l, m: logs.append((l, m)))
        assert "title_selector_miss" not in stats
        assert not [m for l, m in logs if "标题选择器未命中" in m]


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


# ───────────────────────── parse_rules 按 URL 归属选规则（v0.49）─────────────────────────

def test_rules_of_filters_malformed():
    """_rules_of 只收合法规则条目（domains 非空列表 + parse dict）；无规则/垃圾 → []。"""
    assert _rules_of({"parse_rules": [{"domains": ["a.com"], "parse": {"content_selector": "x"}}]})
    assert _rules_of({"parse_rules": []}) == []
    assert _rules_of({}) == []
    assert _rules_of({"parse_rules": [{"domains": [], "parse": {"content_selector": "x"}},
                                      "垃圾", {"domains": ["a.com"], "parse": None}]}) == []


def test_resolve_parse_for_merge_hit_base_miss_and_fastpath():
    """规则命中 → base ∪ rule.parse（规则键覆盖、base 其余键保留）；未命中/无规则 → base 原对象快路径。"""
    base = {"content_selector": "", "selector": "", "pagination": ""}
    rules = [
        {"domains": ["news.example.com"], "parse": {"content_selector": ".artB", "pagination": "?p={n}"}},
        {"domains": ["example.com"], "parse": {"content_selector": ".detailA"}},
    ]
    eff = _resolve_parse_for("https://news.example.com/art/1.html", base, rules)
    assert eff is not base
    assert eff["content_selector"] == ".artB"    # 规则键覆盖 base 空值
    assert eff["pagination"] == "?p={n}"
    assert eff["selector"] == ""                 # base 其余键保留
    # 子域同判：example.com 规则覆盖 news.example.com（授权语义一致）
    eff_sub = _resolve_parse_for("https://blog.example.com/x", base, rules)
    assert eff_sub is not base and eff_sub["content_selector"] == ".detailA"
    # 未命中任何规则 → 返回 base 原对象（零拷贝）
    assert _resolve_parse_for("https://other.example/x", base, rules) is base
    # 无规则 → base 快路径
    assert _resolve_parse_for("https://news.example.com/x", base, []) is base


class TestEngineParseRules:
    """跨站规则源集成：列表抽链与详情正文都按 URL 归属站点选解析。"""

    def _run(self, source, fetcher, raw_root, **kw):
        return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=raw_root,
                                     tenant_id="default", rate_per_min=0, **kw))

    def test_two_heterogeneous_sites_parse_rules(self, tmp_path):
        """A/B 两异构独立站同源：base parse 只对 A 对、B 站若只按 base 必 0 正文 → 规则覆盖生效。

        B 站用 gov.example（与 A 的 example.com 无父子域交叠）——规则按「首个 host_in_allowed 命中」
        解析，若两站域名有子域覆盖关系会命中更宽那条（文档化行为），测试不引入该歧义。
        """
        list_a = ('<html><body><ul class="a">'
                  '<li><a href="/a1">甲一</a></li>'
                  '<li><a href="https://gov.example/art/art3">跨站乙三</a></li></ul></body></html>')
        list_b1 = ('<html><body><ul class="b"><li><a href="/art/art1">乙一</a></li></ul></body></html>')
        list_b2 = ('<html><body><ul class="b"><li><a href="/art/art2">乙二</a></li></ul></body></html>')
        list_b3 = ("<html><body></body></html>")  # gov 站末页：200 + 空列表 → 断链
        mapping = {
            "https://example.com/robots.txt": (404, ""),
            "https://gov.example/robots.txt": (404, ""),
            "https://example.com/list": (200, list_a),
            "https://gov.example/list": (200, list_b1),
            "https://gov.example/list?pn=2": (200, list_b2),
            "https://gov.example/list?pn=3": (200, list_b3),
            "https://example.com/a1": (200, '<html><head><title>甲一</title></head>'
                                         '<body><div class="detailA"><p>A正文一</p></div>'
                                         '<div class="artB">A不该用artB</div></body></html>'),
            "https://gov.example/art/art1": (200, '<html><head><title>乙一</title></head>'
                                          '<body><div class="artB"><p>B正文一</p></div></body></html>'),
            "https://gov.example/art/art2": (200, '<html><head><title>乙二</title></head>'
                                          '<body><div class="artB"><p>B正文二</p></div></body></html>'),
            "https://gov.example/art/art3": (200, '<html><head><title>乙三</title></head>'
                                          '<body><div class="artB"><p>B正文三</p></div></body></html>'),
        }
        f = StubFetcher(mapping)
        src = _approved_source(
            type="list_page",
            seeds=["https://example.com/list", "https://gov.example/list"],
            allowed_domains=["example.com", "gov.example"],
            # base parse 只对 A 站（content_selector=.detailA）；gov 站若未按规则覆盖正文选择器必 0 命中被丢
            parse={"selector": "", "content_selector": ".detailA", "pagination": "", "max_pages": 5},
            parse_rules=[
                {"domains": ["example.com"], "parse": {"selector": "ul.a li a",
                                                       "content_selector": ".detailA", "pagination": ""}},
                {"domains": ["gov.example"], "parse": {"selector": "ul.b li a",
                                                       "content_selector": ".artB", "pagination": "?pn={n}"}},
            ],
        )
        items = self._run(src, f, tmp_path)
        got = {i["_url"]: i["content"] for i in items}
        # 四条详情全到：A 列表 2 条 + gov 编号链 page1/2 各 1 条
        assert set(got) == {"https://example.com/a1", "https://gov.example/art/art1",
                            "https://gov.example/art/art2", "https://gov.example/art/art3"}
        # 正文各按归属站点选择器抽取：A 只用 .detailA（不吃 artB 的「A不该用artB」）；gov 全用 .artB
        assert "A正文一" in got["https://example.com/a1"]
        assert "A不该用artB" not in got["https://example.com/a1"]
        assert "B正文一" in got["https://gov.example/art/art1"]
        assert "B正文二" in got["https://gov.example/art/art2"]
        assert "B正文三" in got["https://gov.example/art/art3"]
        # gov 站编号链自然到底：pn=3（空页）被抓断链，pn=4 绝不空打
        assert "https://gov.example/list?pn=3" in f.calls

    def test_rule_relative_offset_pagination(self, tmp_path):
        """河南形状（规则分支）：种子 …/index.html，第 N 页 = index_{N-1}.html —— 按偏移续链、空页断链。

        回归点：`pagination = "index_{n-1}.html"` 不含字面 `{n}`，旧判据会把它当 CSS「下一页」选择器
        → `extract_links` 静默 0 命中（「抓得到批不下来」形状的静默失败）。本用例锁死该行为。
        """
        seed = "https://hn.example/zc/xzgfxwj/index.html"

        def _lst(*names):
            lis = "".join('<li><a href="/art/%s">%s</a></li>' % (n, n) for n in names)
            return '<html><body><ul class="lb">%s</ul></body></html>' % lis

        mapping = {
            "https://hn.example/robots.txt": (404, ""),
            seed: (200, _lst("s")),                                                  # 第 1 页 = index.html
            "https://hn.example/zc/xzgfxwj/index_1.html": (200, _lst("p2")),         # 第 2 页 = {n-1} → _1
            "https://hn.example/zc/xzgfxwj/index_2.html": (200, _lst()),             # 第 3 页空 → 断链
            "https://hn.example/art/s": (200, '<html><head><title>s</title></head>'
                                              '<body><div class="detail">正文 s</div></body></html>'),
            "https://hn.example/art/p2": (200, '<html><head><title>p2</title></head>'
                                               '<body><div class="detail">正文 p2</div></body></html>'),
        }
        f = StubFetcher(mapping)
        src = _approved_source(
            type="list_page",
            seeds=[seed],
            allowed_domains=["hn.example"],
            parse={"selector": "", "content_selector": ".detail", "pagination": "", "max_pages": 10},
            parse_rules=[{"domains": ["hn.example"], "parse": {
                "selector": "ul.lb li a", "content_selector": ".detail",
                "pagination": "index_{n-1}.html", "max_pages": 10}}],
        )
        items = self._run(src, f, tmp_path)
        assert {i["_url"] for i in items} == {"https://hn.example/art/s", "https://hn.example/art/p2"}
        # 列表页序列：种子 → index_1 → index_2（空页，抓完断链）；index_3 绝不空打
        assert "https://hn.example/zc/xzgfxwj/index_1.html" in f.calls
        assert "https://hn.example/zc/xzgfxwj/index_2.html" in f.calls
        assert "https://hn.example/zc/xzgfxwj/index_3.html" not in f.calls
        assert not any("pn=4" in c for c in f.calls)


# ═════════════════════ 详情页正文是附件（v0.63）═════════════════════
# 河南「规范性文件」栏的发布形态：详情页 `.content` 里只有一个 `<a href="…pdf">名称.pdf</a>`，
# HTML 抽出来的「正文」就是文件名（几十字）。配了 `parse.attachment_selector` 后引擎下载附件、
# 抽其文本并入正文。默认关（选择器空）→ 存量源零行为变化。

ATTACH_PDF_URL = "https://oss.example.net/notice.pdf"
ATTACH_PDF_TEXT = "Henan Regulation No.1 Attachment Body"
ATTACH_DETAIL = (
    '<html><head><title>甲通知</title></head><body>'
    '<div class="content" id="content">'
    f'<p><a href="{ATTACH_PDF_URL}">关于印发甲的通知.pdf</a></p>'
    '<span class="operator">责任编辑：张三</span>'
    '</div></body></html>'
)
# 正文够长的页（fallback 不该触发）：`.content` 里文本远超阈值 200 字
ATTACH_LONG_DETAIL = (
    '<html><head><title>乙通知</title></head><body><div class="content">'
    + "真正文内容。" * 50 + f'<a href="{ATTACH_PDF_URL}">附件.pdf</a></div></body></html>'
)


def _pdf_bytes(text: str) -> bytes:
    """真·PDF（PyMuPDF 写出）：附件用例走完整解析链，不打桩。

    刻意只用 ASCII —— 避开 CJK 内嵌字体的可用性问题，断言点（标记串）与字体无关。
    """
    import pymupdf
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


class AttachmentFetcher(StubFetcher):
    """带 `fetch_bytes`（附件通道）的抓取器桩。

    刻意做成**子类**而非给 `StubFetcher` 加方法：本文件其余桩保持「无 fetch_bytes」形态，
    正好当「抓取器不支持附件下载 → 降级关闭、不报错」的回归护栏（见 TestAttachmentDegrade）。
    """

    def __init__(self, mapping=None, fail=None, blobs=None):
        super().__init__(mapping, fail)
        self.blobs = blobs or {}
        self.byte_calls: list[str] = []

    async def fetch_bytes(self, url, *, max_bytes=None):
        self.byte_calls.append(url)
        if url in self.fail:
            raise ConnectionError("conn refused")
        return self.blobs.get(url, (404, b""))


def _attach_src(**over):
    """河南形态的源：详情页 `.content` 里只有一个 PDF 链接。

    授权域**含** oss.example.net —— 跨域被拦是独立用例（见 TestAttachmentScope）。
    """
    kw = dict(
        type="single_page",
        seeds=["https://example.com/page"],
        allowed_domains=["example.com", "oss.example.net"],
        respect_robots=False,
        parse={"selector": "", "content_selector": ".content", "pagination": "",
               "attachment_selector": "div.content a"},
    )
    kw.update(over)
    return _approved_source(**kw)


class TestAttachmentContent:
    """附件正文主链：下载 → 抽文本 → 按 mode 合成。"""

    def _run(self, source, fetcher, raw_root, **kw):
        # 附件原件也落进 tmp_path（否则默认根 = 仓库 data/ 下，用例会污染工作区）
        kw.setdefault("attach_root", Path(raw_root) / "attach")
        return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=raw_root,
                                     tenant_id="default", **kw))

    def _f(self, page_url="https://example.com/page", body=ATTACH_DETAIL, **blob_over):
        blobs = {ATTACH_PDF_URL: (200, _pdf_bytes(ATTACH_PDF_TEXT))}
        blobs.update(blob_over)
        return AttachmentFetcher({page_url: (200, body)}, blobs=blobs)

    def test_pdf_text_replaces_short_html_text(self, tmp_path):
        f = self._f()
        items = self._run(_attach_src(), f, tmp_path)
        assert f.byte_calls == [ATTACH_PDF_URL]      # 真下载了附件
        assert len(items) == 1
        assert ATTACH_PDF_TEXT in items[0]["content"]
        # fallback = **替换**：不再是「文件名 + 责任编辑」那点壳文本
        assert "关于印发甲的通知.pdf" not in items[0]["content"]

    def test_selector_empty_downloads_nothing(self, tmp_path):
        """默认关：选择器留空 → 连候选都不算，存量源零影响。"""
        f = self._f()
        src = _attach_src(parse={"selector": "", "content_selector": ".content", "pagination": ""})
        items = self._run(src, f, tmp_path)
        assert f.byte_calls == []
        assert items[0]["content"].strip()

    def test_attachment_only_in_embedded_js_array_is_downloaded(self, tmp_path):
        """辽宁形态端到端（v0.72）：附件地址只在 <script> 的 JS 数组里，DOM 里一个 `<a>` 都没有。

        辽宁省公安厅（gat.ln.gov.cn）的「附件」区块是 `document.write` 现拼的 —— 静态抓取时
        `<a href="…docx">` 压根不存在，故 `auto_attachment` 与任何选择器都必然 0 命中。
        这条路径必须不需要 Playwright（渲染的代价是整轮串行 + 每页起一次浏览器）。
        """
        page = ("https://example.com/page")
        body = ('<html><head><title>辽公通191号</title></head><body>'
                '<div class="content"><p>正文很短。</p>'
                '<div class="news-attachment"><ul id="attachList"></ul></div></div>'
                '<script>var attachHuilanMediaArray=new Array();'
                "attachHuilanMediaArray.push({'src':'/gat/xx/2024062515061587390.docx',"
                "'title':'辽公通191号通知.docx','type':'ATTACHMENT'});</script></body></html>")
        docx = b"PK\x03\x04fake-docx"
        f = AttachmentFetcher({page: (200, body)},
                              blobs={"https://example.com/gat/xx/2024062515061587390.docx": (200, docx)})
        # 选择器指向 DOM —— DOM 里没有链接，命中只能来自内嵌 JS 数组
        items = self._run(_attach_src(), f, tmp_path)
        assert f.byte_calls == ["https://example.com/gat/xx/2024062515061587390.docx"]
        ref = items[0]["_attach"][0]
        # 名字取自 JS 的 `title`（文档自己的名字），**不是** URL 末段那串编号，也不是页面标题
        assert ref["name"] == "辽公通191号通知.docx"
        assert ((tmp_path / "attach") / ref["path"]).read_bytes() == docx

    def test_content_off_still_downloads_original_without_merging(self, tmp_path):
        """v0.70 解绑：正文关 = 「不要正文字段」，**不等于关掉附件特性**。

        契约（`_normalize_parse` docstring + 前端提示）只说「每页仍产出一行、正文留空」——它讲的是
        **行**，从没承诺过不下载。旧实现把附件逻辑塞在 `include_content` 分支里，于是「取材」档写着
        「只下载原件，不并入正文」，正文勾一取消却连原件都不下 —— 两个方向相反的操作通向同一结果。
        现在：原件照下、照落盘、照进「附件文件」列，只是不解析、不合成（没有正文字段可供合成）。
        """
        f = self._f()
        src = _attach_src(parse={"selector": "", "content_selector": ".content", "pagination": "",
                                 "attachment_selector": "div.content a", "include_content": False})
        items = self._run(src, f, tmp_path)
        assert f.byte_calls == [ATTACH_PDF_URL]           # 原件照下
        assert len(items) == 1
        assert not items[0]["content"].strip()            # 正文仍留空（契约不变）
        ref = items[0]["_attach"][0]                      # 原件进「附件文件」列的定位符
        # 名字取自**本页标题**（v0.71）而非 URL 末段 `notice.pdf` —— 同一口径覆盖 HTML 页附件
        assert ref["name"] == "甲通知.pdf"
        assert ((tmp_path / "attach") / ref["path"]).read_bytes()[:4] == b"%PDF"
        # 不解析 = 附件文本一个字都没进产物（没处放，解析纯属白烧 OCR）
        assert ATTACH_PDF_TEXT not in items[0]["content"]

    def test_content_off_without_any_attachment_switch_downloads_nothing(self, tmp_path):
        """解绑的**边界**：没配任何附件开关的源，正文关掉后仍然一个字节都不下。

        这条是解绑的安全垫 —— 下载仍要求用户**显式**配过 `attachment_selector` 或开过站点
        「自动识别附件」；解绑只消掉「配了附件却因为关了正文而不下」这个矛盾，不会让存量源
        莫名其妙开始下东西。
        """
        f = self._f()
        src = _attach_src(parse={"selector": "", "content_selector": ".content", "pagination": "",
                                 "include_content": False})   # 无 attachment_selector、站点开关也没开
        items = self._run(src, f, tmp_path)
        assert f.byte_calls == []
        assert len(items) == 1 and not items[0]["content"].strip()

    def test_content_off_with_auto_attachment_still_downloads(self, tmp_path):
        """站点「自动识别附件」的兜底路径（用 `content_selector` 圈容器）在正文关时照样生效。"""
        f = self._f()
        src = _attach_src(auto_attachment=True,
                          parse={"selector": "", "content_selector": ".content", "pagination": "",
                                 "include_content": False})
        items = self._run(src, f, tmp_path)
        assert f.byte_calls == [ATTACH_PDF_URL]
        assert len(items) == 1 and not items[0]["content"].strip()
        assert items[0]["_attach"][0]["name"] == "甲通知.pdf"   # 命名同显式附件选择器那条路

    def test_long_html_text_skips_attachment(self, tmp_path):
        """fallback + 正文够长 → 不下载、不动用户真正文。"""
        f = self._f(body=ATTACH_LONG_DETAIL)
        items = self._run(_attach_src(), f, tmp_path)
        assert f.byte_calls == []
        assert ATTACH_PDF_TEXT not in items[0]["content"]

    # ── v0.71 落盘命名 = 本页标题 ───────────────────────────────────────────────────────────
    def test_original_named_after_page_title(self, tmp_path):
        """原件名 = **本页标题**，不是 URL 末段（`notice.pdf` 这种编号名谁都认不出是哪个文）。"""
        f = self._f()
        items = self._run(_attach_src(), f, tmp_path)   # 标题 = 甲通知
        ref = items[0]["_attach"][0]
        assert ref["name"] == "甲通知.pdf"
        assert ((tmp_path / "attach") / ref["path"]).name.endswith("_甲通知.pdf")

    def test_title_already_carrying_the_suffix_used_once(self, tmp_path):
        """标题自带后缀（政务站的标题常就长这样）→ 只留一个 `.pdf`，不出 `….pdf.pdf`。

        剥后缀必须在 `_safe_filename` **之前**：它把 `.` 一并换成 `_`，剥晚了就认不出后缀了。
        """
        f = self._f(body=ATTACH_DETAIL.replace("甲通知", "关于印发甲的通知.pdf"))
        items = self._run(_attach_src(), f, tmp_path)
        assert items[0]["_attach"][0]["name"] == "关于印发甲的通知.pdf"

    def test_long_title_clipped_and_still_saved(self, tmp_path):
        """超长中文标题必须**按字节**截断：一个路径分量上限 255 字节、中文一字 3 字节，
        不截断则 `open()` 抛 OSError → 原件落不下 → 整行被 `_emit` 丢弃（静默少行，最难查）。"""
        f = self._f(body=ATTACH_DETAIL.replace("甲通知", "长" * 200))
        items = self._run(_attach_src(), f, tmp_path)
        assert len(items) == 1                              # 行没被丢掉
        ref = items[0]["_attach"][0]
        assert ref["name"].endswith(".pdf")
        stem = ref["name"][: -len(".pdf")]
        assert len(stem.encode("utf-8")) <= 170             # 截到 `_MAX_STEM_BYTES`
        assert ((tmp_path / "attach") / ref["path"]).read_bytes()[:4] == b"%PDF"

    def test_unusable_title_falls_back_to_url_name(self, tmp_path):
        """标题全是标点 → 安全化后为空 → 回落 URL 末段名，而不是落成 `file.pdf`。

        （`_safe_filename` 对空串返回 `"file"`；那是个合法兜底值，但对附件来说 URL 末段永远比
        「file」有信息量，故这条分支显式回退。）
        """
        f = self._f(body=ATTACH_DETAIL.replace("甲通知", "///…（ ）"))
        items = self._run(_attach_src(), f, tmp_path)
        assert items[0]["_attach"][0]["name"] == "notice.pdf"

    def test_min_chars_zero_always_uses_attachment(self, tmp_path):
        """阈值 0 = 恒用附件。0 是**合法值**，不能被 `or 200` 吞掉（本仓 0 家族老坑）。"""
        f = self._f(body=ATTACH_LONG_DETAIL)
        src = _attach_src(parse={"selector": "", "content_selector": ".content", "pagination": "",
                                 "attachment_selector": "div.content a", "attachment_min_chars": 0})
        items = self._run(src, f, tmp_path)
        assert f.byte_calls == [ATTACH_PDF_URL]
        assert ATTACH_PDF_TEXT in items[0]["content"]

    def test_append_mode_keeps_html_text(self, tmp_path):
        """append = 正文后追加（正文为空时不留前导空行）。"""
        f = self._f()
        src = _attach_src(parse={"selector": "", "content_selector": ".content", "pagination": "",
                                 "attachment_selector": "div.content a", "attachment_mode": "append"})
        c = self._run(src, f, tmp_path)[0]["content"]
        assert ATTACH_PDF_TEXT in c
        assert c.index("关于印发甲的通知.pdf") < c.index(ATTACH_PDF_TEXT)

    def test_attachment_404_falls_back_to_html_text(self, tmp_path):
        """附件抓不到 → 正文回落 HTML 抽取结果（用户至少拿到文件名），失败进计数。"""
        f = self._f(**{ATTACH_PDF_URL: (404, b"")})
        stats: dict = {}
        items = self._run(_attach_src(), f, tmp_path, stats=stats)
        assert "关于印发甲的通知.pdf" in items[0]["content"]
        # 4xx 不算「下到了」：`downloaded` 只计成功拿到响应体的，与 `failed` 两边不重不漏
        assert stats["attachments"].get("downloaded", 0) == 0
        assert stats["attachments"]["failed"] == 1

    def test_html_link_candidate_is_not_parsed(self, tmp_path):
        """选择器写宽抽到网页链接 → 跳过不解析（`doc_parser` 会把预览页解析成平台壳，
        静默返回「看着像正文的垃圾」，比失败更坏）。"""
        body = ('<html><body><div class="content">'
                '<a href="https://example.com/preview.html">在线预览</a></div></body></html>')
        f = AttachmentFetcher({"https://example.com/page": (200, body)}, blobs={})
        logs: list = []
        self._run(_attach_src(), f, tmp_path, emit_log=lambda l, m: logs.append((l, m)))
        assert f.byte_calls == []                                    # HTML 候选从不发请求
        assert any("未命中可解析的文档链接" in m for _, m in logs)

    def test_doc_parser_runs_in_worker_thread(self, tmp_path, monkeypatch):
        """`doc_parser` 是同步重活（PyMuPDF 翻页 / LibreOffice 子进程 / OCR）——必须在工作线程里跑，
        否则整个事件循环停摆（在飞请求、限速器、取消检查一起卡住）。"""
        import threading
        import octoever.crawl.engine as _eng
        seen: list[str] = []

        def _probe(name, raw, *, ocr=False):
            seen.append(threading.current_thread().name)
            return ATTACH_PDF_TEXT

        monkeypatch.setattr(_eng, "parse_attachment_text", _probe)
        items = self._run(_attach_src(), self._f(), tmp_path)
        assert seen and seen[0] != "MainThread"
        assert ATTACH_PDF_TEXT in items[0]["content"]


class TestAttachmentFileOnly:
    """第三档 `file_only`（v0.66 只下载原件，不并入正文）：原件照落盘，正文保持网页抽取结果。

    与另两档的本质差别：**连解析都不做**（不要文本就不抽，OCR 那几十秒不该花），
    以及因此暴露的 `_emit` 去重塌陷（正文原样保留 → 不能只按正文哈希去重）。
    """

    FILE_ONLY = {"selector": "", "content_selector": ".content", "pagination": "",
                 "attachment_selector": "div.content a", "attachment_mode": "file_only"}

    def _run(self, source, fetcher, raw_root, **kw):
        kw.setdefault("attach_root", Path(raw_root) / "attach")
        return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=raw_root,
                                     tenant_id="default", **kw))

    def test_original_persists_and_text_is_not_merged(self, tmp_path):
        """核心口径：原件落盘 + 正文**不含**附件文本（且仍是网页原文）。"""
        pdf = _pdf_bytes(ATTACH_PDF_TEXT)
        f = AttachmentFetcher({"https://example.com/page": (200, ATTACH_DETAIL)},
                              blobs={ATTACH_PDF_URL: (200, pdf)})
        items = self._run(_attach_src(parse=self.FILE_ONLY), f, tmp_path)
        assert f.byte_calls == [ATTACH_PDF_URL]              # 原件照下
        assert len(items) == 1
        ref = items[0]["_attach"][0]
        assert ((tmp_path / "attach") / ref["path"]).read_bytes() == pdf   # 且真落了盘
        c = items[0]["content"]
        assert ATTACH_PDF_TEXT not in c                      # **没并入正文**
        assert "关于印发甲的通知.pdf" in c                     # 正文 = HTML 抽取结果原样

    def test_skips_parsing_entirely(self, tmp_path, monkeypatch):
        """不解析：`parse_attachment_text` 一次都不调 —— 这一档用户明确不要文本，解析是纯开销
        （开 OCR 的站点单份可到 45 秒）。若退化成「解析完再丢掉」，本条立刻红。"""
        import octoever.crawl.engine as _eng
        calls: list[str] = []
        monkeypatch.setattr(_eng, "parse_attachment_text",
                            lambda name, raw, *, ocr=False: (calls.append(name), "")[1])
        f = AttachmentFetcher({"https://example.com/page": (200, ATTACH_DETAIL)},
                              blobs={ATTACH_PDF_URL: (200, _pdf_bytes(ATTACH_PDF_TEXT))})
        items = self._run(_attach_src(parse=self.FILE_ONLY), f, tmp_path)
        assert calls == []                                   # 连一次都没调
        assert items[0]["_attach"][0]["path"]                # 原件照样在

    def test_long_html_text_still_downloads(self, tmp_path):
        """正文够长也照下（与 `test_long_html_text_skips_attachment` **正好相反**）——
        本档不是「正文过短的兜底」，而是「正文我不动，附件原件我要」。"""
        f = AttachmentFetcher({"https://example.com/page": (200, ATTACH_LONG_DETAIL)},
                              blobs={ATTACH_PDF_URL: (200, _pdf_bytes(ATTACH_PDF_TEXT))})
        items = self._run(_attach_src(parse=self.FILE_ONLY), f, tmp_path)
        assert f.byte_calls == [ATTACH_PDF_URL]              # fallback 在这里是 [] —— 差别即本档
        assert ATTACH_PDF_TEXT not in items[0]["content"]
        assert items[0]["_attach"][0]["path"]

    def test_empty_html_text_still_emits_row_with_attachment(self, tmp_path):
        """正文抽不出文本时**行仍在**（`_emit` 旧口径 `if not text: return` 会把行连同原件一起丢掉，
        导出里干脆没有「附件文件」列 —— 用户要的文件白下载）。"""
        body = ('<html><head><title>丙通知</title></head><body>'
                f'<div class="content"><a href="{ATTACH_PDF_URL}">附件.pdf</a></div></body></html>')
        f = AttachmentFetcher({"https://example.com/page": (200, body)},
                              blobs={ATTACH_PDF_URL: (200, _pdf_bytes(ATTACH_PDF_TEXT))})
        # 选择器指向一个正文里不存在的容器 → 正文抽不出来
        src = _attach_src(parse={**self.FILE_ONLY, "content_selector": ".nope"})
        items = self._run(src, f, tmp_path)
        assert len(items) == 1                               # 行没被丢掉
        assert not items[0]["content"].strip()
        assert items[0]["_attach"][0]["path"]                # 原件仍随行交付

    def test_two_pages_same_text_keep_both_attachments(self, tmp_path):
        """两页正文**完全相同**时不能按正文去重：否则第二页连同它的原件一起消失。
        政务站 `.content` 常只挂一个文件名占位符 —— 这在 file_only 档是常态，不是边角。"""
        seeds = ["https://example.com/a", "https://example.com/b"]
        pdf_a, pdf_b = _pdf_bytes("First Attachment"), _pdf_bytes("Second Attachment")
        urls = ["https://oss.example.net/a.pdf", "https://oss.example.net/b.pdf"]
        body = ('<html><head><title>同标题</title></head><body><div class="content">'
                '<span>占位</span></div></body></html>')
        pages = {}
        for i, u in enumerate(seeds):
            pages[u] = (200, body.replace("</div></body>",
                                          f'<a href="{urls[i]}">附件.pdf</a></div></body>'))
        f = AttachmentFetcher(pages, blobs={urls[0]: (200, pdf_a), urls[1]: (200, pdf_b)})
        src = _attach_src(seeds=seeds, parse={**self.FILE_ONLY, "content_selector": "div.content"})
        items = self._run(src, f, tmp_path)
        assert len(items) == 2                               # 两行都在
        paths = {it["_attach"][0]["path"] for it in items}
        assert len(paths) == 2                               # 且各自指向自己的原件

    def test_preview_returns_html_text_without_writing(self, tmp_path):
        """预览不落盘（`saved_ref` 恒 None）：本档在预览里表现为「正文没被替换」。"""
        f = AttachmentFetcher({"https://example.com/page": (200, ATTACH_DETAIL)},
                              blobs={ATTACH_PDF_URL: (200, _pdf_bytes(ATTACH_PDF_TEXT))})
        items = self._run(_attach_src(parse=self.FILE_ONLY), f, tmp_path, preview=True)
        assert ATTACH_PDF_TEXT not in items[0]["content"]
        assert "_attach" not in items[0]
        assert not (tmp_path / "attach").exists()


class TestAttachmentScope:
    """附件常挂在**另一个域**（CDN / 对象存储）：授权域规则照常生效 + 专用日志 + 计数。"""

    def _run(self, source, fetcher, raw_root, **kw):
        # 附件原件也落进 tmp_path（否则默认根 = 仓库 data/ 下，用例会污染工作区）
        kw.setdefault("attach_root", Path(raw_root) / "attach")
        return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=raw_root,
                                     tenant_id="default", **kw))

    def test_cross_domain_skipped_with_dedicated_hint(self, tmp_path):
        logs, stats = [], {}
        f = AttachmentFetcher({"https://example.com/page": (200, ATTACH_DETAIL)},
                              blobs={ATTACH_PDF_URL: (200, _pdf_bytes(ATTACH_PDF_TEXT))})
        src = _attach_src(allowed_domains=["example.com"])   # 不含 oss.example.net
        items = self._run(src, f, tmp_path, stats=stats, emit_log=lambda l, m: logs.append((l, m)))
        assert f.byte_calls == []                            # 授权域闸在请求之前
        assert stats["attachments"]["skipped_scope"] == 1
        # 专用文案：泛泛的「不在授权域名内」在详情页刷屏时看不出是附件的问题
        assert any("附加授权域" in m for _, m in logs)
        assert "关于印发甲的通知.pdf" in items[0]["content"]   # 正文回落，整轮不受影响


class TestAttachmentAccounting:
    """附件请求吃限速/预算，但**不算「页」**（试抓面板与进度 UI 吃 `fetched`）。"""

    def _run(self, source, fetcher, raw_root, **kw):
        # 附件原件也落进 tmp_path（否则默认根 = 仓库 data/ 下，用例会污染工作区）
        kw.setdefault("attach_root", Path(raw_root) / "attach")
        return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=raw_root,
                                     tenant_id="default", **kw))

    def test_attachment_not_counted_as_fetched_page(self, tmp_path):
        stats: dict = {}
        f = AttachmentFetcher({"https://example.com/page": (200, ATTACH_DETAIL)},
                              blobs={ATTACH_PDF_URL: (200, _pdf_bytes(ATTACH_PDF_TEXT))})
        items = self._run(_attach_src(), f, tmp_path, stats=stats)
        assert len(items) == 1
        assert stats["fetched"] == 1                          # 只有详情页这 1 页
        assert stats["attachments"]["downloaded"] == 1
        assert stats["attachments"]["parsed"] == 1


class TestAttachmentAntiCrawlExemption:
    """附件 403 不累加 `consecutive_blocks`：附件常在**另一个域**的 CDN 上，
    CDN 的 403 不代表主站在拦我们 —— 照加会让「配了附件后任务天天中断」而主站其实完全正常。"""

    def _run(self, source, fetcher, raw_root, **kw):
        # 附件原件也落进 tmp_path（否则默认根 = 仓库 data/ 下，用例会污染工作区）
        kw.setdefault("attach_root", Path(raw_root) / "attach")
        return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=raw_root,
                                     tenant_id="default", **kw))

    @staticmethod
    def _arm(monkeypatch, threshold=2):
        from octoever.config import settings as _cfg
        monkeypatch.setattr(_cfg, "crawl_anticrawl_enabled", True)
        monkeypatch.setattr(_cfg, "crawl_anticrawl_pause_threshold", threshold)
        monkeypatch.setattr(_cfg, "crawl_anticrawl_backoff_seconds", 0)   # 别让用例真睡

    def test_attachment_403_does_not_trip_anticrawl(self, tmp_path, monkeypatch):
        self._arm(monkeypatch)
        seeds = [f"https://example.com/p{i}" for i in range(3)]
        # 三页正文各异 —— `_emit` 按正文去重，同文案三页只会产出一行（不是本条要测的东西）
        pages = {u: (200, ATTACH_DETAIL.replace("甲通知", f"甲通知{i}").replace("张三", f"张三{i}"))
                 for i, u in enumerate(seeds)}
        f = AttachmentFetcher(pages, blobs={ATTACH_PDF_URL: (403, b"")})
        stats: dict = {}
        items = self._run(_attach_src(seeds=seeds), f, tmp_path, stats=stats)   # 不抛 = 通过
        assert len(items) == 3
        assert stats["attachments"]["failed"] == 3
        assert "anticrawl_blocks" not in stats

    def test_main_page_403_still_trips_anticrawl(self, tmp_path, monkeypatch):
        """反例：豁免**只**作用于 raw=True —— 主站连续 403 仍照常抛（否则这条护栏就被拆了）。"""
        from octoever.crawl.anticrawl import AntiCrawlBlocked
        self._arm(monkeypatch)
        seeds = [f"https://example.com/p{i}" for i in range(3)]
        f = StubFetcher({u: (403, "") for u in seeds})
        with pytest.raises(AntiCrawlBlocked):
            self._run(_attach_src(seeds=seeds), f, tmp_path)


class TestAttachmentDegrade:
    """抓取器不支持附件下载（桩无 `fetch_bytes` / 全局上限 0）→ 只 WARN 降级，不报错。"""

    def _run(self, source, fetcher, raw_root, **kw):
        # 附件原件也落进 tmp_path（否则默认根 = 仓库 data/ 下，用例会污染工作区）
        kw.setdefault("attach_root", Path(raw_root) / "attach")
        return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=raw_root,
                                     tenant_id="default", **kw))

    def test_stub_without_fetch_bytes_warns_and_degrades(self, tmp_path):
        logs: list = []
        f = StubFetcher({"https://example.com/page": (200, ATTACH_DETAIL)})
        items = self._run(_attach_src(), f, tmp_path, emit_log=lambda l, m: logs.append((l, m)))
        assert len(items) == 1
        assert any("不支持附件下载" in m for _, m in logs)
        assert "关于印发甲的通知.pdf" in items[0]["content"]   # 正文回落，整轮照跑

    def test_max_mb_zero_disables_attachment_channel(self, tmp_path, monkeypatch):
        """`crawl_attachment_max_mb = 0` 是合法值「不允许下载附件」（0 家族：不可 `or 20` 吞掉）。"""
        from octoever.config import settings as _cfg
        monkeypatch.setattr(_cfg, "crawl_attachment_max_mb", 0)
        logs: list = []
        f = AttachmentFetcher({"https://example.com/page": (200, ATTACH_DETAIL)},
                              blobs={ATTACH_PDF_URL: (200, _pdf_bytes(ATTACH_PDF_TEXT))})
        self._run(_attach_src(), f, tmp_path, emit_log=lambda l, m: logs.append((l, m)))
        assert f.byte_calls == []
        assert any("附件下载已禁用" in m for _, m in logs)


class TestAttachmentHelpers:
    """纯函数：候选筛选 / 格式判定 / 解析分派 / 文本合成。"""

    def test_candidates_doc_first_then_unknown_skips_web(self):
        body = ('<div class="content">'
                '<a href="/preview.html">在线预览</a>'
                '<a href="/download.php?id=7">下载</a>'
                '<a href="/a.pdf">甲.pdf</a>'
                '<a href="/s.zip">素材</a>'
                '<a href="/list/">更多</a>'
                '<a href="/c.doc">乙.doc</a></div>')
        # 名字恒空串：正文容器里的锚文本常是「下载」那类，当文件名会得到一堆 `下载.pdf`
        # （调用方改按页面标题兜底，见 `_attachment_stem`）
        assert attachment_candidates(body, "div.content a", "https://example.com/x/") == [
            ("https://example.com/a.pdf", ""), ("https://example.com/c.doc", ""),
            ("https://example.com/download.php?id=7", ""),
        ]

    def test_candidates_no_selector_is_empty(self):
        """无选择器且页面里没有内嵌 JS 数组 → 空（存量源零影响）。"""
        assert attachment_candidates(ATTACH_DETAIL, "", "https://example.com/") == []


class TestEmbeddedMedia:
    """内嵌 JS 媒体数组（TRS/汇岚模板）：附件地址只在 <script> 里，DOM 是 document.write 现拼的。"""

    # 辽宁省公安厅 gat.ln.gov.cn 的真实形态（2026-09-14 实测；原始 HTML 里 <a> 数为 0）
    JS_PAGE = (
        '<html><body><div class="news-attachment"><ul id="attachList"></ul></div>'
        '<script type="text/javascript">'
        'var attachHuilanMediaArray = new Array();'
        "attachHuilanMediaArray.push({'src':'/gat/xx/2024062515061587390.docx',"
        "'title':'辽公通［2020］191号 关于印发…的通知.docx','type':'ATTACHMENT','size':'25KB'});"
        '</script></body></html>'
    )

    def test_extracts_url_and_name(self):
        assert extract_embedded_media(self.JS_PAGE, "https://gat.ln.gov.cn/xx/index.shtml") == [
            ("https://gat.ln.gov.cn/gat/xx/2024062515061587390.docx",
             "辽公通［2020］191号 关于印发…的通知.docx"),
        ]

    def test_double_quotes_and_json_shape(self):
        body = ('<script>var m=[];m.push({"url":"/a/doc.PDF",'
                '"fileName":"甲通知.PDF"});</script>')
        # 后缀大小写不敏感（`_url_ext` 小写化），文件名原样带下来（后缀由 `_attachment_stem` 剥）
        assert extract_embedded_media(body, "https://x.cn/") == [("https://x.cn/a/doc.PDF", "甲通知.PDF")]

    def test_only_document_suffixes_pass_the_second_gate(self):
        """**双闸的闸门就是这一条**：JS 里到处是 `'/static/app.js'` 这类字符串，只按「不是网页
        后缀」放行会把候选队列占满（每个候选 = 一次真实请求 + 一个抓取预算单位）。"""
        body = ("<script>var a={'src':'/static/app.js'};var b={'src':'/css/site.css'};"
                "var c={'src':'/preview.html'};var d={'src':'/doc/x.pdf'};</script>")
        assert extract_embedded_media(body, "https://x.cn/") == [("https://x.cn/doc/x.pdf", "")]

    def test_value_key_must_look_like_an_address(self):
        """键名不像地址的（`text`/`label`）不当候选 —— 否则 JS 里任何一句带文档后缀的文案都会入选。"""
        body = "<script>var a={'text':'见 /files/x.pdf 附件'};</script>"
        assert extract_embedded_media(body, "https://x.cn/") == []

    def test_no_script_or_no_object_is_silent(self):
        for body in ("", "<html><body>纯 HTML</body></html>",
                     "<script>var s = 'src:/a.pdf';</script>",   # 不是对象字面量
                     "<script>document.write('<a href=\"/a.pdf\">x</a>')</script>"):
            assert extract_embedded_media(body, "https://x.cn/") == []

    def test_duplicates_collapse_and_order_is_kept(self):
        body = ("<script>var m=[];m.push({'src':'/b.pdf'});m.push({'src':'/a.pdf'});"
                "m.push({'src':'/b.pdf','title':'乙'});</script>")
        # 保序 + 首次出现的名字胜出（第二次那条同 URL 直接丢）
        assert extract_embedded_media(body, "https://x.cn/") == [("https://x.cn/b.pdf", ""),
                                                                 ("https://x.cn/a.pdf", "")]

    def test_selector_and_js_array_merge_without_double_download(self):
        """两条来源**并列**：选择器命中了也不代表页面上没有 JS 拼出来的那一份；同 URL 只留一条。"""
        body = ('<div class="content"><a href="/a.pdf">甲.pdf</a></div>'
                "<script>var m=[];m.push({'src':'/a.pdf','title':'甲通知.pdf'});"
                "m.push({'src':'/b.docx','title':'乙通知.docx'});</script>")
        # 选择器那条名字留空 → 排在文档桶里靠前（先出现），JS 那条同 URL 被去重丢掉
        assert attachment_candidates(body, "div.content a", "https://x.cn/") == [
            ("https://x.cn/a.pdf", ""), ("https://x.cn/b.docx", "乙通知.docx"),
        ]

    def test_ext_effective_prefers_known_suffix_then_magic(self):
        assert attachment_ext_effective("https://x/a.pdf", b"junk") == "pdf"   # 已知后缀直接采信
        assert attachment_ext_effective("https://x/download?id=7", b"%PDF-1.7") == "pdf"
        assert attachment_ext_effective("https://x/download?id=7", b"PK\x03\x04zz") == "zip"
        assert attachment_ext_effective("https://x/download?id=7", b"\xd0\xcf\x11\xe0zz") == "ole"
        # 既无文档后缀又无已知魔数 → 认不出（调用方按「不支持的附件类型」跳过，
        # **不**去 `raw.decode("utf-8")` 解出乱码当正文）
        assert attachment_ext_effective("https://x/download?id=7", b"plain text") == ""

    def test_parse_pdf_text_layer_by_default_ocr_only_when_asked(self, monkeypatch):
        from octoever.utils import doc_parser
        seen: list[str] = []
        monkeypatch.setattr(doc_parser, "_parse_pdf_text", lambda raw: seen.append("text") or "T")
        monkeypatch.setattr(doc_parser, "_parse_pdf", lambda raw: seen.append("ocr") or "O")
        assert parse_attachment_text("a.pdf", b"%PDF-x") == "T"
        assert parse_attachment_text("a.pdf", b"%PDF-x", ocr=True) == "O"
        assert seen == ["text", "ocr"]

    def test_parse_real_pdf_extracts_text(self):
        """不打桩：真 PDF 走**默认**（文本层）链路，顺带守住 pymupdf 确实抽得出文本。"""
        assert "Attachment Body" in parse_attachment_text("a.pdf", _pdf_bytes(ATTACH_PDF_TEXT))

    def test_parse_unsupported_type_returns_empty(self):
        assert parse_attachment_text("a.png", b"\x89PNG\r\n") == ""
        assert parse_attachment_text("https://x/download?id=7", b"not a document") == ""

    def test_merge_text_modes(self):
        assert attachment_merge_text("正文", "附件正文", "fallback") == "附件正文"
        assert attachment_merge_text("正文", "附件正文", "append") == "正文\n\n附件正文"
        assert attachment_merge_text("", "附件正文", "append") == "附件正文"   # 正文空 → 不留前导空行


def test_normalize_parse_attachment_keys():
    """源级 3 个附件键：选择器字符串、模式枚举、阈值**非负整数**（0 合法）。"""
    p = _normalize_parse({})
    assert p["attachment_selector"] == ""
    assert p["attachment_mode"] == "fallback"
    assert p["attachment_min_chars"] == 200

    assert _normalize_parse({"attachment_selector": " div.content a "})["attachment_selector"] == "div.content a"
    assert _normalize_parse({"attachment_mode": "append"})["attachment_mode"] == "append"
    # 第三档（v0.66 只收原件）必须原样入库 —— 归一白名单漏了它就会被压回 fallback
    assert _normalize_parse({"attachment_mode": "file_only"})["attachment_mode"] == "file_only"
    for junk in ("", "junk", True, False, None, 1):
        assert _normalize_parse({"attachment_mode": junk})["attachment_mode"] == "fallback", junk

    # 0 = 恒用附件（合法）；负数/非法才回落 200 —— 不得写 `x or 200`
    assert _normalize_parse({"attachment_min_chars": 0})["attachment_min_chars"] == 0
    assert _normalize_parse({"attachment_min_chars": "0"})["attachment_min_chars"] == 0
    assert _normalize_parse({"attachment_min_chars": 50})["attachment_min_chars"] == 50
    for junk in (-1, "abc", "", None, True, False):
        assert _normalize_parse({"attachment_min_chars": junk})["attachment_min_chars"] == 200, junk


def test_normalize_site_parse_attachment_is_declarative():
    """台账层：**只有显式值才算声明**（缺键/垃圾值不落键 —— 落键 = 无条件盖掉归属源）。"""
    from octoever.crawl.source_store import _normalize_site_parse
    assert _normalize_site_parse({"attachment_selector": "div.content a",
                                  "attachment_mode": "append",
                                  "attachment_min_chars": 0}) == {
        "attachment_selector": "div.content a", "attachment_mode": "append",
        "attachment_min_chars": 0,
    }
    # 第三档（file_only）同样算「本层声明」：漏在 elif 白名单外会掉进 str() 通吃分支存成字符串，
    # 前端 ATTACHMENT_MODES.includes() 判它「未声明」→ 台账层配了等于白配。
    assert _normalize_site_parse({"attachment_mode": "file_only"}) == {"attachment_mode": "file_only"}
    for junk in ({}, {"attachment_mode": "junk"}, {"attachment_mode": ""},
                 {"attachment_min_chars": "abc"}, {"attachment_min_chars": -1},
                 {"attachment_min_chars": True}, {"attachment_min_chars": ""}):
        assert _normalize_site_parse(junk) == {}, junk
    # 阈值必须是 int 落库 —— 落进 str() 通吃分支会存成字符串 "200"，运行时才炸
    assert _normalize_site_parse({"attachment_min_chars": "200"})["attachment_min_chars"] == 200


def test_normalize_parse_post_request_keys():
    """直连 POST 列表接口的两个键（v0.67）：方法枚举 + **请求体原样字符串**。

    请求体刻意不做任何解析/美化 —— 它是用户从 DevTools 抄来的字面量，改一个字节就可能被服务端
    拒（多余的引号/换行都算）。归一只能判「非空字符串」，**不能用 `str(v or "")`**：那会把 dict
    变成 Python repr（单引号），发出去是非法 JSON。
    """
    p = _normalize_parse({})
    assert p["request_method"] == "GET"
    assert p["request_body"] == ""

    # 只认规范写法的 POST（大小写不敏感）；其余一切（含 get / 垃圾）都落回 GET
    body = '{"pageNo":{n},"pageSize":20}'
    for raw in ("POST", "post", " Post "):
        assert _normalize_parse({"request_method": raw, "request_body": body})["request_method"] == "POST", raw
    for junk in ("GET", "get", "", "junk", None, True, 1, {}):
        assert _normalize_parse({"request_method": junk, "request_body": body})["request_method"] == "GET", junk
    # **半声明折叠成「没声明」**：没有请求体的 POST 打不出接口，落库必须是 GET ——
    # 只落 method 会让引擎判「未声明」而静默发 GET，用户以为配了 POST 却看不出区别。
    for no_body in (None, "", "   ", 0, False, {"pageNo": 1}, ["a"]):
        assert _normalize_parse({"request_method": "POST", "request_body": no_body})["request_method"] == "GET", no_body
    assert _normalize_parse({"request_method": "POST"})["request_method"] == "GET"   # 连键都没有

    assert _normalize_parse({"request_body": body})["request_body"] == body
    for junk in ("", "   ", None, 0, False, {"pageNo": 1}, ["a"]):
        assert _normalize_parse({"request_body": junk})["request_body"] == "", junk
    # 请求体原样落库（**不 trim 内部** —— 缩进/换行是用户的，改了字节就可能被接口拒）
    pretty = '{\n  "pageNo": {n}\n}'
    assert _normalize_parse({"request_body": pretty})["request_body"] == pretty


def test_normalize_site_parse_post_is_declarative():
    """台账层：只有**显式 POST** / **非空字符串体**才算本层声明，否则不落键（不盖归属源）。"""
    from octoever.crawl.source_store import _normalize_site_parse
    assert _normalize_site_parse({"request_method": "post",
                                  "request_body": '{"pageNo":{n}}'}) == {
        "request_method": "POST", "request_body": '{"pageNo":{n}}',
    }
    # `GET` 不算声明 —— 本层写 GET 的语义是「不改变源级」，落键会把源级的 POST 顶掉
    # 半声明（本层只给方法不给体 / 只给体不给方法）同样不落键：它在下层会退化成 GET，
    # 落键却把源级声明过的 POST 顶掉 —— 「配了却不生效」的另一种写法
    for junk in ({}, {"request_method": "GET"}, {"request_method": "junk"},
                 {"request_method": ""}, {"request_body": ""}, {"request_body": None},
                 {"request_body": 5}, {"request_method": "POST"}, {"request_body": '{"a":1}'}):
        assert _normalize_site_parse(junk) == {}, junk


def test_request_keys_never_enter_cross_site_snapshot():
    """请求体可能带 token，**只能**存在于源/站点本地配置，绝不能进跨站装配快照。

    `_RUNTIME_ONLY_PARSE_KEYS` 是这条的闸门：域名规则（= 站点解析默认快照，被**多个**装配源
    共用）剥掉它们；URL 规则是天然单 URL，行为键随 override 下行（三级继承的第三级）。
    """
    from octoever.crawl.source_store import _RUNTIME_ONLY_PARSE_KEYS, _normalize_parse_rules
    assert "request_body" in _RUNTIME_ONLY_PARSE_KEYS
    assert "request_method" in _RUNTIME_ONLY_PARSE_KEYS
    secret = {"request_method": "POST", "request_body": '{"token":"secret"}',
              "content_selector": ".detail"}
    dom = _normalize_parse_rules([{"domains": ["a.example"], "parse": secret}])
    assert "secret" not in json.dumps(dom, ensure_ascii=False)
    assert dom[0]["parse"] == {"content_selector": ".detail"}
    url_rule = _normalize_parse_rules([{"urls": ["https://a.example/api"], "parse": secret}])
    assert url_rule[0]["parse"]["request_body"] == '{"token":"secret"}'


# ─────────────── 自动识别附件（站点级开关）+ 附件原件落盘（v0.64） ───────────────
#
# v0.63 = 「配了 `attachment_selector` 才处理附件」；本组补两个缺口：
#   ① 站点级 `auto_attachment` 开关（默认关）→ 不配选择器也能自动识别；
#   ② 附件**原件**落盘（对所有附件生效，含显式配选择器的源），导出时随表交付。
# 用户已拍板的边界：自动识别**只在正文容器内**找（复用 `content_selector`），
# **没配正文选择器则不生效** —— 不做整页兜底（短页面/错误页里一个文档链接就会误判）。


def _auto_src(**over):
    """河南形态 + 站点级开关：**不配** `attachment_selector`，只开 `auto_attachment`。

    自动识别只认正文容器，故这里保留 `.content`；「没配正文选择器」单独成例。
    """
    over.setdefault("parse", {"selector": "", "content_selector": ".content", "pagination": ""})
    src = _attach_src(**over)
    src["auto_attachment"] = True
    return src


class TestAutoAttachment:
    """站点级开关的识别范围与落盘（正文合成细节已在 v0.63 的 TestAttachmentContent 覆盖）。"""

    def _run(self, source, fetcher, raw_root, **kw):
        # 附件原件也落进 tmp_path（否则默认根 = 仓库 data/ 下，用例会污染工作区）
        kw.setdefault("attach_root", Path(raw_root) / "attach")
        return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=raw_root,
                                     tenant_id="default", **kw))

    def _f(self, page_url="https://example.com/page", body=ATTACH_DETAIL):
        return AttachmentFetcher({page_url: (200, body)},
                                 blobs={ATTACH_PDF_URL: (200, _pdf_bytes(ATTACH_PDF_TEXT))})

    def test_flag_off_without_selector_changes_nothing(self, tmp_path):
        """零影响回归：存量源（无该键 + 选择器空）→ 不下载、attach_root 下无文件。"""
        f = self._f()
        src = _attach_src(parse={"selector": "", "content_selector": ".content", "pagination": ""})
        items = self._run(src, f, tmp_path)
        assert f.byte_calls == []
        assert items[0]["content"].strip()
        assert not (tmp_path / "attach").exists()

    def test_flag_on_without_content_selector_does_nothing(self, tmp_path):
        """**不做整页兜底**（用户明确选择）：开关开着但没正文选择器 → 判定无容器，不生效。"""
        f = self._f()
        src = _auto_src(parse={"selector": "", "content_selector": "", "pagination": ""})
        items = self._run(src, f, tmp_path)
        assert f.byte_calls == []
        assert "关于印发甲的通知.pdf" in items[0]["content"]   # 正文照旧是 HTML 抽取结果
        assert not (tmp_path / "attach").exists()

    def test_flag_on_finds_pdf_inside_content_container(self, tmp_path):
        stats: dict = {}
        f = self._f()
        items = self._run(_auto_src(), f, tmp_path, stats=stats)
        assert f.byte_calls == [ATTACH_PDF_URL]
        assert ATTACH_PDF_TEXT in items[0]["content"]
        assert stats["attachments"]["parsed"] == 1

    def test_flag_on_respects_min_chars(self, tmp_path):
        """自动识别不改阈值语义：正文够长（fallback）→ 仍不下载。"""
        f = self._f(body=ATTACH_LONG_DETAIL)
        items = self._run(_auto_src(), f, tmp_path)
        assert f.byte_calls == []
        assert "附件.pdf" in items[0]["content"]

    def test_explicit_selector_source_also_persists(self, tmp_path):
        """需求②的回归：落盘是**附件特性**的属性，不是「自动识别」的属性 —— 显式配
        `attachment_selector` 的存量源（v0.63 用户）同样落盘。"""
        pdf = _pdf_bytes(ATTACH_PDF_TEXT)
        f = AttachmentFetcher({"https://example.com/page": (200, ATTACH_DETAIL)},
                              blobs={ATTACH_PDF_URL: (200, pdf)})
        items = self._run(_attach_src(), f, tmp_path)     # 开关**没开**
        ref = items[0]["_attach"][0]
        p = (tmp_path / "attach") / ref["path"]
        assert p.read_bytes() == pdf

    def test_original_lands_on_disk_with_hashed_locator(self, tmp_path):
        """落盘布局 `{源id}/{日期}/{sha1[:16]}_{名字}.{ext}`：哈希前缀是**承重设计**
        （列里只有一个字符串，导出得靠它还原对外文件名）。"""
        pdf = _pdf_bytes(ATTACH_PDF_TEXT)
        f = AttachmentFetcher({"https://example.com/page": (200, ATTACH_DETAIL)},
                              blobs={ATTACH_PDF_URL: (200, pdf)})
        items = self._run(_auto_src(), f, tmp_path)
        ref = items[0]["_attach"][0]
        p = (tmp_path / "attach") / ref["path"]

        assert p.read_bytes() == pdf
        assert ref["size"] == len(pdf) and ref["url"] == ATTACH_PDF_URL
        assert ref["name"] == "甲通知.pdf"                  # v0.71：对外名 = 本页标题（非 URL 末段）
        src_id, day, fname = ref["path"].split("/")        # 三段，且都在 attach_root 内
        assert src_id == "cs_enginetest" and len(day) == 10
        assert fname.startswith(f"{ref['sha1']}_") and fname.endswith("_甲通知.pdf")
        assert not list((tmp_path / "attach").rglob("*.tmp"))   # 原子写不留残渣

    def test_same_pdf_across_runs_and_pages_kept_once(self, tmp_path):
        """内容哈希 = 去重键（**与名字无关**）：两页引用同一份 PDF → 当日目录下**只有一个**文件，
        两条 `_attach.path` 相同（字节照抓两次，省的是磁盘不是请求）。

        v0.71 起这条断言的分量比过去重：名字来源由 URL 末段（稳定）换成页面标题（会变），同日两页
        标题各异（甲通知0/甲通知1）时**必须靠内容哈希而非名字**才能认出是同一份 —— 第二轮的标题
        又换成「甲通知x」，故还需要跨轮按 `*_{key}_*` 找回先存的那份。"""
        pdf = _pdf_bytes(ATTACH_PDF_TEXT)
        seeds = ["https://example.com/a", "https://example.com/b"]
        # `_emit` 按**正文**去重：fallback 模式下两页正文都被替换成同一份附件文本 → 只会产出一行，
        # 那不是本条要测的东西。故用 append 模式（正文各异）把两行都留下来。
        src = _attach_src(seeds=seeds, parse={"selector": "", "content_selector": ".content",
                                              "pagination": "", "attachment_selector": "div.content a",
                                              "attachment_mode": "append"})
        pages = {u: (200, ATTACH_DETAIL.replace("甲通知", f"甲通知{i}").replace("张三", f"张三{i}"))
                 for i, u in enumerate(seeds)}
        f = AttachmentFetcher(pages, blobs={ATTACH_PDF_URL: (200, pdf)})
        items = self._run(src, f, tmp_path)
        assert len(items) == 2
        assert len({it["_attach"][0]["path"] for it in items}) == 1   # 两行指向同一份原件
        assert len(list((tmp_path / "attach").rglob("*.pdf"))) == 1

        # 再跑一轮（可能跨到新的一天）→ 仍只有一个文件、定位符不变
        f2 = AttachmentFetcher({seeds[0]: (200, ATTACH_DETAIL.replace("甲通知", "甲通知x"))},
                               blobs={ATTACH_PDF_URL: (200, pdf)})
        items2 = self._run(_attach_src(seeds=seeds[:1], parse={"selector": "", "content_selector": ".content",
                                                               "pagination": "",
                                                               "attachment_selector": "div.content a",
                                                               "attachment_mode": "append"}), f2, tmp_path)
        assert items2[0]["_attach"][0]["path"] == items[0]["_attach"][0]["path"]
        assert len(list((tmp_path / "attach").rglob("*.pdf"))) == 1

    def test_scanned_pdf_persists_original_without_text(self, tmp_path):
        """扫描件（抽不出文字层，河南那 8 份全是这种）：正文回落 HTML 结果，但**原件照样落盘**
        —— 「下载成功即落盘」与「文本能否抽出」解耦，否则这栏开着开关也等于白配。"""
        blob = b"%PDF-1.4\n%not a real pdf body"
        f = AttachmentFetcher({"https://example.com/page": (200, ATTACH_DETAIL)},
                              blobs={ATTACH_PDF_URL: (200, blob)})
        items = self._run(_auto_src(), f, tmp_path)
        assert "关于印发甲的通知.pdf" in items[0]["content"]        # 正文回落，没被替换
        ref = items[0]["_attach"][0]
        assert ((tmp_path / "attach") / ref["path"]).read_bytes() == blob

    def test_preview_merges_text_but_writes_no_file(self, tmp_path):
        """试抓预览不落盘（对齐 `_save_raw` 的早退纪律），但正文照常合成给用户看。"""
        f = self._f()
        items = self._run(_auto_src(), f, tmp_path, preview=True)
        assert ATTACH_PDF_TEXT in items[0]["content"]
        assert not (tmp_path / "attach").exists()

    def test_max_mb_zero_downloads_and_writes_nothing(self, tmp_path, monkeypatch):
        """`crawl_attachment_max_mb = 0` = 合法值「不允许下载附件」（0 家族：不可 `or 20` 吞掉）。"""
        from octoever.config import settings as _cfg
        monkeypatch.setattr(_cfg, "crawl_attachment_max_mb", 0)
        f = self._f()
        self._run(_auto_src(), f, tmp_path)
        assert f.byte_calls == []
        assert not (tmp_path / "attach").exists()


# ═════════════════════ 详情页**自身**就是文档（v0.69）═════════════════════
# 与上面两节的区别是**方向**：v0.63/v0.66 解决「HTML 详情页里挂着一个 PDF 链接」，
# 本节解决「详情页 URL 自己就是那份 PDF」—— 一个可解析的 HTML 都不存在。
#
# 改之前的行为（实测链路）：PDF 字节被整份下载 → `decode_html` 解成乱码 str → `extract_text`
# 找不到容器返回 "" → `attachment_candidates` 在乱码里抽不到链接 → `_emit` 因「无正文且无原件」
# 整行丢弃。乱码还会进原始 HTML 归档。全部选择器配法都救不了。

DOC_PDF_URL = "https://example.com/files/notice.pdf"
DOC_PDF_TEXT = "Document Page Body Marker"
# 真 fetcher 对 PDF 字节解码后的产物形态（非 ASCII 字节按 latin-1 落成各种怪字符）。
# 用它当桩的**文本路径**返回值：万一这条路径的产物漏进产物里，断言会当场抓到。
DOC_MOJIBAKE = "%PDF-1.7\n\x93\xe2\xb5\xc4\xc2\xd2\xc2\xeb\xc4\xda\xc8\xdd"


def _doc_src(**over):
    """详情页**自身**是 PDF 的源：`single_page` 的种子就是一个 `.pdf` 地址。

    刻意**不配** `attachment_selector` 也不配 `content_selector` —— 这一档不靠任何选择器，
    只认 URL 后缀；配上反而会让人误以为起作用的是选择器。
    """
    kw = dict(
        type="single_page",
        seeds=[DOC_PDF_URL],
        respect_robots=False,
        parse={"selector": "", "content_selector": "", "pagination": ""},
    )
    kw.update(over)
    return _approved_source(**kw)


def _doc_fetcher(seeds, blobs=None, cls=None):
    """文档页形态的桩：**文本路径**恒返回乱码，raw 路径返回真字节。

    于是 `fetcher.calls`（文本路径）为空本身就是「压根没解码」的证据 —— 比断言产物里没有
    乱码更强：产物可以是空的，而解码照样发生过。
    """
    mapping = {u: (200, DOC_MOJIBAKE) for u in seeds}
    return (cls or AttachmentFetcher)(mapping, blobs=blobs or {})


class TestDocumentDetailPage:
    """详情页 URL 自身是文档 → 不解码、不抽正文、原件落盘、正文留空。"""

    def _run(self, source, fetcher, raw_root, **kw):
        kw.setdefault("attach_root", Path(raw_root) / "attach")
        return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=raw_root,
                                     tenant_id="default", **kw))

    def test_never_decoded_and_saved_as_original(self, tmp_path):
        """主用例：文本路径**一次都没走**，原件按字节落盘，正文列为空，标题回落文件名。"""
        pdf = _pdf_bytes(DOC_PDF_TEXT)
        f = _doc_fetcher([DOC_PDF_URL], blobs={DOC_PDF_URL: (200, pdf)})
        src = _doc_src(auto_attachment=True)
        items = self._run(src, f, tmp_path)

        assert f.calls == []                       # ← 没走文本路径 = 没解码（本改动的核心）
        assert f.byte_calls == [DOC_PDF_URL]       # 走的是原始字节通道
        assert len(items) == 1
        it = items[0]
        assert it["content"] == ""                 # 正文**刻意留空**（用户已定）
        assert it["_title"] == "notice"            # 没有 DOM → URL 末段文件名去后缀
        assert it["_doc_page"] is True
        ref = it["_attach"][0]
        assert ref["name"] == "notice.pdf" and ref["size"] == len(pdf)
        assert ((tmp_path / "attach") / ref["path"]).read_bytes() == pdf

    def test_list_anchor_text_names_the_document(self, tmp_path):
        """列表页锚文本 → 文档页标题**与原件名**（v0.71，本改动最有用的一条）。

        没有列表页时只剩 URL 末段 `notice` 可当名字；有了锚文本，「关于印发甲的通知」才认得出来。
        顺带盯住 `_list_extract` 带出锚文本这条线 —— 它一旦退回 `extract_links`（只回 URL），
        这里的名字会静默变回 `notice.pdf`（没有报错、没有日志）。
        """
        list_html = ('<html><body><ul>'
                     f'<li class="item"><a href="/files/notice.pdf">关于印发甲的通知</a></li>'
                     '</ul></body></html>')
        pdf = _pdf_bytes(DOC_PDF_TEXT)
        f = AttachmentFetcher({"https://example.com/list": (200, list_html)},
                             blobs={DOC_PDF_URL: (200, pdf)})
        src = _approved_source(type="list_page", seeds=["https://example.com/list"],
                               respect_robots=False, auto_attachment=True,
                               parse={"selector": "li.item a", "content_selector": "", "pagination": ""})
        items = self._run(src, f, tmp_path)

        assert f.calls == ["https://example.com/list"]   # 文档页仍**没走文本路径**（不解码）
        assert f.byte_calls == [DOC_PDF_URL]
        assert len(items) == 1
        assert items[0]["_title"] == "关于印发甲的通知"
        assert items[0]["_attach"][0]["name"] == "关于印发甲的通知.pdf"
        assert items[0]["content"] == ""                 # 正文仍留空（v0.69 语义不变）

    def test_no_mojibake_in_raw_archive(self, tmp_path):
        """乱码既不进产物，也不进原始 HTML 归档（PDF 存成 .html 没有回放价值）。"""
        pdf = _pdf_bytes(DOC_PDF_TEXT)
        f = _doc_fetcher([DOC_PDF_URL], blobs={DOC_PDF_URL: (200, pdf)})
        items = self._run(_doc_src(auto_attachment=True), f, tmp_path)
        assert DOC_MOJIBAKE not in items[0]["content"]
        assert not list(Path(tmp_path).rglob("*.html"))     # `_save_raw` 整条跳过

    def test_flag_off_downloads_nothing_and_emits_no_row(self, tmp_path):
        """「自动识别附件」关着 → 不下载、不出行；但仍照常按页抓（抓取计数不受影响）。"""
        f = _doc_fetcher([DOC_PDF_URL])
        stats: dict = {}
        items = self._run(_doc_src(), f, tmp_path, stats=stats)   # 没开 auto_attachment
        assert f.byte_calls == []
        assert items == []                          # 无正文且无原件 → _emit 丢弃
        assert f.calls == [DOC_PDF_URL]             # 页照抓（否则 fetched 口径要变）
        assert stats["fetched"] == 1
        assert not (tmp_path / "attach").exists()

    def test_attachment_column_lands_in_persisted_row(self, tmp_path):
        """`_attach` → 落库行「附件文件」列（导出侧唯一的定位符来源）。"""
        from octoever.crawl.export import ATTACH_COL
        from octoever.crawl.persist import _build_rows
        pdf = _pdf_bytes(DOC_PDF_TEXT)
        f = _doc_fetcher([DOC_PDF_URL], blobs={DOC_PDF_URL: (200, pdf)})
        items = self._run(_doc_src(auto_attachment=True), f, tmp_path)
        row = _build_rows(items, task_id="t1")[0]
        assert row[ATTACH_COL] == items[0]["_attach"][0]["path"]
        assert row["content"] == ""
        assert "_doc_page" not in row               # `_` 前缀内部键不进落库行

    def test_oversize_document_skips_page_without_ending_stage(self, tmp_path):
        """一份超限的 PDF **不能**把后面几百页一起带走（HTML 页维持终止语义，那条路径没有这种风险）。"""
        from octoever.crawl.fetcher import AttachmentTooLarge

        class TooLargeFetcher(AttachmentFetcher):
            async def fetch_bytes(self, url, *, max_bytes=None):
                self.byte_calls.append(url)
                if url.endswith("big.pdf"):
                    raise AttachmentTooLarge("40MB > 上限 20MB")
                return self.blobs.get(url, (404, b""))

        big = "https://example.com/files/big.pdf"
        seeds = [big, DOC_PDF_URL]
        pdf = _pdf_bytes(DOC_PDF_TEXT)
        f = TooLargeFetcher({u: (200, DOC_MOJIBAKE) for u in seeds},
                            blobs={DOC_PDF_URL: (200, pdf)})
        items = self._run(_doc_src(seeds=seeds, auto_attachment=True), f, tmp_path)
        assert [it["_url"] for it in items] == [DOC_PDF_URL]   # 后一页照抓照出
        assert f.byte_calls == [big, DOC_PDF_URL]

    def test_content_off_still_collects_the_original(self, tmp_path):
        """正文关（v0.70 解绑后）：原件**照收**、正文仍留空，出行。

        解绑前这里断言的是「一个字节都没下」——那条是从「正文关 = 不要正文」**推**出来的，
        不是契约原文（契约只讲「每页仍产出一行、正文留空」）。可它跟「取材」档的文案
        「只下载原件，不并入正文」正面冲突：两个方向相反的操作通向同一结果。
        """
        pdf = _pdf_bytes(DOC_PDF_TEXT)
        f = _doc_fetcher([DOC_PDF_URL], blobs={DOC_PDF_URL: (200, pdf)})
        src = _doc_src(auto_attachment=True,
                       parse={"selector": "", "content_selector": "", "pagination": "",
                              "include_content": False})
        items = self._run(src, f, tmp_path)
        assert f.byte_calls == [DOC_PDF_URL]        # 原件照下
        assert f.calls == []                        # 但仍然不解码（本形态的核心不变）
        assert len(items) == 1
        assert items[0]["content"] == ""            # 正文仍留空（契约不变）
        ref = items[0]["_attach"][0]
        assert ((tmp_path / "attach") / ref["path"]).read_bytes() == pdf

    def test_max_mb_zero_downloads_nothing(self, tmp_path, monkeypatch):
        """`crawl_attachment_max_mb = 0` = 「不允许下载附件」（0 家族：不得 `or 20` 吞掉）。"""
        from octoever.config import settings as _cfg
        monkeypatch.setattr(_cfg, "crawl_attachment_max_mb", 0)
        f = _doc_fetcher([DOC_PDF_URL])
        items = self._run(_doc_src(auto_attachment=True), f, tmp_path)
        assert f.byte_calls == []
        assert items == []
        assert not (tmp_path / "attach").exists()

    def test_preview_writes_no_file_but_still_reports_the_row(self, tmp_path):
        """预览不落盘（同 `_save_raw` 的早退纪律），但**行照出** —— 不出的话试抓面板显示 0 条，
        用户会以为这一档配坏了。区别只在于没有原件引用。"""
        pdf = _pdf_bytes(DOC_PDF_TEXT)
        f = _doc_fetcher([DOC_PDF_URL], blobs={DOC_PDF_URL: (200, pdf)})
        items = self._run(_doc_src(auto_attachment=True), f, tmp_path, preview=True)
        assert f.byte_calls == [DOC_PDF_URL]
        assert len(items) == 1
        assert items[0]["content"] == "" and "_attach" not in items[0]
        assert items[0]["_title"] == "notice"
        assert not (tmp_path / "attach").exists()

    def test_html_detail_page_with_pdf_link_is_untouched(self, tmp_path):
        """回归护栏：**页面里挂着 PDF 链接**的老路径（v0.63）一行都不能变。

        与本节只差一个 `.content` 包裹 —— 详情页是 HTML，附件在页面**里**。
        """
        f = AttachmentFetcher({"https://example.com/page": (200, ATTACH_DETAIL)},
                              blobs={ATTACH_PDF_URL: (200, _pdf_bytes(ATTACH_PDF_TEXT))})
        items = self._run(_auto_src(), f, tmp_path)
        assert f.calls == ["https://example.com/page"]   # 走的仍是文本路径
        assert f.byte_calls == [ATTACH_PDF_URL]
        assert ATTACH_PDF_TEXT in items[0]["content"]
        assert "_doc_page" not in items[0]


class TestDocumentBackstop:
    """v0.84 魔数兜底：URL 半点线索都没有（`/detail?id=7`）但抓回来的是文档。

    没有这道兜底，这页会被当成 HTML —— 整份 PDF 的乱码当正文落库，快照负载因此爆掉
    （run 210：144 行 × 20~29 万字 = 148MB，撞穿 MySQL `max_allowed_packet`，快照静默写失败）。

    ⚠️ 兜底发生在**解码之后**，原始字节已随解码丢弃 → **这一支不下载原件**（哪怕开了
    `auto_attachment`）。要拿到原件得再发一次请求，那是另一笔预算，本次刻意不做。
    """

    BACKSTOP_URL = "https://example.com/detail?id=7"   # 无任何后缀/查询串线索

    def _run(self, source, fetcher, raw_root, **kw):
        kw.setdefault("attach_root", Path(raw_root) / "attach")
        return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=raw_root,
                                     tenant_id="default", **kw))

    def test_pdf_body_is_not_persisted_as_mojibake(self, tmp_path):
        f = _doc_fetcher([self.BACKSTOP_URL])
        stats: dict = {}
        items = self._run(_doc_src(seeds=[self.BACKSTOP_URL]), f, tmp_path, stats=stats)
        assert f.calls == [self.BACKSTOP_URL]     # 文本路径**确实走了**（URL 判不出来，只能解码后看）
        assert f.byte_calls == []
        assert items == []                        # 关键：不是一行 148 万字乱码，而是 0 行
        assert stats["fetched"] == 1              # 页照抓（抓取计数口径不受影响）
        assert not list(Path(tmp_path).rglob("*.html"))   # 乱码也不进原始 HTML 归档

    def test_backstop_does_not_silently_download(self, tmp_path):
        """开了「自动识别附件」也一样不下 —— 字节已在解码时丢掉，这里没有原件可落。"""
        f = _doc_fetcher([self.BACKSTOP_URL])
        items = self._run(_doc_src(seeds=[self.BACKSTOP_URL], auto_attachment=True), f, tmp_path)
        assert f.byte_calls == []
        assert items == []
        assert not (tmp_path / "attach").exists()

    def test_real_html_page_is_not_sniffed(self, tmp_path):
        """反向护栏：正常 HTML 详情页一个字节都不许被误判（body 以 `<` 开头，魔数不命中）。"""
        f = AttachmentFetcher({"https://example.com/page": (200, ATTACH_DETAIL)})
        items = self._run(_doc_src(seeds=["https://example.com/page"],
                                   parse={"selector": "", "content_selector": ".content",
                                          "pagination": ""}), f, tmp_path)
        assert len(items) == 1
        assert "关于印发甲的通知.pdf" in items[0]["content"]
        assert "_doc_page" not in items[0]


class TestDocumentUrlHelpers:
    """两个纯函数的边界（判据只看 URL，误判会把正常 HTML 页当文档吞掉）。"""

    def test_detects_document_suffixes(self):
        from octoever.crawl.engine import _is_document_url
        for u in ("https://a.cn/x.pdf", "https://a.cn/x.PDF", "https://a.cn/x.docx",
                  "https://a.cn/x.pdf?ver=2", "https://a.cn/x.pdf#p1"):
            assert _is_document_url(u), u

    def test_html_and_extensionless_are_not_documents(self):
        from octoever.crawl.engine import _is_document_url
        for u in ("https://a.cn/x.html", "https://a.cn/x.shtml", "https://a.cn/detail?id=1",
                  "https://a.cn/x.zip", "https://a.cn/x.jpg", "https://a.cn/list/",
                  "https://a.cn/a.b/x"):
            assert not _is_document_url(u), u

    def test_detects_document_in_query_string(self):
        """v0.84：路径末段是无后缀的动作名、真名在查询串里（上海市公安 `/gwk/resource/file`）。

        `_url_ext` 先剥 `?` 再取末段 → 得到 `file`（无后缀）→ v0.69 只看路径那一版判不出来，
        整份 PDF 被 `decode_html` 解成乱码当正文落库（run 210 的 148MB 快照事故）。
        """
        from octoever.crawl.engine import _is_document_url
        for u in (
            "https://www.shanghai.gov.cn/gwk/resource/file"
            "?pathname=2/0001/70/7065.pdf&filename=%E9%80%9A%E7%9F%A5.pdf",
            "https://a.cn/download?file=x.pdf",           # 参数名不限，值说了算
            "https://a.cn/g?p=dir/sub/x.DOCX",            # 值是路径 + 大小写
            "https://a.cn/g?a=1&b=notice.xlsx",           # 多参数里任意一个命中即可
        ):
            assert _is_document_url(u), u

    def test_query_string_does_not_override_a_page_suffix(self):
        """路径末段**明写**网页/脚本后缀（在 `_ATTACHMENT_SKIP_EXTS` 里）→ 查询串说什么都不算文档。

        挡的是「在线预览壳页」那一半误报（`view.php?file=x.pdf` 返回的是 HTML）。
        """
        from octoever.crawl.engine import _is_document_url
        for u in ("https://a.cn/view.php?file=x.pdf", "https://a.cn/p.aspx?doc=通知.docx",
                  "https://a.cn/read.html?f=a.xlsx"):
            assert not _is_document_url(u), u

    def test_query_string_without_doc_value_is_not_a_document(self):
        from octoever.crawl.engine import _is_document_url
        for u in ("https://a.cn/file?id=123", "https://a.cn/file?pathname=2/0001/x",
                  "https://a.cn/file?d=x.zip", "https://a.cn/file?name=notice"):
            assert not _is_document_url(u), u

    def test_decoded_body_backstop(self):
        """兜底判据：URL 毫无线索时，靠解码后头几个字节定夺（ASCII 魔数在任何解码档下都还原）。"""
        from octoever.crawl.engine import _decoded_looks_like_document
        assert _decoded_looks_like_document("%PDF-1.7\n\x93\xe2\xb5")     # 真 PDF 经 latin-1 的形态
        assert _decoded_looks_like_document("PK\x03\x04\x14\x00\x06\x00")
        assert not _decoded_looks_like_document("<html><body>正文</body></html>")
        # fail-open：认不出/取不到 → 当 HTML（这条路径的默认行为，猜错没有代价）
        assert not _decoded_looks_like_document("")
        assert not _decoded_looks_like_document(None)
        assert not _decoded_looks_like_document(b"%PDF-1.7")              # bytes = 已走 raw 通道，无需兜底
        assert not _decoded_looks_like_document("\xd0\xcf\x11\xe0\xa1\xb1")   # OLE 非 ASCII → 不认

    def test_title_from_url(self):
        from octoever.crawl.engine import _doc_title_from_url
        assert _doc_title_from_url("https://a.cn/files/notice.pdf") == "notice"
        assert _doc_title_from_url("https://a.cn/files/%E9%80%9A%E7%9F%A5.pdf") == "通知"
        assert _doc_title_from_url("https://a.cn/files/notice.pdf?v=2#x") == "notice"
        assert _doc_title_from_url("https://a.cn/files/noext") == "noext"


class TestAttachCleanup:
    """附件原件只吃 TTL、不随删任务级联（与原始 HTML 同口径）—— 附件跨 run/跨源共享。"""

    def test_retention_zero_is_noop(self, tmp_path):
        """`0` = 关闭清理，是**合法值**（不得写 `or 7`：那会把它变成「7 天后删」）。"""
        from octoever.crawl.engine import cleanup_expired_attach
        old = tmp_path / "2020-01-01"
        old.mkdir()
        (old / "x.pdf").write_bytes(b"%PDF-1.4")
        assert asyncio.run(cleanup_expired_attach(tmp_path, retention_days=0)) == 0
        assert old.exists()

    def test_expired_day_dirs_removed_fresh_kept(self, tmp_path):
        """判据是**目录 mtime**（不是目录名）—— 目录名只是「哪一天写的」，跨时区/改名都不可信。"""
        from octoever.crawl.engine import cleanup_expired_attach
        old, fresh = tmp_path / "2020-01-01", tmp_path / "2099-01-01"
        for d in (old, fresh):
            d.mkdir()
            (d / "x.pdf").write_bytes(b"%PDF-1.4")
        stale = time.time() - 30 * 86400
        import os
        os.utime(old, (stale, stale))
        assert asyncio.run(cleanup_expired_attach(tmp_path, retention_days=7)) == 1
        assert not old.exists() and fresh.exists()

    def test_missing_root_is_noop(self, tmp_path):
        from octoever.crawl.engine import cleanup_expired_attach
        assert asyncio.run(cleanup_expired_attach(tmp_path / "nope", retention_days=7)) == 0

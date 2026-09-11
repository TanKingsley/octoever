"""爬取引擎测试 —— robots/parser/fetcher/engine/_read_source 接线。"""

import asyncio
import json
import time
import urllib.parse

import pytest

from octoever.crawl.engine import (
    _is_paramjson_pagination,
    _paramjson_page_url,
    _resolve_parse_for,
    _rules_of,
    cleanup_expired_raw,
    resolve_list_pages,
    run_crawl,
)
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
        """列表页条目抽取抛错 → 记失败样本 + 本页跳过，详情阶段照常跑其它页。"""
        import octoever.crawl.engine as _eng
        monkeypatch.setattr(_eng, "extract_links",
                            self._boom_on("BOOM-LIST", extract_links))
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
        assert not any("pn=4" in c for c in f.calls)

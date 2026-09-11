"""XPath 解析器测试 —— extract_links / extract_text 自动识别 XPath 选择器（PRD 1.1）。"""

import json

from octoever.crawl.parser import (
    extract_field,
    extract_links,
    extract_links_from_json_html,
    extract_text,
    extract_title,
    extract_title_ex,
    extract_urls_from_json,
)

LIST_HTML = ('<html><body>'
             '<ul><li class="item"><a href="/a">甲</a></li>'
             '<li class="item"><a href="/b">乙</a></li></ul>'
             '</body></html>')

DETAIL_HTML = ('<html><body><article class="main"><h1>标题</h1>'
               '<p>正文一。</p></article></body></html>')


class TestExtractLinksXPath:
    def test_xpath_contains_class(self):
        """XPath //li[contains(@class,'item')]/a 与 CSS li.item a 等价。"""
        urls = extract_links(LIST_HTML, "//li[contains(@class,'item')]/a", "https://example.com/list")
        assert urls == ["https://example.com/a", "https://example.com/b"]

    def test_xpath_prefix_explicit(self):
        """xpath: 前缀显式声明 XPath（同效）。"""
        urls = extract_links(LIST_HTML, "xpath://li[contains(@class,'item')]/a", "https://example.com/list")
        assert urls == ["https://example.com/a", "https://example.com/b"]

    def test_xpath_descendant_relative(self):
        """./ 相对 XPath 也识别（在根上下文等价 //）。"""
        urls = extract_links(LIST_HTML, "//ul//a", "https://example.com/list")
        assert urls == ["https://example.com/a", "https://example.com/b"]

    def test_css_unchanged(self):
        """CSS 选择器行为不回退。"""
        urls = extract_links(LIST_HTML, "li.item a", "https://example.com/list")
        assert urls == ["https://example.com/a", "https://example.com/b"]

    def test_xpath_empty_no_links(self):
        """XPath 无命中 → []。"""
        urls = extract_links(LIST_HTML, "//a[contains(@class,'missing')]", "https://example.com/list")
        assert urls == []

    def test_xpath_attr_only_nodes_skipped(self):
        """XPath 返回属性节点（//@href）时安全跳过，不抛错。"""
        urls = extract_links(LIST_HTML, "//@href", "https://example.com/list")
        assert urls == []

    def test_container_selector_expands_descendant_anchors(self):
        """命中「条目容器」（li，自身无 href）→ 取容器内全部详情锚点，容器选择器不再莫名抽 0。"""
        urls = extract_links(LIST_HTML, "ul li", "https://example.com/list")
        assert urls == ["https://example.com/a", "https://example.com/b"]

    def test_container_selector_no_anchor_yields_empty(self):
        urls = extract_links('<html><body><div class="news"><p>无链接</p></div></body></html>',
                             "div.news", "https://example.com/list")
        assert urls == []

    def test_anchor_selector_unchanged(self):
        """命中即锚点元素：只取自身 href（行为与容器展开一致、不回退）。"""
        urls = extract_links(LIST_HTML, "li.item a", "https://example.com/list")
        assert urls == ["https://example.com/a", "https://example.com/b"]


class TestExtractTextXPath:
    def test_xpath_content_selector(self):
        text = extract_text(DETAIL_HTML, content_selector="//article[contains(@class,'main')]")
        assert "标题" in text and "正文一" in text

    def test_css_content_selector_still_works(self):
        text = extract_text(DETAIL_HTML, content_selector="article.main")
        assert "标题" in text and "正文一" in text

    def test_xpath_prefix_explicit_text(self):
        text = extract_text(DETAIL_HTML, content_selector="xpath://article")
        assert "正文一" in text


class TestExtractUrlsFromJson:
    """JSON 列表源抽详情 URL（list_page 列表接口模式）。"""

    def test_wrapped_path_extracts(self):
        body = '{"result":{"data":[{"title":"甲","url":"https://example.com/a"},{"title":"乙","url":"https://example.com/b"}]}}'
        urls = extract_urls_from_json(body, data_path="result.data")
        assert urls == ["https://example.com/a", "https://example.com/b"]

    def test_dollar_prefixed_path(self):
        body = '{"result":{"data":[{"url":"/a"},{"url":"/b"}]}}'
        urls = extract_urls_from_json(body, data_path="$.result.data", base_url="https://example.com/list")
        assert urls == ["https://example.com/a", "https://example.com/b"]

    def test_root_array_no_path(self):
        urls = extract_urls_from_json('[{"url":"https://example.com/a"},{"url":"https://example.com/b"}]')
        assert urls == ["https://example.com/a", "https://example.com/b"]

    def test_string_array(self):
        urls = extract_urls_from_json('["https://example.com/a", "https://example.com/b"]')
        assert urls == ["https://example.com/a", "https://example.com/b"]

    def test_url_field_custom_and_href_fallback(self):
        body = '{"list":[{"link":"https://example.com/a"},{"href":"https://example.com/b"}]}'
        urls = extract_urls_from_json(body, data_path="list", url_field="link")
        assert urls == ["https://example.com/a", "https://example.com/b"]  # 缺 link 的条目兜底 href

    def test_invalid_json_returns_empty(self):
        assert extract_urls_from_json("<html>not json</html>", data_path="result.data") == []
        assert extract_urls_from_json("", data_path="result.data") == []

    def test_path_not_array_or_empty(self):
        body = '{"result":{"data":[]}}'
        assert extract_urls_from_json(body, data_path="result.data") == []
        assert extract_urls_from_json(body, data_path="result.missing") == []

    def test_dedup_and_fragment_strip(self):
        body = ('{"result":{"data":[{"url":"https://example.com/a"},'
                '{"url":"https://example.com/a"},{"url":"https://example.com/b#frag"}]}}')
        urls = extract_urls_from_json(body, data_path="result.data")
        assert urls == ["https://example.com/a", "https://example.com/b"]


class TestExtractLinksFromJsonHtml:
    """JSON 壳裹 HTML 列表源（异步 CMS）：data_path 落点是 HTML 字符串 → 条目选择器二次抽链。

    与 extract_urls_from_json（要求落点是条目数组）并列，是 JSON 列表源的第二种形态。
    """

    # 政府 CMS unit 接口典型结构：{code, data:{html: "<style>…<ul><li class=cf><a class=fl href=…>"}}
    FRAGMENT = ('<style>.cf{}</style><div class="page-content">'
                '<ul><li class="cf"><a class="fl" href="/col/1/art1.html">标题一</a></li>'
                '<li class="cf"><a class="fl" href="/col/1/art2.html">标题二</a></li></ul></div>')
    UNIT = ("https://gov.example/api-gateway/jpaas-publish-server/front/page/build/unit?webId=1&pageNo=1")

    @staticmethod
    def _unit(html: str) -> str:
        """把 HTML 片段包成 CMS 单元接口 JSON 响应体。"""
        return json.dumps({"code": "200", "data": {"html": html, "total": 3}}, ensure_ascii=False)

    def test_extracts_links_from_html_field(self):
        body = self._unit(self.FRAGMENT)
        urls = extract_links_from_json_html(body, data_path="data.html",
                                            selector=".page-content li a.fl", base_url=self.UNIT)
        # 锚为站内相对路径 → 按接口 URL 拼接成完整绝对 URL
        assert urls == ["https://gov.example/col/1/art1.html", "https://gov.example/col/1/art2.html"]

    def test_dollar_prefixed_path(self):
        body = self._unit(self.FRAGMENT)
        urls = extract_links_from_json_html(body, data_path="$.data.html",
                                            selector="li a", base_url="https://gov.example/")
        assert urls == ["https://gov.example/col/1/art1.html", "https://gov.example/col/1/art2.html"]

    def test_xpath_selector(self):
        body = self._unit(self.FRAGMENT)
        urls = extract_links_from_json_html(body, data_path="data.html",
                                            selector="//a[contains(@class,'fl')]", base_url=self.UNIT)
        assert urls == ["https://gov.example/col/1/art1.html", "https://gov.example/col/1/art2.html"]

    def test_dedup_and_fragment_strip(self):
        html = self.FRAGMENT + '<a class="fl" href="/col/1/art1.html#frag">重复</a>'
        urls = extract_links_from_json_html(self._unit(html), data_path="data.html",
                                            selector="a.fl", base_url="https://gov.example/")
        assert urls == ["https://gov.example/col/1/art1.html", "https://gov.example/col/1/art2.html"]

    def test_absolute_links_passthrough(self):
        html = '<a class="fl" href="https://other.example/x.html">外链</a>'
        urls = extract_links_from_json_html(self._unit(html), data_path="data.html",
                                            selector="a.fl", base_url=self.UNIT)
        assert urls == ["https://other.example/x.html"]

    def test_non_string_or_missing_path_returns_empty(self):
        # 落点不是字符串（数组/对象）→ 空：本函数只管「HTML 字符串」形态，与数组契约互斥
        body = '{"data":{"html":["https://x.example/a"]}}'
        assert extract_links_from_json_html(body, data_path="data.html", selector="a", base_url=self.UNIT) == []
        assert extract_links_from_json_html(body, data_path="data.missing", selector="a", base_url=self.UNIT) == []

    def test_invalid_json_or_empty_returns_empty(self):
        assert extract_links_from_json_html("<html>not json</html>", data_path="data.html",
                                            selector="a", base_url=self.UNIT) == []
        assert extract_links_from_json_html("", data_path="data.html", selector="a", base_url=self.UNIT) == []

    def test_selector_empty_or_no_hits_returns_empty(self):
        body = self._unit(self.FRAGMENT)
        assert extract_links_from_json_html(body, data_path="data.html", selector="", base_url=self.UNIT) == []
        assert extract_links_from_json_html(body, data_path="data.html", selector="a.missing", base_url=self.UNIT) == []

    def test_fragment_without_links_returns_empty(self):
        # 空页：末页 200 + 空 data.html → 0 链接（引擎据此断 {n} 分页）
        body = self._unit('<style></style><div class="page-content"></div>')
        assert extract_links_from_json_html(body, data_path="data.html",
                                            selector=".page-content a.fl", base_url=self.UNIT) == []

    def test_container_selector_expands_anchors(self):
        """政府 CMS 实际形态：li.cf 容器 + 内部 a.fl 锚点 —— 条目选择器按「容器」配也能抽出详情链。"""
        body = self._unit('<style>.cf{}</style><div class="page-content"><ul>'
                          '<li class="cf"><a class="fl" href="/col/1/art1.html">标题一</a><span>日期</span></li>'
                          '<li class="cf"><a class="fl" href="/col/1/art2.html">标题二</a></li></ul></div>')
        urls = extract_links_from_json_html(body, data_path="data.html",
                                            selector="li.cf", base_url=self.UNIT)
        assert urls == ["https://gov.example/col/1/art1.html", "https://gov.example/col/1/art2.html"]

    def test_anchor_selector_still_works(self):
        # 锚点选择器 a.fl 仍是首选（最省事）；容器展开不干扰它
        body = self._unit(self.FRAGMENT)
        urls = extract_links_from_json_html(body, data_path="data.html",
                                            selector="a.fl", base_url=self.UNIT)
        assert urls == ["https://gov.example/col/1/art1.html", "https://gov.example/col/1/art2.html"]


# ─────────── 绝对路径 XPath（单斜杠开头）───────────
# 浏览器 DevTools「Copy full XPath」的直接产物 `/html/body/div[1]/div[2]`。此前 _is_xpath 只认
# `xpath:`/`//`/`(//`/`./`，单斜杠开头被误判成 CSS → cssselect 抛 SelectorSyntaxError →
# **静默 0 命中**（标题还会静默回退 <title>，用户只看到"抽不出来"而毫无报错）。
# CSS 里 `/` 不是合法起始字符，故收窄到 XPath 不误伤 CSS。

_ABS_HTML = ('<html><head><title>标签页标题</title></head><body>'
             '<div class="wrap"><article class="main"><h1>真标题</h1>'
             '<p>正文一。</p></article></div></body></html>')


class TestAbsoluteXPathSelector:
    def test_absolute_xpath_links(self):
        urls = extract_links(LIST_HTML, "/html/body/ul/li/a", "https://example.com/list")
        assert urls == ["https://example.com/a", "https://example.com/b"]

    def test_absolute_xpath_text(self):
        assert "正文一" in extract_text(_ABS_HTML, content_selector="/html/body/div/article")

    def test_absolute_xpath_field(self):
        assert extract_field(_ABS_HTML, "/html/body/div/article/h1") == "真标题"

    def test_absolute_xpath_title(self):
        """绝对路径选择器命中 → 拿到真标题，而不是回退的 <title>。"""
        assert extract_title(_ABS_HTML, selector="/html/body/div/article/h1") == "真标题"
        assert extract_title_ex(_ABS_HTML, selector="/html/body/div/article/h1")[1] == "selector"

    def test_css_still_routed_to_cssselect(self):
        """回归护栏：CSS 仍走 cssselect，不被绝对路径判定误伤。"""
        assert extract_field(_ABS_HTML, "article.main > h1") == "真标题"
        assert extract_field(_ABS_HTML, "div.wrap h1") == "真标题"


class TestTitleSource:
    """extract_title_ex 的标题来源：诊断「配了选择器却 0 命中、静默回退」靠它。"""

    def test_selector_hit(self):
        assert extract_title_ex(_ABS_HTML, selector="//h1") == ("真标题", "selector")

    def test_fallback_to_title_tag(self):
        assert extract_title_ex(_ABS_HTML, selector="//span[@nope]") == ("标签页标题", "title")
        assert extract_title_ex(_ABS_HTML) == ("标签页标题", "title")  # 未配选择器

    def test_fallback_to_h1(self):
        no_title = ('<html><head></head><body><div class="a"><h1>无 title 页标题</h1>'
                    '<p>正文二。</p></div></body></html>')
        assert extract_title_ex(no_title, selector="//span[@nope]") == ("无 title 页标题", "h1")
        assert extract_title_ex(no_title) == ("无 title 页标题", "h1")

    def test_empty_body_source_empty(self):
        assert extract_title_ex("", selector="//h1") == ("", "")
        assert extract_title_ex("") == ("", "")

    def test_extract_title_is_thin_wrapper(self):
        """extract_title 与 extract_title_ex 同源（防两份实现漂移）。"""
        for sel in ("", "//h1", "//span[@nope]"):
            assert extract_title(_ABS_HTML, selector=sel) == extract_title_ex(_ABS_HTML, selector=sel)[0]


class TestExtractTextNeverRaises:
    """正文出口**绝不抛**（空体 / 解析异常都按空文本）。

    病根（2026-09-11 用户报 `ParserError: Document is empty`）：`extract_text` 是 parser 里
    唯一没做空体守卫的函数，而它被引擎**直接**调用（详情页 / 整站两处），且这两处的 `consume()`
    调用**不在 `_fetch_window` 的 try 内** —— 详情页 HTTP 200 但正文为空（JS 空壳 / CDN 回空体）时
    `lxml.html.fromstring("")` 抛的错会顺着消费链冒出去，把整轮 run 打成 error。
    同族的 extract_links / extract_field / extract_title_ex / api_to_text 都早有守卫，只有它漏了。
    """

    def test_empty_body_returns_empty_string(self):
        assert extract_text("") == ""
        assert extract_text("", content_selector=".detail") == ""

    def test_whitespace_body_returns_empty_string(self):
        assert extract_text("   \n\t ") == ""

    def test_selector_on_empty_body_returns_empty_string(self):
        """内容选择器非空也一样：选择器有值不是跳过守卫的理由。"""
        assert extract_text("", content_selector="//article") == ""

    def test_normal_body_still_works(self):
        """守的是空体，不是把功能关掉 —— 正常页照常出正文。"""
        assert extract_text(DETAIL_HTML).strip() == "标题 \n\n正文一。"
        assert extract_text(DETAIL_HTML, content_selector="article.main") == "标题 \n\n正文一。"

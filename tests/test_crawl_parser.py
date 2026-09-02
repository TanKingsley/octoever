"""XPath 解析器测试 —— extract_links / extract_text 自动识别 XPath 选择器（PRD 1.1）。"""

from octoever.crawl.parser import extract_links, extract_text, extract_urls_from_json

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

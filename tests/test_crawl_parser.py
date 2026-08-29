"""XPath 解析器测试 —— extract_links / extract_text 自动识别 XPath 选择器（PRD 1.1）。"""

from octoever.crawl.parser import extract_links, extract_text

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

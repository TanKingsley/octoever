"""XPath 解析器测试 —— extract_links / extract_text 自动识别 XPath 选择器（PRD 1.1）。"""

import json

from octoever.crawl.parser import (
    api_to_text,
    extract_field,
    extract_link_entries,
    extract_link_entries_from_json_html,
    extract_links,
    extract_links_from_json_html,
    extract_text,
    extract_title,
    extract_title_ex,
    extract_urls_from_json,
    looks_like_json,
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


class TestExtractLinkEntries:
    """`extract_link_entries`（v0.71）：链接**连同锚文本**带回，供详情页标题/原件命名用。"""

    def test_returns_url_and_anchor_text(self):
        assert extract_link_entries(LIST_HTML, "li.item a", "https://example.com/list") == [
            ("https://example.com/a", "甲"), ("https://example.com/b", "乙")]

    def test_container_selector_text_comes_from_the_anchor(self):
        """命中容器（li）时，文本取**那条锚点自己的**，不是整条 li 的文字（否则会把日期等一起当下）。"""
        body = ('<html><body><ul>'
                '<li class="item"><span>2024-01-01</span><a href="/a">甲通知</a></li>'
                '</ul></body></html>')
        assert extract_link_entries(body, "li.item", "https://example.com/list") == [
            ("https://example.com/a", "甲通知")]

    def test_nested_markup_keeps_text_after_a_dropped_script(self):
        """锚点里套 `<span>`/内嵌 `<script>`：脚本本身不进文本，但**它后面的正文不能丢**。

        lxml 的 `remove()` 会把被删节点的 `.tail` 一起丢掉 —— `甲<script>…</script>的通知` 里的
        「的通知」正是 tail。以前只有自定义字段会撞上（少写几个字没人报），v0.71 起锚文本要当
        详情页标题与原件名，丢掉的就是标题的后半截。
        """
        body = ('<html><body><ul><li class="item"><a href="/a">\n  关于<span>印发</span>甲\n'
                '<script>var x=1</script>的通知  </a></li></ul></body></html>')
        # 制表/空格折叠，`\n` 保留（`_WHITESPACE_RE` 只收横向空白，全仓字段/标题同口径）——
        # 落成文件名时 `_safe_filename` 再把 `\n` 换成 `_`。
        assert extract_link_entries(body, "li.item a", "https://example.com/list") == [
            ("https://example.com/a", "关于印发甲\n的通知")]

    def test_empty_selector_or_body_yields_empty(self):
        assert extract_link_entries(LIST_HTML, "", "https://example.com/list") == []
        assert extract_link_entries("", "li.item a", "https://example.com/list") == []

    def test_extract_links_is_the_derived_thin_wrapper(self):
        """`extract_links` 只取 URL（旧接口）；两者必须同序同集合，不得各写一份抽取逻辑。"""
        entries = extract_link_entries(LIST_HTML, "li.item a", "https://example.com/list")
        assert extract_links(LIST_HTML, "li.item a", "https://example.com/list") == [u for u, _ in entries]


class TestExtractLinkEntriesRegex:
    """`link_url_regex` + `link_url_template`（v0.85）：锚点链接由 JS 生成时的自救通道。

    原型就是上海市公安局政策解读：`<a href="javascript:toXxs('<hex>')">`，普通路径把整条丢弃
    （`_push` 过滤 `javascript:`），合规却因为 `_select` 命中 15 个元素而**通过** —— 症状是
    「审批通过、实跑产出 0」。这里逐个钉住「正则优先、未命中回落」的每条分支。
    """

    JS_LIST_HTML = (
        '<html><body><ul id="NewsListUL">'
        '<li><a class="ppk" href="javascript:toXxs(\'aabbcc\')" title="甲解读">\n  甲解读\n</a>'
        '<span>2026-08-24</span></li>'
        '<li><a class="ppk" href="javascript:toXxs(\'ddeeff\')">乙解读</a></li>'
        '</ul></body></html>'
    )
    RX = r"toXxs\('([0-9a-f]+)'\)"
    TPL = "/shga/wzXxfbGj/detail?pa={1}"
    BASE = "https://gaj.sh.gov.cn/shga/wzXxfbGj/getList?pa=27cf"

    def test_js_href_is_rescued_by_regex(self):
        """`javascript:` 的 href 被正则救回 —— 不加正则这里是 `[]`（本次要修的病灶）。"""
        assert extract_link_entries(self.JS_LIST_HTML, "ul#NewsListUL li a", self.BASE) == []
        assert extract_link_entries(self.JS_LIST_HTML, "ul#NewsListUL li a", self.BASE,
                                    link_url_regex=self.RX, link_url_template=self.TPL) == [
            ("https://gaj.sh.gov.cn/shga/wzXxfbGj/detail?pa=aabbcc", "甲解读"),
            ("https://gaj.sh.gov.cn/shga/wzXxfbGj/detail?pa=ddeeff", "乙解读"),
        ]

    def test_root_relative_template_is_joined_against_the_base_host(self):
        """根相对模板走 urljoin → 拿到基准页的主机，不出现重复路径段（裸相对才是那个坑）。"""
        out = extract_link_entries(self.JS_LIST_HTML, "ul#NewsListUL li a", self.BASE,
                                   link_url_regex=self.RX, link_url_template=self.TPL)
        assert all(u.startswith("https://gaj.sh.gov.cn/shga/wzXxfbGj/detail?pa=") for u, _ in out)

    def test_mixed_page_keeps_the_real_href_via_fallback(self):
        """**用户拍板的语义**：正则优先、未命中回落普通路径 —— 同页混着两种条目不丢行。"""
        body = ('<ul><li><a href="javascript:toXxs(\'abc123\')">甲</a></li>'
                '<li><a href="/real/detail?id=1">乙</a></li>'
                '<li><a href="#">丙</a></li></ul>')
        st: dict = {}
        out = extract_link_entries(body, "ul li a", "https://x.test/list",
                                   link_url_regex=self.RX, link_url_template="/d?pa={1}",
                                   stats_out=st)
        assert out == [("https://x.test/d?pa=abc123", "甲"), ("https://x.test/real/detail?id=1", "乙")]
        # `#` 那条两条路都不认（正则不中、回落照旧丢弃）—— 不因为配了正则就把它捡回来
        assert st == {"configured": True, "matched": 1, "by_regex": 1, "by_fallback": 1}

    def test_onclick_is_a_candidate_attribute(self):
        """真 URL 也能只挂在 `onclick` 上（href 完全没有）。"""
        body = '<ul><li><a onclick="go(\'/detail?pa=beef\')">甲</a></li></ul>'
        # 模板 `{1}` 单独成串（捕获组自己就是一条根相对路径）—— 合法，不能按「裸相对」拦
        assert extract_link_entries(body, "ul li a", "https://x.test/list",
                                    link_url_regex=r"go\('([^']+)'\)",
                                    link_url_template="{1}") == [("https://x.test/detail?pa=beef", "甲")]

    def test_container_selector_reaches_onclick_only_anchors(self):
        """命中容器（li）时，只挂 onclick 的锚点也要找得到 —— XPath 那一档随正则一起补上。"""
        body = '<ul><li class="item"><a onclick="go(\'p1\')">甲</a></li></ul>'
        assert extract_link_entries(body, "li.item", "https://x.test/list",
                                    link_url_regex=r"go\('([^']+)'\)",
                                    link_url_template="/d/{1}") == [("https://x.test/d/p1", "甲")]

    def test_template_without_placeholder_is_not_enabled(self):
        """缺 `{1}`：保存闸会拦（no_placeholder），运行时**同步**不启用 —— 不给「配了却静默不生效」留缝。"""
        st: dict = {}
        out = extract_link_entries(self.JS_LIST_HTML, "ul#NewsListUL li a", self.BASE,
                                   link_url_regex=self.RX, link_url_template="/detail",
                                   stats_out=st)
        assert out == [] and st["configured"] is False

    def test_half_pair_is_not_enabled(self):
        """半配对 = 没配（两键都非空才启用），且如实回报 configured=False 而不是假装在用。"""
        for kw in ({"link_url_regex": self.RX}, {"link_url_template": self.TPL}):
            st: dict = {}
            assert extract_link_entries(self.JS_LIST_HTML, "ul#NewsListUL li a", self.BASE,
                                        stats_out=st, **kw) == []
            assert st["configured"] is False

    def test_bare_relative_template_is_refused(self):
        """裸相对模板会 urljoin 出重复路径段（`…/wzXxfbGj/wzXxfbGj/detail?…`）—— 运行时直接不启用。"""
        st: dict = {}
        out = extract_link_entries(self.JS_LIST_HTML, "ul#NewsListUL li a", self.BASE,
                                   link_url_regex=self.RX,
                                   link_url_template="wzXxfbGj/detail?pa={1}", stats_out=st)
        assert out == [] and st["configured"] is False

    def test_bad_regex_fails_open_never_raises(self):
        """`re.error` / 组数不对一律**回落**，绝不抛 —— 接口直调或历史数据也能照常跑完。"""
        for bad in ("([", "toXxs", ""):
            st: dict = {}
            assert extract_link_entries(self.JS_LIST_HTML, "ul#NewsListUL li a", self.BASE,
                                        link_url_regex=bad, link_url_template=self.TPL,
                                        stats_out=st) == []
            assert st == {"configured": False, "matched": 0, "by_regex": 0, "by_fallback": 0}

    def test_default_path_is_untouched(self):
        """两键不传时与加此特性前逐字节等价 —— `extract_links` 的其它调用方（分页跟随 /
        附件候选 / 整站边界）就靠这条不被牵连。"""
        st: dict = {}
        with_out = extract_link_entries(LIST_HTML, "li.item a", "https://example.com/list", stats_out=st)
        assert [u for u, _ in with_out] == extract_links(LIST_HTML, "li.item a", "https://example.com/list")
        assert with_out == [("https://example.com/a", "甲"), ("https://example.com/b", "乙")]
        assert st["configured"] is False and st["by_fallback"] == 2 and st["by_regex"] == 0


class TestExtractLinkEntriesFromJsonHtml:
    def test_carries_anchor_text_through_the_json_shell(self):
        body = json.dumps({"data": {"html": '<div class="list"><a href="/a">甲通知</a></div>'}})
        assert extract_link_entries_from_json_html(body, data_path="data.html",
                                                   selector="div.list a",
                                                   base_url="https://example.com/l") == [
            ("https://example.com/a", "甲通知")]

    def test_extract_links_from_json_html_is_derived(self):
        """旧接口不动：同为派生封装，避免两处落点解析各改一遍（漏一处就是静默失同步）。"""
        body = json.dumps({"data": {"html": '<div class="list"><a href="/a">甲通知</a></div>'}})
        assert extract_links_from_json_html(body, data_path="data.html", selector="div.list a",
                                            base_url="https://example.com/l") == ["https://example.com/a"]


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

    def test_url_field_dotted_path(self):
        """v0.82：`url_field` 支持点分路径（上海市公安 `attrs.zwPDFUrl` 事故）。

        原先只做平铺 `it.get(url_field)` —— 配嵌套字段名时恒 None，整批条目落进 href 兜底再被
        跳过 → 0 条。合规只会报「路径/字段名可能不匹配或接口结构变动」，看着像接口坏了，
        其实是本层根本取不到嵌套字段（`data_path` 走 `_resolve_json_path`、`url_field` 不走）。
        这里同时钉住「相对地址按种子拼接」——该站给的是 `/gwk/resource/file?pathname=…`。
        """
        body = ('{"data":{"records":['
                '{"title":"甲","attrs":{"zwPDFUrl":"/gwk/resource/file?pathname=2/0001/70/abc.pdf"}},'
                '{"title":"乙","attrs":{"zwPDFUrl":"/gwk/resource/file?pathname=2/0001/71/def.pdf"}}]}}')
        assert extract_urls_from_json(
            body, data_path="data.records", url_field="attrs.zwPDFUrl",
            base_url="https://www.shanghai.gov.cn/gwk/policy/page") == [
            "https://www.shanghai.gov.cn/gwk/resource/file?pathname=2/0001/70/abc.pdf",
            "https://www.shanghai.gov.cn/gwk/resource/file?pathname=2/0001/71/def.pdf"]

    def test_url_field_dotted_miss_falls_back_to_href(self):
        """点分取不到值时的兜底与平铺字段同口径（逐条目独立判定，不是一坏全坏）。"""
        body = ('{"data":[{"attrs":{"u":"/x.html"},"href":"/h.html"},'
                '{"attrs":{"u":"/y.html"}}]}')
        assert extract_urls_from_json(body, data_path="data", url_field="attrs.u") == ["/x.html", "/y.html"]
        assert extract_urls_from_json(body, data_path="data", url_field="attrs.nope") == ["/h.html"]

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


class TestJsonpBody:
    """JSONP 响应（`callback({...})`）—— 政务站最常见的接口形态。

    2026-09-14 吉林省公安厅 `infogate.jl.gov.cn/govsearch/jsonp/zf_jd_list.jsp?callback=result`：
    响应头写 `text/html;charset=UTF-8`、体是 `result({"num":210,"nPage":1,"data":[…]})`，
    裸 `json.loads` 必失败却**又不像 HTML** —— 从任何既有判据都看不出它其实是 JSON。
    """

    BODY = ('result({"num":210,"nPage":1,"data":['
            '{"puburl":"http://xxgk.jl.gov.cn/a.html","title":"甲"},'
            '{"puburl":"http://xxgk.jl.gov.cn/b.html","title":"乙"}]})')

    def test_unwraps_callback_and_extracts(self):
        # ⚠️ 回调名 `result` 是 **URL 参数**、不是 JSON 字段 —— 路径写 `data`，不是 `result.data`
        assert extract_urls_from_json(self.BODY, data_path="data", url_field="puburl") == [
            "http://xxgk.jl.gov.cn/a.html", "http://xxgk.jl.gov.cn/b.html"]

    def test_callback_name_is_not_a_json_field(self):
        """吉林那次就是照占位符写了 `result.data` —— 剥壳后顶层只有 `num`/`nPage`/`data` → 0 条。
        这条断言把这个误解钉死（**别**为了「顺手兼容」把回调名当路径）。"""
        assert extract_urls_from_json(self.BODY, data_path="result.data", url_field="puburl") == []

    def test_trailing_semicolon_and_whitespace(self):
        for body in ('\n\n  result({"data":[{"url":"/a"}]});\n',
                     "cb({\"data\":[{\"url\":\"/a\"}]})",
                     "a.b.c({\"data\":[{\"url\":\"/a\"}]});"):
            assert extract_urls_from_json(body, data_path="data") == ["/a"]

    def test_paren_inside_a_string_does_not_break_the_wrapper(self):
        """贪婪匹配取**最后一个** `)` —— JSON 字符串里的括号不该把壳切歪。"""
        body = 'result({"data":[{"url":"/a","title":"通知（一）(试行)"}]})'
        assert extract_urls_from_json(body, data_path="data") == ["/a"]

    def test_looks_like_json_accepts_jsonp_and_rejects_html(self):
        assert looks_like_json(self.BODY) is True
        assert looks_like_json('  {"a":1}') is True
        assert looks_like_json("[1,2]") is True
        assert looks_like_json('<html><body>x</body></html>') is False
        assert looks_like_json("") is False
        # `foo(bar)` 不是 JSONP（壳里必须是对象/数组）—— 否则任何「整页就是一个函数调用」的
        # 文本都被当成 JSON 去解，而它更可能是被误抓的一段代码
        assert looks_like_json("foo(bar)") is False

    def test_only_one_layer_is_unwrapped(self):
        """真实接口没有 `a(b({...}))`；剥两层会把「内层壳」当成数据静默糊过去。"""
        assert extract_urls_from_json('a(b({"data":[{"url":"/x"}]}))', data_path="data") == []

    def test_unparsable_body_is_still_empty(self):
        assert extract_urls_from_json("result(not json at all)", data_path="data") == []
        assert extract_urls_from_json("result(", data_path="data") == []

    def test_json_html_extractor_also_unwraps(self):
        """JSON 壳裹 HTML 那条路共用同一个加载器 —— 否则又是一种「一个入口支持、另一个不支持」。"""
        body = 'cb({"data":{"html":"<ul><li><a href=\\"/a.html\\">甲</a></li></ul>"}})'
        assert extract_links_from_json_html(body, data_path="data.html", selector="li a",
                                            base_url="https://example.com/list") == [
            "https://example.com/a.html"]

    def test_api_to_text_pretty_prints_jsonp(self):
        """API 数据源：JSONP 原样存下去是一段包着函数调用的字符串，解出来才是能读的数据。"""
        out = api_to_text(self.BODY, "text/html")
        assert out.startswith("{\n") and '"puburl"' in out and "result(" not in out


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

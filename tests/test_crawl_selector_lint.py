"""选择器语法体检（`crawl/selector_lint.py` + `parser.probe_selector/count_matches`）纯函数测试。

背景（2026-09-11 湖北 gat.hubei.gov.cn 事故）：入口链接里配的标题选择器
`//div[@class="content"]//h2 ｜//div[@class="article"]//h2` 中 `｜` 是**全角** U+FF5C，
XPath 并集须用半角 `|` → 整条表达式非法 → `parser._select` 把异常吞成 0 命中 →
用户只看到「标题选择器未命中（已回退 <title>/h1）」而没有任何报错。
本模块把那一刻的错误提前到配置时（详见 selector_lint 模块 docstring）。

端点在 tests/test_crawl_source.py::TestValidateSelectorsEndpoint，
保存闸门在 test_crawl_source.py / test_crawl_data_source.py 各自的 Gate 类。
"""

import pytest

from octoever.crawl.parser import count_matches, probe_selector
from octoever.crawl.selector_lint import lint_parse_selectors, lint_selector, lint_selectors

# 事故原始串（全角 ｜）
BAD_UNION = '//div[@class="content"]//h2 ｜//div[@class="article"]//h2'
# 修好之后的同一串
GOOD_UNION = '//div[@class="content"]//h2 | //div[@class="article"]//h2'

def _assert_ok(res: dict, kind: str = "ok") -> None:
    assert res["ok"] is True, res
    assert res["kind"] == kind, res
    assert res["message"] == ""


# ───────────────────────── lint_selector ─────────────────────────

class TestLintSelector:
    def test_fullwidth_union_blocks_and_names_the_char(self):
        """事故串：必须判**阻断级**，且文案点名字符 + 码位 + 半角替代（用户据此一键改对）。"""
        r = lint_selector(BAD_UNION)
        assert r["ok"] is False
        assert r["kind"] == "fullwidth"
        assert r["char"] == "｜" and r["code"] == "U+FF5C" and r["suggest"] == "|"
        assert "｜" in r["message"] and "U+FF5C" in r["message"]

    def test_halfwidth_union_ok(self):
        _assert_ok(lint_selector(GOOD_UNION))

    def test_broken_syntax_without_fullwidth_char(self):
        """纯语法错（无全角可归因）→ kind=syntax，不硬拗成 fullwidth。"""
        r = lint_selector("div[")
        assert r["ok"] is False and r["kind"] == "syntax"
        assert "语法无效" in r["message"]

    def test_fullwidth_inside_quoted_literal_is_exempt(self):
        """**引号内的全角是合法的** —— 这正是「全角扫描不能做成独立闸门」的原因：
        独立闸门会把 `contains(text(),"（一）")` 误杀。放在语法探测失败**之后**做归因 → 零误报。"""
        _assert_ok(lint_selector('//h2[contains(text(),"（一）")]'))

    def test_fullwidth_outside_quotes_warns_but_does_not_block(self):
        """语法能过但引号外有全角 —— CSS 会把 `｜` 当普通标识符（`div ｜ p` 能解析、恒 0 命中），
        与事故同一类静默陷阱、换了个语法面。**只警告不拦**（宁可不报也不误杀）。"""
        r = lint_selector("div ｜ p")
        assert r["ok"] is True and r["kind"] == "fullwidth_warn"
        assert r["message"] and "实际命中 0" in r["message"]

    def test_bare_fullwidth_type_selector_warns(self):
        """单个全角 `｜` 本身就是合法 CSS 类型选择器（lxml 解析得动、返回 []）——
        若只看语法探测就完全无感，故必须有警告档。"""
        r = lint_selector("｜")
        assert r["ok"] is True and r["kind"] == "fullwidth_warn"

    @pytest.mark.parametrize("sel", ["", "   ", None])
    def test_empty_is_ok_and_silent(self, sel):
        _assert_ok(lint_selector(sel), kind="empty")

    def test_xpath_prefix_accepted(self):
        _assert_ok(lint_selector('xpath://div[@class="content"]//h2'))

    def test_css_shapes_accepted(self):
        for sel in ("li.item a", "div.a > p", 'a[href$=".pdf"]', "ul li:nth-child(2)"):
            _assert_ok(lint_selector(sel))

    def test_lxml_missing_never_blocks(self, monkeypatch):
        """缺 lxml（极简部署）→ 一律放行：**缺依赖不拦配置**。"""
        import octoever.crawl.selector_lint as sl
        monkeypatch.setattr(sl, "_lxml_available", lambda: False)
        res = lint_selector(BAD_UNION)
        _assert_ok(res, kind="unavailable")


# ───────────────────────── lint_parse_selectors ─────────────────────────

class TestLintParseSelectors:
    def test_incident_shape_on_title_selector(self):
        issues = lint_parse_selectors({"title_selector": BAD_UNION})
        assert len(issues) == 1
        assert "标题选择器" in issues[0] and "｜" in issues[0]

    def test_where_prefix_points_at_the_origin(self):
        issues = lint_parse_selectors({"title_selector": BAD_UNION}, where="入口链接独立解析")
        assert issues[0].startswith("入口链接独立解析标题选择器：")

    def test_non_selector_keys_are_never_linted(self):
        """`pagination` 是模板（`page/{n}`）、`data_path`/`url_field` 是 JSON 路径 ——
        误 lint 会把完全合法的配置判死。"""
        assert lint_parse_selectors({
            "pagination": "page/{n}", "data_path": "result.data", "url_field": "url",
            "selector": "li.item a",
        }) == []

    def test_field_selector_blocking(self):
        issues = lint_parse_selectors({"fields": [{"name": "作者", "selector": "div["}]})
        assert len(issues) == 1 and "作者" in issues[0]

    def test_field_selector_fullwidth_warn_is_not_blocking(self):
        """警告级（引号外全角）**不拦保存** —— 只出现在行内提示里。"""
        assert lint_parse_selectors({"fields": [{"name": "作者", "selector": "｜"}]}) == []

    def test_field_without_name_falls_back_to_index(self):
        issues = lint_parse_selectors({"fields": [{"selector": "div["}]})
        assert "#1" in issues[0]

    def test_non_dict_parse_is_ignored(self):
        assert lint_parse_selectors(None) == []
        assert lint_parse_selectors("nope") == []

    def test_multiple_issues_all_reported(self):
        issues = lint_parse_selectors({"selector": "div[", "content_selector": BAD_UNION})
        assert len(issues) == 2


# ───────────────────────── lint_selectors（端点用批量） ─────────────────────────

class TestLintSelectorsBatch:
    def test_empty_values_omitted(self):
        """空值不出结果（前端无需渲染），非空才体检。"""
        out = lint_selectors({"a": "", "b": "   ", "c": None, "d": "li a"})
        assert set(out) == {"d"} and out["d"]["ok"] is True

    def test_opaque_keys_are_passed_through(self):
        """键只当**不透明标识**回传（前端用 `fields.0` 之类），后端不解析语义。"""
        out = lint_selectors({"fields.0": BAD_UNION, "selector": "li a"})
        assert out["fields.0"]["ok"] is False
        assert out["selector"]["ok"] is True

    def test_warning_entries_are_returned_too(self):
        """警告级也要回传（否则行内提示无从渲染）—— 与 lint_parse_selectors 的「只回阻断级」不同。"""
        out = lint_selectors({"s": "｜"})
        assert out["s"]["ok"] is True and out["s"]["kind"] == "fullwidth_warn"

    def test_non_dict_returns_empty(self):
        assert lint_selectors(None) == {}


# ───────────────────────── parser 助手 ─────────────────────────

class TestProbeSelector:
    def test_valid_returns_empty_string(self):
        for sel in ("li a", GOOD_UNION, 'xpath://a[@href]', ""):
            assert probe_selector(sel) == ""

    def test_invalid_returns_readable_error(self):
        err = probe_selector(BAD_UNION)
        assert err and "XPathEvalError" in err

    def test_same_dispatch_as_select(self):
        """判定必须 == 运行时契约：`_select` 把 `｜` 那条给 cssselect 还是 xpath，这里就得一样。
        事故串以 `//` 开头 → 走 XPath → XPathEvalError（而非 CSS 的 SelectorSyntaxError）。"""
        assert "XPathEvalError" in probe_selector(BAD_UNION)
        # 不以 `/` 开头的同一类错误走 CSS 分支，报的异常名不同
        assert "SelectorSyntaxError" in probe_selector("div[")

    def test_error_inside_a_predicate_is_caught(self):
        """谓词里的错也必须拦下 —— XPath 谓词是**逐节点惰性求值**的，空骨架体检会整条漏掉。

        实测事故（山西站）：`//div[contains(@class="TRS_UEDITOR")]` —— `contains()` 要两个参数、
        用**逗号**分隔，这里只给了一个「比较表达式」。保存时体检绿灯（当时骨架里没有任何 div，
        谓词压根没被求值），采集时抛 `XPathEvalError` → `_select` 吞成 0 命中 → 用户只看到
        「附件选择器未命中可解析的文档链接」，看不到根因。
        """
        err = probe_selector('//div[contains(@class="TRS_UEDITOR")]')
        assert err and "Invalid number of arguments" in err
        # 同一意图的两种正确写法都得放行（`contains` 版本才能容忍 class 里还有别的类名）
        assert probe_selector('//div[contains(@class,"TRS_UEDITOR")]') == ""
        assert probe_selector(".TRS_UEDITOR") == ""
        # 合法但语义写错的（`class` 当元素名，见广西事故）**仍然放行** —— 那是匹配级问题，
        # 归试抓预览与合规检查管，语法体检不该越权拦。
        assert probe_selector('//div[class="zfxxgk-more"]//li/a') == ""


class TestCountMatches:
    BODY = '<ul><li class="x">1</li><li class="x">2</li><li>3</li></ul>'

    def test_counts_hits(self):
        assert count_matches(self.BODY, "li.x") == (2, "")
        assert count_matches(self.BODY, "//li") == (3, "")

    def test_zero_hits_is_not_an_error(self):
        """0 命中 = 合法选择器 + 页面没这东西 —— 刻意**不记成错误**（否则每次试抓都吓人）。"""
        assert count_matches(self.BODY, "table tr") == (0, "")

    def test_invalid_selector_returns_none_not_zero(self):
        """选择器无效 → `None`（**不能返回 0**）：0 会被读成「页面没有」，而事实是「选择器写错了」，
        两者给用户的下一步动作完全相反。回传的是**原始异常串**（人话包装由调用方做）。"""
        n, err = count_matches(self.BODY, "div[")
        assert n is None and "SelectorSyntaxError" in err

    def test_empty_inputs(self):
        assert count_matches("", "li") == (0, "")
        assert count_matches(self.BODY, "") == (0, "")

    def test_fullwidth_union_errors_instead_of_silently_zero(self):
        n, err = count_matches(self.BODY, BAD_UNION)
        assert n is None and err

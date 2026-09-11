"""入口链接级解析真分流（per-link parse dispatch，v0.58）测试。

背景：`ds.urls[].parse_override`（站点台账的「入口链接独立解析」）存储是 URL 精确粒度，
但 ≤v0.57 的解析是**整源摊平**——`access._url_override_for_seeds` 把 override 并进整个源的
`parse`。后果 = 一条 JSON 栏目的 override 套到同源其余 HTML 种子上（湖北 `gat.hubei.gov.cn`
事故：`data_path=data`/`url_field=URL` 泄漏 → 合规检查拿 HTML 当 JSON 解析 → 0 条）。

v0.58 改为：override → **URL 规则** `{urls, parse, origin}` 进 `parse_rules`，引擎按 URL 精确
命中（`_match_url_rule` 优先于 `_match_domain_rule`），并沿「发现它的那条种子」传导到详情页
（同 host 才继承）。站点 `parse_default` 仍摊平进 `parse`（全种子兜底）。

本文件覆盖：规则选择/合并次序、行为键随规则、清单多种子互不串（湖北回归）、详情继承与跨站回落、
`_normalize_parse_rules` 的 urls 形状、合规检查逐种子探测。
"""

import asyncio
import json

import pytest

from octoever.crawl.access import effective_source, runtime_parse_display
from octoever.crawl.engine import _match_rule_for, _resolve_parse_for, run_crawl
from octoever.crawl.source_store import _normalize_parse_rules

# ───────────────────────── 台账（数据源）测试脚手架 ─────────────────────────
# 与 test_crawl_access.py 同构：conftest 每个测试前清空 meta 库 → 须自行补回 default 租户行，
# 否则 data_source_store.create 返回 None（租户不存在）。

_STORE = "default"


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=_STORE, name=_STORE, database_url=""))
        session.commit()
    finally:
        session.close()


def _ds_store():
    from octoever.crawl.data_source_store import get_data_source_store
    return get_data_source_store()


def _new_ds(**over):
    item = {"name": "示例站点", "domain": "example.com", "category": "科技"}
    item.update(over)
    return _ds_store().create(_STORE, item, "creator")


def _cs(**over):
    """直连 store 建采集源（默认不归属）；带 data_source_id → 归属该站，parse 由站点填充。"""
    from octoever.crawl.source_store import get_crawl_source_store
    item = {
        "name": "测试源",
        "type": "list_page",
        "status": "approved",
        "enabled": True,
        "seeds": ["https://example.com/items"],
        "allowed_domains": ["example.com"],
        "parse": {"selector": "li.item a", "content_selector": "", "pagination": ""},
        "fetch": {"rate_per_min": 10, "timeout": 9, "retry": 3},
    }
    item.update(over)
    return get_crawl_source_store().create(_STORE, item, "creator")


# ───────────────────────── 工具 ─────────────────────────


class StubFetcher:
    def __init__(self, mapping=None, fail=None):
        self.mapping = mapping or {}
        self.fail = set(fail or [])
        self.calls = []

    async def fetch(self, url):
        self.calls.append(url)
        if url in self.fail:
            raise ConnectionError("conn refused")
        return self.mapping.get(url, (404, ""))


def _src(**over):
    src = {
        "id": "cs_perlink",
        "name": "per-link 测试源",
        "status": "approved",
        "enabled": True,
        "type": "list_page",
        "seeds": ["https://example.com/list.html"],
        "allowed_domains": ["example.com"],
        "respect_robots": True,
        "user_agent": "OctoEverDataBot/1.0",
        "fetch": {"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1},
        "parse": {"selector": "", "content_selector": "", "pagination": "", "max_pages": 5},
        "raw_retention_days": 7,
    }
    src.update(over)
    return src


def _run(source, fetcher, raw_root, **kw):
    return asyncio.run(run_crawl(source, fetcher=fetcher, raw_root=raw_root,
                                 tenant_id="default", **kw))


# ───────────────────────── 规则选择与合并（_match_rule_for / _resolve_parse_for）─────────────────────────


class TestRuleSelection:
    def test_url_rule_beats_domain_rule_regardless_of_order(self):
        """URL 规则恒优先于域名规则 —— 两趟匹配，与规则在列表中的次序无关。"""
        url_rule = {"urls": ["https://example.com/a"], "parse": {"content_selector": ".url"}}
        dom_rule = {"domains": ["example.com"], "parse": {"content_selector": ".dom"}}
        for rules in ([url_rule, dom_rule], [dom_rule, url_rule]):
            assert _match_rule_for("https://example.com/a", rules) is url_rule
            eff = _resolve_parse_for("https://example.com/a", {"selector": "s"}, rules)
            assert eff["content_selector"] == ".url" and eff["selector"] == "s"

    def test_domain_rule_applies_to_unmatched_url_only(self):
        url_rule = {"urls": ["https://example.com/a"], "parse": {"content_selector": ".url"}}
        dom_rule = {"domains": ["example.com"], "parse": {"content_selector": ".dom"}}
        eff = _resolve_parse_for("https://example.com/b", {"selector": "s"}, [url_rule, dom_rule])
        assert eff["content_selector"] == ".dom"

    def test_no_rules_returns_base_identity(self):
        """无规则命中 → 恒返回 base **本身**（快路径，既有源逐字节不变，调用方可据 `is` 判定）。"""
        base = {"selector": "s"}
        assert _resolve_parse_for("https://example.com/a", base, []) is base
        assert _resolve_parse_for("https://example.com/a", base, None or []) is base
        # 规则存在但都不命中 → 同样返回 base
        rules = [{"domains": ["other.com"], "parse": {"selector": "x"}}]
        assert _resolve_parse_for("https://example.com/a", base, rules) is base

    def test_url_rule_stacks_over_domain_rule(self):
        """入口链接 override 叠在站点默认之上（base ∪ 域名规则 ∪ URL 规则），未声明键保留站点值。"""
        rules = [
            {"urls": ["https://example.com/a"], "parse": {"title_selector": ".t-ovr"}},
            {"domains": ["example.com"], "parse": {"content_selector": ".c-site", "title_selector": ".t-site"}},
        ]
        eff = _resolve_parse_for("https://example.com/a", {"selector": "s"}, rules)
        assert eff["content_selector"] == ".c-site"   # URL 规则没声明 → 站点默认
        assert eff["title_selector"] == ".t-ovr"      # URL 规则声明 → 盖站点默认

    def test_url_rule_needs_exact_trimmed_match(self):
        rules = [{"urls": [" https://example.com/a "], "parse": {"content_selector": ".x"}}]
        assert _match_rule_for("https://example.com/a", rules) is not None
        assert _match_rule_for("https://example.com/a/", rules) is None
        assert _match_rule_for("https://example.com/a?p=1", rules) is None


# ───────────────────────── _normalize_parse_rules：URL 规则形状 ─────────────────────────


class TestNormalizeParseRules:
    def test_url_rule_keeps_behavior_keys(self):
        """URL 规则**不剥**行为键 —— 这是「行为键随 override」的落点（天然单 URL、无跨站冲突）。"""
        out = _normalize_parse_rules([{
            "urls": [" https://example.com/a ", "https://example.com/a"],  # trim + 去重
            "parse": {"content_selector": ".c", "max_pages": 3, "include_content": False,
                      "include_title": True},
            "origin": {"site": "某站", "kind": "override"},
        }])
        assert out == [{
            "urls": ["https://example.com/a"],
            "parse": {"content_selector": ".c", "max_pages": 3,
                      "include_content": False, "include_title": True},
            "origin": {"site": "某站", "kind": "override"},
        }]

    def test_domain_rule_still_strips_behavior_keys(self):
        """域名规则维持 v0.49 语义：行为键剥除（多站路径读 base parse）。"""
        out = _normalize_parse_rules([{
            "domains": ["example.com"],
            "parse": {"content_selector": ".c", "max_pages": 3, "include_title": False},
        }])
        assert out == [{"domains": ["example.com"], "parse": {"content_selector": ".c"}}]

    def test_urls_win_over_domains_in_one_rule(self):
        """一条规则同时带 urls 与 domains 时以 urls 为准（避免一种规则两种覆盖面产生歧义）。"""
        out = _normalize_parse_rules([{
            "urls": ["https://example.com/a"], "domains": ["example.com"],
            "parse": {"content_selector": ".c", "max_pages": 3},
        }])
        assert "domains" not in out[0]
        assert out[0]["urls"] == ["https://example.com/a"]
        assert out[0]["parse"]["max_pages"] == 3  # URL 规则 → 行为键保留

    def test_empty_and_invalid_dropped(self):
        assert _normalize_parse_rules(None) == []
        assert _normalize_parse_rules([{"urls": [], "parse": {"selector": "x"}}]) == []
        assert _normalize_parse_rules([{"urls": ["https://a"], "parse": {}}]) == []
        assert _normalize_parse_rules([{"domains": [], "parse": {"selector": "x"}}]) == []


# ───────────────────────── 引擎端到端：多种子互不串（湖北回归）─────────────────────────


JSON_LIST_SEED = "https://example.com/data.json"
HTML_LIST_SEED = "https://example.com/list.html"

JSON_BODY = json.dumps({"data": [{"URL": "https://example.com/d-json"}]}, ensure_ascii=False)
HTML_BODY = ('<html><body><ul class="a">'
             '<li><a href="/d-html1">甲一</a></li>'
             '<li><a href="/d-html2">甲二</a></li>'
             '</ul></body></html>')

# Jpage 政务模板：列表体只在内嵌 XML 里，原始 HTML 的 .list 是空的（选择器在原页恒 0 命中）
_JPAGE_BODY = ('<html><body><div class="list"></div><script type="text/xml"><recordset>'
               '<record><![CDATA[<li class="item"><a href="/d-html1">甲一</a></li>]]></record>'
               '<record><![CDATA[<li class="item"><a href="/d-html2">甲二</a></li>]]></record>'
               '</recordset></script></body></html>')


def _hubei_mapping():
    return {
        "https://example.com/robots.txt": (404, ""),
        HTML_LIST_SEED: (200, HTML_BODY),
        JSON_LIST_SEED: (200, JSON_BODY),
        "https://example.com/d-html1": (200, '<html><body><div class="det"><p>正文1</p></div></body></html>'),
        "https://example.com/d-html2": (200, '<html><body><div class="det"><p>正文2</p></div></body></html>'),
        "https://example.com/d-json": (200, '<html><body><div class="det"><p>正文J</p></div></body></html>'),
    }


class TestHubeiRegression:
    """湖北事故的端到端回归：**JSON 栏目的 URL 规则不得泄漏到同域名 HTML 种子**。

    改前 override 摊平进整源 parse → `data_path=data` 套到 HTML 列表 → `extract_urls_from_json`
    对 HTML 抽 0 条 → HTML 栏目产出 0。改后 URL 规则只命中它自己那条种子。
    """

    def test_json_and_html_seeds_each_parse_by_own_profile(self, tmp_path):
        f = StubFetcher(_hubei_mapping())
        src = _src(
            seeds=[HTML_LIST_SEED, JSON_LIST_SEED],
            parse={"selector": "ul.a li a", "content_selector": ".det",
                   "pagination": "", "data_path": "", "url_field": "", "max_pages": 5},
            parse_rules=[{
                "urls": [JSON_LIST_SEED],
                "parse": {"selector": "", "data_path": "data", "url_field": "URL"},
                "origin": {"site": "某站", "kind": "override"},
            }],
        )
        items = _run(src, f, tmp_path)
        got = {i["_url"] for i in items}
        # HTML 种子按 ul.a li a 抽 2 条；JSON 种子按 data_path/url_field 抽 1 条 —— 两条链都通
        assert got == {"https://example.com/d-html1", "https://example.com/d-html2",
                       "https://example.com/d-json"}

    def test_html_seed_not_consumed_by_json_override(self, tmp_path):
        """反向断言：若 override 泄漏进 base，HTML 种子会被 JSON 解析吃成 0 条（改前的故障形态）。"""
        f = StubFetcher(_hubei_mapping())
        # 故意把 override 的 data_path 放进 **base**（模拟 v0.57 的摊平语义）→ HTML 种子抽不出链
        src = _src(
            seeds=[HTML_LIST_SEED],
            parse={"selector": "ul.a li a", "content_selector": ".det",
                   "pagination": "", "data_path": "data", "url_field": "URL", "max_pages": 5},
        )
        items = _run(src, f, tmp_path)
        assert items == []  # 证明「必须按 URL 分流」才是修复点

    def test_override_only_seed_uses_rule_without_site_default(self, tmp_path):
        """只有一条种子且带 override：base 无列表配置，全靠 URL 规则抽链。"""
        f = StubFetcher(_hubei_mapping())
        src = _src(
            seeds=[JSON_LIST_SEED],
            parse={"selector": "", "content_selector": ".det", "pagination": "",
                   "data_path": "", "url_field": "", "max_pages": 5},
            parse_rules=[{"urls": [JSON_LIST_SEED],
                          "parse": {"data_path": "data", "url_field": "URL"}}],
        )
        assert {i["_url"] for i in _run(src, f, tmp_path)} == {"https://example.com/d-json"}


# ───────────────────────── 详情页继承发现它的种子 ─────────────────────────


DETAIL_A = ('<html><body><div class="ctA"><p>A正文</p></div>'
            '<div class="ctB"><p>不该取B</p></div></body></html>')
DETAIL_B = ('<html><body><div class="ctB"><p>B正文</p></div>'
            '<div class="ctA"><p>不该取A</p></div></body></html>')


class TestDetailInheritsDiscoveringSeed:
    def test_same_host_details_use_their_lists_profile(self, tmp_path):
        """两条同域名种子各带不同 content_selector → 各自发现的详情页按**各自**的选择器抽取正文。

        改前详情按详情 URL 的 host 解析（同域名 = 同一条 host 规则）→ 两条链必有一条抽错。
        """
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/a-list": (200, '<ul class="a"><li><a href="/a1">甲</a></li></ul>'),
            "https://example.com/b-list": (200, '<ul class="b"><li><a href="/b1">乙</a></li></ul>'),
            "https://example.com/a1": (200, DETAIL_A),
            "https://example.com/b1": (200, DETAIL_B),
        })
        src = _src(
            seeds=["https://example.com/a-list", "https://example.com/b-list"],
            parse={"selector": "", "content_selector": "", "pagination": "", "max_pages": 5},
            parse_rules=[
                {"urls": ["https://example.com/a-list"],
                 "parse": {"selector": "ul.a li a", "content_selector": ".ctA"}},
                {"urls": ["https://example.com/b-list"],
                 "parse": {"selector": "ul.b li a", "content_selector": ".ctB"}},
            ],
        )
        got = {i["_url"]: i["content"] for i in _run(src, f, tmp_path)}
        assert "A正文" in got["https://example.com/a1"]
        assert "不该取B" not in got["https://example.com/a1"]
        assert "B正文" in got["https://example.com/b1"]
        assert "不该取A" not in got["https://example.com/b1"]

    def test_cross_host_detail_falls_back_to_host_rule(self, tmp_path):
        """**跨站**链接不继承 —— 落到目标站自己的域名规则（保持 v0.49 装配源既有语义）。"""
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://other.com/robots.txt": (404, ""),
            "https://example.com/list": (200, '<ul><li><a href="https://other.com/x">跨站</a></li></ul>'),
            "https://other.com/x": (200, '<div class="ctB"><p>B站正文</p></div>'),
        })
        src = _src(
            seeds=["https://example.com/list"],
            allowed_domains=["example.com", "other.com"],
            parse={"selector": "ul li a", "content_selector": ".ctA", "pagination": "", "max_pages": 5},
            parse_rules=[
                {"urls": ["https://example.com/list"], "parse": {"content_selector": ".ctA"}},
                {"domains": ["other.com"], "parse": {"content_selector": ".ctB"}},
            ],
        )
        got = {i["_url"]: i["content"] for i in _run(src, f, tmp_path)}
        assert "B站正文" in got["https://other.com/x"]  # 按目标站域名规则，而非来源链的 .ctA


# ───────────────────────── 行为键随 override ─────────────────────────


class TestBehaviorKeysRideOverride:
    def test_override_max_pages_caps_only_that_seed(self, tmp_path):
        """URL 规则声明的 max_pages 只压该条种子的翻页链（整轮预算是外层护栏）。"""
        # A 链：编号翻页 1..N；override 声明 max_pages=1 → 只抓第 1 页
        pages = {f"https://example.com/a?pn={n}": (200, f'<ul class="a"><li><a href="/a{n}">x</a></li></ul>')
                 for n in range(1, 4)}
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/a": (200, '<ul class="a"><li><a href="/a1">x</a></li></ul>'),
            **pages,
            "https://example.com/a1": (200, '<div class="d"><p>1</p></div>'),
            "https://example.com/a2": (200, '<div class="d"><p>2</p></div>'),
            "https://example.com/a3": (200, '<div class="d"><p>3</p></div>'),
        })
        src = _src(
            seeds=["https://example.com/a"],
            parse={"selector": "ul.a li a", "pagination": "?pn={n}", "content_selector": ".d",
                   "max_pages": 5},
            parse_rules=[{"urls": ["https://example.com/a"],
                          "parse": {"max_pages": 1}}],
        )
        got = {i["_url"] for i in _run(src, f, tmp_path)}
        assert got == {"https://example.com/a1"}          # 只翻第 1 页（override 的 max_pages=1）
        assert "https://example.com/a?pn=2" not in f.calls

    def test_override_include_content_off_still_emits_rows(self, tmp_path):
        """override 关正文：该链详情页仍**产出空正文行**（不是被 _emit 丢弃）——行为键真随规则。"""
        f = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, '<ul class="a"><li><a href="/d1">甲</a></li></ul>'),
            "https://example.com/d1": (200, '<div class="d"><p>正文一</p></div>'),
        })
        src = _src(
            seeds=["https://example.com/list"],
            parse={"selector": "ul.a li a", "content_selector": ".d", "pagination": "", "max_pages": 5},
            parse_rules=[{"urls": ["https://example.com/list"],
                          "parse": {"include_content": False}}],
        )
        items = _run(src, f, tmp_path)
        assert [i["_url"] for i in items] == ["https://example.com/d1"]
        assert items[0]["content"] == ""  # 正文关 → 空正文行


# ───────────────────────── 合规检查逐种子探测 ─────────────────────────


class TestSelectorCheckPerSeed:
    """`compliance._selector_check`：含 URL 规则时必须**逐种子**取该 URL 的生效解析探测 —— 跳过即失明。"""

    def _check(self, src, mapping):
        from octoever.crawl.compliance import _selector_check

        async def fake_fetcher(url, *, timeout, user_agent):
            if url not in mapping:
                raise ConnectionError("no stub")
            return mapping[url]

        return asyncio.run(_selector_check(src, fake_fetcher, 5, "OctoEverDataBot/1.0"))

    def test_heterogeneous_seeds_probed_each_with_own_parse(self):
        """HTML 种子按 HTML 选择器、JSON 种子按 data_path —— 两条都该通过（湖北场景应批得下来）。"""
        src = _src(
            seeds=[HTML_LIST_SEED, JSON_LIST_SEED],
            parse={"selector": "", "data_path": "", "url_field": ""},
            parse_rules=[{"urls": [JSON_LIST_SEED],
                          "parse": {"data_path": "data", "url_field": "URL"}},
                         {"domains": ["example.com"],
                          "parse": {"selector": "ul.a li a"}}],
        )
        ok, detail = self._check(src, {
            HTML_LIST_SEED: (200, HTML_BODY),
            JSON_LIST_SEED: (200, JSON_BODY),
        })
        assert ok is True

    def test_html_seed_fails_when_rule_would_misapply(self, tmp_path=None):
        """若某条种子的生效解析真的抽不出条目 → 明确报错并**点名该种子**（不再笼统跳过）。"""
        src = _src(
            seeds=[JSON_LIST_SEED],
            parse={"selector": "", "data_path": "", "url_field": ""},
            parse_rules=[{"urls": [JSON_LIST_SEED],
                          "parse": {"data_path": "nope", "url_field": "URL"}}],
        )
        ok, detail = self._check(src, {JSON_LIST_SEED: (200, JSON_BODY)})
        assert ok is False
        assert JSON_LIST_SEED in detail and "data_path=`nope`" in detail

    def test_pure_domain_rules_still_skip(self):
        """纯域名规则的老装配源**维持跳过**（不为它引入新的探测行为 → 不突然批不下来）。"""
        src = _src(parse={"selector": "table.rows tr"})
        src["parse_rules"] = [{"domains": ["gov.example"], "parse": {"selector": "a"}}]
        ok, detail = self._check(src, {})
        assert ok is True and "跳过" in detail

    def test_seed_without_list_parse_is_skipped_not_failed(self):
        """站点没给该种子配列表解析 → 该种子无判据，跳过而不判失败。"""
        src = _src(seeds=["https://example.com/x"], parse={"selector": "", "data_path": ""})
        ok, detail = self._check(src, {})
        assert ok is True and "跳过" in detail

    # ── Jpage 内嵌 XML 列表：合规侧必须与引擎同口径，否则「引擎抓得到、审批永远过不了」──

    def test_jpage_seed_passes_by_deriving_virtual_list(self):
        """Jpage 栏目页原 HTML 无列表 DOM → 不套派生必然 0 命中 → rejected。

        这条正是 `legacy_tls` 那个坑的同形：compliance 自建探测若不同步引擎的预处理，
        功能「看起来做完了」但源永远批不下来。
        """
        src = _src(seeds=[HTML_LIST_SEED], parse={"selector": "li.item a", "content_selector": ""})
        ok, detail = self._check(src, {HTML_LIST_SEED: (200, _JPAGE_BODY)})
        assert ok is True
        assert "Jpage" in detail and "2 个元素" in detail

    def test_jpage_seed_fails_when_explicitly_off(self):
        """显式关闭（用户自救开关）→ 合规也按原始 HTML 判，如实 0 命中、不撒谎放过。"""
        src = _src(seeds=[HTML_LIST_SEED],
                   parse={"selector": "li.item a", "content_selector": "", "embedded_list": "off"})
        ok, detail = self._check(src, {HTML_LIST_SEED: (200, _JPAGE_BODY)})
        assert ok is False
        assert "未命中" in detail

    def test_jpage_seed_skipped_for_render_source(self):
        """渲染源不派生（与引擎同条件）→ 探测侧本就只到 http 级，维持原判据。"""
        src = _src(seeds=[HTML_LIST_SEED],
                   parse={"selector": "li.item a", "content_selector": ""},
                   fetch={"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1,
                          "render": "playwright"})
        ok, detail = self._check(src, {HTML_LIST_SEED: (200, _JPAGE_BODY)})
        assert ok is False and "未命中" in detail


# ───────────────────────── runtime_parse_display 回传 URL 规则 ─────────────────────────


class TestRuntimeParseDisplayUrlRules:
    def test_url_rules_returned_separately(self):
        ds = _new_ds(name="某站", parse_default={"selector": "ul.site li a"})
        _ds_store().add_url(_STORE, ds["id"], {
            "url": "https://example.com/data.json",
            "parse_override": {"data_path": "data", "url_field": "URL"}})
        src = _cs(data_source_id=ds["id"], seeds=["https://example.com/data.json"],
                  parse={"selector": "ul.src li a"})
        got = runtime_parse_display(src, _STORE)
        assert got["mode"] == "site"
        assert got["parse"]["selector"] == "ul.site li a"      # 站点默认进 base
        assert got["from"] == {"selector": "site"}
        assert got["url_rules"][0]["urls"] == ["https://example.com/data.json"]
        assert got["url_rules"][0]["parse"] == {"data_path": "data", "url_field": "URL"}
        assert got["url_rules"][0]["origin"]["kind"] == "override"

    def test_effective_source_url_rules_flow_through_engine(self, tmp_path):
        """台账 → effective_source → 引擎：整条链路（湖北修复的完整路径）。"""
        ds = _new_ds(name="某站", parse_default={"selector": "ul.a li a", "content_selector": ".det"})
        _ds_store().add_url(_STORE, ds["id"], {
            "url": JSON_LIST_SEED, "parse_override": {"data_path": "data", "url_field": "URL"}})
        src = _cs(data_source_id=ds["id"], seeds=[HTML_LIST_SEED, JSON_LIST_SEED],
                  parse={"selector": "", "content_selector": "", "pagination": "", "max_pages": 5})
        eff = effective_source(src, _STORE)
        eff["status"], eff["enabled"] = "approved", True  # create 恒落 draft → 放行引擎准入
        f = StubFetcher(_hubei_mapping())
        items = _run(eff, f, tmp_path)
        assert {i["_url"] for i in items} == {
            "https://example.com/d-html1", "https://example.com/d-html2", "https://example.com/d-json"}

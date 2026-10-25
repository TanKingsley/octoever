"""入口链接级渲染覆盖（`urls[].fetch_override`，v0.88）的闸门。

判据咬住四件会**静默半失效**的事（都是设计稿点名的形状）：

1. **配置层白名单只有两个键**：多收一个 timeout/proxy 就是把站点风控下放到单条链接；
2. **`render=""` 是「显式关闭」不是「未声明」**：用 `or` 归一会被站点档的 `"playwright"` 吞掉，
   站点该关的链接仍开浏览器，且零报错；
3. **只带 `fetch` 的规则不能被 `_rules_of` 滤掉**：滤掉 = 界面存了、引擎看不到；
4. **未声明的链接逐字节沿用站点档**（含详情页同 host 继承 / 跨 host 不继承）。
"""

import asyncio

import pytest

from octoever.crawl.access import _url_override_rules
from octoever.crawl.data_source_store import (
    _URL_EDITABLE_KEYS, _normalize_url_fetch, get_data_source_store)
from octoever.crawl.engine import (
    _has_fetch_override, _resolve_fetch_for, _resolve_parse_for, _rules_of, run_crawl)


DS = "default"


def _rules(url="https://example.com/js", **fetch):
    return [{"urls": [url], "parse": {}, "fetch": fetch}]


# ── 配置层：白名单与「空串 = 显式关闭」 ──

class TestNormalizeUrlFetch:
    def test_只收_render_和_render_scope(self):
        """多收一个传输出口键就是另一量级的问题（设计稿 §5.2）。"""
        assert _normalize_url_fetch({
            "render": "playwright", "render_scope": "list_only",
            "timeout": 3, "proxy": "http://p", "rate_per_min": 1, "legacy_tls": True,
        }) == {"render": "playwright", "render_scope": "list_only"}

    def test_render_空串是显式关闭必须保留(self):
        """🔴 空串是合法值。判据 = 键**在不在**，不是值真不真 ——
        写成 `if v:` 就永远表达不了「站点开、这条关」。"""
        assert _normalize_url_fetch({"render": ""}) == {"render": ""}

    def test_非法渲染后端一律丢弃(self):
        """`palywright` 这类拼写错必须回落站点档，⛔ 不能当成"开着"。"""
        assert _normalize_url_fetch({"render": "palywright"}) == {}
        assert _normalize_url_fetch({"render_scope": "detail_only"}) == {}
        assert _normalize_url_fetch({"render": "off"}) == {}  # 只认 "" / playwright

    def test_非字典与空字典不落键(self):
        assert _normalize_url_fetch(None) == {}
        assert _normalize_url_fetch("playwright") == {}
        assert _normalize_url_fetch({}) == {}

    def test_键进了入口链接可编辑白名单(self):
        assert "fetch_override" in _URL_EDITABLE_KEYS


# ── 规则层：URL 规则带 fetch 子块 ──

class TestRuleLayer:
    def test_url_规则带出_fetch_子块(self):
        ds = {"name": "站", "urls": [
            {"url": "https://example.com/js",
             "fetch_override": {"render": "playwright", "render_scope": "list_only"}},
        ]}
        rules = _url_override_rules(ds, ["https://example.com/js"])
        assert rules[0]["fetch"] == {"render": "playwright", "render_scope": "list_only"}
        assert rules[0]["urls"] == ["https://example.com/js"]

    def test_只有渲染覆盖没有解析覆盖也出规则(self):
        """🔴 唯一判据是「两者之一非空」。⛔ 别照旧的 `if po:` 写，那会让纯渲染覆盖静默消失。"""
        ds = {"name": "站", "urls": [
            {"url": "https://example.com/js", "fetch_override": {"render": ""}}]}
        rules = _url_override_rules(ds, ["https://example.com/js"])
        assert len(rules) == 1
        assert rules[0]["fetch"] == {"render": ""}
        assert rules[0]["parse"] == {}

    def test_rules_of_不滤掉只带_fetch_的规则(self):
        """漏这条 = 引擎分支根本不进，per-link 分流整条失效（v0.58 的同款之坑）。"""
        src = {"parse_rules": _rules(render="playwright")}
        kept = _rules_of(src)
        assert len(kept) == 1
        assert _has_fetch_override(kept) is True
        assert _has_fetch_override(_rules_of({"parse_rules": []})) is False


# ── 解析层：URL 规则恒优先、只松两个键 ──

class TestResolveFetchFor:
    def test_未命中原样沿用站点档(self):
        rules = _rules()
        assert _resolve_fetch_for("https://example.com/other",
                                  {"render": "playwright", "render_scope": "all"}, rules) \
            == ("playwright", "all")
        assert _resolve_fetch_for("https://example.com/js",
                                  {"render": "", "render_scope": "all"}, []) \
            == ("", "all")

    def test_链接可把站点关着的渲染打开(self):
        assert _resolve_fetch_for("https://example.com/js", {"render": ""},
                                  _rules(render="playwright")) == ("playwright", "all")

    def test_链接空串可把站点开着的渲染关掉(self):
        """🔴 空串必须真能关。写成 `f.get("render") or base` 会静默回退成 playwright。"""
        assert _resolve_fetch_for("https://example.com/js", {"render": "playwright"},
                                  _rules(render="")) == ("", "all")

    def test_只声明_render_scope_时渲染开关沿用站点(self):
        assert _resolve_fetch_for("https://example.com/js", {"render": "playwright"},
                                  _rules(render_scope="list_only")) \
            == ("playwright", "list_only")

    def test_规则里混进的其它传输键一律不生效(self):
        """写入侧已拦，这里再兜一层：旧装配快照可能带脏键。"""
        rules = [{"urls": ["https://example.com/js"], "parse": {},
                  "fetch": {"render": "playwright", "timeout": 1, "proxy": "http://evil"}}]
        assert _resolve_fetch_for("https://example.com/js", {"timeout": 15}, rules) \
            == ("playwright", "all")

    def test_解析仍走原路径不受影响(self):
        rules = [{"urls": ["https://example.com/js"], "parse": {"content_selector": ".x"},
                  "fetch": {"render": "playwright"}}]
        assert _resolve_parse_for("https://example.com/js",
                                  {"content_selector": ".base"}, rules)["content_selector"] == ".x"


# ── 存储层：新增 / 更新两条写路径都落键 ──

@pytest.fixture
def tenant_row():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=DS, name=DS, database_url=""))
        session.commit()
    finally:
        session.close()


def _new_ds() -> dict:
    return get_data_source_store().create(
        DS, {"name": "渲染站点", "domain": "example.com"}, "tester")


class TestStoreWrites:
    def test_add_url_落_fetch_override(self, tenant_row):
        ds = _new_ds()
        row = get_data_source_store().add_url(DS, ds["id"], {
            "url": "https://example.com/js",
            "fetch_override": {"render": "playwright", "timeout": 1},
        })
        assert row["fetch_override"] == {"render": "playwright"}

    def test_update_url_可设置也可清除(self, tenant_row):
        ds = _new_ds()
        row = get_data_source_store().add_url(
            DS, ds["id"], {"url": "https://example.com/js"})
        store = get_data_source_store()
        store.update_url(DS, ds["id"], row["id"], {"fetch_override": {"render_scope": "list_only"}})
        got = store.get(DS, ds["id"])["urls"][0]
        assert got["fetch_override"] == {"render_scope": "list_only"}
        # 空/None = 清除（回到继承站点档）
        store.update_url(DS, ds["id"], row["id"], {"fetch_override": {}})
        assert "fetch_override" not in store.get(DS, ds["id"])["urls"][0]

    def test_update_url_不把_fetch_override_烧成布尔(self, tenant_row):
        """落进 `else: bool(patch[k])` 会存成 `True` —— 读回时 `_normalize_url_fetch` 丢弃，
        表现为「保存成功但覆盖消失」（零报错）。"""
        ds = _new_ds()
        row = get_data_source_store().add_url(
            DS, ds["id"], {"url": "https://example.com/js"})
        get_data_source_store().update_url(
            DS, ds["id"], row["id"], {"fetch_override": {"render": ""}})
        got = get_data_source_store().get(DS, ds["id"])["urls"][0]
        assert got["fetch_override"] == {"render": ""}


# ── 引擎端到端：逐 URL render + 详情同 host 继承 ──

class RenderSpyFetcher:
    def __init__(self, mapping):
        self.mapping = mapping
        self.renders = {}

    async def fetch(self, url, **kw):
        self.renders[url] = kw.get("render", "unspecified")
        return self.mapping.get(url, (404, ""))


_LIST_HTML = ('<html><head><title>列表</title></head><body>'
              '<ul><li class="item"><a href="{href}">条目</a></li></ul></body></html>')
_DETAIL_HTML = ('<html><head><title>详情</title></head><body>'
                '<div class="detail"><p>正文正文正文正文。</p></div></body></html>')


def _source(**over) -> dict:
    src = {
        "id": "cs_perlink_render", "name": "逐链接渲染", "status": "approved", "enabled": True,
        "type": "list_page",
        "seeds": ["https://example.com/static", "https://example.com/js"],
        "allowed_domains": ["example.com", "other.net"],
        "respect_robots": False,
        "fetch": {"rate_per_min": 0, "timeout": 5, "retry": 0, "render": ""},
        "parse": {"selector": "li.item a", "content_selector": ".detail", "pagination": ""},
        "parse_rules": [{"urls": ["https://example.com/js"], "parse": {},
                         "fetch": {"render": "playwright"}}],
        "raw_retention_days": 7,
    }
    src.update(over)
    return src


def test_逐链接渲染_站点关_单链接开(tmp_path):
    f = RenderSpyFetcher({
        "https://example.com/static": (200, _LIST_HTML.format(href="https://example.com/d1")),
        "https://example.com/js": (200, _LIST_HTML.format(href="https://other.net/d2")),
        "https://example.com/d1": (200, _DETAIL_HTML),
        "https://other.net/d2": (200, _DETAIL_HTML),
    })
    stats: dict = {}
    asyncio.run(run_crawl(_source(), fetcher=f, raw_root=tmp_path,
                          tenant_id=DS, stats=stats))
    # 种子按各自声明渲染；未声明的照旧静态
    assert f.renders["https://example.com/js"] is True
    assert f.renders["https://example.com/static"] is False
    # 详情页同 host 继承（那条渲染链发现的 d1 在 example.com）；跨 host 不继承
    assert f.renders["https://example.com/d1"] is True
    assert f.renders["https://other.net/d2"] is False
    # 面板判据：本次真的发起过渲染页
    assert stats.get("render_used") is True


def test_未声明覆盖的源不传_render_kwarg(tmp_path):
    """🔴 存量源必须逐字节不变 —— 单参桩（`StubFetcher`）也不能被打挂。"""
    class SingleArgFetcher:
        def __init__(self):
            self.calls = []

        async def fetch(self, url):  # ⛔ 不接受任何 kwarg
            self.calls.append(url)
            if url.endswith("/static") or url.endswith("/js"):
                return 200, _LIST_HTML.format(href="https://example.com/d1")
            return 200, _DETAIL_HTML

    f = SingleArgFetcher()
    asyncio.run(run_crawl(_source(parse_rules=[]), fetcher=f, raw_root=tmp_path,
                          tenant_id=DS))
    assert "https://example.com/js" in f.calls


def test_显式关闭覆盖站点档(tmp_path):
    """站点档开渲染、某条链接声明 `render=""` → 只有那条静态。"""
    src = _source(fetch={"rate_per_min": 0, "timeout": 5, "retry": 0, "render": "playwright"},
                  parse_rules=[{"urls": ["https://example.com/static"], "parse": {},
                                "fetch": {"render": ""}}])
    f = RenderSpyFetcher({
        "https://example.com/static": (200, _LIST_HTML.format(href="https://example.com/d1")),
        "https://example.com/js": (200, _LIST_HTML.format(href="https://example.com/d3")),
        "https://example.com/d1": (200, _DETAIL_HTML),
        "https://example.com/d3": (200, _DETAIL_HTML),
    })
    asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id=DS))
    assert f.renders["https://example.com/static"] is False
    assert f.renders["https://example.com/js"] is True

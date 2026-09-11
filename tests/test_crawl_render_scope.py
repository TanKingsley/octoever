"""渲染范围（`fetch.render_scope` = `all` | `list_only`）测试。

**病根**（2026-09-11 江西省公安厅 `gat.jiangxi.gov.cn` 类站点）：列表页由页面自身 JS 发 POST
取数后把行渲染进 DOM，详情页却是静态文章页。而 `render="playwright"` 是 **fetcher 实例级**开关
（`fetch()` 里 `if self._render:` 不看 URL、不看阶段），于是详情页也逐页开浏览器；更贵的是
渲染开着时整轮被强制串行（engine `window_n=1`）——详情页量级是列表页的百倍，代价全花在废动作上。

本特性把渲染拆到**阶段**粒度：列表/栏目页照常渲染，详情页回落静态 httpx **并拿回并发窗口**。

必须守住的四条（顺序即重要性）：

1. **默认零变化**：缺 `render_scope` 键 = `all` = 列表+详情都渲染，与历史逐字节一致；
2. `list_only` 下**只有**详情页改走静态，列表页不受影响（否则列表抓不到 = 比不做还糟）；
3. `all`/默认下详情页**不传** `render` kwarg（而不是传 True）—— 注入的抓取器桩签名多为 `fetch(url)`，
   无条件带 kwarg 会把它们全打挂（本轮就踩到过）；
4. 归一单点：站点档与源级共用 `norm_render_scope`，非法值/None 落 `all`。
"""

import asyncio

import pytest

from octoever.crawl.access import SITE_DISPLAY_KEYS, default_access, site_transport_display
from octoever.crawl.data_source_store import _normalize_access
from octoever.crawl.engine import run_crawl
from octoever.crawl.fetcher import CrawlFetcher
from octoever.crawl.source_store import (_TRANSPORT_KEYS, _normalize_fetch, _strip_transport,
                                         norm_render_scope)

_LIST = ('<html><head><title>栏目</title></head><body><ul>'
         '<li class="item"><a href="/a">甲</a></li>'
         '<li class="item"><a href="/b">乙</a></li></ul></body></html>')
_DETAIL = '<html><head><title>标题甲</title></head><body><div class="detail">正文甲。</div></body></html>'
# /b 的详情**必须与 /a 不同**：引擎按正文去重，同内容两条详情只会产出一条（与渲染范围无关）
_DETAIL_B = '<html><head><title>标题乙</title></head><body><div class="detail">正文乙。</div></body></html>'


class _RenderSpy:
    """记录每次 fetch 收到的 `render` 覆盖值。`None` = 调用方没传 kwarg（= 用实例默认）。

    引擎只在「本阶段显式关渲染」时才多传这个 kwarg，故 **None 与 False 的区别就是本特性的全部语义**：
    None = 走实例默认（渲染开则渲染）；False = 本次强制静态。
    """

    def __init__(self, mapping):
        self.mapping = mapping
        self.calls: list[tuple[str, object]] = []

    async def fetch(self, url, render=None):
        self.calls.append((url, render))
        return self.mapping.get(url, (404, ""))


def _src(**over):
    src = {
        "id": "cs_scopetest", "name": "渲染范围测试源", "status": "approved", "enabled": True,
        "type": "list_page", "seeds": ["https://example.com/list"],
        "allowed_domains": ["example.com"], "respect_robots": True,
        "user_agent": "OctoEverDataBot/1.0",
        "fetch": {"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1},
        "parse": {"selector": "li.item a", "content_selector": ".detail", "pagination": ""},
        "raw_retention_days": 7,
    }
    src.update(over)
    return src


def _spy(render="playwright"):
    return _RenderSpy({
        "https://example.com/robots.txt": (404, ""),
        "https://example.com/list": (200, _LIST),
        "https://example.com/a": (200, _DETAIL),
        "https://example.com/b": (200, _DETAIL_B),
    })


def _render_overrides(f):
    return {u: r for u, r in f.calls}


# ── 归一单点 ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expect", [
    (None, "all"), ("", "all"), ("all", "all"), ("ALL", "all"),
    ("bogus", "all"), ("detail_only", "all"),
    ("list_only", "list_only"), ("LIST_ONLY", "list_only"), (" list_only ", "list_only"),
])
def test_norm_render_scope(raw, expect):
    """只有显式 `list_only` 才非默认 —— 拼错/未知枚举一律落 all（宁可多渲染，不可漏渲染）。"""
    assert norm_render_scope(raw) == expect


def test_normalize_fetch_defaults_to_all():
    assert _normalize_fetch({})["render_scope"] == "all"
    assert _normalize_fetch({"render_scope": "list_only"})["render_scope"] == "list_only"
    assert _normalize_fetch({"render_scope": "bogus"})["render_scope"] == "all"


def test_normalize_access_defaults_to_all():
    assert _normalize_access({})["render_scope"] == "all"
    assert _normalize_access({"render_scope": "list_only"})["render_scope"] == "list_only"
    assert _normalize_access({"render_scope": "bogus"})["render_scope"] == "all"


def test_default_access_declares_render_scope():
    """存量站点 access 里没有这个键 → `effective_source` 回退 DEFAULT_ACCESS，必须存在且为 all。"""
    assert default_access()["render_scope"] == "all"


# ── 站点权威链（与 render 同族，不能只上收开关不上收范围）──────────────────

def test_render_scope_is_transport_key():
    assert "render_scope" in _TRANSPORT_KEYS, "站点档是这个键的权威，必须在上收清单里"


def test_strip_transport_drops_render_scope():
    """已归属源的 fetch 会被剥离传输键 → render_scope 同被剥（由站点档合并回来）。"""
    out = _strip_transport({"render": "playwright", "render_scope": "list_only",
                            "cookies": {"a": "b"}})
    assert "render_scope" not in out and "render" not in out
    assert out["cookies"] == {"a": "b"}, "会话凭据属源级，不剥"


def test_site_display_includes_render_scope():
    """只读回显块要带上范围 —— 否则前端「随站点」行显示不出真实生效值。"""
    assert "render_scope" in SITE_DISPLAY_KEYS
    assert site_transport_display({})["render_scope"] == "all"


# ── fetcher 逐次覆盖 ───────────────────────────────────────────────────────

def test_fetcher_per_call_render_override(monkeypatch):
    """逐次覆盖只作用于**本次**调用；不传 kwarg 时行为与历史逐字节一致。"""
    f = CrawlFetcher(render="playwright")
    seen: list[tuple[str, str]] = []

    async def _render(url):
        seen.append(("render", url))
        return 200, "R"

    async def _http(url):
        seen.append(("http", url))
        return 200, "H"

    monkeypatch.setattr(f, "_render_fetch", _render)
    monkeypatch.setattr(f, "_http_fetch", _http)

    assert asyncio.run(f.fetch("u1")) == (200, "R")                    # 默认 → 实例配置（渲染）
    assert asyncio.run(f.fetch("u2", render=False)) == (200, "H")      # 显式关 → 静态
    assert asyncio.run(f.fetch("u3")) == (200, "R")                    # 覆盖不外溢到后续调用
    assert seen == [("render", "u1"), ("http", "u2"), ("render", "u3")]


def test_fetcher_static_instance_stays_static():
    """静态源（render 为空）：传不传 render=False 都是静态，且绝不去初始化 renderer。"""
    f = CrawlFetcher(render="")
    assert f._render == ""
    assert f._renderer is None


# ── 引擎分阶段接线 ─────────────────────────────────────────────────────────

def test_list_only_renders_list_but_not_details(tmp_path):
    """本特性的核心断言：列表页照常渲染，详情页显式关渲染 —— 且产出不受影响。"""
    f = _spy()
    src = _src(fetch={"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1,
                      "render": "playwright", "render_scope": "list_only"})
    items = asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id="default"))

    assert len(items) == 2, "详情页走静态也必须照常抽到正文（否则等于把功能关了）"
    over = _render_overrides(f)
    assert over["https://example.com/list"] is None, "列表页照常渲染（用实例默认）"
    assert over["https://example.com/a"] is False, "详情页必须显式关渲染"
    assert over["https://example.com/b"] is False


@pytest.mark.parametrize("scope", [None, "all"])
def test_scope_all_and_default_keep_details_on_instance_default(tmp_path, scope):
    """回归：`all` 与**缺键**（存量源）都必须与改动前逐字节一致 —— 详情页不传 kwarg。"""
    f = _spy()
    fetch = {"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1, "render": "playwright"}
    if scope is not None:
        fetch["render_scope"] = scope
    items = asyncio.run(run_crawl(_src(fetch=fetch), fetcher=f, raw_root=tmp_path,
                                  tenant_id="default"))

    assert len(items) == 2
    over = _render_overrides(f)
    assert over["https://example.com/a"] is None, "all/缺键时详情页不传 kwarg（不是传 True）"
    assert over["https://example.com/b"] is None


def test_static_source_detail_never_passes_kwarg(tmp_path):
    """静态源（render 为空）：详情阶段也不传 kwarg（render 为假 → 传 None）→ 与历史等价。"""
    f = _spy()
    fetch = {"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1, "render": ""}
    items = asyncio.run(run_crawl(_src(fetch=fetch), fetcher=f, raw_root=tmp_path,
                                  tenant_id="default"))
    assert len(items) == 2
    assert _render_overrides(f)["https://example.com/a"] is None


def test_list_only_with_concurrency_restores_detail_window(tmp_path, monkeypatch):
    """「仅列表页」的另一半收益：详情阶段拿回并发窗口（渲染开着时 window_n 恒 1）。

    用带延迟的桩量真并发峰值：详情页静态时窗口应为 `crawl_concurrency` 而不是 1。
    """
    monkeypatch.setattr("octoever.config.settings.crawl_concurrency", 4)
    peak = 0

    class _SlowSpy(_RenderSpy):
        def __init__(self, mapping):
            super().__init__(mapping)
            self._active = 0

        async def fetch(self, url, render=None):
            nonlocal peak
            self._active += 1
            peak = max(peak, self._active)
            try:
                await asyncio.sleep(0.02)
                return await super().fetch(url, render=render)
            finally:
                self._active -= 1

    f = _SlowSpy({
        "https://example.com/robots.txt": (404, ""),
        "https://example.com/list": (200, _LIST),
        "https://example.com/a": (200, _DETAIL),
        "https://example.com/b": (200, _DETAIL_B),
    })
    src = _src(fetch={"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1,
                      "render": "playwright", "render_scope": "list_only"})
    asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id="default"))
    assert peak >= 2, "仅列表页渲染时详情阶段必须恢复并发（否则串行约束白留着）"

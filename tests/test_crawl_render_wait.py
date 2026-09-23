"""JS 渲染取帧稳定化（v0.37）render_wait —— 各接缝单测。

链路：config 默认 → engine 读/钳（_render_wait_of）→ CrawlFetcher 存 → _render_fetch 转发 →
renderer 有界 networkidle 等待（预算内等数据落地、超时不挂死）。另覆盖 source_store 持久化与
preview cache key 区分。playwright 相关全用桩，不要求环境安装 playwright。
"""

import asyncio

from octoever.crawl.engine import run_crawl


def _engine_src(fetch_over=None):
    """最小单页源（render 开，渲染等待各场景用 fetch_over 覆盖）。"""
    fetch = {"rate_per_min": 0, "timeout": 5, "retry": 1, "render": "playwright"}
    if fetch_over:
        fetch.update(fetch_over)
    return {
        "id": "cs_rwtest", "name": "渲染等待测试源", "status": "approved", "enabled": True,
        "type": "single_page", "seeds": ["https://example.com/page"],
        "allowed_domains": ["example.com"], "respect_robots": False,
        "user_agent": "OctoEverDataBot/1.0",
        "fetch": fetch, "parse": {"selector": "", "content_selector": "", "pagination": ""},
        "raw_retention_days": 7,
    }


class _RecFetcher:
    """记下构造 kwargs 的 CrawlFetcher 替身：fetch 恒定回 200（robots 亦然），close 无副作用。"""

    def __init__(self, **kw):
        self.kw = kw

    async def fetch(self, url):
        return 200, "<html>ok</html>"

    async def close(self):
        pass


def _engine_kwargs(monkeypatch, tmp_path, fetch_over=None, default=None):
    """跑一遍 run_crawl（render 源），返回捕获到的 CrawlFetcher 构造 kwargs + 日志。"""
    import octoever.crawl.engine as eng
    seen = {}

    class Rec(_RecFetcher):
        def __init__(self, **kw):
            seen["kw"] = kw
            super().__init__(**kw)

    monkeypatch.setattr(eng, "CrawlFetcher", Rec)
    if default is not None:
        monkeypatch.setattr(eng.settings, "crawl_render_wait_default", default)
    logs = []
    asyncio.run(run_crawl(
        _engine_src(fetch_over),
        raw_root=str(tmp_path), tenant_id="default", rate_per_min=0,
        emit_log=lambda lv, msg: logs.append(f"{lv} {msg}"),
    ))
    return seen["kw"], logs


class TestEngineRenderWait:
    def test_fetch_cfg_missing_render_wait_falls_back_to_settings(self, monkeypatch, tmp_path):
        kw, logs = _engine_kwargs(monkeypatch, tmp_path, default=5.0)  # render 开、未配 render_wait
        assert kw["render_wait"] == 5.0
        assert any(l.startswith("INFO") and "networkidle" in l for l in logs), "应 emit 稳定化 INFO 日志"

    def test_explicit_render_wait_wins(self, monkeypatch, tmp_path):
        kw, _ = _engine_kwargs(monkeypatch, tmp_path, fetch_over={"render_wait": 5})
        assert kw["render_wait"] == 5.0

    def test_explicit_zero_disables(self, monkeypatch, tmp_path):
        kw, logs = _engine_kwargs(monkeypatch, tmp_path, fetch_over={"render_wait": 0})
        assert kw["render_wait"] == 0.0
        assert not any("networkidle" in l for l in logs), "render_wait=0 不应 emit 稳定化日志"

    def test_garbage_render_wait_falls_back(self, monkeypatch, tmp_path):
        kw, _ = _engine_kwargs(monkeypatch, tmp_path, fetch_over={"render_wait": "abc"})
        assert kw["render_wait"] == 15.0  # 垃圾值 → 全局默认（未 monkeypatch → config 默认 15）

    def test_render_wait_capped_at_30(self, monkeypatch, tmp_path):
        kw, _ = _engine_kwargs(monkeypatch, tmp_path, fetch_over={"render_wait": 99})
        assert kw["render_wait"] == 30.0


class TestFetcherForwardsRenderWait:
    def test_forwarded_to_renderer(self, monkeypatch):
        import octoever.crawl.renderer as renderer_mod
        from octoever.crawl.fetcher import CrawlFetcher
        seen = {}

        class StubRenderer:
            async def fetch(self, url, *, timeout=15.0, render_wait=0.0):
                seen["timeout"] = timeout
                seen["render_wait"] = render_wait
                return 200, "<html>x</html>"

            async def close(self):
                pass

        monkeypatch.setattr(renderer_mod, "PlaywrightRenderer", StubRenderer)

        async def run(rw=None, configured=True):
            f = CrawlFetcher(render="playwright", timeout=7.0,
                             **({"render_wait": rw} if configured else {}))
            try:
                await f.fetch("https://example.com/x")
            finally:
                await f.close()

        asyncio.run(run(3))
        assert seen == {"timeout": 7.0, "render_wait": 3}
        asyncio.run(run(0))
        assert seen["render_wait"] == 0, "显式 0 必须原样转发（不能被吞成默认）"
        seen.clear()
        asyncio.run(run(configured=False))
        assert seen["render_wait"] == 0, "未配置 → 默认 0（domcontentloaded 即取行为不变）"


class _FakePage:
    """只实现 `fetch` 实际用到的那几口：on / goto / wait_for_load_state / content / close。

    🔴 `on` **必须存在**：`fa95bef`（渲染抓取如实回传 HTTP 状态）让 `renderer.fetch` 一进来
    就 `page.on("response", ...)`，而这一个文件里的替身当时漏了它 ⇒ 这个类的四条用例
    （`TestRendererBoundedWait`）从那天起一直红，红的原因与它们要测的"等待预算"毫无关系。
    本类**不触发**回调（这些用例只断言等待行为，不关心状态）—— 真要验状态回传的替身在
    `tests/test_crawl_renderer.py`，那里的 `_FakePage` 会 `_fire`。
    """

    def __init__(self, wait_error=None):
        self.calls = []
        self.error = wait_error
        self.handlers = []

    def on(self, event, fn):
        if event == "response":
            self.handlers.append(fn)

    async def goto(self, url, *, wait_until=None, timeout=None):
        self.calls.append(("goto", wait_until, timeout))

    async def wait_for_load_state(self, state, *, timeout=None):
        self.calls.append(("wait", state, timeout))
        if self.error:
            raise self.error

    async def content(self):
        self.calls.append(("content",))
        return "<html>data</html>"

    async def close(self):
        pass


class _FakeBrowser:
    def __init__(self, page):
        self.page = page

    async def new_page(self):
        return self.page


class TestRendererBoundedWait:
    """fake page 验证取帧时机：goto(domcontentloaded) → 可选 networkidle → content。"""

    def _run(self, render_wait, wait_error=None):
        from octoever.crawl.renderer import PlaywrightRenderer

        page = _FakePage(wait_error)
        r = PlaywrightRenderer()
        r._browser = _FakeBrowser(page)  # 绕过 _ensure 真实启动 chromium
        status, html = asyncio.run(r.fetch("https://example.com/x", timeout=3.0, render_wait=render_wait))
        return page, status, html

    def test_waits_networkidle_then_content(self):
        page, status, html = self._run(5)
        assert status == 200 and html == "<html>data</html>"
        assert page.calls[0] == ("goto", "domcontentloaded", 3000)
        assert ("wait", "networkidle", 5000) in page.calls
        assert page.calls[-1] == ("content",)

    def test_wait_timeout_still_returns_dom(self):
        page, status, html = self._run(2, wait_error=TimeoutError("idle 超时"))
        assert status == 200 and html == "<html>data</html>", "预算耗尽静默继续，不打断采集"

    def test_zero_wait_skips_wait(self):
        page, _, _ = self._run(0)
        assert [c[0] for c in page.calls] == ["goto", "content"], "render_wait<=0 保持 domcontentloaded 即取"

    def test_negative_wait_skips_wait(self):
        page, _, _ = self._run(-1)
        assert [c[0] for c in page.calls] == ["goto", "content"]


class TestSourceStoreNormalizeRenderWait:
    def _norm(self, fetch):
        from octoever.crawl.source_store import _normalize_fetch
        return _normalize_fetch(fetch)

    def test_missing_defaults_15(self):
        assert self._norm({"render": "playwright"})["render_wait"] == 15

    def test_zero_preserved(self):
        assert self._norm({"render_wait": 0})["render_wait"] == 0

    def test_clamped_to_30(self):
        assert self._norm({"render_wait": 99})["render_wait"] == 30

    def test_garbage_falls_back_to_15(self):
        assert self._norm({"render_wait": "x"})["render_wait"] == 15


class TestPreviewCacheKeyRenderWait:
    """不同渲染等待 → 不同快照（缓存 key 自动区分，无需改 preview_cache）。"""

    def _req(self, render_wait):
        return {
            "type": "single_page",
            "seeds": ["https://example.com/a"],
            "allowed_domains": ["example.com"],
            "fetch": {"render": "playwright", "render_wait": render_wait},
            "parse": {"selector": "", "content_selector": ".detail", "pagination": ""},
        }

    def test_distinct_by_render_wait(self):
        import octoever.crawl.preview_cache as pc
        keys = {pc.cache_key("t", "u", self._req(rw), 5, "playwright") for rw in (0, 2, 5)}
        assert len(keys) == 3, "render_wait 0/2/5 必须落不同缓存 key"

    def test_same_render_wait_stable(self):
        import octoever.crawl.preview_cache as pc
        a = pc.cache_key("t", "u", self._req(2), 5, "playwright")
        b = pc.cache_key("t", "u", self._req(2), 5, "playwright")
        assert a == b

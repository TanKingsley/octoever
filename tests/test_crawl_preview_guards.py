"""试抓预览 P3 护栏测试 —— 每用户限流(429) / 10s 硬超时 / Redis 快照缓存 / 0 命中诊断 / 渲染并发 ≤5。

被测代码：
- crawl/preview_limits.py（每用户内存滑动窗口：静态 10/min · 渲染 3/min）
- crawl/preview_cache.py（快照缓存 key + 薄包）＋ routes 缓存命中早返
- crawl/preview_diagnosis.py（0 命中归因纯函数）
- routes.preview_crawl 新守卫序（限流 → 缓存 → 10s 超时 → 诊断）
- fetcher._render_fetch 渲染并发 ≤5 + degrade 信号

隔离约定：模块 autouse `_guard_off` 把所有 preview 的缓存打 no-op 并清零限流窗口；
需要「真缓存命中」/「可控窗口」的用例在函数内二次 monkeypatch 覆盖。
"""

import asyncio

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

STORE = "default"
_ROLE_OF = {"gp_editor": "editor", "gp_sa": "super_admin"}


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=STORE, name=STORE, database_url=""))
        session.commit()
    finally:
        session.close()


@pytest.fixture(autouse=True)
def _guard_off(monkeypatch):
    """默认把 preview 缓存打 no-op（防真实 Redis 快照跨用例复用）+ 限流窗口每用例清零。"""
    import octoever.crawl.routes as routes
    from octoever.crawl import preview_limits
    monkeypatch.setattr(routes, "preview_cache_get", lambda key: None)
    monkeypatch.setattr(routes, "preview_cache_set", lambda *a, **k: False)
    preview_limits.reset()


@pytest.fixture
def _jwt_secret(monkeypatch):
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "jwt_secret", "test-secret-preview-guards")


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("gp_editor", "Guard@12345", STORE, role="editor")
    UserStore().create("gp_sa", "GuardSa@12345", STORE, role="super_admin")


def _tok(user: str):
    from octoever.auth.jwt_handler import create_token
    return create_token(user, STORE, _ROLE_OF[user])


def _client(user: str = "gp_editor"):
    return TestClient(app, headers={"Authorization": f"Bearer {_tok(user)}"})


def _sample(**over):
    item = {
        "name": "护栏预览源",
        "type": "list_page",
        "seeds": ["https://example.com/items"],
        "allowed_domains": ["example.com"],
        "parse": {"selector": "li.item a", "content_selector": "", "pagination": "",
                  "data_path": "", "url_field": ""},
    }
    item.update(over)
    return item


async def _fake_run_ok(*a, **kw):
    return []


# ───────────────────────── 每用户限流（preview_limits 纯函数） ─────────────────────────

class TestRateLimitUnit:
    def test_static_11th_raises(self):
        import octoever.crawl.preview_limits as pl
        pl.reset()
        for _ in range(pl.STATIC_BUCKET):
            pl.allow_preview("t", "u1", uses_render=False)
        with pytest.raises(pl.RateLimitedError) as ei:
            pl.allow_preview("t", "u1", uses_render=False)
        assert ei.value.retry_after > 0
        assert "轻量静态" in ei.value.message

    def test_render_bucket_separate_from_static(self):
        """渲染请求同时占静态 + 渲染两桶：3 次渲染 + 后续静态把静态桶打满前，渲染桶先触发 429。"""
        import octoever.crawl.preview_limits as pl
        pl.reset()
        for _ in range(pl.RENDER_BUCKET):
            pl.allow_preview("t", "u2", uses_render=True)
        # 第 4 次渲染 → 渲染桶满
        with pytest.raises(pl.RateLimitedError) as ei:
            pl.allow_preview("t", "u2", uses_render=True)
        assert "浏览器渲染" in ei.value.message
        # 静态请求仍可用（静态桶只被 3 次渲染消耗，< 10）
        pl.allow_preview("t", "u2", uses_render=False)

    def test_render_consumes_static_too(self):
        import octoever.crawl.preview_limits as pl
        pl.reset()
        # 9 次纯静态 + 1 次渲染 = 静态 10/10 → 下一个静态也 429
        for _ in range(pl.STATIC_BUCKET - 1):
            pl.allow_preview("t", "u3", uses_render=False)
        pl.allow_preview("t", "u3", uses_render=True)  # 静态第 10 次
        with pytest.raises(pl.RateLimitedError):
            pl.allow_preview("t", "u3", uses_render=False)

    def test_isolated_by_user_and_tenant(self):
        import octoever.crawl.preview_limits as pl
        pl.reset()
        for _ in range(pl.STATIC_BUCKET):
            pl.allow_preview("t1", "busy", uses_render=False)
        with pytest.raises(pl.RateLimitedError):
            pl.allow_preview("t1", "busy", uses_render=False)
        # 另一用户 / 另一租户不受影响
        pl.allow_preview("t1", "other", uses_render=False)
        pl.allow_preview("t2", "busy", uses_render=False)

    def test_window_recovers_after_expiry(self, monkeypatch):
        import octoever.crawl.preview_limits as pl
        clock = [1000.0]
        monkeypatch.setattr(pl, "_now", lambda: clock[0])
        pl.reset()
        for _ in range(pl.STATIC_BUCKET):
            pl.allow_preview("t", "u4", uses_render=False)
        with pytest.raises(pl.RateLimitedError):
            pl.allow_preview("t", "u4", uses_render=False)
        clock[0] += pl.WINDOW_SECONDS + 1  # 整窗滑出 → 放行
        pl.allow_preview("t", "u4", uses_render=False)

    def test_reset_clears(self):
        import octoever.crawl.preview_limits as pl
        pl.reset()
        for _ in range(pl.STATIC_BUCKET):
            pl.allow_preview("t", "u5", uses_render=False)
        with pytest.raises(pl.RateLimitedError):
            pl.allow_preview("t", "u5", uses_render=False)
        pl.reset()
        pl.allow_preview("t", "u5", uses_render=False)  # 清零后可继续


# ───────────────────────── 每用户限流（routes 集成：HTTP 429） ─────────────────────────

class TestRateLimitRoute:
    def test_static_11th_returns_429(self, _users, monkeypatch):
        calls = []

        async def _counting(*a, **kw):
            calls.append(1)
            return await _fake_run_ok(*a, **kw)

        monkeypatch.setattr("octoever.crawl.routes.run_crawl", _counting)
        c = _client("gp_editor")
        for _ in range(10):
            r = c.post("/api/v1/crawl/preview", json=_sample())
            assert r.status_code == 200, r.text
        r11 = c.post("/api/v1/crawl/preview", json=_sample())
        assert r11.status_code == 429
        assert "试抓预览过于频繁" in r11.json()["detail"]
        assert int(r11.headers.get("retry-after", "0")) > 0
        assert len(calls) == 10, "429 不应吞成 200 ok:False，也不应触发 run_crawl"

    def test_render_4th_returns_429(self, _users, monkeypatch):
        monkeypatch.setattr("octoever.crawl.routes.run_crawl", _fake_run_ok)
        c = _client("gp_editor")
        for _ in range(3):
            r = c.post("/api/v1/crawl/preview", json=_sample(force_render="playwright"))
            assert r.status_code == 200, r.text
        r4 = c.post("/api/v1/crawl/preview", json=_sample(force_render="playwright"))
        assert r4.status_code == 429
        assert "浏览器渲染" in r4.json()["detail"]

    def test_limit_isolation_between_users(self, _users, monkeypatch):
        monkeypatch.setattr("octoever.crawl.routes.run_crawl", _fake_run_ok)
        a = _client("gp_editor")
        for _ in range(10):
            assert a.post("/api/v1/crawl/preview", json=_sample()).status_code == 200
        assert a.post("/api/v1/crawl/preview", json=_sample()).status_code == 429
        # 同一租户另一 editor 独立额度 → 仍可预览
        from octoever.auth.user_store import UserStore
        UserStore().create("gp_editor2", "Guard2@12345", STORE, role="editor")
        _ROLE_OF["gp_editor2"] = "editor"
        b = _client("gp_editor2")
        assert b.post("/api/v1/crawl/preview", json=_sample()).status_code == 200


# ───────────────────────── 10s 硬超时 ─────────────────────────

class TestTimeout:
    def test_slow_run_returns_timeout_ok_false(self, _users, monkeypatch):
        import octoever.crawl.routes as routes
        monkeypatch.setattr(routes, "_PREVIEW_TIMEOUT_SECONDS", 0.05)

        async def slow(*a, **kw):
            kw["stats"]["fetched"] = 1  # 模拟超时前已抓了 1 次
            await asyncio.sleep(0.5)    # 远超预算 → wait_for 取消

        monkeypatch.setattr("octoever.crawl.routes.run_crawl", slow)
        r = _client("gp_editor").post("/api/v1/crawl/preview", json=_sample())
        assert r.status_code == 200  # 超时按业务失败回，不抛 500
        body = r.json()
        assert body["ok"] is False
        assert "超时" in body["message"]
        assert body["fetched"] == 1  # 中途进度保留

    def test_fast_run_still_ok(self, _users, monkeypatch):
        import octoever.crawl.routes as routes
        monkeypatch.setattr(routes, "_PREVIEW_TIMEOUT_SECONDS", 0.05)

        async def fast(*a, **kw):
            return [{"_url": "https://example.com/a", "_title": "A", "content": "C"}]

        monkeypatch.setattr("octoever.crawl.routes.run_crawl", fast)
        r = _client("gp_editor").post("/api/v1/crawl/preview", json=_sample())
        assert r.status_code == 200
        assert r.json()["ok"] is True

    def test_render_mode_uses_render_wall_not_static(self, _users, monkeypatch):
        """渲染模式超时墙走 settings.crawl_preview_render_timeout_seconds（v0.37.2），非静态 10s 常量。

        静态墙故意调大到 100s：若路由误用静态墙，slow 睡 0.5s 后返回 None → 走通用 except（非超时）；
        只有正确用渲染墙（0.05s）才会在 wait_for 处被切 → ok:False + 超时文案。
        """
        import octoever.crawl.routes as routes
        monkeypatch.setattr(routes, "_PREVIEW_TIMEOUT_SECONDS", 100.0)
        monkeypatch.setattr(routes.settings, "crawl_preview_render_timeout_seconds", 0.05)

        async def slow(*a, **kw):
            kw["stats"]["fetched"] = 1
            await asyncio.sleep(0.5)  # 远超渲染墙 → wait_for 取消

        monkeypatch.setattr("octoever.crawl.routes.run_crawl", slow)
        r = _client("gp_editor").post("/api/v1/crawl/preview",
                                      json=_sample(fetch={"render": "playwright"}))
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is False
        assert "超时" in body["message"]  # 渲染墙被命中 → 超时回，而非通用异常
        assert body["fetched"] == 1      # 中途进度保留


# ───────────────────────── 渲染模式单页超时地板（v0.37.2） ─────────────────────────

class TestRenderPageTimeoutFloor:
    """browser 预览把单页 goto 超时垫到 60s 地板（引擎逐页超时=fetch.timeout，缺省 15s 撞墙）。

    只对 uses_render 生效；显式已 ≥60s 不降；静态模式不动。改动仅本次 run_source
    （effective_source 已 deepcopy），不落库、不碰站点/源配置。
    """

    def _floor(self, monkeypatch):
        seen = {}

        async def cap(source, *a, **kw):
            seen["src"] = source
            return [{"_url": "https://example.com/a", "_title": "A", "content": "C"}]

        monkeypatch.setattr("octoever.crawl.routes.run_crawl", cap)
        return seen

    def test_render_absent_timeout_floored_to_60(self, _users, monkeypatch):
        seen = self._floor(monkeypatch)
        r = _client("gp_editor").post("/api/v1/crawl/preview",
                                      json=_sample(fetch={"render": "playwright"}))
        assert r.status_code == 200 and r.json()["ok"] is True
        assert (seen["src"].get("fetch") or {}).get("timeout") == 60.0, \
            "render 预览且源无显式超时 → 单页超时须垫到地板 60s"

    def test_render_preserves_explicit_larger_timeout(self, _users, monkeypatch):
        seen = self._floor(monkeypatch)
        r = _client("gp_editor").post("/api/v1/crawl/preview",
                                      json=_sample(fetch={"render": "playwright", "timeout": 90}))
        assert r.status_code == 200
        assert (seen["src"].get("fetch") or {}).get("timeout") == 90, "显式 90s > 地板 → 不应被下调"

    def test_static_mode_untouched(self, _users, monkeypatch):
        seen = self._floor(monkeypatch)
        r = _client("gp_editor").post("/api/v1/crawl/preview", json=_sample())
        assert r.status_code == 200
        assert (seen["src"].get("fetch") or {}).get("timeout") is None, "静态模式不垫超时地板"


# ───────────────────────── Redis 快照缓存 ─────────────────────────

class TestCache:
    def test_key_stability(self):
        from octoever.crawl.preview_cache import cache_key
        base = {"name": "x", "type": "list_page", "seeds": ["https://example.com/a", "https://example.com/b"],
                "allowed_domains": ["example.com"], "parse": {"selector": "li a", "pagination": ""}}
        # 种子乱序 / 无关噪音键 → 同 key
        k1 = cache_key("t", "u", base, 5, "")
        k2 = cache_key("t", "u", {**base, "seeds": ["https://example.com/b", "https://example.com/a"],
                                  "name": "另一个名字", "description": "噪音"}, 5, "")
        assert k1 == k2
        # 用户 / 渲染方式 / fetch_limit 不同 → 不同 key（跨用户会话、渲染结果都不可复用）
        assert cache_key("t", "u2", base, 5, "") != k1
        assert cache_key("t", "u", base, 5, "playwright") != k1
        assert cache_key("t", "u", base, 3, "") != k1
        # 影响抓取的字段不同 → 不同 key
        assert cache_key("t", "u", {**base, "parse": {"selector": "div.x", "pagination": ""}}, 5, "") != k1

    def test_hit_returns_cached_no_rerun(self, _users, monkeypatch):
        import octoever.crawl.routes as routes
        calls = []

        async def should_not_run(*a, **kw):
            calls.append(1)
            raise AssertionError("缓存命中不应重跑 run_crawl")

        monkeypatch.setattr("octoever.crawl.routes.run_crawl", should_not_run)
        monkeypatch.setattr(routes, "preview_cache_get", lambda key: {
            "ok": True, "fetched": 2, "count": 1,
            "items": [{"url": "https://example.com/x", "title": "缓存条目", "content": "来自缓存"}],
            "html": "<html>缓存</html>", "html_url": "", "logs": []})
        r = _client("gp_editor").post("/api/v1/crawl/preview", json=_sample())
        assert r.status_code == 200
        body = r.json()
        assert body["cached"] is True
        assert body["items"][0]["title"] == "缓存条目"
        assert calls == [], "缓存命中必须短路 run_crawl"

    def test_cache_disabled_no_op_reruns(self, _users, monkeypatch):
        calls = []

        async def _counting(*a, **kw):
            calls.append(1)
            return []

        monkeypatch.setattr("octoever.crawl.routes.run_crawl", _counting)
        c = _client("gp_editor")
        for _ in range(2):
            assert c.post("/api/v1/crawl/preview", json=_sample()).status_code == 200
        assert len(calls) == 2, "缓存打 no-op 时相同请求也应每次真跑"

    def test_no_cache_field_not_in_cache_key(self):
        """no_cache 只控制是否读快照，不参与缓存 key（与自动请求同 key，绕读不污染）。"""
        from octoever.crawl.preview_cache import cache_key
        base = _sample()
        assert cache_key("t", "u", base, 5, "") == cache_key("t", "u", {**base, "no_cache": True}, 5, "")

    def test_manual_no_cache_bypasses_snapshot(self, _users, monkeypatch):
        """手动「重新抓取」(no_cache=true)：无视已有 ok 快照真打目标页，ok 后仍写回快照。"""
        import octoever.crawl.routes as routes
        calls, writes = [], []

        async def cap(*a, **kw):
            calls.append(1)
            return [{"_url": "https://example.com/x", "_title": "真抓", "content": "C"}]

        monkeypatch.setattr("octoever.crawl.routes.run_crawl", cap)
        monkeypatch.setattr(routes, "preview_cache_get", lambda key: {  # 已有 5min ok 快照
            "ok": True, "fetched": 9, "count": 9,
            "items": [{"url": "https://example.com/x", "title": "旧快照", "content": "old"}],
            "html": "", "html_url": "", "logs": []})
        monkeypatch.setattr(routes, "preview_cache_set", lambda *a, **k: writes.append(a))
        r = _client("gp_editor").post("/api/v1/crawl/preview",
                                      json=_sample(fetch={"render": "playwright"}, no_cache=True))
        assert r.status_code == 200
        body = r.json()
        assert body.get("cached") is not True
        assert body["ok"] is True
        assert body["items"][0]["title"] == "真抓", "手动 no_cache 必须真抓，不得复用旧快照"
        assert len(calls) == 1 and len(writes) == 1, "强抓仍真跑且 ok 后写回快照"


# ───────────────────────── 0 命中诊断（纯函数） ─────────────────────────

class TestDiagnosis:
    def _d(self, stats=None, logs=None, **kw):
        from octoever.crawl.preview_diagnosis import diagnose_zero_hits
        return diagnose_zero_hits(stats=stats, logs=logs, **kw)

    def test_robots_blocked(self):
        out = self._d(stats={"fetched": 0},
                      logs=["WARN 跳过：robots.txt 禁止 https://example.com/a"])
        assert out["kind"] == "blocked"
        assert "robots.txt" in out["message"]

    def test_blacklist_blocked(self):
        out = self._d(stats={"fetched": 0},
                      logs=["WARN 跳过：目标域命中全局域名黑名单 https://evil.com/a"])
        assert out["kind"] == "blocked"
        assert "黑名单" in out["message"]

    def test_render_degraded_when_requested(self):
        out = self._d(stats={"fetched": 0}, logs=[], render_requested=True, render_degraded=True)
        assert out["kind"] == "render_degraded"
        assert "降级" in out["message"]

    def test_degraded_flag_from_stats(self):
        # 引擎收尾把 degrade 写进 stats.render_degraded → 诊断只看 stats 也能归因
        out = self._d(stats={"fetched": 0, "render_degraded": True}, logs=[], render_requested=True)
        assert out["kind"] == "render_degraded"

    def test_no_content_list_suggests_render(self):
        out = self._d(stats={"fetched": 3, "list_total": 2, "list_hit": 0},
                      logs=["INFO 列表页 https://example.com: 抽到 0 个链接"])
        assert out["kind"] == "no_content"
        assert out["suggests_render"] is True

    def test_no_content_content_stage_after_render_no_suggest(self):
        out = self._d(stats={"fetched": 2, "list_total": 1, "list_hit": 1,
                             "detail_total": 2, "content_hit": 0},
                      logs=[], render_requested=True)
        assert out["kind"] == "no_content"
        assert out["suggests_render"] is False
        assert "渲染" in out["message"]

    def test_http_fail_not_misclassified_as_blocked_when_parse_ok(self):
        """列表页解析正常（list_hit>0）但内容全空 + 个别详情 404 → 归因内容选择器，而非整个目标被封。"""
        out = self._d(stats={"fetched": 5, "list_total": 1, "list_hit": 1,
                             "detail_total": 2, "content_hit": 0},
                      logs=["WARN 详情页 https://example.com/d2: HTTP 404"])
        assert out["kind"] == "no_content"

    def test_pure_http_404_falls_to_blocked(self):
        out = self._d(stats={"fetched": 1},
                      logs=["WARN 列表页抓取失败 https://example.com/items: HTTP 404"])
        assert out["kind"] == "blocked"
        assert "404" in out["message"]

    def test_connect_failure_blocked(self):
        out = self._d(stats={"fetched": 0},
                      logs=["WARN 列表页抓取失败 https://example.com/items: ConnectionError"])
        assert out["kind"] == "blocked"

    def test_other_fallback(self):
        out = self._d(stats={"fetched": 1}, logs=[], render_requested=True)
        assert out["kind"] in ("other", "no_content")


# ───────────────────────── 渲染并发 ≤5 与 degrade 信号（fetcher） ─────────────────────────

class TestRenderGuard:
    def test_concurrency_capped(self, monkeypatch):
        import octoever.crawl.renderer as renderer_mod
        from octoever.crawl.fetcher import CrawlFetcher
        active = {"now": 0, "max": 0}

        class StubRenderer:
            async def fetch(self, url, *, timeout=15.0, **kwargs):
                active["now"] += 1
                active["max"] = max(active["max"], active["now"])
                await asyncio.sleep(0.02)
                active["now"] -= 1
                return 200, "<html>r</html>"

            async def close(self):
                pass

        monkeypatch.setattr(renderer_mod, "PlaywrightRenderer", StubRenderer)

        async def run():
            f = CrawlFetcher(render="playwright", timeout=5.0)
            try:
                await asyncio.gather(*[f.fetch("https://example.com/x") for _ in range(12)])
            finally:
                await f.close()
            return active["max"]

        max_active = asyncio.run(run())
        assert 2 <= max_active <= 5

    def test_render_degrade_sets_flag_and_falls_back(self, monkeypatch):
        import octoever.crawl.renderer as renderer_mod
        from octoever.crawl.fetcher import CrawlFetcher

        class BoomRenderer:
            async def fetch(self, url, *, timeout=15.0, **kwargs):
                raise ImportError("playwright 未安装")

            async def close(self):
                pass

        monkeypatch.setattr(renderer_mod, "PlaywrightRenderer", BoomRenderer)

        async def run():
            f = CrawlFetcher(render="playwright")
            async def fake_http(url):
                return 200, "<html>fallback</html>"
            f._http_fetch = fake_http
            try:
                status, body = await f.fetch("https://example.com/x")
                return status, body, f.render_degraded, f._render, f._renderer
            finally:
                await f.close()

        status, body, degraded, render_reset, renderer_after = asyncio.run(run())
        assert (status, body) == (200, "<html>fallback</html>")
        assert degraded is True
        assert render_reset == ""     # 后续请求不再走渲染
        assert renderer_after is None


# ───────────────────────── 关闭字段的自查提示（预览开头 WARN） ─────────────────────────
# 源配置把「默认抓取字段」的标题/正文关掉时，产出里对应字段恒为空 —— 表现与「选择器写错」**完全
# 一致**（实测踩过：用户以为"不勾选"= 改用自定义选择器，结果选择器整段不执行，怎么改都没反应）。
# 预览本就是校验选择器的地方 → 开头补一条可操作 WARN；正式运行不打（只抓 URL 是合法配置）。

class TestFetchFlagHints:
    def _warns(self, monkeypatch, src_over=None, **parse_over):
        monkeypatch.setattr("octoever.crawl.routes.run_crawl", _fake_run_ok)
        src = _sample(parse={"selector": "li.item a", "content_selector": "", "pagination": "",
                             "data_path": "", "url_field": "", **parse_over},
                      **(src_over or {}))
        r = _client("gp_editor").post("/api/v1/crawl/preview", json=src)
        assert r.status_code == 200, r.text
        return [line for line in r.json()["logs"] if "默认抓取字段" in line]

    def test_both_off_warns_once_listing_both(self, _users, monkeypatch):
        warns = self._warns(monkeypatch, include_title=False, include_content=False)
        assert len(warns) == 1
        assert warns[0].startswith("WARN")
        assert "标题" in warns[0] and "正文" in warns[0]

    def test_only_content_off_names_content_only(self, _users, monkeypatch):
        warns = self._warns(monkeypatch, include_content=False)
        assert len(warns) == 1
        assert "正文" in warns[0] and "标题" not in warns[0]

    def test_only_title_off_names_title_only(self, _users, monkeypatch):
        warns = self._warns(monkeypatch, include_title=False)
        assert len(warns) == 1
        assert "标题" in warns[0] and "正文" not in warns[0]

    def test_declared_true_and_absent_are_silent(self, _users, monkeypatch):
        """未声明 = 默认抓；显式 true 也是抓 —— 都不该提示（判定式与引擎 is not False 同口径）。"""
        assert self._warns(monkeypatch) == []
        assert self._warns(monkeypatch, include_title=True, include_content=True) == []

    def test_api_source_omits_title_hint(self, _users, monkeypatch):
        """api 源表单不显示「标题」勾选 → 提示须可操作，绝不提它（否则用户找不到开关改）。"""
        warns = self._warns(monkeypatch, src_over={"type": "api"},
                            include_title=False, include_content=False)
        assert len(warns) == 1
        assert "正文" in warns[0] and "标题" not in warns[0]

    def test_hint_precedes_run_logs(self, _users, monkeypatch):
        """提示在 run 之前 emit → 排在过程日志最前，一眼可见（不被抓取日志埋掉）。"""
        async def noisy(*a, **kw):
            kw["emit_log"]("INFO", "详情 1/1: https://example.com/a content=10")
            return []
        monkeypatch.setattr("octoever.crawl.routes.run_crawl", noisy)
        src = _sample(parse={"selector": "li.item a", "content_selector": "", "pagination": "",
                             "data_path": "", "url_field": "", "include_content": False})
        logs = _client("gp_editor").post("/api/v1/crawl/preview", json=src).json()["logs"]
        assert "默认抓取字段" in logs[0]

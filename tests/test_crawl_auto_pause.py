"""反爬自适应测试 —— 暂停判定/恢复 / engine 403×N→AntiCrawlBlocked（含 except Exception 不吞）
/ launch_run 闸 / extraction 兜底 / runner 落暂停+告警 / resume 端点。

注意：`tests/test_crawl_anticrawl.py` 已被 P2-② 代理池/登录态/无头浏览器 占用，本文件命名错开。
- alert 单例缓存必须清（同 drift/quality 测试）。
- engine 反爬默认关：用例显式 monkeypatch settings.crawl_anticrawl_enabled=True。
"""

import asyncio

import pytest

from octoever.config import settings
from octoever.crawl.anticrawl import (AntiCrawlBlocked, SourcePaused, _lazy_clear_expired,
                                      assert_source_active, default_anti_crawl_state,
                                      is_source_paused, pause_source, resume_source)
from octoever.crawl.engine import run_crawl
from octoever.crawl.source_store import get_crawl_source_store

TENANT = "default"


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=TENANT, name=TENANT, database_url=""))
        session.commit()
    finally:
        session.close()


@pytest.fixture(autouse=True)
def _reset_alert_store():
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    yield
    _astore._stores.clear()


@pytest.fixture(autouse=True)
def _enable_anticrawl(monkeypatch):
    """默认把反爬开关打开、阈值调小、退避归零（用例可再覆盖）。"""
    monkeypatch.setattr(settings, "crawl_anticrawl_enabled", True)
    monkeypatch.setattr(settings, "crawl_anticrawl_pause_threshold", 2)
    monkeypatch.setattr(settings, "crawl_anticrawl_backoff_seconds", 0)
    monkeypatch.setattr(settings, "crawl_anticrawl_pause_seconds", 1800)


def _src(**over):
    src = {
        "id": "cs_auto_pause_test",
        "name": "反爬暂停测试源",
        "status": "approved",
        "enabled": True,
        "type": "list_page",
        "seeds": ["https://example.com/list"],
        "allowed_domains": ["example.com"],
        "respect_robots": True,
        "user_agent": "OctoEverDataBot/1.0",
        "fetch": {"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1},
        "parse": {"selector": "li.item a", "content_selector": ".detail", "pagination": ""},
        "raw_retention_days": 7,
        "alerts": {"enabled": True, "channels": ["webhook"]},
    }
    src.update(over)
    return src


ROBOTS = {"https://example.com/robots.txt": (404, "")}
LIST_TWO = '<html><body><ul><li class="item"><a href="/a">甲</a></li><li class="item"><a href="/b">乙</a></li></ul></body></html>'


class StubFetcher:
    def __init__(self, mapping=None):
        self.mapping = mapping or {}

    async def fetch(self, url):
        return self.mapping.get(url, (404, ""))


# ───────────────────────── 暂停判定 / 恢复 纯逻辑 ─────────────────────────

class TestPauseState:
    def test_default_state_shape(self):
        st = default_anti_crawl_state()
        assert st["paused"] is False
        assert set(st) == {"paused", "paused_at", "paused_until", "pause_reason",
                           "consecutive_blocks", "last_blocked_at"}

    def test_not_paused(self):
        assert is_source_paused({}) is False
        assert is_source_paused({"anti_crawl": {"paused": False}}) is False

    def test_paused_until_future(self):
        from datetime import datetime, timedelta
        until = (datetime.now() + timedelta(minutes=30)).isoformat()
        assert is_source_paused({"anti_crawl": {"paused": True, "paused_until": until}}) is True

    def test_expired_auto_resumes(self):
        from datetime import datetime, timedelta
        until = (datetime.now() - timedelta(minutes=1)).isoformat()
        assert is_source_paused({"anti_crawl": {"paused": True, "paused_until": until}}) is False

    def test_malformed_until_defensive(self):
        assert is_source_paused({"anti_crawl": {"paused": True, "paused_until": "垃圾"}}) is False
        assert is_source_paused({"anti_crawl": {"paused": True, "paused_until": ""}}) is False

    def test_lazy_clear_expired(self):
        from datetime import datetime, timedelta
        expired = {"paused": True, "paused_until": (datetime.now() - timedelta(minutes=1)).isoformat(),
                   "pause_reason": "x", "consecutive_blocks": 3}
        fresh = _lazy_clear_expired({"anti_crawl": expired})
        assert fresh is not None and fresh["paused"] is False
        # 未过期 → 不清
        active = {"paused": True, "paused_until": (datetime.now() + timedelta(minutes=30)).isoformat()}
        assert _lazy_clear_expired({"anti_crawl": active}) is None
        # 未暂停 → 无事
        assert _lazy_clear_expired({"anti_crawl": {"paused": False}}) is None

    def test_assert_active(self):
        assert_source_active({})  # 不抛
        from datetime import datetime, timedelta
        until = (datetime.now() + timedelta(minutes=30)).isoformat()
        with pytest.raises(SourcePaused):
            assert_source_active({"anti_crawl": {"paused": True, "paused_until": until, "pause_reason": "测试"}})


# ───────────────────────── engine 403/429 → AntiCrawlBlocked ─────────────────────────

class TestEngineAntiCrawl:
    def test_403_pierces_detail_exception_swallow(self, tmp_path):
        """连续 403 达阈值 → AntiCrawlBlocked 必须穿透详情页 `except Exception`（最高优先坑）。"""
        f = StubFetcher({**ROBOTS,
                         "https://example.com/list": (200, LIST_TWO),
                         "https://example.com/a": (403, ""),
                         "https://example.com/b": (403, "")})
        stats = {}
        with pytest.raises(AntiCrawlBlocked):
            asyncio.run(run_crawl(_src(), fetcher=f, raw_root=tmp_path, fetch_limit=10,
                                  stats=stats, tenant_id=TENANT))
        assert stats["anticrawl_blocks"] == 2

    def test_below_threshold_no_raise(self, tmp_path, monkeypatch):
        """单次 403（未达阈值 2）→ 不抛，运行正常收尾（0 产出，无暂停信号）。"""
        monkeypatch.setattr(settings, "crawl_anticrawl_pause_threshold", 5)
        f = StubFetcher({**ROBOTS,
                         "https://example.com/list": (200, LIST_TWO),
                         "https://example.com/a": (403, ""),
                         "https://example.com/b": (200, "<html><body><div class='detail'>正文</div></body></html>")})
        stats = {}
        items = asyncio.run(run_crawl(_src(), fetcher=f, raw_root=tmp_path, fetch_limit=10,
                                      stats=stats, tenant_id=TENANT))
        assert stats["anticrawl_blocks"] == 1
        assert len(items) == 1  # b 正常产出，本轮不被阻断

    def test_disabled_no_raise(self, tmp_path, monkeypatch):
        """默认关（crawl_anticrawl_enabled=False）→ 403 不触发退避/阻断（零行为变化）。"""
        monkeypatch.setattr(settings, "crawl_anticrawl_enabled", False)
        f = StubFetcher({**ROBOTS,
                         "https://example.com/list": (200, LIST_TWO),
                         "https://example.com/a": (403, ""),
                         "https://example.com/b": (403, "")})
        stats = {}
        items = asyncio.run(run_crawl(_src(), fetcher=f, raw_root=tmp_path, fetch_limit=10,
                                      stats=stats, tenant_id=TENANT))
        assert "anticrawl_blocks" not in stats
        assert len(items) == 0  # 两个详情都 403 → 无产出，但不抛、不暂停

    def test_429_also_blocks(self, tmp_path):
        """429 与 403 同判。"""
        f = StubFetcher({**ROBOTS,
                         "https://example.com/list": (200, LIST_TWO),
                         "https://example.com/a": (429, ""),
                         "https://example.com/b": (429, "")})
        stats = {}
        with pytest.raises(AntiCrawlBlocked):
            asyncio.run(run_crawl(_src(), fetcher=f, raw_root=tmp_path, fetch_limit=10,
                                  stats=stats, tenant_id=TENANT))
        assert stats["anticrawl_blocks"] == 2


# ───────────────────────── pause / resume（store 持久化）─────────────────────────

class TestPausePersist:
    def _new(self, **over):
        created = get_crawl_source_store().create(TENANT, _src(**over), "creator")
        assert created is not None
        return created

    def test_pause_source_persists(self):
        src = self._new()
        pause_source(get_crawl_source_store(), TENANT, src["id"], "连续 403/429", 1800)
        fresh = get_crawl_source_store().get(TENANT, src["id"])
        st = fresh["anti_crawl"]
        assert st["paused"] is True
        assert st["pause_reason"] == "连续 403/429"
        assert st["paused_until"] > st["paused_at"]

    def test_resume_clears(self):
        src = self._new()
        pause_source(get_crawl_source_store(), TENANT, src["id"], "连续 403/429", 1800)
        resume_source(get_crawl_source_store(), TENANT, src["id"])
        fresh = get_crawl_source_store().get(TENANT, src["id"])
        assert fresh["anti_crawl"]["paused"] is False

    def test_pause_unknown_source_none(self):
        assert pause_source(get_crawl_source_store(), TENANT, "cs_nope", "x", 1800) is None
        assert resume_source(get_crawl_source_store(), TENANT, "cs_nope") is None


# ───────────────────────── launch_run / extraction 公共闸 ─────────────────────────

class TestActiveGate:
    def test_launch_run_rejects_paused_source(self):
        from octoever.crawl.runner import launch_run
        src = self._new()
        pause_source(get_crawl_source_store(), TENANT, src["id"], "测试", 1800)
        with pytest.raises(SourcePaused):
            asyncio.run(launch_run(get_crawl_source_store().get(TENANT, src["id"]),
                                   TENANT, trigger="manual"))

    def _new(self, **over):
        created = get_crawl_source_store().create(TENANT, _src(**over), "creator")
        assert created is not None
        return created

    def test_read_crawl_guards_paused_source(self):
        """extraction 侧兜底：提取引用暂停中的采集源 → 抛 SourcePaused（该源失败隔离）。"""
        from octoever.extraction.engine_sources import _read_source
        src = self._new()
        pause_source(get_crawl_source_store(), TENANT, src["id"], "测试", 1800)
        with pytest.raises(SourcePaused):
            asyncio.run(_read_source(
                {"type": "crawl", "crawl_source_id": src["id"]},
                store=None, current_model=None, emit_log=lambda l, m: None,
                tenant_id=TENANT))



# ───────────────────────── runner 落暂停 + 告警 ─────────────────────────

class TestRunnerPause:
    def test_anticrawl_pause_writes_state_and_error(self, monkeypatch):
        from octoever.crawl.runner import _execute_run
        from octoever.crawl.runs_store import get_run, start_run
        from octoever.crawl import runner as runner_mod
        src = get_crawl_source_store().create(TENANT, _src(), "creator")
        sid = src["id"]
        rid = start_run(TENANT, sid, src["name"], "schedule")
        runner_mod._run_state[sid] = {"running": True, "run_id": rid}

        async def fake_run_crawl(source, *, emit_log=None, tenant_id=None, fetch_limit=0,
                                 stats=None, cancel_event=None, fetch_budget=None, **kw):
            stats["fetched"] = 2
            stats["anticrawl_blocks"] = 2
            raise AntiCrawlBlocked("连续 2 次 403/429")

        monkeypatch.setattr("octoever.crawl.engine.run_crawl", fake_run_crawl)
        asyncio.run(_execute_run(src, TENANT, rid, fetch_limit=10, trigger="schedule"))

        row = get_run(TENANT, rid)
        assert row["status"] == "error"
        assert "反爬" in row["error"]
        # 落暂停态
        fresh = get_crawl_source_store().get(TENANT, sid)
        assert fresh["anti_crawl"]["paused"] is True
        assert fresh["anti_crawl"]["pause_reason"] == "连续 403/429"
        # 「反爬」进非重试标记：trigger=schedule 也不布防自动重试
        from octoever.crawl.runs_store import is_retryable_error
        assert is_retryable_error(row["error"], "schedule") is False

    def test_pause_alert_rule_id(self):
        """告警 rule_id=crawl_anticrawl_pause，渠道取源 alerts。"""
        from octoever.crawl.runner import _send_pause_alert
        from octoever.alerts import get_alert_store
        src = get_crawl_source_store().create(TENANT, _src(), "creator")
        asyncio.run(_send_pause_alert(src, TENANT, src["id"]))
        hist = get_alert_store(TENANT).get_rule_history("crawl_anticrawl_pause", days=3650, limit=50)
        assert len(hist) == 1
        assert hist[0].rule_id == "crawl_anticrawl_pause"
        assert hist[0].rule_name == "反爬自动暂停告警"
        assert hist[0].task_id == src["id"]

    def test_pause_alert_disabled_channels_skip(self):
        from octoever.crawl.runner import _send_pause_alert
        from octoever.alerts import get_alert_store
        src = get_crawl_source_store().create(
            TENANT, _src(alerts={"enabled": False, "channels": ["webhook"]}), "creator")
        asyncio.run(_send_pause_alert(src, TENANT, src["id"]))
        assert get_alert_store(TENANT).get_rule_history("crawl_anticrawl_pause", days=3650, limit=50) == []

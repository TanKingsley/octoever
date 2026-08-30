"""漂移告警测试 —— hit_rate / record_run 状态机 / run_crawl 统计 / _read_crawl 接线。

- alert 单例缓存必须清（conftest 只清 DB 表，alerts.store._stores 的 in-memory _loaded
  缓存会跨测试残留渠道/历史）。
- record_run 对真实 store 运行：每次调用后 re-read store.get 验证 drift_state 持久化。
"""

import asyncio

import pytest

from octoever.crawl.drift import hit_rate, record_run
from octoever.crawl.engine import run_crawl
from octoever.crawl.source_store import get_crawl_source_store

TENANT = "default"


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每测试先清空 meta 库（autouse），此处补回 default 租户行。"""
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
    """清掉 alerts.store 的单例缓存（DB 表由 conftest 清，in-memory 缓存必须这里清）。"""
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    yield
    _astore._stores.clear()


def _src(**over):
    src = {
        "id": "cs_drift_test",
        "name": "漂移测试源",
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
        "drift": {"enabled": True, "threshold": 50, "consecutive": 3, "channels": ["webhook"]},
    }
    src.update(over)
    return src


ROBOTS = {"https://example.com/robots.txt": (404, "")}
LIST_TWO = '<html><body><ul><li class="item"><a href="/a">甲</a></li><li class="item"><a href="/b">乙</a></li></ul></body></html>'
LIST_ONE = '<html><body><ul><li class="item"><a href="/a">甲</a></li></ul></body></html>'
LIST_NONE = '<html><body><div>无列表项</div></body></html>'
DETAIL_OK = '<html><body><div class="detail"><p>正文内容。</p></div></body></html>'
DETAIL_NODETAIL = '<html><body><div>无正文</div></body></html>'


class StubFetcher:
    """按 URL 返回 (status, body)；未配置 → (404, "")。"""

    def __init__(self, mapping=None):
        self.mapping = mapping or {}

    async def fetch(self, url):
        return self.mapping.get(url, (404, ""))


# ───────────────────────── hit_rate 纯函数 ─────────────────────────

class TestHitRate:
    def test_full_hit(self):
        assert hit_rate({"list_total": 1, "list_hit": 1, "detail_total": 2, "content_hit": 2}) == 100.0

    def test_all_miss(self):
        assert hit_rate({"list_total": 1, "list_hit": 0, "detail_total": 1, "content_hit": 0}) == 0.0

    def test_half(self):
        assert hit_rate({"list_total": 2, "list_hit": 1, "detail_total": 2, "content_hit": 1}) == 50.0

    def test_no_pages_defensive_100(self):
        assert hit_rate({"list_total": 0, "list_hit": 0, "detail_total": 0, "content_hit": 0}) == 100.0


# ───────────────────────── run_crawl 统计 ─────────────────────────

class TestRunCrawlStats:
    def test_list_page_hit_counts_both_phases(self, tmp_path):
        f = StubFetcher({**ROBOTS,
                         "https://example.com/list": (200, LIST_TWO),
                         "https://example.com/a": (200, DETAIL_OK),
                         "https://example.com/b": (200, DETAIL_OK)})
        stats = {}
        asyncio.run(run_crawl(_src(), fetcher=f, raw_root=tmp_path, fetch_limit=10, stats=stats, tenant_id="default"))
        assert stats["list_total"] == 1 and stats["list_hit"] == 1
        assert stats["detail_total"] == 2 and stats["content_hit"] == 2

    def test_list_selector_miss(self, tmp_path):
        f = StubFetcher({**ROBOTS, "https://example.com/list": (200, LIST_NONE)})
        stats = {}
        asyncio.run(run_crawl(_src(), fetcher=f, raw_root=tmp_path, fetch_limit=10, stats=stats, tenant_id="default"))
        assert stats["list_total"] == 1 and stats["list_hit"] == 0
        assert stats["detail_total"] == 0 and stats["content_hit"] == 0  # 无链接 → 详情阶段不跑

    def test_content_selector_miss(self, tmp_path):
        f = StubFetcher({**ROBOTS,
                         "https://example.com/list": (200, LIST_ONE),
                         "https://example.com/a": (200, DETAIL_NODETAIL)})
        stats = {}
        asyncio.run(run_crawl(_src(), fetcher=f, raw_root=tmp_path, fetch_limit=10, stats=stats, tenant_id="default"))
        assert stats["list_total"] == 1 and stats["list_hit"] == 1
        assert stats["detail_total"] == 1 and stats["content_hit"] == 0

    def test_empty_content_selector_detail_not_counted(self, tmp_path):
        """空 content_selector 的 list_page：整页兜底恒非空 → 详情阶段不计（防掩蔽列表漂移）。"""
        f = StubFetcher({**ROBOTS,
                         "https://example.com/list": (200, LIST_ONE),
                         "https://example.com/a": (200, DETAIL_OK)})
        src = _src(parse={"selector": "li.item a", "content_selector": "", "pagination": ""})
        stats = {}
        asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, fetch_limit=10, stats=stats, tenant_id="default"))
        assert stats["list_total"] == 1 and stats["list_hit"] == 1
        assert stats["detail_total"] == 0 and stats["content_hit"] == 0

    def test_stats_none_regression(self, tmp_path):
        f = StubFetcher({**ROBOTS,
                         "https://example.com/list": (200, LIST_ONE),
                         "https://example.com/a": (200, DETAIL_OK)})
        items = asyncio.run(run_crawl(_src(), fetcher=f, raw_root=tmp_path, fetch_limit=10, tenant_id="default"))
        assert isinstance(items, list)


# ───────────────────────── record_run 状态机 ─────────────────────────

class TestRecordRun:
    def _new(self, **over):
        created = get_crawl_source_store().create(TENANT, _src(**over), "creator")
        assert created is not None
        return created

    def _low(self):
        return {"list_total": 1, "list_hit": 0, "detail_total": 0, "content_hit": 0}  # 0%

    def _good(self):
        return {"list_total": 1, "list_hit": 1, "detail_total": 0, "content_hit": 0}  # 100%

    def _store(self):
        from octoever.alerts import get_alert_store
        return get_alert_store(TENANT)

    def test_increments_and_triggers(self):
        src = self._new()
        sid = src["id"]
        for _ in range(3):
            asyncio.run(record_run(src, self._low(), tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, sid)
        assert src["drift_state"]["consecutive_low"] == 3
        assert src["drift_state"]["triggered"] is True
        hist = self._store().get_rule_history("drift", days=3650, limit=50)
        assert len(hist) == 1
        assert hist[0].rule_id == "drift"
        assert hist[0].task_id == sid
        assert hist[0].rule_name == "采集源漂移告警"

    def test_custom_threshold_honored(self):
        """按源配置生效（非硬编码 50/3）：threshold=80 + consecutive=1 → 一次低命中即触发。"""
        src = self._new(drift={"enabled": True, "threshold": 80, "consecutive": 1,
                               "channels": ["webhook"]})
        sid = src["id"]
        asyncio.run(record_run(src, self._low(), tenant_id=TENANT))
        src = get_crawl_source_store().get(TENANT, sid)
        assert src["drift_state"]["consecutive_low"] == 1
        assert src["drift_state"]["triggered"] is True

    def test_latch_prevents_refire(self):
        src = self._new()
        sid = src["id"]
        for _ in range(4):  # 触发(3) + 再低(4)
            asyncio.run(record_run(src, self._low(), tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, sid)
        assert src["drift_state"]["consecutive_low"] == 4
        assert src["drift_state"]["triggered"] is True
        hist = self._store().get_rule_history("drift", days=3650, limit=50)
        assert len(hist) == 1  # 未重复告警

    def test_recovery_resets_and_can_retrigger(self):
        src = self._new()
        sid = src["id"]
        for _ in range(3):
            asyncio.run(record_run(src, self._low(), tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, sid)
        assert src["drift_state"]["triggered"] is True
        # 恢复
        asyncio.run(record_run(src, self._good(), tenant_id=TENANT))
        src = get_crawl_source_store().get(TENANT, sid)
        assert src["drift_state"]["consecutive_low"] == 0
        assert src["drift_state"]["triggered"] is False
        assert src["drift_state"]["last_rate"] == 100.0
        # 再低 → 可再次触发
        for _ in range(3):
            asyncio.run(record_run(src, self._low(), tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, sid)
        assert src["drift_state"]["triggered"] is True
        hist = self._store().get_rule_history("drift", days=3650, limit=50)
        assert len(hist) == 2

    def test_disabled_noop(self):
        src = self._new(drift={"enabled": False})
        sid = src["id"]
        state = asyncio.run(record_run(src, self._low(), tenant_id=TENANT))
        assert state is None
        persisted = get_crawl_source_store().get(TENANT, sid)
        assert persisted["drift_state"]["consecutive_low"] == 0
        assert self._store().get_rule_history("drift", days=3650, limit=50) == []

    def test_no_pages_noop(self):
        src = self._new()
        state = asyncio.run(record_run(src, {"list_total": 0, "list_hit": 0,
                                             "detail_total": 0, "content_hit": 0}, tenant_id=TENANT))
        assert state is None

    def test_empty_channels_no_latch(self):
        """渠道留空 → 不发送、不闩锁，连续次数继续累加（之后配渠道仍能告警）。"""
        src = self._new(drift={"enabled": True, "threshold": 50, "consecutive": 2, "channels": []})
        sid = src["id"]
        for _ in range(3):
            asyncio.run(record_run(src, self._low(), tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, sid)
        assert src["drift_state"]["consecutive_low"] == 3
        assert src["drift_state"]["triggered"] is False
        assert self._store().get_rule_history("drift", days=3650, limit=50) == []

    def test_old_source_without_drift_noop(self):
        src = {"id": "cs_old", "name": "旧源"}  # 无 drift 键
        assert asyncio.run(record_run(src, self._low(), tenant_id=TENANT)) is None

    def test_source_deleted_no_crash(self):
        src = self._new()
        sid = src["id"]
        assert get_crawl_source_store().delete(TENANT, sid)
        state = asyncio.run(record_run(src, self._low(), tenant_id=TENANT))
        assert state is not None
        assert state["consecutive_low"] == 1  # 回写失败不 raise，返回新状态


# ───────────────────────── _read_crawl 接线 ─────────────────────────

def test_read_crawl_invokes_record_run(monkeypatch):
    from octoever.extraction.engine_sources import _read_source

    src = get_crawl_source_store().create(
        TENANT,
        _src(drift={"enabled": True, "threshold": 50, "consecutive": 1, "channels": ["webhook"]}),
        "creator",
    )
    sid = src["id"]

    async def fake_run(source, *, fetcher=None, emit_log=None, tenant_id="default",
                       raw_root=None, fetch_limit=None, rate_per_min=None, stats=None,
                       fetch_budget=None):
        stats["list_total"] = 1
        stats["list_hit"] = 0  # 0% 命中 → 1 次即触发
        return []

    monkeypatch.setattr("octoever.crawl.engine.run_crawl", fake_run)
    asyncio.run(_read_source(
        {"type": "crawl", "crawl_source_id": sid, "fetch_limit": 10},
        store=None, current_model=None, emit_log=lambda l, m: None, tenant_id=TENANT,
    ))

    from octoever.alerts import get_alert_store
    hist = get_alert_store(TENANT).get_rule_history("drift", days=3650, limit=50)
    assert len(hist) == 1
    assert hist[0].rule_id == "drift"
    persisted = get_crawl_source_store().get(TENANT, sid)
    assert persisted["drift_state"]["triggered"] is True

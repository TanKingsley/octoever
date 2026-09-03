"""爬虫调度器测试 —— 聚焦 B11：调度重试配额耗尽死循环修复。

`_retry_due_runs` 是纯函数式（无分布式锁包裹），可直接 `asyncio.run` 调用：
- 配额耗尽（预检查 & claim 后竞态）→ 退避到下一个本地自然日 00:00（配额重置点），
  替代原「每 5 分钟重排一次、整天死循环不落终局」；
- 配额可用 → 照常 claim + launch（trigger=schedule_retry）；
- 单飞锁等瞬时拦截 → 短退避（+5min）不变。

meta 库由 conftest 自动重定向到临时 SQLite 并在每个测试前清空，
此处与 test_crawl_source 同风格补回 default 租户行。
"""

import asyncio
from datetime import datetime, timedelta
from datetime import time as dtime

import pytest

from octoever.crawl.scheduler import CrawlScheduler
from octoever.crawl.source_store import get_crawl_source_store
from octoever.models.base import get_meta_session
from octoever.models.core import Tenant

STORE = "default"


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每个测试先清空 meta 库（autouse），此处补回 default 租户行。"""
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=STORE, name=STORE, database_url=""))
        session.commit()
    finally:
        session.close()


def _mk_source(**over):
    item = {
        "name": "定时源",
        "type": "list_page",
        "seeds": ["https://example.com/items"],
        "allowed_domains": ["example.com"],
        "parse": {"selector": "li.item a", "content_selector": "", "pagination": ""},
        "fields": ["title", "url"],
        "to_rag": False,
        "schedule": {"type": "daily", "hour": 8},
        "enabled": True,
    }
    item.update(over)
    return item


def _approved_source(**over):
    """走完整状态机建一个 approved + enabled 的源（调度器只对 approved+enabled 生效）。"""
    store = get_crawl_source_store()
    it = store.create(STORE, _mk_source(**over), "creator")
    store.submit(STORE, it["id"])
    store.finish_check(STORE, it["id"], {"ok": True, "items": []})
    return store.approve(STORE, it["id"], "admin")


def _due_retry(source_id: dict, source_name: str, error: str = "Connection refused") -> int:
    """建一条 error + 已到期 next_retry_at 的重试行，返回 run_id。"""
    from octoever.crawl.runs_store import finish_run, reschedule_retry, start_run

    run_id = start_run(STORE, source_id, source_name, "schedule")
    finish_run(run_id, status="error", fetched=5, produced=0, error=error,
               retry_policy={"max_retries": 3, "base_seconds": 60, "cap_seconds": 300})
    reschedule_retry(run_id, datetime.now() - timedelta(minutes=1))  # noqa: DTZ005  # 拨回过去 → 立刻到期
    return run_id


def _expect_midnight() -> datetime:
    """独立计算的「下一个本地自然日 00:00」（不引用实现，避免同错）。"""
    return datetime.combine(datetime.now().date() + timedelta(days=1), dtime.min)  # noqa: DTZ005


def _assert_is_midnight(value: str):
    dt = datetime.fromisoformat(value)
    assert dt.hour == 0 and dt.minute == 0 and dt.second == 0
    assert dt.date() == _expect_midnight().date()  # 与实现同日（秒级竞态可忽略）


# ───────────────────────── B11 配额耗尽死循环 ─────────────────────────

class TestQuotaExhaustedRetry:
    def test_quota_exhausted_defers_to_midnight_not_5min(self, monkeypatch):
        """配额耗尽：到期重试行退避到次日 0 点（配额重置点），不调用 launch_run。"""
        import octoever.crawl.scheduler as sched_mod
        from octoever.crawl.runs_store import get_run

        it = _approved_source()
        run_id = _due_retry(it["id"], it["name"])

        monkeypatch.setattr(sched_mod, "budget", lambda tenant: 0)  # 配额耗尽
        async def _bomb(*a, **k):  # 不应被调用
            raise AssertionError("配额耗尽不应尝试 launch_run")
        monkeypatch.setattr(sched_mod, "launch_run", _bomb)

        asyncio.run(CrawlScheduler(tenant_id=STORE)._retry_due_runs("2026-08-31 10:00"))

        row = get_run(STORE, run_id)
        assert row["next_retry_at"], "应仍排期（下次配额重置点），不能静默丢重试"
        _assert_is_midnight(row["next_retry_at"])

    def test_quota_race_defers_to_midnight(self, monkeypatch):
        """claim 后 launch 时被并发耗尽（QuotaExceeded 竞态）→ 同退避到次日 0 点。"""
        import octoever.crawl.scheduler as sched_mod
        from octoever.crawl.quota import QuotaExceeded
        from octoever.crawl.runs_store import get_run

        it = _approved_source()
        run_id = _due_retry(it["id"], it["name"])

        monkeypatch.setattr(sched_mod, "budget", lambda tenant: 10)  # 预检查有余量
        async def _race(*a, **k):
            raise QuotaExceeded("每日抓取配额已用尽")
        monkeypatch.setattr(sched_mod, "launch_run", _race)

        asyncio.run(CrawlScheduler(tenant_id=STORE)._retry_due_runs("2026-08-31 10:00"))

        row = get_run(STORE, run_id)
        assert row["next_retry_at"], "竞态拦截后不能静默丢重试"
        _assert_is_midnight(row["next_retry_at"])

    def test_quota_available_launches_normally(self, monkeypatch):
        """配额可用：照常 claim + launch（trigger=schedule_retry），行落终局（next_retry_at=None）。"""
        import octoever.crawl.scheduler as sched_mod
        from octoever.crawl.runs_store import get_run

        it = _approved_source()
        run_id = _due_retry(it["id"], it["name"])
        calls = []

        monkeypatch.setattr(sched_mod, "budget", lambda tenant: None)  # 未启用配额 → 不限
        async def _launch(source, tenant_id, *, trigger, initial_retry_count=0):
            calls.append((source["id"], trigger, initial_retry_count))
            return {"run_id": run_id, "trigger": trigger}
        monkeypatch.setattr(sched_mod, "launch_run", _launch)

        asyncio.run(CrawlScheduler(tenant_id=STORE)._retry_due_runs("2026-08-31 10:00"))

        # initial_retry_count 继承自行的 retry_count（finish_run 已 +1 → 1），链式全局上限
        assert calls == [(it["id"], "schedule_retry", 1)], "应触发重试 launch 并继承重试计数"
        row = get_run(STORE, run_id)
        assert row["next_retry_at"] == "", "已 launch → 行落终局，不再排期"

    def test_singleflight_keeps_short_defer(self, monkeypatch):
        """单飞锁/正在抓取等瞬时拦截：保持短退避（+5min）不变，与配额耗尽区分。"""
        import octoever.crawl.scheduler as sched_mod
        from octoever.crawl.runs_store import get_run

        it = _approved_source()
        run_id = _due_retry(it["id"], it["name"])

        monkeypatch.setattr(sched_mod, "budget", lambda tenant: None)
        async def _busy(*a, **k):
            raise RuntimeError("该采集源正在抓取中，请稍候")
        monkeypatch.setattr(sched_mod, "launch_run", _busy)

        asyncio.run(CrawlScheduler(tenant_id=STORE)._retry_due_runs("2026-08-31 10:00"))

        row = get_run(STORE, run_id)
        dt = datetime.fromisoformat(row["next_retry_at"])
        soon = datetime.now() + timedelta(minutes=5)  # noqa: DTZ005
        assert abs((dt - soon).total_seconds()) < 120, "瞬时拦截应短退避约 5 分钟"


# ───────────────────────── B 轮：站点级反爬暂停（access.health）跳过重试 ─────────────────────────

class TestSiteHealthRetrySkip:
    def test_retry_due_runs_skips_site_paused_linked_source(self, monkeypatch):
        """已归属源所属站点被站点级暂停（B 轮）→ _retry_due_runs 跳过该行，不 launch。

        与源级 cs.anti_crawl 暂停同语义（is_source_paused(effective_source(...)) 双轨判定），
        到期自动放行。行保持排期（next_retry_at 仍在），不静默丢重试。
        """
        import octoever.crawl.scheduler as sched_mod
        from octoever.crawl.access import pause_site
        from octoever.crawl.data_source_store import get_data_source_store
        from octoever.crawl.runs_store import get_run

        ds = get_data_source_store().create(STORE, {
            "name": "示例站点", "domain": "example.com", "category": "科技"}, "creator")
        it = _approved_source(data_source_id=ds["id"])  # approved+enabled 且已归属
        run_id = _due_retry(it["id"], it["name"])
        pause_site(STORE, ds["id"], "站点级反爬暂停", 1800)

        monkeypatch.setattr(sched_mod, "budget", lambda tenant: None)
        calls = []
        async def _launch(source, tenant_id, *, trigger, initial_retry_count=0):
            calls.append(source["id"])
            return {}
        monkeypatch.setattr(sched_mod, "launch_run", _launch)

        asyncio.run(CrawlScheduler(tenant_id=STORE)._retry_due_runs("2026-08-31 10:00"))

        assert calls == [], "站点级暂停中不应自动重试（空耗配额与对方资源）"
        row = get_run(STORE, run_id)
        assert row["next_retry_at"], "跳过≠丢弃：行仍排期，站点恢复后重试"

    def test_retry_due_runs_launches_when_site_healthy(self, monkeypatch):
        """对照：站点 health 正常 → 照常 claim + launch（证明拦截只来自站点暂停，非链接本身）。"""
        import octoever.crawl.scheduler as sched_mod
        from octoever.crawl.data_source_store import get_data_source_store

        ds = get_data_source_store().create(STORE, {
            "name": "示例站点", "domain": "example.com", "category": "科技"}, "creator")
        it = _approved_source(data_source_id=ds["id"])
        _due_retry(it["id"], it["name"])

        monkeypatch.setattr(sched_mod, "budget", lambda tenant: None)
        calls = []
        async def _launch(source, tenant_id, *, trigger, initial_retry_count=0):
            calls.append(source["id"])
            return {}
        monkeypatch.setattr(sched_mod, "launch_run", _launch)

        asyncio.run(CrawlScheduler(tenant_id=STORE)._retry_due_runs("2026-08-31 10:00"))
        assert calls == [it["id"]]

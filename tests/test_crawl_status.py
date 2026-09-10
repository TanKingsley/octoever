"""任务状态判定（empty / partial）测试 —— 2026-09-10「成功率恒 100%」根因修复。

背景：`status = "success"` 原 [runner.py] 是**初值**，只有异常路径才改写 → 「success」实际等于
「进程没崩」。于是「抓了 N 页一条没提出」也显示「完成」。本模块锁定新口径：

- `_resolve_status(quality)`：`no_data → "empty"`；`partial → "partial"`；否则 `"success"`。
- `evaluate_quality` 出 `no_data` / `partial`（事实判定，无人工阈值）。
- 收手 run（cancelled / paused / 反爬）**也落 quality_flags**（含 outcomes 与分阶段原始计数），
  但**不调 record_quality** —— empty/partial 不进告警也不布防重试（谓词只认 error）。
"""

import asyncio

import pytest

from octoever.crawl.runner import _resolve_status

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


def _src(**over):
    src = {
        "id": "cs_status_test",
        "name": "状态判定测试源",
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
    }
    src.update(over)
    return src


# ───────────────────────── _resolve_status 纯函数矩阵 ─────────────────────────

class TestResolveStatus:
    def test_no_data_is_empty(self):
        assert _resolve_status({"no_data": True, "partial": False}) == "empty"

    def test_partial(self):
        assert _resolve_status({"no_data": False, "partial": True}) == "partial"

    def test_success_when_clean(self):
        assert _resolve_status({"no_data": False, "partial": False}) == "success"

    def test_no_data_wins_over_partial(self):
        """两态互斥（partial 要求 produced>0），万一同时置位按「一条都没提出」优先。"""
        assert _resolve_status({"no_data": True, "partial": True}) == "empty"

    def test_none_and_empty_dict_are_success(self):
        """quality 计算失败（runner 防御返回 {}）→ 回落 success，与旧默认一致。"""
        assert _resolve_status(None) == "success"
        assert _resolve_status({}) == "success"

    def test_all_seen_round_stays_success(self):
        """增量空轮（all_seen）0 产出是常态 → no_data=False → success，不误报「未采集到」。"""
        assert _resolve_status({"no_data": False, "partial": False}) == "success"


# ───────────────────────── 收手 run 也落 quality（不告警） ─────────────────────────

class TestTerminalRunsCarryQuality:
    """终局异常分支回写 quality_flags：不再留空串，否则这些页连成功率分母都进不去。

    同时锁死「不调 record_quality」——收手 run 只落库不告警。
    """

    def _prepare(self, monkeypatch, *, exc, fetched=5, outcomes=None, quality_calls=None):
        from octoever.crawl import runner as runner_mod
        from octoever.crawl.runs_store import start_run
        from octoever.crawl.source_store import get_crawl_source_store
        src = get_crawl_source_store().create(TENANT, _src(), "creator")
        sid = src["id"]
        rid = start_run(TENANT, sid, src["name"], "manual")
        runner_mod._run_state[sid] = {"running": True, "run_id": rid}

        async def fake_run_crawl(source, *, emit_log=None, tenant_id=None, fetch_limit=0,
                                 stats=None, cancel_event=None, fetch_budget=None, **kw):
            stats["fetched"] = fetched
            stats["list_total"] = 1
            stats["list_hit"] = 1
            stats["detail_total"] = 4
            stats["content_hit"] = 1
            if outcomes:
                stats["outcomes"] = outcomes
            raise exc

        async def fake_persist(tid, source, items, *, task_id):
            return {"saved": len(items), "target_table": "", "datasource_id": ""}

        async def fake_record_quality(*a, **kw):
            (quality_calls if quality_calls is not None else []).append(1)

        async def noop_pause_alert(*a, **kw):
            return None

        monkeypatch.setattr("octoever.crawl.engine.run_crawl", fake_run_crawl)
        monkeypatch.setattr("octoever.crawl.persist.persist_crawl_results", fake_persist)
        monkeypatch.setattr("octoever.crawl.quality.record_quality", fake_record_quality)
        monkeypatch.setattr("octoever.crawl.runner._send_pause_alert", noop_pause_alert)
        return src, rid, sid

    def test_cancelled_run_persists_outcomes_and_counts(self, monkeypatch):
        from octoever.crawl.engine import CrawlCancelled
        from octoever.crawl.runner import _execute_run
        from octoever.crawl.runs_store import get_run
        calls = []
        exc = CrawlCancelled("已手动终止")
        exc.items = []
        src, rid, _ = self._prepare(monkeypatch, exc=exc,
                                    outcomes={"ok": 4, "http_4xx": 1}, quality_calls=calls)
        asyncio.run(_execute_run(src, TENANT, rid, fetch_limit=10, trigger="manual"))

        row = get_run(TENANT, rid)
        q = row["quality_flags"]
        assert row["status"] == "cancelled"
        assert q, "收手 run 的 quality_flags 不该是空串"
        assert q["outcomes"] == {"ok": 4, "http_4xx": 1}
        assert q["list_total"] == 1 and q["list_hit"] == 1
        assert q["detail_total"] == 4 and q["content_hit"] == 1
        assert calls == [], "收手 run 只落库，不得触发质量告警"

    def test_paused_run_persists_quality_and_intent_cleared(self, monkeypatch):
        from octoever.crawl import runner as runner_mod
        from octoever.crawl.engine import CrawlCancelled
        from octoever.crawl.runs_store import get_run
        calls = []
        exc = CrawlCancelled("已暂停，可继续")
        exc.items = []
        src, rid, sid = self._prepare(monkeypatch, exc=exc, quality_calls=calls)
        runner_mod._pause_intent.add(rid)
        try:
            asyncio.run(runner_mod._execute_run(src, TENANT, rid, fetch_limit=10, trigger="manual"))
        finally:
            runner_mod._pause_intent.discard(rid)

        row = get_run(TENANT, rid)
        assert row["status"] == "paused"
        assert row["quality_flags"]["detail_total"] == 4
        assert calls == []
        # finally 清理：pause 意图与收手信号都不残留（run_id 不复用 → 残留即泄漏）
        assert rid not in runner_mod._pause_intent
        assert runner_mod.get_cancel_event(rid) is None

    def test_anticrawl_run_persists_quality(self, monkeypatch):
        from octoever.crawl.anticrawl import AntiCrawlBlocked
        from octoever.crawl.runner import _execute_run
        from octoever.crawl.runs_store import get_run
        calls = []
        exc = AntiCrawlBlocked("连续 403/429")
        exc.items = []
        src, rid, _ = self._prepare(monkeypatch, exc=exc,
                                    outcomes={"ok": 1, "http_4xx": 4}, quality_calls=calls)
        asyncio.run(_execute_run(src, TENANT, rid, fetch_limit=10, trigger="manual"))

        row = get_run(TENANT, rid)
        assert row["status"] == "error"          # 反爬仍是 error（走告警/不布防重试的既有分支）
        assert row["quality_flags"]["http_bad"] == 4
        assert calls == []

    def test_unexpected_exception_still_error(self, monkeypatch):
        from octoever.crawl.runner import _execute_run
        from octoever.crawl.runs_store import get_run
        calls = []
        src, rid, _ = self._prepare(monkeypatch, exc=RuntimeError("boom"), quality_calls=calls)
        asyncio.run(_execute_run(src, TENANT, rid, fetch_limit=10, trigger="manual"))

        row = get_run(TENANT, rid)
        assert row["status"] == "error"
        assert "boom" in row["error"]
        assert row["quality_flags"]["list_hit"] == 1
        assert calls == []


# ───────────────────────── 成功路径三态（真跑 _execute_run） ─────────────────────────

class TestSuccessPathStatus:
    def _prepare(self, monkeypatch, *, items, stats_extra):
        from octoever.crawl import runner as runner_mod
        from octoever.crawl.runs_store import start_run
        from octoever.crawl.source_store import get_crawl_source_store
        src = get_crawl_source_store().create(TENANT, _src(), "creator")
        sid = src["id"]
        rid = start_run(TENANT, sid, src["name"], "manual")
        runner_mod._run_state[sid] = {"running": True, "run_id": rid}

        async def fake_run_crawl(source, *, emit_log=None, tenant_id=None, fetch_limit=0,
                                 stats=None, cancel_event=None, fetch_budget=None, **kw):
            stats["fetched"] = 5
            stats.update(stats_extra)
            return items

        async def fake_persist(tid, source, items, *, task_id):
            return {"saved": len(items), "target_table": "", "datasource_id": ""}

        monkeypatch.setattr("octoever.crawl.engine.run_crawl", fake_run_crawl)
        monkeypatch.setattr("octoever.crawl.persist.persist_crawl_results", fake_persist)
        return src, rid

    def test_empty_status_written(self, monkeypatch):
        from octoever.crawl.runner import _execute_run
        from octoever.crawl.runs_store import get_run
        src, rid = self._prepare(monkeypatch, items=[], stats_extra={})
        asyncio.run(_execute_run(src, TENANT, rid, fetch_limit=10, trigger="manual"))
        assert get_run(TENANT, rid)["status"] == "empty"

    def test_partial_status_written(self, monkeypatch):
        from octoever.crawl.runner import _execute_run
        from octoever.crawl.runs_store import get_run
        items = [{"content": "x" * 100}]
        src, rid = self._prepare(monkeypatch, items=items,
                                 stats_extra={"list_total": 1, "list_hit": 1,
                                              "detail_total": 4, "content_hit": 1})
        asyncio.run(_execute_run(src, TENANT, rid, fetch_limit=10, trigger="manual"))
        assert get_run(TENANT, rid)["status"] == "partial"

    def test_all_hit_is_success(self, monkeypatch):
        from octoever.crawl.runner import _execute_run
        from octoever.crawl.runs_store import get_run
        items = [{"content": "x" * 100}]
        src, rid = self._prepare(monkeypatch, items=items,
                                 stats_extra={"list_total": 1, "list_hit": 1,
                                              "detail_total": 1, "content_hit": 1,
                                              "outcomes": {"ok": 2}})
        asyncio.run(_execute_run(src, TENANT, rid, fetch_limit=10, trigger="manual"))
        assert get_run(TENANT, rid)["status"] == "success"

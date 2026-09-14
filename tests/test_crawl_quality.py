"""内容质量护栏测试 —— evaluate_quality 纯函数 / record_quality 闩锁状态机 / runner 接线。

- alert 单例缓存必须清（同 test_crawl_drift：conftest 只清 DB 表，alerts.store._stores
  in-memory 缓存跨测试残留渠道/历史）。
- record_quality 对真实 store 运行：每次调用后 re-read store.get 验证 quality_state 持久化。
- runner 接线：monkeypatch `octoever.crawl.engine.run_crawl`（_execute_run 函数内 import ，
  调用时解析）→ 全空产出 → 任务行 quality_flags.empty=true，且 status 由 _resolve_status
  判为 **empty**（未采集到）——2026-09-10 起空产出不再是 success（用户拍板「没获取到=采集失败」）。
  告警谓词仍只认 error，故 empty 不触发失败告警（见 test_crawl_status.py）。
"""

import asyncio

import pytest

from octoever.crawl.engine import run_crawl
from octoever.crawl.quality import evaluate_quality, record_quality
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
        "id": "cs_quality_test",
        "name": "质量测试源",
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


# ───────────────────────── evaluate_quality 纯函数 ─────────────────────────

class TestEvaluateQuality:
    def test_empty_signal(self):
        q = evaluate_quality({"fetched": 3}, [], _src())
        assert q["empty"] is True and q["produced"] == 0
        assert q["ratio"] == 0.0 and q["low_text"] is False

    def test_not_empty(self):
        items = [{"content": "x" * 100} for _ in range(3)]
        q = evaluate_quality({"fetched": 3}, items, _src())
        assert q["empty"] is False and q["produced"] == 3
        assert q["ratio"] == 1.0 and q["low_text"] is False

    def test_zero_fetched_defensive(self):
        """fetched=0 不算 empty（源未抓到页是另一回事，不污染空产出判定）。"""
        q = evaluate_quality({"fetched": 0}, [], _src())
        assert q["empty"] is False and q["ratio"] == 0.0

    def test_low_text(self):
        items = [{"content": "短"} for _ in range(3)]  # 每个 1 字符 < 50
        q = evaluate_quality({"fetched": 3}, items, _src())
        assert q["low_text"] is True and q["empty"] is False

    def test_low_text_disabled_by_zero_threshold(self):
        from octoever.config import settings
        old = settings.crawl_quality_min_text_len
        settings.crawl_quality_min_text_len = 0
        try:
            q = evaluate_quality({"fetched": 3}, [{"content": "短"}], _src())
            assert q["low_text"] is False
        finally:
            settings.crawl_quality_min_text_len = old

    def test_dedup_ratio(self):
        q = evaluate_quality({"fetched": 5, "dedup_content": 9}, [{"content": "a"}], _src())
        assert q["dedup_ratio"] == 0.9

    def test_dedup_ratio_zero_seen(self):
        q = evaluate_quality({"fetched": 0, "dedup_content": 0}, [], _src())
        assert q["dedup_ratio"] == 0.0

    def test_ratio_partial(self):
        q = evaluate_quality({"fetched": 4}, [{"content": "x"}], _src())
        assert q["ratio"] == 0.25

    def test_stats_none_regression(self):
        q = evaluate_quality(None, None, _src())
        assert q["empty"] is False and q["fetched"] == 0 and q["produced"] == 0

    def test_dedup_high_flag(self):
        """B2：去重率超阈值 → dedup_high 信号（旧死键 crawl_quality_max_dedup_ratio 启用）。"""
        q = evaluate_quality({"fetched": 5, "dedup_content": 19}, [{"content": "x"}], _src())
        assert q["dedup_ratio"] == 0.95 and q["dedup_high"] is True
        assert q["empty"] is False and q["bad"] is True

    def test_ratio_low_flag(self):
        """B2：比例口径启用且 ratio 低于阈值 → ratio_low 信号（旧死键 ratio_enabled/min_ratio 启用）。"""
        from octoever.config import settings
        old = settings.crawl_quality_ratio_enabled
        settings.crawl_quality_ratio_enabled = True
        try:
            q = evaluate_quality({"fetched": 20}, [{"content": "x"}], _src())
            assert q["ratio"] == 0.05 and q["ratio_low"] is True
            assert q["empty"] is False and q["bad"] is True
        finally:
            settings.crawl_quality_ratio_enabled = old

    def test_ratio_low_off_by_default(self):
        """比例口径默认关 → 低比例不触发 ratio_low（不改变既有行为）。"""
        q = evaluate_quality({"fetched": 20}, [{"content": "x"}], _src())
        assert q["ratio_low"] is False

    def test_bad_false_when_all_signals_ok(self):
        q = evaluate_quality({"fetched": 3}, [{"content": "x" * 100} for _ in range(3)], _src())
        assert q["bad"] is False

    def test_low_text_exempt_when_content_off(self):
        """正文关源（parse.include_content=False）：每行 content 空是刻意设计，不误触 low_text/闩锁告警。"""
        items = [{"content": ""} for _ in range(3)]
        q = evaluate_quality({"fetched": 3}, items, _src(parse={"include_content": False}))
        assert q["produced"] == 3 and q["ratio"] == 1.0
        assert q["low_text"] is False and q["avg_text_len"] == 0
        assert q["bad"] is False  # empty/去重/比例均不触发

    def test_low_text_still_fires_when_content_on_empty(self):
        """对照：正文仍抓却整批空内容 → low_text 照旧触发（豁免只针对刻意关正文的源）。"""
        items = [{"content": ""} for _ in range(3)]
        q = evaluate_quality({"fetched": 3}, items, _src(parse={"content_selector": ".detail"}))
        assert q["low_text"] is True and q["bad"] is True

    # ── 文档页行（详情页自身就是 PDF/Word，v0.69 引擎埋 `_doc_page`）──

    def test_low_text_exempt_for_document_page_rows(self):
        """整批都是文档页行 → 正文留空是设计，不误触 low_text/闩锁告警。

        没有这条豁免，纯 PDF 源会**永久**判低文本 → 进 bad → 持续告警 + 布防重试，
        而它其实一切正常。
        """
        items = [{"content": "", "_doc_page": True} for _ in range(3)]
        q = evaluate_quality({"fetched": 3}, items, _src(parse={"content_selector": ".detail"}))
        assert q["produced"] == 3 and q["ratio"] == 1.0
        assert q["low_text"] is False and q["avg_text_len"] == 0
        assert q["bad"] is False

    def test_low_text_averages_over_non_document_rows_only(self):
        """混合源：平均长度只在非文档页行上算 —— 否则几行文档页就能把整源拖进 low_text。"""
        items = [{"content": "x" * 100}, {"content": "", "_doc_page": True}]
        q = evaluate_quality({"fetched": 2}, items, _src(parse={"content_selector": ".detail"}))
        assert q["produced"] == 2
        assert q["avg_text_len"] == 100 and q["low_text"] is False

    def test_real_empty_html_rows_still_fire_alongside_documents(self):
        """对照：非文档页行仍然空 → low_text 照旧触发（豁免不能变成整源的免死金牌）。"""
        items = [{"content": ""}, {"content": "", "_doc_page": True}]
        q = evaluate_quality({"fetched": 2}, items, _src(parse={"content_selector": ".detail"}))
        assert q["low_text"] is True and q["bad"] is True

    # ── 任务状态判定字段（2026-09-10，供 runner._resolve_status）──

    def test_no_data_ignores_fetched(self):
        """no_data 不看 fetched：0 页 0 产出（全被 robots/黑名单拦）也该判 empty。
        与既有 empty 的关键差异 —— 后者要求 fetched>0，保持原样不动。"""
        q = evaluate_quality({"fetched": 0}, [], _src())
        assert q["no_data"] is True and q["empty"] is False

    def test_no_data_exempt_for_all_seen_round(self):
        """增量空轮（本轮全 URL 已见、seen_new==0）→ 非 no_data：0 产出是常态，不该报「未采集到」。"""
        q = evaluate_quality({"fetched": 5, "seen_skipped": 5, "seen_new": 0}, [], _src())
        assert q["all_seen"] is True and q["no_data"] is False

    def test_partial_on_missed_detail(self):
        """抓到详情页却没提出正文（detail_total 3 / content_hit 1）→ miss_detail=2 → partial。"""
        items = [{"content": "x" * 100}]
        q = evaluate_quality({"fetched": 4, "list_total": 1, "list_hit": 1,
                              "detail_total": 3, "content_hit": 1}, items, _src())
        assert q["miss_detail"] == 2
        assert q["partial"] is True and q["no_data"] is False

    def test_partial_on_http_bad(self):
        """本轮有页面请求失败（4xx/5xx/error）→ http_bad > 0 → partial（即使详情页全命中）。"""
        items = [{"content": "x" * 100}]
        q = evaluate_quality({"fetched": 3, "detail_total": 1, "content_hit": 1,
                              "outcomes": {"ok": 2, "http_4xx": 1}}, items, _src())
        assert q["http_bad"] == 1
        assert q["miss_detail"] == 0 and q["partial"] is True

    def test_full_hit_is_not_partial(self):
        items = [{"content": "x" * 100} for _ in range(3)]
        q = evaluate_quality({"fetched": 4, "list_total": 1, "list_hit": 1,
                              "detail_total": 3, "content_hit": 3,
                              "outcomes": {"ok": 4}}, items, _src())
        assert q["miss_detail"] == 0 and q["http_bad"] == 0
        assert q["partial"] is False and q["no_data"] is False

    def test_partial_does_not_change_bad(self):
        """partial **不并入** bad —— bad 驱动告警闩锁与推送，行为必须零变化。"""
        items = [{"content": "x" * 100}]
        q = evaluate_quality({"fetched": 4, "detail_total": 3, "content_hit": 1}, items, _src())
        assert q["partial"] is True and q["bad"] is False

    def test_zero_produced_is_never_partial(self):
        """0 产出走 no_data/empty 口径，绝不同时是 partial（两态互斥，前端按 status 单值渲染）。"""
        q = evaluate_quality({"fetched": 4, "detail_total": 3, "content_hit": 0}, [], _src())
        assert q["partial"] is False and q["no_data"] is True

    def test_new_fields_survive_stats_none(self):
        """stats=None 防御路径下新增四键仍存在：缺失计数记 0 → 不可能 partial。
        no_data 为 True 是**有意**的（0 页 0 产出同样是「没采集到」，判定不看 fetched）。"""
        q = evaluate_quality(None, None, _src())
        assert q["miss_detail"] == 0 and q["http_bad"] == 0
        assert q["partial"] is False and q["no_data"] is True


# ───────────────────────── record_quality 闩锁状态机 ─────────────────────────

class TestRecordQuality:
    def _new(self, **over):
        created = get_crawl_source_store().create(TENANT, _src(**over), "creator")
        assert created is not None
        return created

    def _empty(self):
        return {"empty": True, "low_text": False, "dedup_high": False, "ratio_low": False,
                "dedup_ratio": 1.0, "ratio": 0.0, "bad": True, "fetched": 3, "produced": 0}

    def _good(self):
        return {"empty": False, "low_text": False, "dedup_high": False, "ratio_low": False,
                "dedup_ratio": 0.0, "ratio": 1.0, "bad": False, "fetched": 3, "produced": 3}

    def _bad(self, **over):
        base = {"empty": False, "low_text": False, "dedup_high": False, "ratio_low": False,
                "dedup_ratio": 0.0, "ratio": 1.0, "bad": True, "fetched": 3, "produced": 3,
                "avg_text_len": 100}
        base.update(over)
        return base

    def _store(self):
        from octoever.alerts import get_alert_store
        return get_alert_store(TENANT)

    def test_increments_and_triggers(self):
        src = self._new()
        sid = src["id"]
        for _ in range(3):
            asyncio.run(record_quality(src, {}, self._empty(), tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, sid)
        assert src["quality_state"]["consecutive_bad"] == 3
        assert src["quality_state"]["triggered"] is True
        hist = self._store().get_rule_history("crawl_quality", days=3650, limit=50)
        assert len(hist) == 1
        assert hist[0].rule_id == "crawl_quality"
        assert hist[0].task_id == sid
        assert hist[0].rule_name == "内容质量告警"

    def test_latch_prevents_refire(self):
        src = self._new()
        sid = src["id"]
        for _ in range(4):  # 触发(3) + 再空(4)
            asyncio.run(record_quality(src, {}, self._empty(), tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, sid)
        assert src["quality_state"]["consecutive_bad"] == 4
        assert src["quality_state"]["triggered"] is True
        hist = self._store().get_rule_history("crawl_quality", days=3650, limit=50)
        assert len(hist) == 1  # 未重复告警

    def test_recovery_resets_and_can_retrigger(self):
        src = self._new()
        sid = src["id"]
        for _ in range(3):
            asyncio.run(record_quality(src, {}, self._empty(), tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, sid)
        assert src["quality_state"]["triggered"] is True
        asyncio.run(record_quality(src, {}, self._good(), tenant_id=TENANT))
        src = get_crawl_source_store().get(TENANT, sid)
        assert src["quality_state"]["consecutive_bad"] == 0
        assert src["quality_state"]["triggered"] is False
        for _ in range(3):  # 恢复后再空 → 重新告警
            asyncio.run(record_quality(src, {}, self._empty(), tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, sid)
        assert src["quality_state"]["triggered"] is True
        hist = self._store().get_rule_history("crawl_quality", days=3650, limit=50)
        assert len(hist) == 2

    def test_no_channels_no_alert_but_counts(self):
        """渠道留空 → 只累加连续计数、不发送、不闩锁（triggered 保持 False）。"""
        src = self._new(alerts={"enabled": True, "channels": []})
        sid = src["id"]
        for _ in range(4):
            asyncio.run(record_quality(src, {}, self._empty(), tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, sid)
        assert src["quality_state"]["consecutive_bad"] == 4
        assert src["quality_state"]["triggered"] is False
        assert self._store().get_rule_history("crawl_quality", days=3650, limit=50) == []

    def test_alerts_disabled_no_alert(self):
        src = self._new(alerts={"enabled": False, "channels": ["webhook"]})
        for _ in range(4):
            asyncio.run(record_quality(src, {}, self._empty(), tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, src["id"])
        assert src["quality_state"]["triggered"] is False
        assert self._store().get_rule_history("crawl_quality", days=3650, limit=50) == []

    def test_good_run_no_runtime_write(self):
        """非空产出且无历史闩锁 → 不写 quality_state（避免每轮都动源配置）。"""
        src = self._new()
        asyncio.run(record_quality(src, {}, self._good(), tenant_id=TENANT))
        fresh = get_crawl_source_store().get(TENANT, src["id"])
        assert "quality_state" not in fresh

    def test_alerts_missing_defensive(self):
        """旧源无 alerts 字段 → 不告警但计数仍写回（传入手工去 alert 的 dict 模拟旧数据）。"""
        src = self._new()
        src.pop("alerts", None)  # 模拟旧数据：无 alerts 配置
        state = None
        for _ in range(4):
            state = asyncio.run(record_quality(src, {}, self._empty(), tenant_id=TENANT))
            src["quality_state"] = state  # 模拟 store 回写后的再读（回传累积态）
        assert state is not None
        assert state["consecutive_bad"] == 4
        assert state["triggered"] is False
        assert self._store().get_rule_history("crawl_quality", days=3650, limit=50) == []

    def test_unknown_source_no_raise(self):
        """源已删除 → update_runtime 返回 None，record_quality 不抛。"""
        state = asyncio.run(record_quality(_src(), {}, self._empty(), tenant_id=TENANT))
        assert state is not None and state["consecutive_bad"] == 1

    # ── B2：low_text / dedup_high / ratio_low 同样驱动闩锁与告警（不再只展示） ──

    def _assert_triggered(self, quality):
        src = self._new()
        sid = src["id"]
        for _ in range(3):
            asyncio.run(record_quality(src, {}, quality, tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, sid)
        assert src["quality_state"]["consecutive_bad"] == 3
        assert src["quality_state"]["triggered"] is True
        hist = self._store().get_rule_history("crawl_quality", days=3650, limit=50)
        assert len(hist) == 1
        assert "质量异常" in hist[0].message

    def test_low_text_drives_latch_and_alert(self):
        """B2：连续低文本 → 触发告警（旧实现只展示 quality_flags）。"""
        self._assert_triggered(self._bad(low_text=True, avg_text_len=10))

    def test_dedup_high_drives_latch_and_alert(self):
        """B2：连续高去重率 → 触发告警。"""
        self._assert_triggered(self._bad(dedup_high=True, dedup_ratio=0.95))

    def test_ratio_low_drives_latch_and_alert(self):
        """B2：比例口径启用且连续低比例 → 触发告警。"""
        self._assert_triggered(self._bad(ratio_low=True, ratio=0.05))

    def test_mixed_signals_count_together(self):
        """B2：全空与低文本交替 → 同一闩锁连续计数，混到阈值即告警。"""
        src = self._new()
        sid = src["id"]
        seq = [self._empty(), self._bad(low_text=True, avg_text_len=5), self._bad(dedup_high=True, dedup_ratio=0.99)]
        for q in seq:
            asyncio.run(record_quality(src, {}, q, tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, sid)
        assert src["quality_state"]["consecutive_bad"] == 3
        assert src["quality_state"]["triggered"] is True
        assert len(self._store().get_rule_history("crawl_quality", days=3650, limit=50)) == 1

    def test_legacy_state_migrates_no_refire(self):
        """B2：旧 quality_state（consecutive_empty 键）平滑迁移；已触发过 → 不再重告警。"""
        src = self._new()
        sid = src["id"]
        old = {"consecutive_empty": 5, "last_empty": True, "last_checked_at": "2026-08-30T10:00:00",
               "triggered": True}
        get_crawl_source_store().update_runtime(TENANT, sid, {"quality_state": old})
        src = get_crawl_source_store().get(TENANT, sid)
        state = asyncio.run(record_quality(src, {}, self._empty(), tenant_id=TENANT))
        assert state["consecutive_bad"] == 6  # 旧计数 5 迁移 + 本轮 1
        assert state["triggered"] is True      # 已闩锁不重告警
        assert self._store().get_rule_history("crawl_quality", days=3650, limit=50) == []

    def test_legacy_state_migrated_recovers(self):
        """B2：旧闩锁状态遇到恢复轮 → 计数清零、闩锁解除（迁移后仍可再触发）。"""
        src = self._new()
        sid = src["id"]
        get_crawl_source_store().update_runtime(
            TENANT, sid, {"quality_state": {"consecutive_empty": 3, "triggered": True}})
        src = get_crawl_source_store().get(TENANT, sid)
        asyncio.run(record_quality(src, {}, self._good(), tenant_id=TENANT))
        fresh = get_crawl_source_store().get(TENANT, sid)
        assert fresh["quality_state"]["consecutive_bad"] == 0
        assert fresh["quality_state"]["triggered"] is False


# ───────────────────────── runner 接线：全空 → quality_flags ─────────────────────────

class TestRunnerWiring:
    """_execute_run 全链路：run_crawl → quality → persist → finish_run(quality_flags)。

    _execute_run 由 launch_run 调用（其先填 _run_state[sid]）；直接测试需手动补占位。
    persist_crawl_results 也一并 stub，隔离业务库落库。
    """

    def _prepare(self, monkeypatch, *, items, fetched):
        from octoever.crawl import runner as runner_mod
        from octoever.crawl.runs_store import start_run
        src = get_crawl_source_store().create(
            TENANT, _src(alerts={"enabled": True, "channels": ["webhook"]}), "creator")
        sid = src["id"]
        rid = start_run(TENANT, sid, src["name"], "manual")
        # 模拟 launch_run 先占位（_execute_run 结尾 update 该 dict）
        runner_mod._run_state[sid] = {"running": True, "run_id": rid}

        async def fake_run_crawl(source, *, emit_log=None, tenant_id=None, fetch_limit=0,
                                 stats=None, cancel_event=None, fetch_budget=None, **kw):
            stats["fetched"] = fetched
            return items

        async def fake_persist(tid, source, items, *, task_id):
            return {"saved": len(items), "target_table": "", "datasource_id": ""}

        monkeypatch.setattr("octoever.crawl.engine.run_crawl", fake_run_crawl)
        monkeypatch.setattr("octoever.crawl.persist.persist_crawl_results", fake_persist)
        return src, rid, sid

    def test_empty_run_marks_quality_flags(self, monkeypatch):
        from octoever.crawl.runner import _execute_run
        from octoever.crawl.runs_store import get_run
        src, rid, _ = self._prepare(monkeypatch, items=[], fetched=3)
        asyncio.run(_execute_run(src, TENANT, rid, fetch_limit=10, trigger="manual"))

        row = get_run(TENANT, rid)
        # 2026-09-10：抓了 3 页产出 0 条 → status=empty（此前恒 success，是「全是 100%」的根因）
        assert row["status"] == "empty"
        assert row["produced"] == 0
        assert row["quality_flags"]["empty"] is True
        assert row["quality_flags"]["no_data"] is True
        assert row["quality_flags"]["fetched"] == 3
        # 任务行回写路径上的 run_crawl 调用者（真实引擎）不受 monkeypatch 影响
        assert callable(run_crawl)

    def test_good_run_quality_flags_not_empty(self, monkeypatch):
        from octoever.crawl.runner import _execute_run
        from octoever.crawl.runs_store import get_run
        items = [{"content": "x" * 100, "source_ref": "u1", "title": "t1"}]
        src, rid, _ = self._prepare(monkeypatch, items=items, fetched=3)
        asyncio.run(_execute_run(src, TENANT, rid, fetch_limit=10, trigger="manual"))

        row = get_run(TENANT, rid)
        assert row["status"] == "success"
        assert row["quality_flags"]["empty"] is False
        assert row["quality_flags"]["produced"] == 1
        assert row["quality_flags"]["ratio"] == 0.33


# ───────────────────────── _sanitize_config 脱敏快照（P2-D1）─────────────────────────

class TestSanitizeConfigRedaction:
    """快照脱敏：cookies/login 置空、敏感头剥离、proxy/proxies userinfo 剥除（保留 host[:port]）。"""

    def _cfg(self, **fetch):
        return {"name": "s", "type": "list_page", "fetch": {"timeout": 5, **fetch}}

    def test_cookies_and_login_emptied(self):
        from octoever.crawl.versioning import _sanitize_config
        out = _sanitize_config(self._cfg(
            cookies={"sid": "secret"}, login={"username": "u", "password": "p"}))
        assert out["fetch"]["cookies"] == {}
        assert out["fetch"]["login"] == {}
        assert "sid" not in out["fetch"]["cookies"]

    def test_sensitive_headers_stripped_others_kept(self):
        from octoever.crawl.versioning import _sanitize_config
        out = _sanitize_config(self._cfg(headers={
            "Authorization": "Bearer xxx", "X-Api-Key": "k", "User-Agent": "Bot/1.0"}))
        assert "Authorization" not in out["fetch"]["headers"]
        assert "X-Api-Key" not in out["fetch"]["headers"]
        assert out["fetch"]["headers"]["User-Agent"] == "Bot/1.0"

    def test_proxy_userinfo_stripped(self):
        from octoever.crawl.versioning import _sanitize_config
        out = _sanitize_config(self._cfg(proxy="http://user:pass@proxy.example.com:8080"))
        assert out["fetch"]["proxy"] == "http://proxy.example.com:8080"

    def test_proxies_list_userinfo_stripped_each(self):
        from octoever.crawl.versioning import _sanitize_config
        out = _sanitize_config(self._cfg(proxies=[
            "http://a:b@p1.example.com:8080", "http://c@d@p2.example.com"]))
        assert out["fetch"]["proxies"] == [
            "http://p1.example.com:8080", "http://p2.example.com"]

    def test_proxy_without_userinfo_unchanged(self):
        from octoever.crawl.versioning import _sanitize_config
        out = _sanitize_config(self._cfg(proxy="http://proxy.example.com:8080"))
        assert out["fetch"]["proxy"] == "http://proxy.example.com:8080"

    def test_proxy_ipv6_userinfo_stripped(self):
        from octoever.crawl.versioning import _sanitize_config
        out = _sanitize_config(self._cfg(proxy="http://u:p@[::1]:8080"))
        assert out["fetch"]["proxy"] == "http://[::1]:8080"

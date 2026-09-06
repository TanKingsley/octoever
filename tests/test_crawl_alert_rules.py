"""采集源告警规则表（alerts.rules）测试 —— 三类事件规则化 + 存量回退。

背景：原每源 alerts.{enabled,channels} 一拖三（任务失败 / 反爬暂停 / 内容质量），无独立开关。
本特性在 alerts 上加 `rules` 事件规则表：rules 非空 = 每事件独立判定（权威）；rules 空/缺失 =
完全回退旧 alerts.{enabled,channels}（存量源逐字节不变）。漂移仍走独立 drift 块，不在此表。

- 纯单元：crawl/alerts_rules.alert_channels 判定矩阵 + source_store._normalize_alert_rules 白名单；
- store 往返：create 存 rules / 旧源缺省补空 rules / update 整块替换；
- runner 解耦：任务失败与反爬暂停各自规则行独立触发，rules 覆盖旧 enabled 主开关；
- quality 解耦：quality 规则关（即使旧 enabled=True）→ 只计数不告警；规则开 → 正常告警。

（渠道未实际配置时 send 仍落 failed entry → add_history → history 可断言，同既有 drift/quality 测试。）
"""

import asyncio

import pytest

from octoever.crawl import alerts_rules
from octoever.crawl import source_store as sstore
from octoever.crawl.source_store import get_crawl_source_store

TENANT = "default"
EVENTS = ("task_failed", "anticrawl_pause", "quality")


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
    """清 alerts.store 单例缓存（conftest 只清 DB 表，in-memory 缓存跨测试残留渠道/历史）。"""
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    yield
    _astore._stores.clear()


def _rule(ev, on=False, chans=()):
    return {"id": f"alert_{ev}", "event": ev, "enabled": on, "channels": list(chans)}


def _alert_legacy(enabled=True, chans=("webhook",)):
    return {"enabled": enabled, "channels": list(chans)}


def _alert_rules(*rows):
    """构造规则模式 alerts：全部事件行齐全（缺省关），enabled/channels 由开启行派生。"""
    by = {r["event"]: r for r in rows if r["event"] in EVENTS}
    rules = [_rule(ev) if ev not in by else by[ev] for ev in EVENTS]
    on = [r for r in rules if r["enabled"]]
    chans = sorted({c for r in on for c in r["channels"]})
    return {"enabled": len(on) > 0, "channels": chans, "rules": rules}


def _src(**over):
    src = {
        "id": "cs_alert_rules_test",
        "name": "告警规则测试源",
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
        "alerts": _alert_legacy(),
    }
    src.update(over)
    return src


# ───────────────────────── 纯单元：alerts_rules.alert_channels 判定矩阵 ─────────────────────────

class TestAlertChannelsResolver:
    def test_rules_authoritative_enabled(self):
        src = _src(alerts=_alert_rules(_rule("task_failed", True, ("email", "webhook"))))
        assert alerts_rules.alert_channels(src, "task_failed") == ["email", "webhook"]

    def test_rules_disabled_empty(self):
        src = _src(alerts=_alert_rules(_rule("task_failed", False, ("email",))))
        assert alerts_rules.alert_channels(src, "task_failed") == []

    def test_rules_missing_event_empty(self):
        """规则表权威：未列该事件（如只配了 quality）→ 该事件不告警，不回退旧键。"""
        src = _src(alerts=_alert_rules(_rule("quality", True, ("webhook",))))
        assert alerts_rules.alert_channels(src, "task_failed") == []

    def test_rules_override_legacy_master(self):
        """rules 非空即使全关也覆盖旧 enabled=True（权威口径，防旧键误开）。"""
        src = _src(alerts={
            "enabled": True, "channels": ["webhook"],
            "rules": [_rule(e) for e in EVENTS],  # 全关
        })
        assert alerts_rules.alert_channels(src, "anticrawl_pause") == []

    def test_fallback_legacy_enabled(self):
        src = _src(alerts={"enabled": True, "channels": ["webhook", "email"]})
        assert alerts_rules.alert_channels(src, "task_failed") == ["webhook", "email"]

    def test_fallback_disabled_empty(self):
        src = _src(alerts={"enabled": False, "channels": ["webhook"]})
        assert alerts_rules.alert_channels(src, "quality") == []

    def test_missing_alerts_safe(self):
        assert alerts_rules.alert_channels(_src(alerts=None), "task_failed") == []
        assert alerts_rules.alert_channels({}, "quality") == []

    def test_has_rules_and_rule_for(self):
        src = _src(alerts=_alert_rules(_rule("quality", True)))
        assert alerts_rules.has_rules(src) is True
        assert alerts_rules.rule_for(src, "quality")["enabled"] is True
        assert alerts_rules.rule_for(src, "task_failed")["enabled"] is False  # 行存在但关
        assert alerts_rules.has_rules(_src(alerts=_alert_legacy())) is False

    def test_rule_for_missing_event_none(self):
        """部分规则表（仅 quality 一条）→ 未列事件 rule_for=None、渠道 []。"""
        raw = {"enabled": True, "channels": ["webhook"],
               "rules": [_rule("quality", True, ("webhook",))]}
        src = _src(alerts=raw)
        assert alerts_rules.rule_for(src, "task_failed") is None
        assert alerts_rules.alert_channels(src, "task_failed") == []


# ───────────────────────── 纯单元：normalize 白名单 ─────────────────────────

class TestNormalizeAlertRules:
    def test_default_empty(self):
        out = sstore._normalize_alerts({"enabled": True, "channels": ["email"]})
        assert out["enabled"] is True and out["channels"] == ["email"]
        assert out["rules"] == []  # 旧形态 → 空规则（回退），不默认开启任何事件

    def test_whitelist_drop_invalid_and_dedupe(self):
        raw = {
            "rules": [
                {"id": "a", "event": "task_failed", "enabled": True, "channels": ["email"]},
                {"id": "b", "event": "task_failed", "enabled": True, "channels": ["webhook"]},  # 同 event 去重
                {"id": "c", "event": "quality", "enabled": True, "channels": []},
                {"id": "d", "event": "evaporate", "enabled": True},  # 非法 event
                {"event": "anticrawl_pause"},  # 无 id
                "junk",
            ]
        }
        rules = sstore._normalize_alerts(raw)["rules"]
        assert [r["event"] for r in rules] == ["task_failed", "quality", "anticrawl_pause"]
        assert rules[0]["channels"] == ["email"]           # 去重留首条
        assert rules[0]["id"] == "a"
        assert rules[2]["id"] == "alert_anticrawl_pause"    # 缺 id 派生
        assert rules[2]["enabled"] is False
        assert all(r["channels"] for r in rules[:1]) and rules[1]["channels"] == []

    def test_non_list_safe(self):
        assert sstore._normalize_alert_rules(None) == []
        assert sstore._normalize_alert_rules({"event": "quality"}) == []


# ───────────────────────── store 往返 ─────────────────────────

class TestStoreRoundTrip:
    def test_create_persists_rules(self):
        alerts = _alert_rules(_rule("task_failed", True, ("email",)), _rule("quality", True, ("webhook",)))
        src = get_crawl_source_store().create(TENANT, _src(alerts=alerts), "creator")
        got = get_crawl_source_store().get(TENANT, src["id"])["alerts"]
        assert [r["event"] for r in got["rules"]] == list(EVENTS)
        assert got["rules"][0]["enabled"] is True and got["rules"][0]["channels"] == ["email"]
        assert got["rules"][1]["enabled"] is False                 # 缺省关
        assert got["rules"][2]["enabled"] is True and got["rules"][2]["channels"] == ["webhook"]

    def test_legacy_alerts_no_rules_stored_empty(self):
        """旧形态源（只配 enabled/channels）→ 落库补 rules:[]，保留回退语义。"""
        src = get_crawl_source_store().create(TENANT, _src(alerts=_alert_legacy()), "creator")
        alerts = get_crawl_source_store().get(TENANT, src["id"])["alerts"]
        assert alerts["enabled"] is True and alerts["channels"] == ["webhook"]
        assert alerts["rules"] == []

    def test_update_replaces_rules_whole(self):
        src = get_crawl_source_store().create(
            TENANT, _src(alerts=_alert_rules(_rule("task_failed", True, ("email",)))), "creator")
        # 整表替换为 quality 一条开（task_failed 行消失）
        upd = get_crawl_source_store().update(TENANT, src["id"], {
            "alerts": _alert_rules(_rule("quality", True, ("sms",))),
        })
        rules = upd["alerts"]["rules"]
        assert rules[0]["enabled"] is False and rules[0]["channels"] == []   # task_failed 已被替换为关
        assert rules[2]["enabled"] is True and rules[2]["channels"] == ["sms"]
        # update 后规则模式生效：task_failed 关 → 旧 enabled 主开关也已被派生关掉，无残留
        assert upd["alerts"]["enabled"] is True


# ───────────────────────── runner：失败 / 反爬暂停 各自独立 ─────────────────────────

class TestRunnerRuleDecoupling:
    def _hist(self, rule_id):
        from octoever.alerts import get_alert_store
        return get_alert_store(TENANT).get_rule_history(rule_id, days=3650, limit=50)

    def test_failure_and_pause_independent(self):
        """同源仅开 task_failed：失败 → 告警；反爬暂停 → 不告警（原一拖三会都发）。"""
        from octoever.crawl.runner import _send_failure_alert
        alerts = _alert_rules(_rule("task_failed", True, ("webhook",)))  # anticrawl/quality 关
        src = get_crawl_source_store().create(TENANT, _src(alerts=alerts), "creator")
        asyncio.run(_send_failure_alert(src, TENANT, 1001, "boom"))
        hist = self._hist("crawl_failure")
        assert len(hist) == 1 and hist[0].rule_name == "采集任务失败告警"
        assert self._hist("crawl_anticrawl_pause") == []

    def test_pause_only_when_its_rule_on(self):
        from octoever.crawl.runner import _send_failure_alert, _send_pause_alert
        alerts = _alert_rules(_rule("anticrawl_pause", True, ("webhook",)))  # task_failed 关
        src = get_crawl_source_store().create(TENANT, _src(alerts=alerts), "creator")
        asyncio.run(_send_pause_alert(src, TENANT, src["id"]))
        assert len(self._hist("crawl_anticrawl_pause")) == 1
        asyncio.run(_send_failure_alert(src, TENANT, 1002, "boom"))
        assert self._hist("crawl_failure") == []

    def test_rules_override_legacy_master_pause(self):
        """rules 全关但旧 enabled=True → 反爬暂停不告警（权威规则表覆盖旧主开关）。"""
        from octoever.crawl.runner import _send_pause_alert
        alerts = {"enabled": True, "channels": ["webhook"], "rules": [_rule(e) for e in EVENTS]}
        src = get_crawl_source_store().create(TENANT, _src(alerts=alerts), "creator")
        asyncio.run(_send_pause_alert(src, TENANT, src["id"]))
        assert self._hist("crawl_anticrawl_pause") == []


# ───────────────────────── quality：规则关只计数 / 规则开正常告警 ─────────────────────────

class TestQualityRuleDecoupling:
    def _empty(self):
        return {"empty": True, "low_text": False, "dedup_high": False, "ratio_low": False,
                "dedup_ratio": 1.0, "ratio": 0.0, "bad": True, "fetched": 3, "produced": 0}

    def _new(self, **over):
        return get_crawl_source_store().create(TENANT, _src(**over), "creator")

    def _store(self):
        from octoever.alerts import get_alert_store
        return get_alert_store(TENANT)

    def test_rule_disabled_counts_but_no_alert(self):
        """quality 规则关 + 旧 enabled=True（主开关被规则覆盖）→ 连续累计、不告警不闩锁。"""
        from octoever.crawl.quality import record_quality
        alerts = {"enabled": True, "channels": ["webhook"], "rules": [_rule(e) for e in EVENTS]}
        src = self._new(alerts=alerts)
        sid = src["id"]
        for _ in range(4):
            asyncio.run(record_quality(src, {}, self._empty(), tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, sid)
        assert src["quality_state"]["consecutive_bad"] == 4
        assert src["quality_state"]["triggered"] is False
        assert self._store().get_rule_history("crawl_quality", days=3650, limit=50) == []

    def test_rule_enabled_triggers(self):
        """仅 quality 规则开（任务失败/反爬均关）→ 连续达阈值正常告警，rule 元数据不变。"""
        from octoever.crawl.quality import record_quality
        alerts = _alert_rules(_rule("quality", True, ("webhook",)))
        src = self._new(alerts=alerts)
        sid = src["id"]
        for _ in range(3):
            asyncio.run(record_quality(src, {}, self._empty(), tenant_id=TENANT))
            src = get_crawl_source_store().get(TENANT, sid)
        assert src["quality_state"]["triggered"] is True
        hist = self._store().get_rule_history("crawl_quality", days=3650, limit=50)
        assert len(hist) == 1
        assert hist[0].rule_id == "crawl_quality"
        assert hist[0].rule_name == "内容质量告警"

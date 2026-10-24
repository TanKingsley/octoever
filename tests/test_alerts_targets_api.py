"""`GET /alerts/targets` —— 个人渠道页那张「哪些告警会通过这个渠道找到我」的来源清单。

这张表**只读**，但它是用户排查「配了个人渠道却没收到」的唯一入口，所以它说的每句话
都必须和 `alerts/store.py resolve_instances` 的实际判定**同口径**。本文件钉住的正是
几处「写错了也不报错、只是静静地说反话」的地方：

1. `reaches_me` 的分类：`tenant_only` 必须真的对应「受众闸门关掉个人渠道路径」；
2. 🔴 成本模型的 join key 是 `m.name or m.id`（与 `background.py:169` 逐字一致）——
   写成 `m.id` 会让成本行**永远**显示「未订阅」且不报错；
3. 🔴 采集源历史必须**同时**按 rule_id 与 task_id 匹配（rule_id 只区分事件、对所有源共用）；
4. 订阅表读不出来时端点必须**降级**而不是 500（迁移未跑 + 只重启新代码的那个真实场景）；
5. 系统巡检进表但**不可订阅**（后端受众硬编码 tenant，个人渠道永远收不到）。
"""

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

_TENANT = "default"


@pytest.fixture(autouse=True)
def _reset_alert_store():
    """清 alerts.store 单例缓存（in-memory 缓存跨测试残留渠道/规则/历史）。"""
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    yield
    _astore._stores.clear()


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=_TENANT, name=_TENANT, database_url=""))
        session.commit()
    finally:
        session.close()


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-targets-0123456789"


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    us = UserStore()
    us.create("tgt_ana", "Ana@123456", _TENANT, role="analyst")
    us.create("tgt_view", "View@123456", _TENANT, role="viewer")


def _client(user: str, role: str) -> TestClient:
    from octoever.auth.jwt_handler import create_token
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, _TENANT, role)}"})


# ── 造数据的小工具 ──

def _make_rule(store, *, name, channels, audience="user", rtype="task_status", **kw):
    from octoever.alerts.store import AlertRule
    r = AlertRule(name=name, channels=list(channels), audience=audience, trigger_type=rtype, **kw)
    return store.create_rule(r)


def _make_source(name, *, rules=None, alerts=None, drift=None):
    """造一个采集源。`rules` 走二次 update（`create` 不接受 rules 键的直通）。

    ⚠️ `create` 里 `enabled` 恒被 `_new_source` 置 False（须审批后才可启用），传它没用 ——
    端点回传的 `enabled` 对这四类目标都不参与判定，测试里不断言它。
    """
    from octoever.crawl.source_store import get_crawl_source_store
    store = get_crawl_source_store()
    payload = {"name": name}
    if alerts is not None:
        payload["alerts"] = alerts
    if drift is not None:
        payload["drift"] = drift
    src = store.create(_TENANT, payload, "tgt_ana")
    if rules is not None and src:
        store.update(_TENANT, src["id"], {"alerts": {"rules": rules}})
        src = store.get(_TENANT, src["id"])
    return src


def _rule_row(event, enabled, channels, audience="user"):
    return {"event": event, "enabled": enabled, "channels": list(channels), "audience": audience}


def _targets(client, channel=""):
    q = f"?channel={channel}" if channel else ""
    r = client.get(f"/api/v1/alerts/targets{q}")
    assert r.status_code == 200, r.text
    return r.json()


def _by_type(payload, ttype):
    return [t for t in payload["targets"] if t["target_type"] == ttype]


# ═══════════════════════════════════════════════════════════
# 角色门槛 / 参数校验
# ═══════════════════════════════════════════════════════════

def test_viewer_can_read_own_targets(_users):
    """🔴 v0.98：这是**个人派生视图**（身份被 `_current_user` 钉死），降到 viewer+。

    v0.91 曾与 /alerts 其余读侧统一在 analyst+ —— 但用户中心「通知渠道」那一屏
    「我的渠道」在上、「哪些告警会找到我」在下，只放开上面会让编辑者看到半屏 403。
    ⚠️ 已知取舍：行里的**目标名**（规则名/采集源名/成本模型名）是租户级的，降门后 viewer
    也看得到这些名字 —— 有意接受，不是漏判。
    """
    r = _client("tgt_view", "viewer").get("/api/v1/alerts/targets")
    assert r.status_code == 200, r.text
    assert "targets" in r.json()


def test_unknown_channel_is_rejected(_users):
    """未知渠道类型 → 400（不要静默返回一张空表，那会被当成「没有告警」）。"""
    assert _client("tgt_ana", "analyst").get("/api/v1/alerts/targets?channel=telegram").status_code == 400


# ═══════════════════════════════════════════════════════════
# 渠道过滤 + verdict
# ═══════════════════════════════════════════════════════════

def test_filters_by_channel_and_marks_audience_gate(_users):
    """只列发往该渠道的目标；受众=tenant 的行标成 tenant_only（这正是收不到的原因）。"""
    from octoever.alerts.store import get_alert_store
    store = get_alert_store(_TENANT)
    _make_rule(store, name="走企微的规则", channels=["wecom"])
    _make_rule(store, name="走邮件的规则", channels=["email"])
    _make_rule(store, name="只发租户级的规则", channels=["wecom"], audience="tenant")

    c = _client("tgt_ana", "analyst")
    names = {t["name"]: t for t in _by_type(_targets(c, "wecom"), "rule")}
    assert set(names) == {"走企微的规则", "只发租户级的规则"}, "email 规则不该出现在企微筛选里"
    assert names["走企微的规则"]["reaches_me"] == "not_subscribed"
    assert names["只发租户级的规则"]["reaches_me"] == "tenant_only"
    assert names["只发租户级的规则"]["audience"] == "tenant"

    assert [t["name"] for t in _by_type(_targets(c, "email"), "rule")] == ["走邮件的规则"]


def test_subscription_flips_reaches_me(_users):
    """订阅后该行变成 subscribed —— 这是这张表与写入侧唯一的对账点。"""
    from octoever.alerts.store import get_alert_store
    store = get_alert_store(_TENANT)
    rule = _make_rule(store, name="可订阅规则", channels=["wecom"])

    c = _client("tgt_ana", "analyst")
    assert _by_type(_targets(c, "wecom"), "rule")[0]["reaches_me"] == "not_subscribed"

    assert c.post("/api/v1/alerts/subscriptions",
                  json={"target_type": "rule", "target_id": rule.id}).status_code == 200
    row = _by_type(_targets(c, "wecom"), "rule")[0]
    assert row["subscribed"] is True and row["reaches_me"] == "subscribed"


def test_rule_rows_carry_initiator_seed_but_never_a_verdict(_users):
    """发起人种子是**静态布尔**，不是 verdict —— 它在读侧不可知（见端点内注释）。"""
    from octoever.alerts.store import get_alert_store
    _make_rule(get_alert_store(_TENANT), name="规则A", channels=["wecom"])

    row = _by_type(_targets(_client("tgt_ana", "analyst"), "wecom"), "rule")[0]
    assert row["initiator_seed"] is True
    assert row["reaches_me"] in ("subscribed", "tenant_only", "not_subscribed")


# ═══════════════════════════════════════════════════════════
# 个人规则（v0.99）：见得到自己的、见不到别人的
# ═══════════════════════════════════════════════════════════

def test_my_personal_rule_row_is_marked_mine(_users):
    """🔴 自己的个人规则：`reaches_me='mine'` + 不可订阅 + 无发起人种子。

    `mine` 必须在 `_verdict` 里**排在 `subscribable` 判断之前** —— 个人规则也是
    `subscribable=False`，先判那个会把它 early-return 成 `"system"`（「系统级通知」），
    与「你自己的私有规则」正好是相反的两件事。
    """
    from octoever.alerts.store import get_alert_store
    _make_rule(get_alert_store(_TENANT), name="我的私有规则", channels=["wecom"],
               owner_user_id="tgt_ana")

    row = _by_type(_targets(_client("tgt_ana", "analyst"), "wecom"), "rule")[0]
    assert row["reaches_me"] == "mine"          # 不是 "system"
    assert row["subscribable"] is False
    assert row["initiator_seed"] is False       # 收件人被钉死成本人，没有发起人那一半
    assert row["owner_user_id"] == "tgt_ana"
    assert row["subscribed"] is False


def test_other_persons_personal_rule_is_invisible(_users):
    """🔴 别人的个人规则**完全不出现在我的表里**（连名字都不给）。

    这张表是 viewer+ —— 不过滤就等于把每个人私有规则的名字列给全租户。
    与 `GET /rules` 只出通用规则是同一条理由，只是这里还得放行我自己的那些。
    """
    from octoever.alerts.store import get_alert_store
    store = get_alert_store(_TENANT)
    _make_rule(store, name="别人的私有规则", channels=["wecom"], owner_user_id="tgt_view")

    an = _client("tgt_ana", "analyst")
    view = _client("tgt_view", "viewer")

    assert _by_type(_targets(an, "wecom"), "rule") == []
    # 本人（viewer 身份）看得到自己那条 —— 降门到 viewer+ 之后这条依然成立
    mine = _by_type(_targets(view, "wecom"), "rule")
    assert [r["name"] for r in mine] == ["别人的私有规则"]
    assert mine[0]["reaches_me"] == "mine"


def test_common_and_personal_rules_coexist_in_targets(_users):
    """通用规则与我的个人规则**同表并存**，各自的 verdict 互不串味。"""
    from octoever.alerts.store import get_alert_store
    store = get_alert_store(_TENANT)
    _make_rule(store, name="通用规则", channels=["wecom"])
    _make_rule(store, name="我的私有规则", channels=["wecom"], owner_user_id="tgt_ana")

    rows = {t["name"]: t for t in _by_type(_targets(_client("tgt_ana", "analyst"), "wecom"), "rule")}
    assert rows["通用规则"]["reaches_me"] == "not_subscribed"
    assert rows["通用规则"]["subscribable"] is True and rows["通用规则"]["initiator_seed"] is True
    assert rows["我的私有规则"]["reaches_me"] == "mine"
    assert rows["我的私有规则"]["subscribable"] is False


# ═══════════════════════════════════════════════════════════
# 🔴 成本模型的 join key
# ═══════════════════════════════════════════════════════════

def test_cost_model_subscription_uses_name_as_join_key(_users):
    """🔴 钉住 `m.name or m.id`：订阅写的是**模型名**，端点必须以同一表达式回认。

    写成 `m.id` 时这条测试会红在 `subscribed` 上 —— 而线上不会报任何错，
    只会静静地对每个成本模型都说「你没订阅」。
    """
    from octoever.cost.store import CostModel, get_cost_store
    store = get_cost_store(_TENANT)
    m = CostModel(name="deepseek-v3", identifier="ds-v3", provider="deepseek",
                  warn_enabled=True, warn_channels=["wecom"])
    store.create_model(m)

    c = _client("tgt_ana", "analyst")
    rows = _by_type(_targets(c, "wecom"), "cost_model")
    assert len(rows) == 1
    row = rows[0]
    assert row["target_id"] == "deepseek-v3", "join key 必须是 name"
    assert row["event"] == "warn" and row["reaches_me"] == "not_subscribed"

    # 用**端点回传的** target_id 原样订阅 —— 前端就是这么干的
    assert c.post("/api/v1/alerts/subscriptions",
                  json={"target_type": "cost_model", "target_id": row["target_id"]}).status_code == 200
    assert _by_type(_targets(c, "wecom"), "cost_model")[0]["reaches_me"] == "subscribed"


def test_cost_model_tenant_audience_is_tenant_only(_users):
    from octoever.cost.store import CostModel, get_cost_store
    get_cost_store(_TENANT).create_model(CostModel(
        name="内部模型", identifier="internal-1", provider="internal",
        warn_enabled=True, warn_channels=["wecom"], audience="tenant"))

    row = _by_type(_targets(_client("tgt_ana", "analyst"), "wecom"), "cost_model")[0]
    assert row["reaches_me"] == "tenant_only"


# ═══════════════════════════════════════════════════════════
# 采集源：逐事件 + 存量回退 + 漂移
# ═══════════════════════════════════════════════════════════

def test_source_events_are_independent(_users):
    """rules 非空即权威：只列 enabled 且渠道命中的事件，未列该事件 = 关。"""
    src = _make_source("浙江源", rules=[
        _rule_row("task_failed", True, ["wecom"]),
        _rule_row("quality", True, ["email"]),
    ])
    assert src, "建源失败"

    c = _client("tgt_ana", "analyst")
    rows = _by_type(_targets(c, "wecom"), "source")
    assert [(r["event"], r["name"]) for r in rows] == [("task_failed", "浙江源")]
    # 同一个源在两个渠道下都只有一个订阅开关（订阅粒度 = 源）
    assert rows[0]["target_id"] == src["id"] and rows[0]["subscribed"] is False


def test_legacy_source_collapses_to_one_row(_users):
    """存量源（rules 空）= 三事件共用一条渠道 → 折成一行，不要 3 行一模一样的噪声。"""
    _make_source("存量源", alerts={"enabled": True, "channels": ["wecom"], "audience": "user"})

    rows = _by_type(_targets(_client("tgt_ana", "analyst"), "wecom"), "source")
    assert len(rows) == 1
    assert rows[0]["event"] == ""
    assert "旧式配置" in rows[0]["condition"]


def test_source_drift_is_its_own_row(_users):
    """漂移走 `source["drift"]` 独立配置，不经 alerts.rules。"""
    _make_source("漂移源", rules=[_rule_row("task_failed", True, ["email"])],
                 drift={"enabled": True, "channels": ["wecom"], "threshold": 40, "consecutive": 2})

    rows = _by_type(_targets(_client("tgt_ana", "analyst"), "wecom"), "source")
    assert [r["event"] for r in rows] == ["drift"]
    assert "40" in rows[0]["condition"] and "2" in rows[0]["condition"]


def test_source_subscription_is_source_level(_users):
    src = _make_source("订阅源", rules=[_rule_row("task_failed", True, ["wecom"], audience="user")])
    c = _client("tgt_ana", "analyst")
    assert c.post("/api/v1/alerts/subscriptions",
                  json={"target_type": "source", "target_id": src["id"]}).status_code == 200
    assert _by_type(_targets(c, "wecom"), "source")[0]["reaches_me"] == "subscribed"


# ═══════════════════════════════════════════════════════════
# 最近投递（last）—— 匹配键的坑
# ═══════════════════════════════════════════════════════════

def test_last_matches_on_rule_id_AND_task_id(_users):
    """🔴 rule_id 只区分事件、**对所有源共用** —— 只按它匹配会把 A 源的投递记到 B 源头上。

    这里让两个源都有 drift 行，只有 B 有历史：A 必须还是 None。
    """
    from octoever.alerts.store import AlertHistory, get_alert_store
    a = _make_source("源A", drift={"enabled": True, "channels": ["wecom"]})
    b = _make_source("源B", drift={"enabled": True, "channels": ["wecom"]})
    store = get_alert_store(_TENANT)
    store.add_history(AlertHistory(rule_id="drift", rule_name="漂移", task_id=b["id"],
                                   channel="wecom", status="success", message="boom"))

    rows = {r["name"]: r for r in _by_type(_targets(_client("tgt_ana", "analyst"), "wecom"), "source")}
    assert rows["源B"]["last"] and rows["源B"]["last"]["status"] == "success"
    assert rows["源A"]["last"] is None, "A 源没有历史，不该被 B 源的记录串上"


def test_last_prefers_non_skipped_on_tie(_users):
    """同一秒内 success 与 skipped 并列时优先 success —— skipped 是**某个订阅者**的私事。"""
    from octoever.alerts.store import AlertHistory, get_alert_store
    src = _make_source("并列源", drift={"enabled": True, "channels": ["wecom"]})
    store = get_alert_store(_TENANT)
    store.add_history(AlertHistory(rule_id="drift", task_id=src["id"], channel="wecom",
                                   status="skipped", error="个人渠道未配置"))
    store.add_history(AlertHistory(rule_id="drift", task_id=src["id"], channel="wecom",
                                   status="success", message="ok"))

    row = _by_type(_targets(_client("tgt_ana", "analyst"), "wecom"), "source")[0]
    assert row["last"]["status"] == "success"


def test_extraction_rule_last_is_task_agnostic(_users):
    """规则行手里没有 task.id，只能到「规则×渠道」粒度。"""
    from octoever.alerts.store import AlertHistory, get_alert_store
    store = get_alert_store(_TENANT)
    rule = _make_rule(store, name="有历史的规则", channels=["wecom"])
    store.add_history(AlertHistory(rule_id=rule.id, task_id="task-xyz", channel="wecom",
                                   status="success", message="ok"))

    row = _by_type(_targets(_client("tgt_ana", "analyst"), "wecom"), "rule")[0]
    assert row["last"] and row["last"]["status"] == "success"


# ═══════════════════════════════════════════════════════════
# 系统巡检：进表但不可订阅
# ═══════════════════════════════════════════════════════════

def test_patrol_rows_are_visible_but_not_subscribable(_users, monkeypatch):
    """渠道串（**全角逗号也要认**）；受众硬编码 tenant → 永不发个人。

    2026-09-27 改造后这里加了 `mcp_quota` 一行：它一直是 `_send_patrol_alert` 的一支
    （告警照发、历史照落），但目标屏只列了 quota/disk ⇒ 那条告警在「为什么发给我」这一屏
    上根本不存在。

    ⚠️ 顺序是 `list_alert_targets` 最后按 `(module, name, event)` 排出来的，**不是** kind 表的
    顺序：四行同属 `patrol` 模块 ⇒ 按名字排（外 < 抓 < 数 < 磁）。加一行会挤进中间来。
    """
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "crawl_patrol_channels", "wecom，email", raising=False)

    rows = _by_type(_targets(_client("tgt_ana", "analyst"), "wecom"), "patrol")
    assert [r["event"] for r in rows] == ["mcp_quota", "quota", "datasource", "disk"]
    assert all(r["subscribable"] is False for r in rows)
    assert all(r["reaches_me"] == "system" for r in rows)
    assert all(r["subscribed"] is False for r in rows)
    # 三条租户级的渠道是**播种时**从平台串抄来的（所以仍是切的、仍是全角的）；磁盘那条是现读
    assert [r["channels"] for r in rows] == [
        ["wecom", "email"], ["wecom", "email"], ["wecom", "email"], ["wecom", "email"],
    ], "全角逗号必须被切开"


def test_patrol_absent_when_channel_not_configured(_users, monkeypatch):
    """平台串里没有 `wecom` ⇒ 四行都不出（租户级那三条的渠道正是播种时从它抄来的）。

    这条用例单跑时是绿的，与上一条同文件时**依赖 `_users` fixture 给的全新租户**：
    租户级规则行是惰性补种 + 播种时抄平台现值，所以「换了平台串再读」看到的是**旧渠道**。
    """
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "crawl_patrol_channels", "email", raising=False)
    assert _by_type(_targets(_client("tgt_ana", "analyst"), "wecom"), "patrol") == []


# ═══════════════════════════════════════════════════════════
# 降级：订阅表读不出来时不许 500
# ═══════════════════════════════════════════════════════════

def test_degrades_when_subscriptions_unreadable(_users, monkeypatch):
    """🔴 迁移没跑 + 只重启新代码的真实场景：订阅读失败必须降级，不能把只读清单一起赔进去。"""
    from octoever.alerts.store import AlertStore
    from octoever.alerts.store import get_alert_store
    _make_rule(get_alert_store(_TENANT), name="规则A", channels=["wecom"])

    def _boom(self, user_id=""):
        raise RuntimeError("Table 'alert_subscriptions' doesn't exist")

    monkeypatch.setattr(AlertStore, "list_subscriptions", _boom)

    payload = _targets(_client("tgt_ana", "analyst"), "wecom")
    assert payload["subscriptions_available"] is False
    assert payload["targets"], "只读清单必须照常返回"
    assert all(t["subscribed"] is False for t in payload["targets"])


def test_channel_ready_reflects_personal_instance(_users):
    """`channel_ready` 取的是**个人**实例（复用 readiness 的唯一判据），未配 = False。"""
    c = _client("tgt_ana", "analyst")
    assert _targets(c, "wecom")["channel_ready"] is False

    from octoever.alerts.store import get_alert_store
    get_alert_store(_TENANT).update_channel(
        "wecom", {"enabled": True, "config": {"webhook_url": "https://qyapi.weixin.qq.com/x"}},
        "tgt_ana")
    assert _targets(c, "wecom")["channel_ready"] is True

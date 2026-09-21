"""个人规则的作用域（v0.99）—— `list_rules` 三态、id 拌 owner、以及**触发链路的端到端**。

这条特性的两个面（`test_alerts_audience_resolve.py` 管投递、`test_alerts_my_rules_api.py`
管 API），中间夹着的就是本文件：store 层的按归属取用，以及 `alerts/trigger.py`
把 `rule.owner_user_id` 透传下去之后**真的一条都不外泄**。

🔴 端到端那条（`test_trigger_delivers_personal_rule_to_owner_only`）是本轮唯一
「三处都改对了才算数」的用例：store 分支对了但 `trigger.py` 忘了传 owner，它会红；
传了但 `list_rules()` 被误收窄成 `list_rules("")`（个人规则整体消失），它也会红。
"""

import asyncio

import pytest

from octoever.alerts.store import AlertRule, get_alert_store

TENANT = "default"
_ALICE = "alice"
_BOB = "bob"


@pytest.fixture(autouse=True)
def _reset_alert_store():
    """清 alerts.store 单例缓存（in-memory 缓存跨测试残留，conftest 只清 DB 表）。"""
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    yield
    _astore._stores.clear()


def _rule(name: str, owner: str = "", **kw) -> AlertRule:
    return AlertRule(name=name, channels=["wecom"], owner_user_id=owner, **kw)


def _enable(store, ch_type: str, owner: str = "", config: dict | None = None) -> None:
    store.update_channel(ch_type, {"enabled": True, "config": config or {}}, owner)


# ═══════════════════════════════════════════════════════════
# list_rules 三态
# ═══════════════════════════════════════════════════════════


def test_list_rules_three_states():
    """`None` = 全部（发送侧用）/ `""` = 通用 / `"<user>"` = 那个人的。

    🔴 别把 `None` 和 `""` 合成一个 —— 合了之后发送侧就再也看不到个人规则，
    症状是「规则建好了、一条都不发」且毫无报错。
    """
    store = get_alert_store(TENANT)
    common = store.create_rule(_rule("通用规则"))
    alice = store.create_rule(_rule("甲的规则", _ALICE))
    bob = store.create_rule(_rule("乙的规则", _BOB))

    ids = lambda rs: {r.id for r in rs}          # noqa: E731
    assert ids(store.list_rules()) == {common.id, alice.id, bob.id}
    assert ids(store.list_rules("")) == {common.id}
    assert ids(store.list_rules(_ALICE)) == {alice.id}
    assert ids(store.list_rules(_BOB)) == {bob.id}
    assert store.list_rules("nobody") == []


def test_rules_are_tenant_scoped():
    """另一个租户既看不到、也取不到本租户的个人规则（作用域判据的底层仍是 tenant）。"""
    mine = get_alert_store(TENANT).create_rule(_rule("甲的规则", _ALICE))

    other = get_alert_store("huggingbe")
    assert other.list_rules() == []
    assert other.get_rule(mine.id) is None


def test_personal_rule_id_carries_the_owner():
    """🔴 同名规则分属不同人 → **不同 id**。

    不拌 owner 的话，两个用户在同一秒建一条同名规则会算出同一个 id，
    第二个人的规则会把第一个人的**顶掉**（主键相同 = UPDATE 语义）。
    这条测试不需要 sleep —— 两次 `create_rule` 天然落在同一秒里。
    """
    store = get_alert_store(TENANT)
    a = store.create_rule(_rule("任务失败告警", _ALICE))
    b = store.create_rule(_rule("任务失败告警", _BOB))
    c = store.create_rule(_rule("任务失败告警"))           # 通用

    assert len({a.id, b.id, c.id}) == 3
    assert store.get_rule(a.id).owner_user_id == _ALICE
    assert store.get_rule(b.id).owner_user_id == _BOB
    assert store.get_rule(c.id).owner_user_id == ""
    # 三条都还在（没有互相顶掉）
    assert len(store.list_rules()) == 3


def test_owner_cannot_be_transferred_by_update():
    """归属创建后**不可改**：`update_rule` 的白名单不收 `owner_user_id`。

    否则 PUT 一次就能把别人的私有规则过继到自己名下（或把自己的甩给别人）。
    """
    store = get_alert_store(TENANT)
    r = store.create_rule(_rule("甲的规则", _ALICE))

    assert store.update_rule(r.id, {"name": "改个名", "owner_user_id": _BOB})
    assert store.get_rule(r.id).owner_user_id == _ALICE
    assert store.get_rule(r.id).name == "改个名"


# ═══════════════════════════════════════════════════════════
# 触发链路端到端：个人规则只发所有者
# ═══════════════════════════════════════════════════════════


class _FakeTask:
    """`check_and_trigger` 只读这几个字段（`task_status` 无阈值那条分支）。"""

    id = "task-e2e"
    name = "某次提取任务"
    status = "failed"
    created_by = _BOB                 # 🔴 发起人是 bob，规则却是 alice 的
    config_id = "cfg-1"
    success_count = 0
    failed_count = 5
    total_count = 5
    avg_duration_ms = 100.0
    total_duration_ms = 500.0
    progress_pct = 100


@pytest.fixture
def sent(monkeypatch):
    """记录每一次真实发送的 `(渠道类型, 收件人, 目标 URL)`。"""
    calls: list[tuple] = []

    async def fake_send(channel_type, channel, message, *, timeout=15.0):
        calls.append((channel_type, channel.owner_user_id,
                      channel.config.get("webhook_url", "")))
        return {"success": True}

    monkeypatch.setattr("octoever.alerts.senders.send_alert", fake_send)
    return calls


def test_trigger_delivers_personal_rule_to_owner_only(sent):
    """🔴 本轮唯一的真安全问题，端到端钉死。

    alice 建一条 `scope_type='all'` 的个人规则，**bob** 跑了一个失败任务：
    消息只能进 alice 的个人企微，租户级与 bob 的个人渠道都得是空的。
    漏传 `owner_user_id` 时这条会红在 `sent` 上（bob 会收到），
    `list_rules()` 被收窄成 `list_rules("")` 时它会红在「alice 一条都没收到」上。
    """
    store = get_alert_store(TENANT)
    _enable(store, "wecom", "", {"webhook_url": "https://corp"})
    _enable(store, "wecom", _ALICE, {"webhook_url": "https://alice"})
    _enable(store, "wecom", _BOB, {"webhook_url": "https://bob"})     # 发起人，必须缺席

    rule = store.create_rule(AlertRule(
        name="甲的私有监视器", channels=["wecom"], owner_user_id=_ALICE,
        condition_groups=[[{"type": "task_status", "status": "failed"}]]))
    # 🔴 故意**绕过 API 的 400 守卫**直接插一行「bob 订阅了 alice 的私有规则」——
    # 这模拟的是守卫上线之前就存在的行（或将来某条绕过路径）。owner 分支必须整体无视它。
    assert store.add_subscription(_BOB, "rule", rule.id)

    # 通用规则也来一条（受众 tenant，故不摊给发起人）：
    # 让「租户级照常发」与「私有那条不外泄」同时可观察，且 bob 的缺席完全归因于个人规则。
    common = store.create_rule(AlertRule(
        name="通用失败告警", channels=["wecom"], audience="tenant",
        condition_groups=[[{"type": "task_status", "status": "failed"}]]))

    from octoever.alerts.trigger import check_and_trigger
    triggered = asyncio.run(check_and_trigger(_FakeTask(), TENANT))

    assert {t.rule_id for t in triggered} == {rule.id, common.id}, "两条规则都该被触发"
    assert sorted(sent) == sorted([
        ("wecom", "", "https://corp"),          # 通用规则 → 租户级（照常）
        ("wecom", _ALICE, "https://alice"),     # 个人规则 → 只有所有者本人
    ]), sent
    assert all(owner != _BOB for _, owner, _ in sent), \
        "发起人 bob 既没收到别人的私有规则，也没被那行订阅带进来"


def test_triggered_personal_rule_records_history_under_its_own_rule(sent):
    """历史行上盖的是**个人规则的 id 与名字** —— `/my-history` 就是按它反查的。"""
    store = get_alert_store(TENANT)
    _enable(store, "wecom", _ALICE, {"webhook_url": "https://alice"})
    rule = store.create_rule(AlertRule(
        name="甲的私有监视器", channels=["wecom"], owner_user_id=_ALICE,
        condition_groups=[[{"type": "task_status", "status": "failed"}]]))

    from octoever.alerts.trigger import check_and_trigger
    asyncio.run(check_and_trigger(_FakeTask(), TENANT))

    rows = store.get_rule_history(rule.id, days=1)
    assert rows and rows[0].rule_name == "甲的私有监视器"
    assert rows[0].status == "success"


def test_triggered_personal_rule_without_channels_records_failed(sent):
    """没配个人渠道 → 历史里留一条 `failed`（不是静默消失），且**不回落**租户级。"""
    store = get_alert_store(TENANT)
    _enable(store, "wecom", "", {"webhook_url": "https://corp"})      # 租户级配了也没用
    rule = store.create_rule(AlertRule(
        name="没配渠道的规则", channels=["wecom"], owner_user_id=_ALICE,
        condition_groups=[[{"type": "task_status", "status": "failed"}]]))

    from octoever.alerts.trigger import check_and_trigger
    asyncio.run(check_and_trigger(_FakeTask(), TENANT))

    assert sent == []
    rows = store.get_rule_history(rule.id, days=1)
    assert [r.status for r in rows] == ["failed"]
    assert "没有发出去" in rows[0].error


def test_trigger_still_ignores_disabled_rules(sent):
    """停用的个人规则不求值（与通用规则同一道闸）。"""
    store = get_alert_store(TENANT)
    _enable(store, "wecom", _ALICE, {"webhook_url": "https://alice"})
    store.create_rule(AlertRule(
        name="停用的规则", channels=["wecom"], owner_user_id=_ALICE, enabled=False,
        condition_groups=[[{"type": "task_status", "status": "failed"}]]))

    from octoever.alerts.trigger import check_and_trigger
    assert asyncio.run(check_and_trigger(_FakeTask(), TENANT)) == []
    assert sent == []

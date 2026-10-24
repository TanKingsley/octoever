"""告警受众解析（P2）—— resolve_instances 的叠加语义 / 不回落 / 订阅 / 发起人种子。

背景：全仓此前**没有「受众」概念**，6 个发送调用点只收渠道类型。P2 引入
`audience` 闸门 + `alert_subscriptions` 订阅表后，「发哪几个渠道实例」第一次成为
一个需要判定的问题 —— 判定只有 `AlertStore.resolve_instances` 一份实现。

本文件锁死的五条硬约束（见 docs/archive/notification-channels-plan.md §4）：
1. **叠加不替换**：租户级实例永远是基线，个人实例是额外交付 —— 否则第一个订阅者
   出现时租户级渠道会**静默失联**，管理员以为告警坏了；
2. **不回落**：个人实例未启用 → 记 skipped 跳过，绝不回落租户级（回落=重复发）；
3. **按实例 id 去重**：同一个人既订阅又是发起人时只发一份；
4. **audience='tenant' 是闸门**：订阅一律不生效（系统级通知不能被个人渠道接走）；
5. **个人邮件借租户级 SMTP 凭据**：白名单式合并，只覆盖 to_addrs。

另一条**刻意保留**的旧口径：源里配了渠道类型、但该类型一条记录都没产生时，
仍产出一条 `status='failed'` 的「渠道未配置或未启用」—— 这是「我配了渠道怎么没收到」
的排查线索，也是 drift/quality 闩锁谓词 `if entries:` 的输入。
"""

import asyncio

import pytest

from octoever.alerts.store import get_alert_store

TENANT = "default"
_ALICE = "alice"
_BOB = "bob"


@pytest.fixture(autouse=True)
def _reset_alert_store():
    """清 alerts.store 单例缓存（conftest 只清 DB 表，in-memory 缓存跨测试残留）。"""
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    yield
    _astore._stores.clear()


@pytest.fixture
def sent(monkeypatch):
    """把真实网络发送换成记录器，返回 `[(channel_type, owner_user_id, config), ...]`。"""
    calls: list[tuple] = []

    async def fake_send(channel_type, channel, message, *, timeout=15.0):
        calls.append((channel_type, channel.owner_user_id, dict(channel.config)))
        return {"success": True}

    monkeypatch.setattr("octoever.alerts.senders.send_alert", fake_send)
    return calls


def _enable(store, ch_type: str, owner: str = "", config: dict | None = None) -> None:
    store.update_channel(ch_type, {"enabled": True, "config": config or {}}, owner)


def _owners(instances) -> list[str]:
    return [i.owner_user_id for i in instances]


def _skip_reasons(notices) -> list[tuple[str, str]]:
    return [(n["channel"], n["owner_user_id"]) for n in notices]


# ═══════════════════════════════════════════════════════════
# 约束 1 / 3：叠加不替换 + 按实例 id 去重
# ═══════════════════════════════════════════════════════════


def test_tenant_baseline_and_personal_instance_stack():
    """租户级基线**永远**发；订阅者的个人实例是额外交付（不替换）。"""
    store = get_alert_store(TENANT)
    _enable(store, "wecom", "", {"webhook_url": "https://corp"})
    _enable(store, "wecom", _ALICE, {"webhook_url": "https://alice"})
    assert store.add_subscription(_ALICE, "rule", "r1")

    instances, notices = store.resolve_instances(
        ["wecom"], audience="user", target_type="rule", target_id="r1")

    assert _owners(instances) == ["", _ALICE]      # 租户级在前，个人在后
    assert notices == []
    assert [i.config.get("webhook_url") for i in instances] == \
        ["https://corp", "https://alice"]


def test_dedup_by_instance_id_when_subscriber_is_also_initiator():
    """约束 3：alice 既订阅又是发起人 → 她的实例只发一次（按实例 id 去重，不按 type）。"""
    store = get_alert_store(TENANT)
    _enable(store, "wecom", "")
    _enable(store, "wecom", _ALICE)
    store.add_subscription(_ALICE, "rule", "r1")

    instances, _ = store.resolve_instances(
        ["wecom"], audience="user", initiator=_ALICE,
        target_type="rule", target_id="r1")

    assert _owners(instances) == ["", _ALICE]
    assert len({i.id for i in instances}) == 2


def test_initiator_seed_needs_no_subscription_row():
    """发起人种子是本设计**唯一**的隐式受众：谁跑的任务，告警白送他一份。"""
    store = get_alert_store(TENANT)
    _enable(store, "email", "", {"smtp_host": "smtp.corp", "username": "u",
                                 "password": "p", "to_addrs": ["ops@corp"]})
    _enable(store, "email", _BOB, {"to_addrs": ["bob@corp"]})

    instances, notices = store.resolve_instances(
        ["email"], audience="user", initiator=_BOB,
        target_type="rule", target_id="r-no-subscribers")

    assert _owners(instances) == ["", _BOB]
    assert notices == []


def test_unrelated_subscriber_is_not_included():
    """订阅行按 target 隔离：订阅 r2 的人不该收到 r1 的告警。"""
    store = get_alert_store(TENANT)
    _enable(store, "wecom", "")
    _enable(store, "wecom", _BOB)
    store.add_subscription(_BOB, "rule", "r2")

    instances, _ = store.resolve_instances(
        ["wecom"], audience="user", target_type="rule", target_id="r1")

    assert _owners(instances) == [""]


# ═══════════════════════════════════════════════════════════
# 约束 2：不回落
# ═══════════════════════════════════════════════════════════


def test_disabled_personal_instance_is_skipped_not_fallen_back():
    """约束 2：个人实例未启用 → 记 skipped，**不回落**租户级（回落=重复发）。"""
    store = get_alert_store(TENANT)
    _enable(store, "wecom", "")                    # 租户级可用
    store.add_subscription(_ALICE, "rule", "r1")   # 但 alice 自己那份没配

    instances, notices = store.resolve_instances(
        ["wecom"], audience="user", target_type="rule", target_id="r1")

    assert _owners(instances) == [""]              # 只有租户级那一次
    assert _skip_reasons(notices) == [("wecom", _ALICE)]
    assert notices[0]["status"] == "skipped"


# ═══════════════════════════════════════════════════════════
# 约束 4：audience 闸门
# ═══════════════════════════════════════════════════════════


def test_audience_tenant_ignores_subscriptions_entirely():
    """audience='tenant'（巡检走这条）：即使配了个人渠道、也有人订阅，一律不生效。"""
    store = get_alert_store(TENANT)
    _enable(store, "wecom", "")
    _enable(store, "wecom", _ALICE)
    store.add_subscription(_ALICE, "rule", "r1")

    instances, notices = store.resolve_instances(
        ["wecom"], audience="tenant", initiator=_ALICE,
        target_type="rule", target_id="r1")

    assert _owners(instances) == [""]
    assert notices == []


def test_unknown_audience_value_normalizes_to_user():
    """写坏值朝宽处倒（'user'）—— 不会让告警静默消失；零订阅时两者本就等价。

    `'tenant '` 是**唯一的例外**（首尾空白被剥掉 → 'tenant'）：前端下拉改版后可能带空白，
    把它当坏值会静默放宽一个用户明确选择的闸门。
    """
    store = get_alert_store(TENANT)
    _enable(store, "wecom", "")
    _enable(store, "wecom", _ALICE)
    store.add_subscription(_ALICE, "rule", "r1")

    for bogus in ("", None, "USER", "系统", "tenant_", "all"):
        instances, _ = store.resolve_instances(
            ["wecom"], audience=bogus, target_type="rule", target_id="r1")
        assert _owners(instances) == ["", _ALICE], f"audience={bogus!r} 应归一到 user"

    instances, _ = store.resolve_instances(
        ["wecom"], audience="tenant ", target_type="rule", target_id="r1")
    assert _owners(instances) == [""], "带空白的 'tenant' 仍是 tenant"


# ═══════════════════════════════════════════════════════════
# 约束 5：个人邮件借租户级 SMTP 凭据（白名单式）
# ═══════════════════════════════════════════════════════════

_TENANT_SMTP = {"smtp_host": "smtp.corp", "smtp_port": 465, "username": "ops",
                "password": "tenant-secret", "from_addr": "ops@corp"}


def test_personal_email_borrows_tenant_smtp_whitelist():
    """个人实例只带 to_addrs；其余 SMTP 字段**一律**取租户级，半填的 smtp_host 顶不掉。"""
    store = get_alert_store(TENANT)
    _enable(store, "email", "", dict(_TENANT_SMTP))
    _enable(store, "email", _ALICE, {"to_addrs": ["alice@corp"],
                                     "smtp_host": "BOGUS", "password": "leak"})
    store.add_subscription(_ALICE, "rule", "r1")

    instances, _ = store.resolve_instances(
        ["email"], audience="user", target_type="rule", target_id="r1")
    personal = next(i for i in instances if i.owner_user_id == _ALICE)

    assert personal.config["smtp_host"] == "smtp.corp"       # 不是 BOGUS
    assert personal.config["password"] == "tenant-secret"    # 不是 leak
    assert personal.config["to_addrs"] == ["alice@corp"]     # 只有收件人是自己的
    assert set(personal.config) == {"smtp_host", "smtp_port", "username",
                                    "password", "from_addr", "to_addrs"}


def test_personal_email_resolution_does_not_pollute_cached_instance():
    """🔴 合并必须发生在**副本**上：就地改会把租户级 SMTP 密码写进缓存里的个人实例，
    随后 GET /my-channels 就会把它原样吐给前端（凭据泄漏）。"""
    store = get_alert_store(TENANT)
    _enable(store, "email", "", dict(_TENANT_SMTP))
    _enable(store, "email", _ALICE, {"to_addrs": ["alice@corp"]})
    store.add_subscription(_ALICE, "rule", "r1")

    store.resolve_instances(["email"], audience="user",
                            target_type="rule", target_id="r1")

    cached = store.get_channel("email", _ALICE)
    assert cached.config == {"to_addrs": ["alice@corp"]}     # 原样，没被合并写回
    assert "password" not in cached.config
    assert "smtp_host" not in cached.config


def test_personal_email_skipped_when_tenant_email_unavailable():
    """约束 5 尾句：租户级邮件实例不存在/未启用 → 个人邮件记 skipped（走约束 1，不回落）。"""
    store = get_alert_store(TENANT)
    _enable(store, "email", _ALICE, {"to_addrs": ["alice@corp"]})   # 个人配了，租户级没配
    store.add_subscription(_ALICE, "rule", "r1")

    instances, notices = store.resolve_instances(
        ["email"], audience="user", target_type="rule", target_id="r1")

    assert _owners(instances) == []
    assert _skip_reasons(notices) == [("email", _ALICE)]
    assert "租户级" in notices[0]["reason"]


# ═══════════════════════════════════════════════════════════
# 刻意保留的旧口径：配置了类型但一条记录都没产生 → failed
# ═══════════════════════════════════════════════════════════


def test_nothing_configured_still_reports_failed():
    """源里写了 channels 但渠道实例未启用、且无人订阅 → 仍留一条「渠道未配置或未启用」。

    这条在引入受众**之前**就存在，且是 drift/quality 闩锁谓词 `if entries:` 的输入。
    改造必须给出同样的事实，否则用户会丢掉「配了渠道但没生效」这个信号。
    """
    store = get_alert_store(TENANT)
    instances, notices = store.resolve_instances(["webhook"], audience="user")

    assert instances == []
    assert len(notices) == 1
    assert notices[0]["status"] == "failed"
    assert notices[0]["owner_user_id"] == ""
    assert notices[0]["reason"] == "渠道未配置或未启用"


def test_no_channel_types_reports_nothing():
    """渠道列表本身为空 → 一条记录都不产生（drift 的 `test_empty_channels_no_latch` 依赖它）。"""
    store = get_alert_store(TENANT)
    instances, notices = store.resolve_instances([], audience="user")
    assert instances == [] and notices == []


# ═══════════════════════════════════════════════════════════
# 个人规则（v0.99）：收件人恒为所有者本人 —— 本轮唯一的真安全问题
# ═══════════════════════════════════════════════════════════
#
# `owner_user_id` 非空 = 个人规则，①② 两段**同时跳过**。下面四条断言把这件事拆成
# 「必须有谁」与「必须没有谁」两半，任何一半单独被破坏都还是一条能跑通的实现：
#
# | 断言 | 被破坏后的症状 |
# |---|---|
# | ① 所有者本人在内 | 私有规则**一条都发不出去**（静默） |
# | ② 租户级基线**不在**内 | 私有规则捅进**全租户群** |
# | ③ 订阅者**不在**内 | 订阅过租户级规则的人被私有规则顺带命中 |
# | ④ `initiator`（另一个人）**不在**内 | **别人跑一次任务，我的私有规则发到他的个人渠道** |


def test_personal_rule_reaches_only_the_owner():
    """核心不变式：④ 条断言一次全钉，租户级/订阅者/发起人三者都得缺席。"""
    store = get_alert_store(TENANT)
    _enable(store, "wecom", "", {"webhook_url": "https://corp"})     # 租户级基线（必须缺席）
    _enable(store, "wecom", _ALICE, {"webhook_url": "https://alice"})
    _enable(store, "wecom", _BOB, {"webhook_url": "https://bob"})     # 发起人（必须缺席）
    store.add_subscription(_BOB, "rule", "my-rule-1")                 # 订阅者（必须缺席）

    instances, notices = store.resolve_instances(
        ["wecom"], audience="user", initiator=_BOB,
        target_type="rule", target_id="my-rule-1", owner_user_id=_ALICE)

    assert _owners(instances) == [_ALICE]                      # ① 只有所有者本人
    assert [i.config["webhook_url"] for i in instances] == ["https://alice"]
    assert "" not in _owners(instances)                        # ② 无租户级基线
    assert _BOB not in _owners(instances)                      # ③ + ④ 无订阅者/发起人
    assert notices == []                                       # 发到了就不该有 failed 条


def test_personal_rule_ignores_audience_tenant():
    """`audience` 对个人规则**无意义** —— 传 'tenant' 也不能放宽成发基线。"""
    store = get_alert_store(TENANT)
    _enable(store, "wecom", "", {"webhook_url": "https://corp"})
    _enable(store, "wecom", _ALICE, {"webhook_url": "https://alice"})

    instances, _ = store.resolve_instances(
        ["wecom"], audience="tenant", owner_user_id=_ALICE)

    assert _owners(instances) == [_ALICE]


def test_personal_rule_missing_channel_is_failed_not_skipped():
    """个人渠道没配好 → `failed` 且措辞说到「没有发出去」。

    🔴 不能用 `skipped`：历史屏把 `skipped` 渲染成「已抑制」，读起来像
    「我们选择不打扰你」—— 与「你这条规则一条都没发出去」正好相反。
    """
    store = get_alert_store(TENANT)
    _enable(store, "wecom", "", {"webhook_url": "https://corp"})   # 租户级配了也没用
    store.add_subscription(_ALICE, "rule", "r1")

    instances, notices = store.resolve_instances(
        ["wecom"], owner_user_id=_ALICE)

    assert instances == []                                     # 约束 1：不回落租户级
    assert _skip_reasons(notices) == [("wecom", _ALICE)]
    assert notices[0]["status"] == "failed"
    assert "没有发出去" in notices[0]["reason"]


def test_personal_rule_with_no_channels_reports_nothing():
    """渠道列表为空 → 零记录（与 `test_no_channel_types_reports_nothing` 同口径）。"""
    store = get_alert_store(TENANT)
    _enable(store, "wecom", _ALICE)
    instances, notices = store.resolve_instances([], owner_user_id=_ALICE)
    assert instances == [] and notices == []


def test_personal_rule_email_borrows_tenant_smtp_without_polluting_cache():
    """约束 5 走 owner 段时同样成立 —— 两条路径共用 `_personal_instance`，这里验的是**没抄漏**。"""
    store = get_alert_store(TENANT)
    _enable(store, "email", "", dict(_TENANT_SMTP))
    _enable(store, "email", _ALICE, {"to_addrs": ["alice@corp"]})

    instances, _ = store.resolve_instances(["email"], owner_user_id=_ALICE)

    assert _owners(instances) == [_ALICE]
    assert instances[0].config["smtp_host"] == "smtp.corp"
    assert instances[0].config["to_addrs"] == ["alice@corp"]
    # 就地改会把这个密码写进缓存里的个人实例
    assert store.get_channel("email", _ALICE).config == {"to_addrs": ["alice@corp"]}


def test_personal_rule_email_requires_tenant_smtp():
    """租户级邮件缺失 → 个人邮件也发不出（借不到凭据），同样记 failed 不回落。"""
    store = get_alert_store(TENANT)
    _enable(store, "email", _ALICE, {"to_addrs": ["alice@corp"]})

    instances, notices = store.resolve_instances(["email"], owner_user_id=_ALICE)

    assert instances == []
    assert notices[0]["status"] == "failed"
    assert notices[0]["owner_user_id"] == _ALICE


def test_empty_owner_user_id_is_the_old_behaviour():
    """`owner_user_id=""`（5 个非规则调用点）必须与改造前**逐字一致**：租户级 + 订阅者都发。"""
    store = get_alert_store(TENANT)
    _enable(store, "wecom", "")
    _enable(store, "wecom", _ALICE)
    store.add_subscription(_ALICE, "rule", "r1")

    a, _ = store.resolve_instances(["wecom"], audience="user",
                                   target_type="rule", target_id="r1")
    b, _ = store.resolve_instances(["wecom"], audience="user",
                                   target_type="rule", target_id="r1",
                                   owner_user_id="")

    assert _owners(a) == _owners(b) == ["", _ALICE]


# ═══════════════════════════════════════════════════════════
# 订阅 CRUD
# ═══════════════════════════════════════════════════════════


def test_subscription_crud_and_validation():
    store = get_alert_store(TENANT)

    assert store.add_subscription(_ALICE, "rule", "r1")
    assert store.add_subscription(_ALICE, "rule", "r1") is True          # 幂等
    assert store.add_subscription(_BOB, "rule", "r2")
    assert store.list_subscribers("rule", "r1") == {_ALICE}
    assert store.list_subscribers("rule", "r2") == {_BOB}
    assert store.list_subscribers("source", "r1") == set()               # target_type 区分

    # 白名单闸：非法类型 / 空 target / **空 user** 一律 False（空 user 的行永远不会被解析）
    assert store.add_subscription(_ALICE, "task", "t1") is False
    assert store.add_subscription(_ALICE, "rule", "") is False
    assert store.add_subscription("", "rule", "r1") is False
    assert store.add_subscription("   ", "rule", "r1") is False
    assert len(store.list_subscriptions()) == 2

    assert store.remove_subscription(_ALICE, "rule", "r1") is True
    assert store.remove_subscription(_ALICE, "rule", "r1") is False      # 已删
    assert store.list_subscribers("rule", "r1") == set()

    mine = store.list_subscriptions(_BOB)
    assert [s["target_id"] for s in mine] == ["r2"]
    assert mine[0]["user_id"] == _BOB


def test_subscriptions_are_tenant_scoped():
    """另一个租户看不到、也解析不到本租户的订阅行。"""
    get_alert_store(TENANT).add_subscription(_ALICE, "rule", "r1")
    assert get_alert_store("huggingbe").list_subscribers("rule", "r1") == set()


# ═══════════════════════════════════════════════════════════
# deliver_alert：唯一入口的收敛行为
# ═══════════════════════════════════════════════════════════


def test_deliver_alert_sends_and_reports_skipped(sent):
    """端到端：租户级发一份 + 订阅者未配置的个人实例记一条 skipped。"""
    store = get_alert_store(TENANT)
    _enable(store, "wecom", "")
    store.add_subscription(_ALICE, "rule", "r1")

    entries = asyncio.run(_deliver(store, ["wecom"], "hello",
                                   audience="user", target_type="rule", target_id="r1"))

    assert [(e.channel, e.status) for e in entries] == [("wecom", "success"), ("wecom", "skipped")]
    assert sent == [("wecom", "", {})]
    assert _ALICE in entries[1].error       # 谁被跳过了要写清楚，否则无从排查


def test_deliver_alert_swallows_resolution_failure(monkeypatch):
    """约束 4：解析失败绝不冒泡 —— 告警是业务收尾的旁路，炸了不能影响主流程。"""
    store = get_alert_store(TENANT)

    def _boom(*a, **kw):
        raise RuntimeError("订阅表挂了")

    monkeypatch.setattr(store, "resolve_instances", _boom)
    entries = asyncio.run(_deliver(store, ["wecom"], "hello"))

    assert len(entries) == 1
    assert entries[0].status == "failed"
    assert "订阅表挂了" in entries[0].error


async def _deliver(store, channels, message, **kwargs):
    from octoever.alerts.senders import deliver_alert
    return await deliver_alert(store, channels, message, retries=1, **kwargs)

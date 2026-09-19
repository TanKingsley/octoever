"""告警渠道**实例**主键（P0 回归）—— 第二个租户不得再撞主键。

背景：`alert_channels` 原是 `PRIMARY KEY (type)`，即**全库每种渠道只能存在一行**。
生产有两个租户（default / huggingbe），huggingbe 打开「告警通知」时 store 发现本租户
0 行 → `_ensure_default_channels` 插入同 type 行 → IntegrityError。
迁移 b1c2d3e4f5a6 把主键换成 `id`、唯一约束落到 `(tenant_id, owner_user_id, type)`。

- 撞主键回归：两个租户各自 list_channels() 都成功，且行互不干扰；
- id 确定性：同 (tenant,type,owner) → 同 id；任一分量变 → id 变（迁移回填与代码生成同口径）；
- 写路径：update_channel 在「本租户还没有该渠道」时建的是**本租户**的行，不碰别人的。
"""

import pytest

from octoever.alerts.store import _channel_id, get_alert_store

_TENANT_A = "default"
_TENANT_B = "huggingbe"
_TYPES = ["wecom", "feishu", "email", "webhook", "sms"]


@pytest.fixture(autouse=True)
def _reset_alert_store():
    """清 alerts.store 单例缓存（conftest 只清 DB 表，in-memory 缓存跨测试残留）。"""
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    yield
    _astore._stores.clear()


def _rows(tenant_id: str, owner_user_id: str | None = None) -> list[tuple[str, str, str, str]]:
    """该租户的 (id, tenant_id, owner_user_id, type) 直读库，绕开 in-memory 缓存。

    `owner_user_id=None` 取全部作用域；给空串则只取租户级。
    """
    from octoever.models.alerts import AlertChannel as AC
    from octoever.models.base import get_meta_session
    session = get_meta_session()
    try:
        q = session.query(AC).filter(AC.tenant_id == tenant_id)
        if owner_user_id is not None:
            q = q.filter(AC.owner_user_id == owner_user_id)
        return [
            (r.id, r.tenant_id, r.owner_user_id, r.type)
            for r in q.order_by(AC.owner_user_id, AC.type).all()
        ]
    finally:
        session.close()


def test_second_tenant_lists_its_own_channels():
    """P0 回归：第二个租户 list_channels() 不再 IntegrityError，且两租户各有一套。"""
    a = get_alert_store(_TENANT_A).list_channels()
    b = get_alert_store(_TENANT_B).list_channels()  # 修前此处抛 IntegrityError

    assert [c.type for c in a] == _TYPES
    assert [c.type for c in b] == _TYPES

    rows = _rows(_TENANT_B)
    assert len(rows) == len(_TYPES)
    assert {r[1] for r in rows} == {_TENANT_B}      # 只建了自己的行，没抢 default 的
    assert {r[2] for r in rows} == {""}             # 默认建的是租户级实例
    assert {r[3] for r in rows} == set(_TYPES)

    # default 的 5 行原样还在（未被覆盖/删除）
    assert {r[1] for r in _rows(_TENANT_A)} == {_TENANT_A}


def test_channel_id_is_deterministic_and_scope_scoped():
    """id 口径：同分量同 id；租户 / 类型 / owner 任一变则变（迁移回填依赖此确定性）。"""
    assert _channel_id("t1", "wecom") == _channel_id("t1", "wecom")
    assert _channel_id("t1", "wecom") != _channel_id("t2", "wecom")
    assert _channel_id("t1", "wecom") != _channel_id("t1", "email")
    assert _channel_id("t1", "wecom") != _channel_id("t1", "wecom", "alice")
    assert len(_channel_id("t1", "wecom")) == 12


def test_update_channel_writes_only_its_own_tenant_row():
    """写路径：update_channel 落的是**本租户**那行，不碰别家的同 type 行。"""
    store_b = get_alert_store(_TENANT_B)
    store_b.list_channels()
    get_alert_store(_TENANT_A).list_channels()

    assert store_b.update_channel("wecom", {"enabled": True}).enabled is True

    rows_b = {r[3]: r for r in _rows(_TENANT_B)}
    assert rows_b["wecom"][2] == ""                     # 租户级
    assert rows_b["wecom"][3] == "wecom"
    assert rows_b["wecom"][1] == _TENANT_B
    assert len(rows_b) == len(_TYPES)                   # 再写不产生第二行

    # default 的 wecom 没被这次更新牵连（仍是各自独立实例）
    rows_a = {r[3]: r for r in _rows(_TENANT_A)}
    assert rows_a["wecom"][1] == _TENANT_A
    assert rows_a["wecom"][0] != rows_b["wecom"][0]


# ═══════════════════════════════════════════════════════════
# P1：个人作用域（owner_user_id = 用户名）
# ═══════════════════════════════════════════════════════════


def test_personal_channels_are_isolated_per_user():
    """两个用户在**同一租户**内各有一套 5 实例，互不可见、互不覆盖。"""
    store = get_alert_store(_TENANT_A)
    alice = store.list_channels("alice")
    bob = store.list_channels("bob")

    assert [c.type for c in alice] == _TYPES
    assert [c.type for c in bob] == _TYPES
    store.list_channels("")                                       # 租户级同时存在，不冲突
    assert len(_rows(_TENANT_A, "")) == len(_TYPES)

    owners = {r[2] for r in _rows(_TENANT_A)}
    assert owners == {"", "alice", "bob"}
    # 同一 type 的三个作用域实例 id 两两不同（id 含 owner 分量）
    by_type = [r[0] for r in _rows(_TENANT_A) if r[3] == "wecom"]
    assert len(set(by_type)) == 3


def test_personal_channel_write_does_not_touch_tenant_row():
    """同 type 的租户级实例与个人实例是**两行**，写个人那行不改变租户级那行。"""
    store = get_alert_store(_TENANT_A)
    store.list_channels("")
    tenant_before = {r[3]: r for r in _rows(_TENANT_A, "")}

    store.update_channel("wecom", {"enabled": True, "config": {"webhook_url": "https://mine"}}, "alice")

    tenant_after = {r[3]: r for r in _rows(_TENANT_A, "")}
    assert tenant_after == tenant_before                       # 租户级行 id/enabled 原样
    assert store.get_channel("wecom", "").config.get("webhook_url") is None
    assert store.get_channel("wecom", "alice").config["webhook_url"] == "https://mine"


def test_update_channel_self_heals_without_prior_list():
    """P1 消除的坑：不先 list_channels 就 update_channel，旧实现直接 return None（静默 404）。

    现在会先补齐该作用域的默认实例；仍不认 5 种平台类型之外的名字（白名单未被削弱）。
    """
    store = get_alert_store(_TENANT_B)          # 全新 store，缓存空

    assert store.update_channel("feishu", {"enabled": True}, "carol").enabled is True
    assert store.get_channel("feishu", "carol") is not None
    assert _rows(_TENANT_B, "carol")             # 行确实落了库
    assert store.update_channel("dingtalk", {"enabled": True}, "carol") is None

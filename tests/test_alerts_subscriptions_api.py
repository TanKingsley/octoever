"""告警订阅 API（P2）+ 规则的 audience 往返。

订阅是**纯个人行为**，但 v0.91 起**三个端点都要 analyst**：

- `POST/DELETE /alerts/subscriptions` 的角色门槛与 `/my-channels` 同口径 —— user_id 一律钉死成
  请求者自己、**绝不从 body 读**（否则任何人都能给别人的名字插订阅行），但「作用域钉死」只解决
  「改谁的」，解决不了「谁能改」，于是整个 `/alerts` 读侧统一在 analyst+ 一条线上；
- `GET /alerts/subscriptions`（全租户名单）是管理视角，同样 analyst；
- 规则的 audience 是 §3.2 的闸门，必须能从 API 写进去、也能读回来。

`recipients` 字段已随 P2 删除（空壳：库里全 `{}`、代码零引用、与订阅制并存会出现两个真相源）。
"""

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

_TENANT = "default"


@pytest.fixture(autouse=True)
def _reset_alert_store():
    """清 alerts.store 单例缓存（in-memory 缓存跨测试残留，conftest 只清 DB 表）。"""
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    yield
    _astore._stores.clear()


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-subscriptions-0123456789"


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    us = UserStore()
    us.create("sub_alice", "Alice@12345", _TENANT, role="admin")
    us.create("sub_bob", "Bob@12345", _TENANT, role="analyst")


def _client(user: str, role: str) -> TestClient:
    from octoever.auth.jwt_handler import create_token
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, _TENANT, role)}"})


# ═══════════════════════════════════════════════════════════
# 订阅端点
# ═══════════════════════════════════════════════════════════


def test_analyst_can_subscribe_and_list_own(_users):
    """analyst 订阅后只看得见自己的行 —— 作用域钉死 owner（与角色门槛正交）。"""
    bob, alice = _client("sub_bob", "analyst"), _client("sub_alice", "admin")

    assert bob.post("/api/v1/alerts/subscriptions",
                    json={"target_type": "rule", "target_id": "r1"}).status_code == 200
    assert alice.post("/api/v1/alerts/subscriptions",
                      json={"target_type": "source", "target_id": "crawl_9"}).status_code == 200

    mine = bob.get("/api/v1/alerts/subscriptions/mine").json()["subscriptions"]
    assert [(s["user_id"], s["target_type"], s["target_id"]) for s in mine] == \
        [("sub_bob", "rule", "r1")]


def test_subscription_target_is_idempotent_and_validated(_users):
    """重复订阅是 ok（幂等）；非法 target_type / 空 target_id 是 400。"""
    bob = _client("sub_bob", "analyst")
    body = {"target_type": "cost_model", "target_id": "deepseek-chat"}

    assert bob.post("/api/v1/alerts/subscriptions", json=body).status_code == 200
    assert bob.post("/api/v1/alerts/subscriptions", json=body).status_code == 200
    assert len(bob.get("/api/v1/alerts/subscriptions/mine").json()["subscriptions"]) == 1

    for bad in ({"target_type": "task", "target_id": "t1"},       # 白名单外
                {"target_type": "rule", "target_id": ""},
                {"target_id": "r1"}):                             # 缺 target_type
        assert bob.post("/api/v1/alerts/subscriptions", json=bad).status_code == 400


def test_user_id_in_body_is_ignored(_users):
    """🔴 作用域守卫：别人把 user_id 塞进 body 也不能替我订阅/替别人订阅。"""
    bob = _client("sub_bob", "analyst")
    r = bob.post("/api/v1/alerts/subscriptions",
                 json={"target_type": "rule", "target_id": "r1", "user_id": "sub_alice"})
    assert r.status_code == 200

    from octoever.alerts.store import get_alert_store
    store = get_alert_store(_TENANT)
    assert store.list_subscribers("rule", "r1") == {"sub_bob"}     # 不是 sub_alice


def test_unsubscribe_only_affects_caller(_users):
    bob, alice = _client("sub_bob", "analyst"), _client("sub_alice", "admin")
    for c in (bob, alice):
        c.post("/api/v1/alerts/subscriptions", json={"target_type": "rule", "target_id": "r1"})

    assert bob.delete("/api/v1/alerts/subscriptions",
                      params={"target_type": "rule", "target_id": "r1"}).status_code == 200

    from octoever.alerts.store import get_alert_store
    assert get_alert_store(_TENANT).list_subscribers("rule", "r1") == {"sub_alice"}
    # 已删 → 404（而不是静默成功）
    assert bob.delete("/api/v1/alerts/subscriptions",
                      params={"target_type": "rule", "target_id": "r1"}).status_code == 404


def test_personal_rule_cannot_be_subscribed(_users):
    """🔴 v0.99：个人规则恒发本人，订阅它是**空的** —— 在写入处直接 400。

    `store.add_subscription` 不校验目标是否存在/可见，不堵的话任何人知道 rule id 就能插一行。
    那行在投递上完全无效（`resolve_instances` 的 owner 分支跳过订阅段），但它会污染
    `GET /subscriptions?target_type=rule&target_id=…` 的名单，也会让人在界面上以为自己订上了。

    ⚠️ 同时钉住**没有顺手改掉**的另一件事：订阅一个**不存在的**规则 id 仍然 200 ——
    那是本特性之前就有的行为（留下死行），不在这一轮的范围内。
    """
    from octoever.alerts.store import AlertRule, get_alert_store
    store = get_alert_store(_TENANT)
    personal = store.create_rule(AlertRule(name="某人的私有规则", channels=["wecom"],
                                           owner_user_id="sub_alice"))

    bob = _client("sub_bob", "analyst")
    r = bob.post("/api/v1/alerts/subscriptions",
                 json={"target_type": "rule", "target_id": personal.id})
    assert r.status_code == 400, r.text
    assert "本人" in r.text
    assert store.list_subscribers("rule", personal.id) == set()

    # 通用规则照常可订阅
    common = store.create_rule(AlertRule(name="通用规则", channels=["wecom"]))
    assert bob.post("/api/v1/alerts/subscriptions",
                    json={"target_type": "rule", "target_id": common.id}).status_code == 200
    # 不存在的 id 仍是 200（既有行为，未改）
    assert bob.post("/api/v1/alerts/subscriptions",
                    json={"target_type": "rule", "target_id": "nope"}).status_code == 200


def test_tenant_wide_listing_requires_analyst(_users):
    """🔴 分界线：**全租户名单**（管理视角）要 analyst，**自己的订阅**谁都能管（v0.98）。

    两者路径前缀相同，差别在语义 —— `/subscriptions` 不带 `target_*` 返回所有人的行，
    是管理面；`/subscriptions/mine` 与增删（写入恒被 `_current_user` 钉死）是自服务。
    v0.91 曾把这三条写路径也一并抬到 analyst+，代价是 viewer/editor 连自己的订阅都点不了
    （用户中心「通知渠道」里那张「哪些告警会找到我」的星标就是走这几个端点）。
    """
    viewer = _client("sub_bob", "viewer")     # 同一用户签 viewer 的 token，专测闸门
    bob, alice = _client("sub_bob", "analyst"), _client("sub_alice", "admin")
    bob.post("/api/v1/alerts/subscriptions", json={"target_type": "rule", "target_id": "r1"})
    alice.post("/api/v1/alerts/subscriptions", json={"target_type": "rule", "target_id": "r1"})

    # 管理视角（全租户名单）仍要 analyst+
    assert viewer.get("/api/v1/alerts/subscriptions").status_code == 403

    # 自服务：viewer 能读自己的、能增删自己的 —— 但增删只影响自己那一行
    assert viewer.get("/api/v1/alerts/subscriptions/mine").status_code == 200
    assert viewer.post("/api/v1/alerts/subscriptions",
                       json={"target_type": "rule", "target_id": "r2"}).status_code == 200
    assert viewer.delete("/api/v1/alerts/subscriptions",
                         params={"target_type": "rule", "target_id": "r2"}).status_code == 200

    # 🔴 越权红线：viewer 的增删**动不到**别人的行
    subs = alice.get("/api/v1/alerts/subscriptions",
                     params={"target_type": "rule", "target_id": "r1"}).json()["subscriptions"]
    assert {s["user_id"] for s in subs} == {"sub_bob", "sub_alice"}


# ═══════════════════════════════════════════════════════════
# 规则的 audience 往返
# ═══════════════════════════════════════════════════════════


def test_rule_audience_round_trips_and_recipients_is_gone(_users):
    alice = _client("sub_alice", "admin")

    created = alice.post("/api/v1/alerts/rules", json={
        "name": "只发租户级", "channels": ["email"], "audience": "tenant",
        "conditions": [{"type": "task_status", "status": "failed"}],
    })
    assert created.status_code == 200
    rule_id = created.json()["id"]

    rule = next(r for r in alice.get("/api/v1/alerts/rules").json()["rules"] if r["id"] == rule_id)
    assert rule["audience"] == "tenant"
    assert "recipients" not in rule                      # 空壳字段已删，不再出现在契约里

    # 缺省 → 'user'（零订阅时与 'tenant' 等价，不是静默行为变更）
    other = alice.post("/api/v1/alerts/rules",
                       json={"name": "默认受众", "channels": ["email"]}).json()["id"]
    rule2 = next(r for r in alice.get("/api/v1/alerts/rules").json()["rules"] if r["id"] == other)
    assert rule2["audience"] == "user"

    # PUT 改受众
    assert alice.put(f"/api/v1/alerts/rules/{rule_id}",
                     json={"audience": "user"}).status_code == 200
    rule = next(r for r in alice.get("/api/v1/alerts/rules").json()["rules"] if r["id"] == rule_id)
    assert rule["audience"] == "user"

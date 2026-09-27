"""个人告警规则 API（v0.99）—— `/my-rules` 的作用域钉死与两组端点的互斥。

一条个人规则「只有本人可见」与「只发给本人」是**同一个 `owner_user_id` 的两面**，
本文件测的是**可见性那一面**（投递那一面在 `test_alerts_audience_resolve.py`）。
两个作用域各自成组，互不串门：

| | `/rules`（通用） | `/my-rules`（个人） |
|---|---|---|
| 作用域 | `owner_user_id == ""` | `owner_user_id == 当前用户` |
| 角色门 | analyst 读 / analyst 改 / admin 删 | editor+ 全组 |
| 拿别人的 id | 404 | 404 |

🔴 **越权一律 404 而不是 403**：403 等于承认「这条 id 存在，只是不归你」，
拿 id 试一遍就能枚举出别人建了哪些私有规则。这两件事在调用方看来必须是同一件。
"""

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

TENANT = "default"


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
    _config.settings.jwt_secret = "test-secret-for-my-rules-0123456789abc"


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    us = UserStore()
    us.create("rule_ed", "Ed@12345", TENANT, role="editor")
    us.create("rule_other", "Other@12345", TENANT, role="editor")
    us.create("rule_an", "An@12345", TENANT, role="analyst")
    us.create("rule_admin", "Admin@12345", TENANT, role="admin")
    us.create("rule_viewer", "V@12345", TENANT, role="viewer")


def _client(user: str, role: str) -> TestClient:
    from octoever.auth.jwt_handler import create_token
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, TENANT, role)}"})


def _make(client: TestClient, name: str, **extra) -> str:
    body = {"name": name, "channels": ["wecom"],
            "condition_groups": [[{"type": "task_status", "status": "failed"}]], **extra}
    r = client.post("/api/v1/alerts/my-rules", json=body)
    assert r.status_code == 200, r.text
    return r.json()["id"]


# ═══════════════════════════════════════════════════════════
# 作用域钉死：归属只认登录身份
# ═══════════════════════════════════════════════════════════


def test_editor_crud_on_own_rules(_users):
    """editor 走完 建 → 列 → 改 → 删 全程，且只看得见自己的。"""
    ed = _client("rule_ed", "editor")
    rid = _make(ed, "我的失败提醒")

    rules = ed.get("/api/v1/alerts/my-rules").json()["rules"]
    assert [r["id"] for r in rules] == [rid]
    assert rules[0]["owner_user_id"] == "rule_ed"
    assert rules[0]["name"] == "我的失败提醒"

    assert ed.put(f"/api/v1/alerts/my-rules/{rid}", json={"enabled": False}).status_code == 200
    assert ed.get("/api/v1/alerts/my-rules").json()["rules"][0]["enabled"] is False

    assert ed.delete(f"/api/v1/alerts/my-rules/{rid}").status_code == 200
    assert ed.get("/api/v1/alerts/my-rules").json()["rules"] == []


def test_owner_is_pinned_and_body_cannot_inject_it(_users):
    """🔴 body 里的 `owner_user_id` 一律忽略 —— 否则就是「谁都能给别人建一条以他名义发的规则」。

    与订阅那半「user_id 绝不从 body 读」是同一条铁律。
    """
    ed = _client("rule_ed", "editor")
    rid = _make(ed, "试图冒名", owner_user_id="rule_other")

    assert ed.get("/api/v1/alerts/my-rules").json()["rules"][0]["owner_user_id"] == "rule_ed"
    # 而且没有被写进另一个人的名下
    other = _client("rule_other", "editor")
    assert other.get("/api/v1/alerts/my-rules").json()["rules"] == []

    # PUT 同样不能靠 body 转移归属
    ed.put(f"/api/v1/alerts/my-rules/{rid}", json={"owner_user_id": "rule_other", "name": "改个名"})
    assert other.get("/api/v1/alerts/my-rules").json()["rules"] == []
    assert ed.get("/api/v1/alerts/my-rules").json()["rules"][0]["owner_user_id"] == "rule_ed"


def test_rules_are_invisible_to_each_other(_users):
    """两个人的个人规则互为不可见 —— 这正是本轮要的东西。"""
    ed = _client("rule_ed", "editor")
    other = _client("rule_other", "editor")
    ed_id = _make(ed, "甲私有")
    other_id = _make(other, "乙私有")

    assert [r["id"] for r in ed.get("/api/v1/alerts/my-rules").json()["rules"]] == [ed_id]
    assert [r["id"] for r in other.get("/api/v1/alerts/my-rules").json()["rules"]] == [other_id]


def test_same_name_two_users_do_not_collide(_users):
    """同名规则分属两人 → 两条 id 不同的行（id 里拌了 owner，见 `store.create_rule`）。"""
    ed = _client("rule_ed", "editor")
    other = _client("rule_other", "editor")
    a = _make(ed, "任务失败告警")
    b = _make(other, "任务失败告警")

    assert a != b
    assert len(ed.get("/api/v1/alerts/my-rules").json()["rules"]) == 1
    assert len(other.get("/api/v1/alerts/my-rules").json()["rules"]) == 1


# ═══════════════════════════════════════════════════════════
# 越权一律 404（不是 403）
# ═══════════════════════════════════════════════════════════


def test_other_persons_rule_is_404_not_403(_users):
    """🔴 404 而非 403：403 等于承认「这条 id 存在，只是不归你」，可用来枚举别人的私有规则。"""
    ed = _client("rule_ed", "editor")
    other = _client("rule_other", "editor")
    victim = _make(other, "乙的规则")

    assert ed.put(f"/api/v1/alerts/my-rules/{victim}", json={"enabled": False}).status_code == 404
    assert ed.delete(f"/api/v1/alerts/my-rules/{victim}").status_code == 404
    # 没被改动
    assert other.get("/api/v1/alerts/my-rules").json()["rules"][0]["enabled"] is True

    # 不存在的 id 也是同一个答案（两者在调用方看来必须一致）
    assert ed.put("/api/v1/alerts/my-rules/nope", json={"enabled": False}).status_code == 404


def test_common_rule_is_404_on_my_rules_endpoints(_users):
    """通用规则不能从个人端点改到 —— 否则 editor 就能改全租户的规则。"""
    an = _client("rule_an", "analyst")
    r = an.post("/api/v1/alerts/rules", json={"name": "全租户的规则", "channels": []})
    assert r.status_code == 200, r.text
    common = r.json()["id"]

    ed = _client("rule_ed", "editor")
    assert ed.put(f"/api/v1/alerts/my-rules/{common}", json={"enabled": False}).status_code == 404
    assert ed.delete(f"/api/v1/alerts/my-rules/{common}").status_code == 404


def test_personal_rule_is_404_on_tenant_rule_endpoints(_users):
    """反向：能管通用规则的人也碰不到别人的个人规则（连 admin 也一样）。"""
    ed = _client("rule_ed", "editor")
    mine = _make(ed, "我的规则")

    an = _client("rule_an", "analyst")
    admin = _client("rule_admin", "admin")
    assert an.put(f"/api/v1/alerts/rules/{mine}", json={"enabled": False}).status_code == 404
    # 删除那组的门更高（admin），用 admin 才走得到 404 —— 否则测到的只是角色门的 403
    assert admin.delete(f"/api/v1/alerts/rules/{mine}").status_code == 404
    # 个人规则不进通用规则的列表。
    # ⚠️ 这里**不能**再断言 `== []`：`GET /rules` 现在会顺带为本租户**惰性补种**两条巡检规则行
    # （配额 / 外部工具用量，见 `alerts/patrol.py`）⇒ 通用列表对任何租户都**恒非空**。
    # 原意（个人规则不外泄）改成更强的形状：返回的每一条都得是系统巡检行，且 `mine` 不在其中。
    rules = an.get("/api/v1/alerts/rules").json()["rules"]
    assert mine not in {r["id"] for r in rules}, rules
    assert len(rules) == 2 and all(r["is_system"] for r in rules), rules
    # 也没被删掉
    assert len(ed.get("/api/v1/alerts/my-rules").json()["rules"]) == 1


def test_reorder_ignores_personal_rule_ids(_users):
    """重排只作用于通用规则：塞个人规则 id 进来既不报错也不生效。

    不筛的话 analyst 能改到别人的个人规则的 `sort_order` —— 不算越权改内容，
    但那是别人的私有列表顺序，没有理由让外人动。
    """
    from octoever.alerts.store import get_alert_store

    ed = _client("rule_ed", "editor")
    mine = _make(ed, "我的规则")
    store = get_alert_store(TENANT)
    before = store.get_rule(mine).sort_order

    an = _client("rule_an", "analyst")
    common = an.post("/api/v1/alerts/rules", json={"name": "通用规则", "channels": []}).json()["id"]
    assert an.post("/api/v1/alerts/rules/reorder",
                   json={"rule_ids": [mine, common]}).status_code == 200

    assert store.get_rule(mine).sort_order == before          # 个人规则没被排到
    assert store.get_rule(common).sort_order == 1             # 通用规则照常生效


# ═══════════════════════════════════════════════════════════
# 角色门：个人规则 editor+（三档分界线中的第三档）
# ═══════════════════════════════════════════════════════════


def test_viewer_is_denied_on_my_rules(_users):
    """viewer 连列都不行 —— 个人**渠道**是 viewer+，个人**规则**是 editor+。"""
    viewer = _client("rule_viewer", "viewer")
    assert viewer.get("/api/v1/alerts/my-rules").status_code == 403
    assert viewer.post("/api/v1/alerts/my-rules", json={"name": "偷偷建"}).status_code == 403
    assert viewer.get("/api/v1/alerts/my-history").status_code == 403


def test_editor_can_read_own_rules_but_not_tenant_ones(_users):
    """editor 在 `/my-rules` 是 200、在 `/rules` 仍是 403 —— 两组端点的门各自独立。"""
    ed = _client("rule_ed", "editor")
    assert ed.get("/api/v1/alerts/my-rules").status_code == 200
    assert ed.get("/api/v1/alerts/rules").status_code == 403


# ═══════════════════════════════════════════════════════════
# /my-history：让编辑者看得见自己的规则有没有发出去
# ═══════════════════════════════════════════════════════════


def test_my_history_only_shows_my_rules(_users):
    """`/my-history` 按「我的个人规则 id 集合」反查 `alert_history`（行上没有 owner 列）。

    没有这个端点，编辑者建完规则就永远看不到它有没有发出去 —— 全租户视角的
    `GET /alerts/history` 是 analyst+，而那正是编辑者够不到的那一档（哪怕只看自己的）。
    """
    from octoever.alerts.store import AlertHistory, get_alert_store

    ed = _client("rule_ed", "editor")
    other = _client("rule_other", "editor")
    mine = _make(ed, "我的规则")
    theirs = _make(other, "乙的规则")

    store = get_alert_store(TENANT)
    for rid, name in ((mine, "我的规则"), (theirs, "乙的规则"), ("", "巡检")):
        store.add_history(AlertHistory(id="", rule_id=rid, rule_name=name, channel="wecom",
                                       status="success", message="x", task_id="t1",
                                       task_name="任务", triggered_at="2026-09-21 10:00:00"))

    rows = ed.get("/api/v1/alerts/my-history").json()["history"]
    assert [r["rule_id"] for r in rows] == [mine]        # 乙的、以及无归属的巡检都被滤掉

    # skipped / failed 的 notice 同样盖了 rule_id（`alerts/trigger.py` 对所有条目都盖），
    # 「配了渠道却没配好」那一条 —— 恰恰是最需要被看到的一条 —— 也查得到
    store.add_history(AlertHistory(id="", rule_id=mine, rule_name="我的规则", channel="email",
                                   status="failed", message="x", error="个人渠道未配置"))
    statuses = [r["status"] for r in ed.get("/api/v1/alerts/my-history").json()["history"]]
    assert sorted(statuses) == ["failed", "success"]


# ═══════════════════════════════════════════════════════════
# 历史的**第三条出口**：可见性同样按归属收口
# ═══════════════════════════════════════════════════════════
#
# `alert_history` 行上没有 owner 列，只有 `rule_id`。「只有自己可见」在 `GET /rules`
# 与 `_rule_targets` 各收口过一次，历史是第三条 —— 漏掉它，私有规则的名字与正文
# （正文里带任务名）照样全租户可读。


def _hist(store, rid, name, *, status="success", channel="wecom"):
    from octoever.alerts.store import AlertHistory
    h = AlertHistory(id="", rule_id=rid, rule_name=name, channel=channel, status=status,
                     message=f"{name} 的正文", task_id="t1", task_name="任务",
                     triggered_at="2026-09-21 10:00:00")
    store.add_history(h)
    return h


def test_tenant_history_hides_other_peoples_private_rules(_users):
    """analyst 看得到租户级历史与**自己**的私有规则历史，看不到别人私有规则那几条。"""
    from octoever.alerts.store import get_alert_store

    other = _client("rule_other", "editor")
    an = _client("rule_an", "analyst")
    # analyst 也是 editor+，自己也建得出一条私有规则 —— 「我自己的」与「别人的」要分得开
    common = an.post("/api/v1/alerts/rules", json={"name": "通用规则", "channels": []}).json()["id"]
    theirs = _make(other, "乙的私有")
    my_own = _make(an, "我自己的私有")

    store = get_alert_store(TENANT)
    _hist(store, common, "通用规则")
    _hist(store, theirs, "乙的私有")
    _hist(store, my_own, "我自己的私有")

    names = [h["rule_name"] for h in an.get("/api/v1/alerts/history").json()["history"]]
    assert "通用规则" in names
    assert "我自己的私有" in names, "自己看自己的不算泄漏，不该被一起滤掉"
    assert "乙的私有" not in names, "别人的私有规则名字被列给了全租户"


def test_rule_history_is_404_for_others_private_rule(_users):
    """按 id 直查也要挡住 —— 上面的列表过滤挡不住「拿着 id 直接问」。"""
    from octoever.alerts.store import get_alert_store

    other = _client("rule_other", "editor")
    theirs = _make(other, "乙的私有")
    _hist(get_alert_store(TENANT), theirs, "乙的私有")

    an = _client("rule_an", "analyst")
    assert an.get(f"/api/v1/alerts/rules/{theirs}/history").status_code == 404
    # 自己建的仍可查（同一条路径，两种答案）
    my_own = _make(an, "我自己的私有")
    assert an.get(f"/api/v1/alerts/rules/{my_own}/history").status_code == 200


def test_resend_of_others_private_rule_is_404(_users):
    from octoever.alerts.store import get_alert_store

    other = _client("rule_other", "editor")
    theirs = _make(other, "乙的私有")
    h = _hist(get_alert_store(TENANT), theirs, "乙的私有", status="failed")

    an = _client("rule_an", "analyst")
    assert an.post(f"/api/v1/alerts/history/{h.id}/resend").status_code == 404


def test_my_resend_resolves_my_own_personal_channel(_users, monkeypatch):
    """🔴 重发**必须落到所有者自己的个人实例**上。

    `entry.channel` 只是个类型串，按它去 `get_channel(type)` 取到的是**租户级**渠道 ——
    一条私有规则的失败记录点一次重发，正文就进了全租户群。这里用假发送器把传进去的
    实例抓下来断言归属。
    """
    import octoever.alerts.senders as _senders
    from octoever.alerts.store import get_alert_store

    seen = []

    async def _fake(channel_type, channel, message, *, timeout=15.0):
        seen.append((channel_type, channel.owner_user_id))
        return {"success": True, "error": ""}

    monkeypatch.setattr(_senders, "send_alert", _fake)

    ed = _client("rule_ed", "editor")
    mine = _make(ed, "我的私有")
    # 个人渠道要有配置才解析得出来（与列表页同一口径）
    ed.put("/api/v1/alerts/my-channels/wecom",
           json={"enabled": True, "config": {"webhook_url": "https://example.com/hook"}})
    h = _hist(get_alert_store(TENANT), mine, "我的私有", status="failed")

    r = ed.post(f"/api/v1/alerts/my-history/{h.id}/resend")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok"
    assert seen == [("wecom", "rule_ed")], "重发用错了渠道实例（应为本人的个人实例）"


def test_my_resend_rejects_someone_elses_entry(_users):
    from octoever.alerts.store import get_alert_store

    other = _client("rule_other", "editor")
    theirs = _make(other, "乙的私有")
    h = _hist(get_alert_store(TENANT), theirs, "乙的私有", status="failed")

    ed = _client("rule_ed", "editor")
    assert ed.post(f"/api/v1/alerts/my-history/{h.id}/resend").status_code == 404
    # 通用规则的历史也不归个人端点管（editor 够不到 analyst+ 那条，也没必要够到）
    assert ed.post("/api/v1/alerts/my-history/nope/resend").status_code == 404

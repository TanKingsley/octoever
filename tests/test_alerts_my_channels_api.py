"""「我的渠道」API（P1）—— 个人作用域的读写与权限边界。

设计前提（docs/archive/notification-channels-plan.md §3）：渠道实例的作用域由 `owner_user_id` 决定，
`""` = 租户级、非空 = 个人。API 层只做两件事：

- 把作用域**钉死成请求者自己**（`request.scope["username"]`），前端传什么都不影响归属；
- 取不到用户名时**报错而不是回落空串** —— 空串就是租户级，静默回落等于让普通人
  把配置写进全租户渠道（唯一键 `(tenant, owner, type)` 会顶掉那一行）。

权限（v0.91 起）：`/my-channels` 读写测试**都要 analyst+** —— 作用域钉死 owner 只解决「改谁的」，
解决不了「谁能改」：渠道 config 里的地址就是服务端出站请求的目标，无门槛 = 任何 viewer 都能
让服务器替自己打内网。作用域与角色是两个**正交**闸门，现在两者都要过。`/channels` 的写仍是 admin。
"""

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

_TENANT = "default"
_TYPES = ["wecom", "feishu", "email", "webhook", "sms"]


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
    _config.settings.jwt_secret = "test-secret-for-my-channels-0123456789"   # ≥32 字节免 HMAC 告警


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    us = UserStore()
    us.create("chan_alice", "Alice@12345", _TENANT, role="admin")
    # bob 是 analyst：这些用例测的是**作用域**（owner 钉死），别让他被新的角色门槛挡在前面
    # 而失去意义。角色维度的边界另有 test_my_channels_role_gate_matches_tenant_write 覆盖。
    us.create("chan_bob", "Bob@12345", _TENANT, role="analyst")


def _client(user: str, role: str) -> TestClient:
    from octoever.auth.jwt_handler import create_token
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, _TENANT, role)}"})


def test_my_channels_is_scoped_to_the_caller(_users):
    """alice 存个人企微 → bob 看到的自己那份仍是未配置；租户级那栏两边都不动。"""
    alice, bob = _client("chan_alice", "admin"), _client("chan_bob", "analyst")

    mine = alice.get("/api/v1/alerts/my-channels").json()["channels"]
    assert [c["type"] for c in mine] == _TYPES
    assert all(c["config"] == {} for c in mine)          # 初始都是未配置的空实例

    assert alice.put("/api/v1/alerts/my-channels/wecom",
                     json={"enabled": True, "config": {"webhook_url": "https://alice"}}).status_code == 200

    alice_wecom = next(c for c in alice.get("/api/v1/alerts/my-channels").json()["channels"]
                       if c["type"] == "wecom")
    assert alice_wecom["enabled"] is True
    assert alice_wecom["config"]["webhook_url"] == "https://alice"

    bob_wecom = next(c for c in bob.get("/api/v1/alerts/my-channels").json()["channels"]
                     if c["type"] == "wecom")
    assert bob_wecom["enabled"] is False                 # 各人一份，互不可见
    assert bob_wecom["config"] == {}

    # 租户级那栏没被个人写入牵连
    tenant_wecom = next(c for c in alice.get("/api/v1/alerts/channels").json()["channels"]
                        if c["type"] == "wecom")
    assert tenant_wecom["enabled"] is False


def test_personal_and_tenant_channels_split_by_scope_not_by_role(_users):
    """🔴 闸门的分界线是**作用域**，不是角色（v0.98 翻转自 v0.91 的「统一 analyst+」）：

    - **个人渠道**：viewer 也能写（作用域被 `owner_user_id` 钉死成自己，是自服务）。
      v0.91 曾要求 analyst+，理由是「渠道地址会被服务端真发出去」—— 那个风险的正解是
      **写侧的地址闸门**（`_reject_internal_channel_targets`，v0.98 已补齐非标准 IPv4 绕过），
      不是按角色关门。按角色关门的代价是 viewer/editor 连自己的通知偏好都配不了。
    - **租户级渠道**：analyst 仍 403、admin 才 200 —— 平台配置不因个人渠道放开而降级。
    """
    viewer = _client("chan_bob", "viewer")      # 同一个用户，只是这次签 viewer 的 token
    analyst = _client("chan_bob", "analyst")
    admin = _client("chan_alice", "admin")

    personal = {"enabled": True, "config": {}}
    assert viewer.put("/api/v1/alerts/my-channels/feishu", json=personal).status_code == 200
    assert analyst.put("/api/v1/alerts/my-channels/feishu", json=personal).status_code == 200

    tenant = {"enabled": True, "config": {}}
    assert analyst.put("/api/v1/alerts/channels/feishu", json=tenant).status_code == 403
    assert admin.put("/api/v1/alerts/channels/feishu", json=tenant).status_code == 200


def test_viewer_personal_channel_still_passes_the_ssrf_gate(_users):
    """🔴 放开角色门的**前提**：地址闸门对 viewer 一样生效。

    这条是这次改动的安全边界 —— 若写侧闸门松了，放开角色门就等于「任何 viewer 都能让
    服务器替自己打内网」（v0.91 抬门的原始理由）。故拿修前能绕过的写法在 **viewer 身份**下再验一次。
    """
    viewer = _client("chan_bob", "viewer")
    for bypass in ("http://2130706433/x", "http://127.1/x", "http://10.0.0.1/x"):
        r = viewer.put("/api/v1/alerts/my-channels/webhook",
                       json={"enabled": True, "config": {"url": bypass}})
        assert r.status_code == 400, f"viewer 用 {bypass} 绕过了内网闸门（{r.status_code}）"

    # 正常公网地址照常存得下去（别把闸门收紧成谁都用不了）
    ok = viewer.put("/api/v1/alerts/my-channels/webhook",
                    json={"enabled": True, "config": {"url": "https://example.com/hook"}})
    assert ok.status_code == 200, ok.text


def test_personal_email_test_says_where_to_test(_users):
    """个人邮件实例没有 SMTP 凭据（借用租户级的），直发必失败 —— 如实说清去哪测。"""
    alice = _client("chan_alice", "admin")
    alice.put("/api/v1/alerts/my-channels/email", json={"enabled": True, "config": {"to_addrs": "a@b.com"}})

    body = alice.post("/api/v1/alerts/my-channels/email/test").json()
    assert body["ok"] is False
    assert "租户级" in body["msg"]


def test_unknown_channel_type_is_404(_users):
    """白名单未被削弱：5 种平台类型之外仍然 404（update_channel 自愈只补已知类型）。"""
    alice = _client("chan_alice", "admin")
    assert alice.put("/api/v1/alerts/my-channels/dingtalk", json={"enabled": True}).status_code == 404
    assert alice.get("/api/v1/alerts/my-channels/dingtalk").status_code == 404


def test_current_user_refuses_empty_username():
    """作用域守卫：取不到用户名必须 400，**绝不能回落空串**（空串 = 租户级 = 越权写入）。"""
    from fastapi import HTTPException

    from octoever.api.routes_alerts import _current_user

    class _Req:
        def __init__(self, scope): self.scope = scope

    with pytest.raises(HTTPException) as ei:
        _current_user(_Req({}))
    assert ei.value.status_code == 400
    with pytest.raises(HTTPException):
        _current_user(_Req({"username": "   "}))     # 纯空白同样拒绝

    assert _current_user(_Req({"username": " alice "})) == "alice"

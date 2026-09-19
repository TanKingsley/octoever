"""渠道凭据的读写闭环 —— 读侧摘掉的键，写侧不得当成「删除」。

🔴 修的 bug：`GET /alerts/channels` 会把 `password` / `secret_key` / `secret` 从 config 里
**摘掉**（不是掩码），而前端是「读回来 → 编辑 → 原样 PUT 回」的往返模式。
于是管理员打开邮件渠道卡片（拿到的 config 里根本没有 password）、保存一次
（哪怕只改了「启用」开关），**SMTP 密码就被静默抹掉了**；而且保存时打了 `_manual=true`，
之后 `_sync_email_from_config` 也不会再补回来。

修法与既有口径一致（见 `crawl` 的凭据脱敏）：**读侧照旧摘，写侧把「没带」当「不改」。**
API 边界是唯一同时知道「读了什么」和「写了什么」的地方，所以合并放在路由层。
"""

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

_TENANT = "default"
# 读侧该摘哪些键 —— 与实现里的 `_HIDDEN_CONFIG_KEYS` 逐字对齐（下面的 test_hidden_key_set_is_pinned
# 把两者钉在一起）。`sign_key` 是 v0.93 补的：它原先只被**详情**接口对非管理员摘，
# 列表接口漏了 → 任何 analyst 都能拿到飞书签名密钥。
_HIDDEN = ("password", "secret_key", "secret", "sign_key")


@pytest.fixture(autouse=True)
def _reset_alert_store():
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    yield
    _astore._stores.clear()


@pytest.fixture
def _admin():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-credential-roundtrip-0123456789"
    from octoever.auth.user_store import UserStore
    UserStore().create("cred_admin", "Admin@12345", _TENANT, role="admin")
    from octoever.auth.jwt_handler import create_token
    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token('cred_admin', _TENANT, 'admin')}"})


def _set_email_password(admin_client, password: str) -> None:
    """先把密码写进去（模拟「原本配好的邮件渠道」）。"""
    r = admin_client.put("/api/v1/alerts/channels/email", json={
        "enabled": True,
        "config": {"smtp_host": "smtp.example.com", "username": "bot", "password": password,
                   "to_addrs": "ops@example.com"},
    })
    assert r.status_code == 200


def _stored_email_config():
    from octoever.alerts.store import get_alert_store
    return get_alert_store(_TENANT).get_channel("email").config


def _set_feishu_sign_key(admin_client, sign_key: str) -> None:
    r = admin_client.put("/api/v1/alerts/channels/feishu", json={
        "enabled": True,
        "config": {"webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/test-token",
                   "sign_key": sign_key},
    })
    assert r.status_code == 200


def _stored_feishu_config():
    from octoever.alerts.store import get_alert_store
    return get_alert_store(_TENANT).get_channel("feishu").config


def test_hidden_key_set_is_pinned():
    """`_HIDDEN_CONFIG_KEYS` 是读侧摘键的**唯一事实源**（列表接口 + 详情接口的非管理员分支
    都走它）。钉住字面量：往里加键的人会被迫同时改这里，也就被迫读一遍上面那段代价说明。
    两个接口原先各抄一份字面量，正是那次漂移让 `sign_key` 只在详情里被摘。"""
    from octoever.api.routes_alerts import _HIDDEN_CONFIG_KEYS
    assert tuple(_HIDDEN_CONFIG_KEYS) == _HIDDEN


def test_list_read_path_hides_the_feishu_sign_key(_admin):
    """🔴 v0.93 修的洞：飞书签名密钥与 webhook 地址配合可伪造群消息，是凭据不是配置。
    修前列表接口原样返回它（详情接口却对非管理员摘掉 —— 详情刻意藏的，列表漏了）。"""
    _set_feishu_sign_key(_admin, "sig-k3y")

    listed = next(c for c in _admin.get("/api/v1/alerts/channels").json()["channels"]
                  if c["type"] == "feishu")
    assert "sign_key" not in listed["config"]
    assert listed["config"]["webhook_url"].startswith("https://")   # 非敏感键照常返回
    assert _stored_feishu_config()["sign_key"] == "sig-k3y"          # 库里还在


def test_feishu_sign_key_survives_a_list_shaped_round_trip(_admin):
    """摘了就必须在写侧补回 —— 否则「打开卡片 → 保存」会把签名密钥静默抹掉，
    正是 `password` 当年吃的那个亏（见文件头）。"""
    _set_feishu_sign_key(_admin, "sig-k3y")

    listed = next(c for c in _admin.get("/api/v1/alerts/channels").json()["channels"]
                  if c["type"] == "feishu")
    payload = {"enabled": False, "config": dict(listed["config"], _manual=True)}
    assert _admin.put("/api/v1/alerts/channels/feishu", json=payload).status_code == 200

    assert _stored_feishu_config()["sign_key"] == "sig-k3y"


def test_list_read_path_hides_credentials(_admin):
    """读侧口径先钉住：列表接口**不带**这几个键 —— 这正是下面往返丢数据的成因。"""
    _set_email_password(_admin, "s3cret")

    listed = next(c for c in _admin.get("/api/v1/alerts/channels").json()["channels"]
                  if c["type"] == "email")
    assert "password" not in listed["config"]
    assert listed["config"]["smtp_host"] == "smtp.example.com"     # 非敏感键照常返回
    assert _stored_email_config()["password"] == "s3cret"          # 库里还在


def test_saving_a_list_shaped_payload_keeps_the_password(_admin):
    """🔴 回归本体：拿列表接口返回的 config 原样 PUT 回去（前端 saveAlertChannel 就是这么干的），
    只改 enabled —— 密码必须原样留在库里。修前这里会被抹成缺失。"""
    _set_email_password(_admin, "s3cret")

    listed = next(c for c in _admin.get("/api/v1/alerts/channels").json()["channels"]
                  if c["type"] == "email")
    payload = {"enabled": False, "config": dict(listed["config"], _manual=True)}
    assert _admin.put("/api/v1/alerts/channels/email", json=payload).status_code == 200

    cfg = _stored_email_config()
    assert cfg["password"] == "s3cret"        # ← 修前：该键直接消失（管理员从此发不出邮件）


def test_enabled_flag_does_actually_change(_admin):
    """上一条只证明密码没丢 —— 顺带确认这次 PUT 真的生效了（不是整体被忽略）。"""
    _set_email_password(_admin, "s3cret")
    listed = next(c for c in _admin.get("/api/v1/alerts/channels").json()["channels"]
                  if c["type"] == "email")
    _admin.put("/api/v1/alerts/channels/email",
               json={"enabled": False, "config": dict(listed["config"], _manual=True)})

    from octoever.alerts.store import get_alert_store
    assert get_alert_store(_TENANT).get_channel("email").enabled is False


def test_explicitly_sending_a_new_password_overwrites(_admin):
    """带了新值就照写 —— 保留逻辑只兜「没带」，不能把正常改密码也吞掉。"""
    _set_email_password(_admin, "old-pw")
    _admin.put("/api/v1/alerts/channels/email", json={
        "enabled": True, "config": {"password": "new-pw", "to_addrs": "ops@example.com"}})

    cfg = _stored_email_config()
    assert cfg["password"] == "new-pw"
    # PUT 的 config 仍是**整份替换**（除下面那几个隐藏键）—— 只兜凭据，不兜其它键。
    # 前端每次都提交完整 config，所以这是对的；也正因为这样，隐藏键才必须单独兜。
    assert "smtp_host" not in cfg

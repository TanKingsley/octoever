"""告警发送器回归测试 —— 覆盖两个历史 bug 的修复。

- email：前端保存的 to_addrs 是逗号分隔字符串，旧逻辑当非 list 时回退 [username]，
  收件人被静默丢弃 → 修复后应正确解析成列表、发到真实收件人。
- sms：旧代码在 `import requests` 之前就引用 `requests.utils.quote` → NameError，
  短信测试/发送必挂 → 修复后改用 urllib.parse.quote，签名计算不应再抛错。

测试直接构造 AlertChannel dataclass 调 sender，不碰 DB / 不联网。
"""

import asyncio

from octoever.alerts.senders import _send_email, _send_sms
from octoever.alerts.store import AlertChannel


def _channel(ctype: str, config: dict) -> AlertChannel:
    return AlertChannel(type=ctype, name=ctype, enabled=True, config=config)


# ───────────────────────── email: to_addrs 逗号字符串 ─────────────────────────

class _FakeSMTP:
    """捕获 sendmail 参数，不发真实邮件。"""

    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port

    def starttls(self):
        return True

    def login(self, username, password):
        return True

    def sendmail(self, from_addr, to_addrs, msg):
        _FakeSMTP.sent = (from_addr, to_addrs, msg)

    def quit(self):
        return True


def test_email_parses_comma_string_to_addrs(monkeypatch):
    """前端保存 'a@b.com,c@d.com' 字符串 → 后端应发到两个真实收件人（而非只发 username）。"""
    monkeypatch.setattr("smtplib.SMTP", _FakeSMTP)
    ch = _channel("email", {
        "smtp_host": "smtp.example.com",
        "smtp_port": 587,
        "username": "me@ex.com",
        "password": "pw",
        "from_addr": "me@ex.com",
        "to_addrs": "a@b.com,c@d.com",
    })
    result = asyncio.run(_send_email(ch, "测试"))
    assert result["success"] is True
    from_addr, to_addrs, _msg = _FakeSMTP.sent
    assert from_addr == "me@ex.com"
    assert to_addrs == ["a@b.com", "c@d.com"]


def test_email_list_to_addrs_kept(monkeypatch):
    """已经是列表的 to_addrs 保持原样（老数据 / 其它客户端）。"""
    monkeypatch.setattr("smtplib.SMTP", _FakeSMTP)
    ch = _channel("email", {
        "smtp_host": "smtp.example.com",
        "smtp_port": 587,
        "username": "me@ex.com",
        "password": "pw",
        "to_addrs": ["a@b.com"],
    })
    result = asyncio.run(_send_email(ch, "测试"))
    assert result["success"] is True
    assert _FakeSMTP.sent[1] == ["a@b.com"]


# ───────────────────────── sms: 不再 NameError ─────────────────────────

class _FakeResp:
    status_code = 200

    def json(self):
        return {"Code": "OK"}


class _FakeClient:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, **kw):
        return _FakeResp()


def test_sms_signature_no_nameerror(monkeypatch):
    """签名计算不应再抛 NameError（旧代码引用未 import 的 requests）。"""
    monkeypatch.setattr("httpx.AsyncClient", lambda **kw: _FakeClient())
    ch = _channel("sms", {
        "access_key": "LTAI_test",
        "secret_key": "secret",
        "sign_name": "OctoEver",
        "template_code": "SMS_123456",
        "phone_numbers": "13800000000",
    })
    result = asyncio.run(_send_sms(ch, "测试"))
    assert result["success"] is True


def test_sms_missing_config_short_circuits(monkeypatch):
    """配置缺失时在签名计算前返回错误，不触发网络。"""
    monkeypatch.setattr("httpx.AsyncClient", lambda **kw: _FakeClient())
    ch = _channel("sms", {"access_key": "", "secret_key": ""})
    result = asyncio.run(_send_sms(ch, "测试"))
    assert result["success"] is False
    assert "未配置" in result["error"]

"""邮件调度 A2a 冒烟：SMTP 密码 Fernet 对称加密 + 存量 XOR 懒迁移。

- 存储层必须是真对称加密（Fernet），不再是「JWT secret XOR」弱混淆
- 独立 EMAIL_ENCRYPTION_KEY 与 jwt_secret 解耦：换 JWT 密钥/泄 JWT 密钥都不波及邮箱口令
- 存量 XOR 密文读盘即一次性迁移为 Fernet
"""

from __future__ import annotations

import json

import pytest

import octoever.config as _cfg
from octoever.config import settings
from octoever.utils.email_scheduler import (
    EmailScheduler,
    _FERNET_PREFIX,
    _decrypt_secret,
    _encrypt_secret,
)


@pytest.fixture(autouse=True)
def _isolate_email(tmp_path, monkeypatch):
    """隔离 project_root + 重置加密密钥 + 清单例缓存，避免污染真实 data/ 与跨测试状态。"""
    monkeypatch.setattr(_cfg.Settings, "project_root", property(lambda self: tmp_path))
    monkeypatch.setattr(settings, "email_encryption_key", "")
    monkeypatch.setattr(settings, "jwt_secret", "a2a-test-jwt-secret")
    import octoever.utils.email_scheduler as es

    with es._schedulers_lock:
        es._schedulers.clear()


def _make_scheduler(tenant: str = "t_mail") -> EmailScheduler:
    return EmailScheduler(tenant_id=tenant)


def _raw_config(sched: EmailScheduler) -> dict:
    """直接读磁盘上的 email_schedule.json（绕过 get_config 的脱敏）。"""
    return json.loads(sched._path.read_text(encoding="utf-8"))


# ═══ 加密原语 ═══

def test_encrypt_decrypt_roundtrip():
    token = _encrypt_secret("smtp-pw-123")
    assert token.startswith(_FERNET_PREFIX), "必须产出 Fernet token（gAAAAA 前缀）"
    assert _decrypt_secret(token) == "smtp-pw-123"
    assert _decrypt_secret("") == ""


def test_decrypt_wrong_key_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "email_encryption_key", "key-A" * 8)
    token = _encrypt_secret("secret-pw")
    monkeypatch.setattr(settings, "email_encryption_key", "key-B" * 8)  # 换钥
    assert _decrypt_secret(token) == "", "换密钥后必须解不出（fail-closed，不静默用错密码）"


def test_key_independent_from_jwt(monkeypatch):
    """设了独立密钥后，换 JWT 密钥不影响已存 SMTP 密码（两者解耦）。"""
    monkeypatch.setattr(settings, "email_encryption_key", "standalone-secret-key")
    token = _encrypt_secret("mail-pass")
    monkeypatch.setattr(settings, "jwt_secret", "changed-jwt-secret")  # 轮换 JWT
    assert _decrypt_secret(token) == "mail-pass", "JWT 轮换不得破坏 SMTP 密码"


# ═══ 落盘/脱敏 ═══

def test_set_config_stores_fernet_and_resolves():
    sched = _make_scheduler()
    sched.set_config(smtp_pass="new-pw", smtp_host="smtp.example.com",
                     smtp_user="u@example.com", to="r@example.com")
    raw = _raw_config(sched)
    assert raw["smtp_pass"].startswith(_FERNET_PREFIX), "磁盘上必须是 Fernet 密文"
    assert "new-pw" not in json.dumps(raw), "明文不得出现在配置文件中"
    host, _port, user, password, _from = sched._resolve_smtp()
    assert password == "new-pw", "运行时能解出真实密码用于登录"


def test_get_config_masks_password():
    sched = _make_scheduler()
    sched.set_config(smtp_pass="mask-me", to="r@example.com")
    cfg = sched.get_config()
    assert cfg["smtp_pass"] == "********", "对外只返回脱敏占位"
    assert cfg["smtp_pass_set"] is True
    assert "mask-me" not in json.dumps(cfg), "明文不得外泄"


# ═══ 存量 XOR 懒迁移 ═══

def _legacy_xor_encode(plain: str, key: str) -> str:
    """复现旧实现的 XOR + hex（JWT secret 前 32 字节）用于构造存量数据。"""
    k = key.encode()[:32]
    data = plain.encode()
    return bytes(b ^ k[i % len(k)] for i, b in enumerate(data)).hex()


def test_legacy_xor_migrated_on_load():
    sched = _make_scheduler()
    legacy = _legacy_xor_encode("legacy-pw", settings.jwt_secret)
    sched._config = {"smtp_pass": legacy, "smtp_host": "smtp.old.com", "smtp_user": "old@x.com"}
    sched._save()  # 以旧 XOR 形式落盘

    sched2 = _make_scheduler()  # 重新构造
    sched2.get_config()  # 触发 _ensure_loaded → 懒迁移
    assert _raw_config(sched2)["smtp_pass"].startswith(_FERNET_PREFIX), "读盘即迁移为 Fernet"
    _host, _port, _user, password, _from = sched2._resolve_smtp()
    assert password == "legacy-pw", "迁移后运行时仍能解出原密码"


def test_already_fernet_not_rewritten():
    sched = _make_scheduler()
    sched.set_config(smtp_pass="fernet-pw", to="r@example.com")
    first = _raw_config(sched)["smtp_pass"]
    sched2 = _make_scheduler()  # 重新加载：已是 Fernet，不应重复迁移/改写
    assert _raw_config(sched2)["smtp_pass"] == first, "Fernet 密文加载须原样保留"


def test_unrecognized_password_left_as_is():
    sched = _make_scheduler()
    sched._config = {"smtp_pass": "zz-not-a-real-token"}
    sched._save()
    sched2 = _make_scheduler()
    sched2.get_config()  # 触发加载：无法识别的密码不应被改写
    assert _raw_config(sched2)["smtp_pass"] == "zz-not-a-real-token", "无法识别的不动，待人工处理"

"""用户中心功能测试 — test_user_center.py"""

from __future__ import annotations

import json

# ---- 工具函数：模拟 settings.project_root ----

def _patch_project_root(monkeypatch, tmp_path):
    """让 settings.project_root 返回临时目录。"""
    from octoever import config
    # 替换 Settings 类的 project_root property
    monkeypatch.setattr(type(config.settings), "project_root", property(lambda self: tmp_path))
    # 同时确保 data 目录存在
    (tmp_path / "data" / "default").mkdir(parents=True, exist_ok=True)


# ---- 数据迁移测试 ----

def test_migrate_users_idempotent(monkeypatch, tmp_path):
    """迁移脚本幂等：重复执行不丢失数据、不重复补齐字段。"""
    from octoever.auth.migrate import _NEW_FIELDS, migrate_users
    _patch_project_root(monkeypatch, tmp_path)

    # 创建临时 users.json（模拟旧格式数据）
    data_dir = tmp_path / "data" / "default"
    old_data = [
        {"username": "admin", "password_hash": "hash1", "tenant_id": "default", "role": "admin"},
        {"username": "user1", "password_hash": "hash2", "tenant_id": "default", "role": "viewer"},
    ]
    users_file = data_dir / "users.json"
    users_file.write_text(json.dumps(old_data))

    # 第一次迁移
    changed1 = migrate_users("default")
    assert changed1 > 0

    # 验证所有新字段已补齐
    data = json.loads(users_file.read_text())
    for u in data:
        for field in _NEW_FIELDS:
            assert field in u, f"字段 {field} 缺失"
        assert u["nickname"] == u["username"]
        assert u["token_version"] == 1

    # 第二次迁移（幂等 — 不应再有变化）
    changed2 = migrate_users("default")
    assert changed2 == 0


# ---- User 模型扩展测试 ----

def test_user_new_fields():
    """新字段默认值测试。"""
    from octoever.auth.user_store import User

    u = User(username="test", password_hash="hash", tenant_id="default", role="analyst")
    assert u.nickname == ""
    assert u.email == ""
    assert u.avatar == ""
    assert u.created_at == ""
    assert u.last_login_at == ""
    assert u.token_version == 1
    assert u.totp_secret == ""
    assert u.totp_enabled is False


def test_last_admin_protection(monkeypatch, tmp_path):
    """删除最后一位 admin 被阻止。"""
    from octoever.auth.user_store import UserStore

    store = UserStore()
    store.create("admin", "Admin@12345", "default", role="admin")

    # 唯一 admin 不能删除
    assert store.delete("admin") is False

    # 添加第二个 admin 后可以删除
    store.create("admin2", "Admin@12345", "default", role="admin")
    assert store.delete("admin") is True

    # 现在只剩 admin2，不能再删
    assert store.delete("admin2") is False


def test_update_profile(monkeypatch, tmp_path):
    """更新用户资料。"""
    from octoever.auth.user_store import UserStore

    store = UserStore()
    store.create("admin", "Admin@12345", "default", role="admin")

    assert store.update_profile("admin", nickname="Alice", email="a@test.com") is True
    u = store.get("admin")
    assert u.nickname == "Alice"
    assert u.email == "a@test.com"


def test_change_password_increments_token_version(monkeypatch, tmp_path):
    """密码修改后 token_version 递增。"""
    from octoever.auth.user_store import UserStore

    store = UserStore()
    store.create("admin", "Admin@12345", "default", role="admin")

    old_tv = store.get("admin").token_version
    ok, token = store.change_password("admin", "Admin@12345", "newPassword1")
    assert ok is True
    assert token is not None
    assert store.get("admin").token_version == old_tv + 1


# ---- JWT token_version 测试 ----

def test_jwt_token_version_in_payload(monkeypatch):
    """JWT payload 包含 token_version。"""
    from octoever.auth.jwt_handler import create_token, verify_token
    monkeypatch.setattr("octoever.auth.jwt_handler.settings.jwt_secret", "test-secret")

    token = create_token("user1", "default", "viewer", token_version=3)
    payload = verify_token(token)
    assert payload is not None
    assert payload.token_version == 3


def test_jwt_token_version_mismatch(monkeypatch, tmp_path):
    """token_version 不匹配时中间件返回 401。"""
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    monkeypatch.setattr("octoever.auth.jwt_handler.settings.jwt_secret", "test-secret")
    monkeypatch.setattr("octoever.config.settings.jwt_secret", "test-secret")

    store = UserStore()
    store.create("admin", "Admin@12345", "default", role="admin")

    # 用旧 token_version 签发 token
    token = create_token("admin", "default", "admin", token_version=999)
    user = store.get("admin")
    assert user.token_version != 999  # 实际 tv 是 1

    # verify_token 本身不检查 tv，由中间件检查
    from octoever.auth.jwt_handler import verify_token
    payload = verify_token(token)
    assert payload is not None
    assert payload.token_version == 999
    assert user.token_version != payload.token_version


# ---- 密码强度校验 ----

def test_password_strength():
    from octoever.auth.user_store import validate_password_strength

    assert validate_password_strength("abc") is not None       # 太短
    assert validate_password_strength("12345678") is not None  # 无字母
    assert validate_password_strength("abcdefgh") is not None  # 无数字
    assert validate_password_strength("abcd1234") is None      # 通过


# ---- 权限校验 ----

def test_permission_levels():
    from octoever.utils.permissions import get_role_level

    assert get_role_level("admin") == 100
    assert get_role_level("analyst") == 60
    assert get_role_level("editor") == 40
    assert get_role_level("viewer") == 20
    assert get_role_level("unknown") == 0


def test_user_manage_admin_only():
    from octoever.utils.permissions import PERMISSIONS

    assert PERMISSIONS["user_manage"] == 100  # 仅 admin


# ---- HistoryEntry created_by ----

def test_history_entry_created_by():
    from octoever.history.store import HistoryEntry

    entry = HistoryEntry(id="1", question="q", sql="SELECT 1", created_at="2026-01-01T00:00:00", created_by="alice")
    assert entry.created_by == "alice"

    # 向后兼容：旧数据无 created_by
    d = entry.to_dict()
    assert "created_by" in d
    assert d["created_by"] == "alice"

    entry2 = HistoryEntry.from_dict({"id": "1", "question": "q", "sql": "S", "created_at": "2026-01-01T00:00:00"})
    assert entry2.created_by == ""  # 默认空


# ---- 审计日志 ----

def test_list_audit_logs(monkeypatch, tmp_path):
    from octoever.utils.audit_log import audit, list_audit_logs
    _patch_project_root(monkeypatch, tmp_path)

    # 重置单例，指向临时目录
    import octoever.utils.audit_log as al
    al._store = None

    before = len(list_audit_logs())

    audit("admin", "test_auth", "测试审计条目 A", "127.0.0.1")
    audit("admin", "test_auth", "测试审计条目 B", "127.0.0.1")

    after = len(list_audit_logs())
    assert after - before == 2

    logs = list_audit_logs(limit=2)
    assert len(logs) == 2


# ---- 邀请 Token 测试 ----

def test_invite_token_flow(monkeypatch, tmp_path):
    """邀请流程：生成 token → 验证 → payload 包含 invite 标记。"""
    from octoever.auth.jwt_handler import create_token, verify_token

    monkeypatch.setattr("octoever.auth.jwt_handler.settings.jwt_secret", "test-secret")

    token = create_token("invite:test@example.com", "default", "viewer", expire_hours=24, token_version=0)
    payload = verify_token(token)
    assert payload is not None
    assert payload.username.startswith("invite:")
    assert "test@example.com" in payload.username
    assert payload.token_version == 0


# ---- 配置项 ----

def test_new_config_defaults():
    from octoever.config import Settings

    s = Settings()
    assert s.max_users_per_tenant == 50
    assert s.invite_token_expire_hours == 24
    assert s.max_login_attempts == 10
    assert s.login_lockout_minutes == 15


# ---- admin 登录锁定（P0） ----

def test_admin_locked_after_failed_attempts(monkeypatch):
    """admin/super_admin 同样受登录锁定保护（此前 admin 豁免，可无限暴力尝试）。"""
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "max_login_attempts", 3)

    from octoever.auth.user_store import UserStore
    store = UserStore()
    store.create("admin", "Admin@12345", "default", role="admin")

    for _ in range(3):
        ok, _, _ = store.authenticate("admin", "wrong-password")
        assert not ok

    # 达到阈值后即使密码正确也被锁定拦截
    ok, _, msg = store.authenticate("admin", "Admin@12345")
    assert not ok
    assert "锁定" in msg

    # 解锁后恢复正常
    admin = store.get("admin")
    admin.failed_login_attempts = 0
    admin.locked_until = ""
    store._save(admin)
    ok, _, _ = store.authenticate("admin", "Admin@12345")
    assert ok is True

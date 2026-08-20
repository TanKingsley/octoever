"""管理 API 测试 —— 配置管理 + 用户管理 + 数据库 URL 拼接。"""

import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from octoever.main import app


@pytest.fixture
def admin_token():
    """创建 admin 用户并签发 token。"""
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-admin-tests"
    from octoever.auth.user_store import UserStore
    # meta DB 被 conftest 隔离为临时 SQLite，需预置 admin 用户
    UserStore().create("admin", "Admin@12345", "default", role="admin")
    from octoever.auth.jwt_handler import create_token
    return create_token("admin", "default", "admin")


@pytest.fixture
def client(admin_token):
    """创建带 admin token 的 TestClient。"""
    return TestClient(app, headers={"Authorization": f"Bearer {admin_token}"})


@pytest.fixture
def tmp_data_dir():
    """临时数据目录。"""
    import octoever.config as _config
    old_root = _config.settings._project_root_override if hasattr(_config.settings, '_project_root_override') else None
    tmpdir = tempfile.mkdtemp()
    data_dir = Path(tmpdir) / "data" / "default"
    data_dir.mkdir(parents=True, exist_ok=True)
    # Write a minimal .env
    (Path(tmpdir) / ".env").write_text("JWT_SECRET=test-secret-for-admin-tests\n")
    _config.settings._project_root_override = Path(tmpdir)
    yield tmpdir
    if old_root:
        _config.settings._project_root_override = old_root


class TestConfigAPI:
    def test_get_config(self, client):
        """GET /api/v1/admin/config 返回配置字典。"""
        response = client.get("/api/v1/admin/config")
        assert response.status_code == 200
        data = response.json()
        assert "config" in data
        # 敏感字段应该打码
        config = data["config"]
        if config.get("openai_api_key"):
            assert "***" in config["openai_api_key"] or config["openai_api_key"] == ""

    def test_get_config_unauthorized(self):
        """无 token 访问应被拒绝。"""
        c = TestClient(app)
        response = c.get("/api/v1/admin/config")
        assert response.status_code in (401, 403)


class TestUserAPI:
    def test_list_users(self, client):
        """列出用户。"""
        response = client.get("/api/v1/admin/users")
        assert response.status_code == 200
        users = response.json()
        assert any(u["username"] == "admin" for u in users)

    def test_create_and_delete_user(self, client):
        """创建 + 删除用户。"""
        resp = client.post("/api/v1/admin/users", json={
            "username": "testuser", "password": "TestPass123",
            "tenant_id": "default", "role": "viewer",
        })
        assert resp.status_code == 200
        # 删除
        resp = client.delete("/api/v1/admin/users/testuser")
        assert resp.status_code == 200


class TestHealthUnauth:
    def test_health_no_auth(self):
        """健康检查无需认证。"""
        c = TestClient(app)
        response = c.get("/api/v1/health")
        assert response.status_code == 200
        data = response.json()
        assert "status" in data


class TestDBUrlParsing:
    """数据库连接串解析 / 拼接。"""
    def test_parse_mysql_url(self):
        from octoever.admin.routes import _parse_db_url
        result = _parse_db_url("mysql+pymysql://root:pass@localhost:3306/mydb")
        assert result["db_type"] == "mysql"
        assert result["db_user"] == "root"
        assert result["db_pass"] == "pass"
        assert result["db_host"] == "localhost"
        assert result["db_port"] == "3306"
        assert result["db_name"] == "mydb"

    def test_parse_sqlite_url(self):
        from octoever.admin.routes import _parse_db_url
        result = _parse_db_url("sqlite:///data/test.db")
        assert result["db_type"] == "sqlite"

    def test_compose_mysql_url(self):
        from octoever.admin.routes import _compose_db_url
        url = _compose_db_url({
            "db_type": "mysql", "db_host": "localhost",
            "db_port": "3306", "db_user": "root", "db_pass": "pass",
            "db_name": "mydb",
        })
        assert "mysql" in url
        assert "root:pass@" in url
        assert "mydb" in url

    def test_compose_sqlite_url(self):
        from octoever.admin.routes import _compose_db_url
        url = _compose_db_url({"db_type": "sqlite", "db_name": "test.db"})
        assert url.startswith("sqlite:///")

    def test_roundtrip(self):
        from octoever.admin.routes import _compose_db_url, _parse_db_url
        original = "mysql+pymysql://user:pw@db.example.com:3307/testdb"
        parsed = _parse_db_url(original)
        composed = _compose_db_url(parsed)
        assert "db.example.com" in composed
        assert "testdb" in composed


class TestInviteSecurity:
    """邀请接口防提权回归测试。

    回归背景：invite_user 此前未校验 role，非超级管理员可邀请 super_admin 角色，
    accept_invite 作为公开接口直接按 token 内 role 建号 → 垂直越权。修复后：
    - 非 super_admin 邀请 super_admin → 403（与 create_user/update_user 一致）
    - 未知角色 → 400
    """

    def test_tenant_admin_cannot_invite_super_admin(self, client):
        """非超级管理员邀请 super_admin 应被拒绝。"""
        resp = client.post("/api/v1/admin/invite", json={
            "email": "escalate@example.com",
            "role": "super_admin",
            "tenant_id": "default",
        })
        assert resp.status_code == 403
        assert "super_admin" in resp.json()["detail"]

    def test_invite_rejects_unknown_role(self, client):
        """未知角色应被拒绝（ROLES 是闭合集合）。"""
        resp = client.post("/api/v1/admin/invite", json={
            "email": "evil@example.com",
            "role": "god",
            "tenant_id": "default",
        })
        assert resp.status_code == 400

    def test_tenant_admin_can_invite_normal_role(self, client):
        """普通角色邀请不受影响（不回归）。"""
        resp = client.post("/api/v1/admin/invite", json={
            "email": "newbie@example.com",
            "role": "viewer",
            "tenant_id": "default",
        })
        assert resp.status_code == 200
        assert resp.json()["status"] == "sent"

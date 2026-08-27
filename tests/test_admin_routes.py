"""管理 API 测试 —— 配置管理 + 用户管理 + 数据库 URL 拼接。"""

import json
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
def sa_token():
    """创建 super_admin 用户并签发 token。"""
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-admin-tests"
    from octoever.auth.user_store import UserStore
    UserStore().create("sa", "SaAdmin@123", "default", role="super_admin")
    from octoever.auth.jwt_handler import create_token
    return create_token("sa", "default", "super_admin")


@pytest.fixture
def sa_client(sa_token):
    """创建带 super_admin token 的 TestClient。"""
    return TestClient(app, headers={"Authorization": f"Bearer {sa_token}"})


@pytest.fixture
def tmp_data_dir():
    """临时数据目录 + 临时 .env（隔离配置测试，绝不写真实仓库 .env）。
    快照-恢复 settings 全量内存态：既把 _env_file_override 重定向到临时文件（写 .env 不落真实仓库），
    又把热生效测试改过的 database_url / sql_gen_model 等还原，避免污染后续用例（schema_retriever 连错库）。"""
    import octoever.config as _config
    settings = _config.settings
    snapshot = dict(settings.__dict__)
    tmpdir = tempfile.mkdtemp()
    data_dir = Path(tmpdir) / "data" / "default"
    data_dir.mkdir(parents=True, exist_ok=True)
    # 此前 _project_root_override 是死代码，config.project_root 不读它，
    # 导致 PUT /admin/config 直接改写真实仓库 .env，把 gpt-4o-mini / 假 Key 写进去 → 服务重启后模型配置"失效"
    (Path(tmpdir) / ".env").write_text("JWT_SECRET=test-secret-for-admin-tests\n")
    settings._env_file_override = Path(tmpdir) / ".env"
    yield tmpdir
    settings.__dict__.clear()
    settings.__dict__.update(snapshot)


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


class TestTestDbInstanceLevel:
    """/test-db：空库名（实例级数据源）表单测试应切到列库模式，返回 databases 字段。"""

    def _fake_engine_factory(self, rows, calls):
        class FakeResult:
            def __init__(self, rows):
                self._rows = rows

            def fetchmany(self, n):
                return self._rows

        class FakeConn:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql):
                calls["sql"] = str(sql)
                return FakeResult(rows)

        class FakeEngine:
            def connect(self):
                return FakeConn()

        return FakeEngine

    def test_mysql_empty_db_name_lists_databases(self, monkeypatch, sa_client):
        """空库名 MySQL 表单测试 → list_mode=databases，返回 databases 而非 tables（超管专属路径）。"""
        calls = {}
        monkeypatch.setattr("sqlalchemy.create_engine",
                            lambda *a, **k: self._fake_engine_factory([("anti_fraud_case",), ("crawler",)], calls)())
        resp = sa_client.post("/api/v1/admin/test-db", json={"db": {
            "db_type": "mysql", "db_host": "127.0.0.1", "db_port": "3306",
            "db_user": "root", "db_pass": "x", "db_name": "",
        }})
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["list_mode"] == "databases"
        assert data["databases"] == ["anti_fraud_case", "crawler"]
        assert "tables" not in data
        assert "SHOW DATABASES" in calls["sql"].upper()

    def test_mysql_with_db_name_lists_tables(self, monkeypatch, sa_client):
        """带库名 MySQL 表单测试 → list_mode=tables，返回 tables（不回归）。"""
        calls = {}
        monkeypatch.setattr("sqlalchemy.create_engine",
                            lambda *a, **k: self._fake_engine_factory([("case_info",)], calls)())
        resp = sa_client.post("/api/v1/admin/test-db", json={"db": {
            "db_type": "mysql", "db_host": "127.0.0.1", "db_port": "3306",
            "db_user": "root", "db_pass": "x", "db_name": "anti_fraud_case",
        }})
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["list_mode"] == "tables"
        assert data["tables"] == ["case_info"]
        assert "databases" not in data
        assert "SHOW TABLES" in calls["sql"].upper()


class TestTenantAdminPrivilegeBoundary:
    """P0 越权防护回归：租户 admin 不能做超管专属操作。

    回归背景：此前租户 admin 可读全部租户审计、改全局 .env / jwt_secret / 数据库连接、
    经 /test-db 表单测试探测任意内网主机（SSRF）。修复后按 super_admin 收口。
    """

    def test_tenant_admin_cannot_test_arbitrary_db(self, client):
        """表单测任意 host/port 有 SSRF 风险，租户 admin 应被拒（403）。"""
        resp = client.post("/api/v1/admin/test-db", json={"db": {
            "db_type": "mysql", "db_host": "10.0.0.5", "db_port": "3306",
            "db_user": "root", "db_pass": "x", "db_name": "",
        }})
        assert resp.status_code == 403

    def test_tenant_admin_cannot_update_db_config(self, client):
        """租户 admin 不能改全局数据库连接（超管专属）。"""
        resp = client.put("/api/v1/admin/config", json={"db": {
            "db_type": "mysql", "db_host": "10.0.0.5", "db_port": "3306",
            "db_user": "root", "db_pass": "x", "db_name": "test",
        }})
        assert resp.status_code == 403

    def test_tenant_admin_cannot_update_sensitive_config(self, client):
        """租户 admin 明文改 openai_api_key 应被拒（全局密钥超管专属）。"""
        resp = client.put("/api/v1/admin/config", json={"openai_api_key": "sk-fake-123"})
        assert resp.status_code == 403

    def test_tenant_admin_can_update_normal_config(self, client, tmp_data_dir):
        """租户 admin 改非敏感字段不回归（仍可配置本空间通用项）。"""
        resp = client.put("/api/v1/admin/config", json={"sql_gen_model": "gpt-4o-mini"})
        assert resp.status_code == 200

    def test_super_admin_can_update_sensitive_config(self, sa_client, tmp_data_dir):
        """超管仍可改敏感字段（不回归超管能力）。"""
        resp = sa_client.put("/api/v1/admin/config", json={"openai_api_key": "sk-real-123"})
        assert resp.status_code == 200

    def test_tenant_admin_audit_only_own_tenant(self, client):
        """租户 admin 查审计只能看到本空间条目，读不到其他租户审计。"""
        from octoever.utils.audit_log import audit, set_tenant_context
        audit("alice", "test_auth", "DEFAULT 租户审计", "1.1.1.1")
        set_tenant_context("tenant-b")
        try:
            audit("bob", "test_auth", "TENANT_B 审计", "2.2.2.2")
        finally:
            set_tenant_context(None)
        resp = client.get("/api/v1/admin/audit")
        assert resp.status_code == 200
        details = [e["detail"] for e in resp.json()["entries"]]
        assert any("DEFAULT 租户审计" in d for d in details)
        assert not any("TENANT_B 审计" in d for d in details)

    def test_super_admin_sees_all_tenants_audit(self, sa_client):
        """超管可跨租户查审计（不回归超管能力）。"""
        from octoever.utils.audit_log import audit, set_tenant_context
        audit("alice", "test_auth", "DEFAULT 审计", "1.1.1.1")
        set_tenant_context("tenant-b")
        try:
            audit("bob", "test_auth", "TENANT_B 审计", "2.2.2.2")
        finally:
            set_tenant_context(None)
        resp = sa_client.get("/api/v1/admin/audit")
        assert resp.status_code == 200
        details = [e["detail"] for e in resp.json()["entries"]]
        assert any("DEFAULT 审计" in d for d in details)
        assert any("TENANT_B 审计" in d for d in details)


class TestConfigIsolationAndHotApply:
    """配置「保存不生效 / 连接失效」根因修复回归：
    - 测试写 .env 隔离（_env_file_override），杜绝污染真实仓库 .env
    - 保存热生效：settings 内存同步 + 引擎/连接池缓存失效，免重启
    - 测试连接脱敏密码兜底：db_pass=******** 时用存量密码，不再假失败
    """

    def test_config_write_isolated_to_override_env(self, sa_client, tmp_data_dir):
        """PUT /config 只写 override .env，真实仓库 .env 不被污染。"""
        import octoever.config as _config
        from octoever.admin.routes import _env_path

        env_path = _env_path()
        assert str(env_path).startswith(str(tmp_data_dir)), "配置应写到 override .env"
        assert env_path != _config.settings.project_root / ".env"

        resp = sa_client.put("/api/v1/admin/config", json={"sql_gen_model": "gpt-4o-test"})
        assert resp.status_code == 200
        assert "SQL_GEN_MODEL=gpt-4o-test" in env_path.read_text()

        real_env = _config.settings.project_root / ".env"
        if real_env.exists():
            assert "gpt-4o-test" not in real_env.read_text(), "真实 .env 不得被测试污染"

    def test_hot_apply_updates_memory_settings(self, sa_client, tmp_data_dir):
        """保存后 sql_gen_model 立即反映到内存 settings（免重启）。"""
        import octoever.config as _config
        resp = sa_client.put("/api/v1/admin/config", json={"sql_gen_model": "gpt-4o-hot"})
        assert resp.status_code == 200
        assert resp.json().get("hot_reloaded") is True
        assert _config.settings.sql_gen_model == "gpt-4o-hot"

    def test_hot_apply_db_url_updates_settings_and_clears_caches(self, sa_client, tmp_data_dir):
        """数据库连接保存后：settings.database_url 立即更新 + 主引擎缓存清空 + 连接池失效。"""
        import octoever.config as _config
        from octoever.api import deps as _deps
        from octoever.db import tenant_connector as _tc

        # 先造一个已缓存的引擎，验证保存后被清掉
        _deps._engine.clear()
        _deps._engine["default\0\0"] = object()
        assert len(_deps._engine) == 1

        resp = sa_client.put("/api/v1/admin/config", json={"db": {
            "db_type": "mysql", "db_host": "10.9.8.7", "db_port": "3306",
            "db_user": "root", "db_pass": "realpass123", "db_name": "hot_db",
        }})
        assert resp.status_code == 200
        assert "mysql+pymysql://root:realpass123@10.9.8.7:3306/hot_db" == _config.settings.database_url
        assert _deps._engine == {}, "引擎缓存应被清空，下次查询按新模型/Key/库重建"
        assert resp.json().get("needs_restart") is None, "数据库连接已热生效，不应再标记需重启"

    def test_hot_apply_db_url_keeps_old_password_when_masked(self, sa_client, tmp_data_dir):
        """数据库保存时 db_pass 回传脱敏 → 保留存量密码（不把 ****** 写进连接串）。"""
        import octoever.config as _config
        resp = sa_client.put("/api/v1/admin/config", json={"db": {
            "db_type": "mysql", "db_host": "10.9.8.7", "db_port": "3306",
            "db_user": "root", "db_pass": "********", "db_name": "hot_db",
        }})
        assert resp.status_code == 200
        assert "********" not in _config.settings.database_url
        assert "root:********" not in _config.settings.database_url

    def test_test_db_masked_password_uses_env_password(self, monkeypatch, sa_client, tmp_data_dir):
        """/test-db 表单测试：db_pass 回传脱敏值时用存量密码拼连接串，不再必失败。"""
        from octoever.config import settings
        # 存量连接串里的真实密码
        settings.database_url = "mysql+pymysql://root:real-env-pass@127.0.0.1:3306/anti_fraud_case"
        captured = {}

        class FakeResult:
            def fetchmany(self, n):
                return [("case_info",)]

        class FakeConn:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql):
                return FakeResult()

        class FakeEngine:
            def connect(self):
                return FakeConn()

        monkeypatch.setattr("sqlalchemy.create_engine",
                            lambda url, **k: captured.update(url=url) or FakeEngine())
        resp = sa_client.post("/api/v1/admin/test-db", json={"db": {
            "db_type": "mysql", "db_host": "127.0.0.1", "db_port": "3306",
            "db_user": "root", "db_pass": "********", "db_name": "anti_fraud_case",
        }})
        assert resp.status_code == 200
        assert resp.json()["ok"] is True
        assert "real-env-pass" in captured["url"], "脱敏密码应回退到存量密码"
        assert "********" not in captured["url"]


class TestModelPoolConfig:
    """多 LLM 模型池配置：GET 打码 / PUT 持久化 + 热生效 + 引号回归 / 超管专属。"""

    def test_get_config_returns_masked_pool_list(self, sa_client, tmp_data_dir):
        """GET /config 返回 llm_models 数组，api_key 打码、保留 key。"""
        import octoever.config as _config
        _config.settings.llm_models = json.dumps([
            {"key": "k1", "name": "A", "provider": "openai", "model": "gpt-4o",
             "api_key": "sk-secret", "enabled": True, "priority": 1}
        ])
        resp = sa_client.get("/api/v1/admin/config")
        assert resp.status_code == 200
        pool = resp.json()["config"]["llm_models"]
        assert isinstance(pool, list)
        assert pool[0]["key"] == "k1"
        assert pool[0]["api_key"] == "***"
        assert pool[0]["model"] == "gpt-4o"

    def test_put_persists_hot_applies_and_roundtrips_env(self, sa_client, tmp_data_dir):
        """PUT 模型池：内存热生效 + override .env 行可被 python-dotenv 解析（引号回归）。"""
        import octoever.config as _config
        from dotenv import dotenv_values
        from octoever.admin.routes import _env_path

        resp = sa_client.put("/api/v1/admin/config", json={"llm_models": [
            {"key": "", "name": "DeepSeek", "provider": "openai", "model": "deepseek-v4-flash",
             "base_url": "https://api.deepseek.com", "api_key": "sk-new-123", "enabled": True, "priority": 0},
            {"key": "", "name": "GPT", "provider": "openai", "model": "gpt-4o",
             "api_key": "sk-new-456", "enabled": True, "priority": 1},
        ]})
        assert resp.status_code == 200
        # 内存热生效：settings.llm_models 是合法 JSON
        parsed = json.loads(_config.settings.llm_models)
        assert len(parsed) == 2
        assert parsed[0]["api_key"] == "sk-new-123"
        assert parsed[0]["key"], "新条目应自动补 key"
        assert parsed[1]["key"] != parsed[0]["key"], "key 应全局唯一"
        # .env 行可被 python-dotenv 解析 + json.loads 成功（此前双引号包裹会写坏 JSON）
        vals = dotenv_values(_env_path())
        assert "LLM_MODELS" in vals
        assert json.loads(vals["LLM_MODELS"]) == parsed

    def test_put_masked_key_matches_existing_by_key(self, sa_client, tmp_data_dir):
        """api_key 回传 *** 时按 key 匹配存量条目回填（编辑不改 Key 不丢密钥）。"""
        import octoever.config as _config
        _config.settings.llm_models = json.dumps([
            {"key": "k-exist", "provider": "openai", "model": "gpt-4o", "api_key": "real-secret"}
        ])
        resp = sa_client.put("/api/v1/admin/config", json={"llm_models": [
            {"key": "k-exist", "provider": "openai", "model": "gpt-4o", "api_key": "***"}
        ]})
        assert resp.status_code == 200
        parsed = json.loads(_config.settings.llm_models)
        assert parsed[0]["api_key"] == "real-secret"

    def test_put_masked_key_without_match_400(self, sa_client, tmp_data_dir):
        """masked api_key 无匹配存量条目 → 400（防把 *** 当密钥写进去）。"""
        import octoever.config as _config
        _config.settings.llm_models = json.dumps([
            {"key": "k-exist", "provider": "openai", "model": "gpt-4o", "api_key": "real-secret"}
        ])
        resp = sa_client.put("/api/v1/admin/config", json={"llm_models": [
            {"key": "k-other", "provider": "openai", "model": "gpt-4o", "api_key": "***"}
        ]})
        assert resp.status_code == 400

    def test_put_invalid_provider_400(self, sa_client, tmp_data_dir):
        resp = sa_client.put("/api/v1/admin/config", json={"llm_models": [
            {"provider": "google", "model": "gemini"}
        ]})
        assert resp.status_code == 400

    def test_put_missing_model_400(self, sa_client, tmp_data_dir):
        resp = sa_client.put("/api/v1/admin/config", json={"llm_models": [
            {"provider": "openai", "model": ""}
        ]})
        assert resp.status_code == 400

    def test_non_sa_real_key_403(self, client, tmp_data_dir):
        """租户 admin 传真实 api_key → 403（模型池含全局密钥，超管专属）。"""
        resp = client.put("/api/v1/admin/config", json={"llm_models": [
            {"provider": "openai", "model": "gpt-4o", "api_key": "sk-real"}
        ]})
        assert resp.status_code == 403

    def test_non_sa_masked_key_silently_skipped(self, client, tmp_data_dir):
        """租户 admin 全 masked → 静默跳过，存量池不被清空。"""
        import octoever.config as _config
        _config.settings.llm_models = json.dumps([
            {"key": "k1", "provider": "openai", "model": "gpt-4o", "api_key": "secret"}
        ])
        # 只传 masked 池（且带一个非敏感字段保证有内容可保存）→ 池不被清空、不被 403
        resp = client.put("/api/v1/admin/config", json={
            "llm_models": [{"key": "k1", "provider": "openai", "model": "gpt-4o", "api_key": "***"}],
            "sql_gen_model": "gpt-4o-mini",
        })
        assert resp.status_code == 200
        assert json.loads(_config.settings.llm_models)[0]["api_key"] == "secret"

    def test_put_clears_engine_cache(self, sa_client, tmp_data_dir):
        """PUT 模型池 → 主生成引擎缓存清空（下次按新池重建）。"""
        from octoever.api import deps as _deps
        _deps._engine.clear()
        _deps._engine["default\0\0"] = object()
        resp = sa_client.put("/api/v1/admin/config", json={"llm_models": [
            {"provider": "openai", "model": "gpt-4o", "api_key": "sk-x", "enabled": True, "priority": 0}
        ]})
        assert resp.status_code == 200
        assert _deps._engine == {}, "模型池变更应清空引擎缓存"

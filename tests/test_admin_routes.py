"""管理 API 测试 —— 配置管理 + 用户管理 + 数据库 URL 拼接。"""

import hashlib
import io
import json
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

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
    def test_get_config(self, sa_client, tmp_data_dir):
        """GET /api/v1/admin/config 返回配置字典（超管专属）。"""
        response = sa_client.get("/api/v1/admin/config")
        assert response.status_code == 200
        data = response.json()
        assert "config" in data
        # 敏感字段应该打码
        config = data["config"]
        if config.get("openai_api_key"):
            assert "***" in config["openai_api_key"] or config["openai_api_key"] == ""

    def test_tenant_admin_cannot_read_config(self, client):
        """租户 admin 读全局配置应被拒（B4：全局配置整表收为超管控制台）。"""
        response = client.get("/api/v1/admin/config")
        assert response.status_code == 403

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
    B4：全局配置控制台（GET/PUT /config、/test-llm）整表收为超管专属——租户 admin 改任何
    全局字段（含 sql_gen_model 等非密钥项）都会跨租户热生效，一律 403。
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

    def test_tenant_admin_cannot_update_normal_config(self, client):
        """租户 admin 改任意全局字段（含非密钥的 sql_gen_model）应 403 —— B4：全局 .env 配置整表收为超管专属。"""
        resp = client.put("/api/v1/admin/config", json={"sql_gen_model": "gpt-4o-mini"})
        assert resp.status_code == 403

    def test_super_admin_cannot_write_moved_secret_via_legacy(self, sa_client, tmp_data_dir):
        """V4b：`openai_api_key` 等已迁到「平台配置」（加密落库、不可回显）。

        旧端点写的是明文 `.env`，而 compose 不挂载 `/app/.env` ⇒ `up -d` 即丢。
        ⛔ 不能假装保存成功：只剩迁移字段时回 400。
        """
        resp = sa_client.put("/api/v1/admin/config", json={"openai_api_key": "sk-real-123"})
        assert resp.status_code == 400
        assert "No valid config fields" in resp.text

    def test_tenant_admin_cannot_test_llm(self, client):
        """租户 admin 调 /test-llm（默认与模型池 entry 两种形态）→ 403（测全局凭据+回写池皆超管专属）。"""
        resp = client.post("/api/v1/admin/test-llm", json={"openai_api_key": "sk-fake", "sql_gen_model": "gpt-4o"})
        assert resp.status_code == 403
        resp = client.post("/api/v1/admin/test-llm", json={"entry": {
            "key": "k1", "provider": "openai", "model": "gpt-4o", "api_key": "sk-fake",
        }})
        assert resp.status_code == 403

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

    @pytest.fixture(autouse=True)
    def _env_fallback(self, monkeypatch):
        """默认走「缺根钥 ⇒ 写 .env」的回落路径（与出厂一致）。

        ⚠️ 别依赖开发机 `.env`：装了 `PLATFORM_SECRET_KEY` 的机器上池会改走加密库，
        本组「.env 里有 LLM_MODELS」的断言会整组换含义（而测试仍可能全绿）。
        """
        import octoever.config as _config

        monkeypatch.setattr(_config.settings, "platform_secret_key", "")

    def test_根钥在时池密文进库且不再写env(self, sa_client, tmp_data_dir, monkeypatch):
        """V4f：有根钥 ⇒ 池加密进 `platform_settings`，`.env` 里**一份都不留**。"""
        import octoever.config as _config
        from dotenv import dotenv_values

        from octoever.admin.routes import _env_path
        from octoever.utils.settings_store import delete_override, get_override

        monkeypatch.setattr(_config.settings, "platform_secret_key",
                            "test-pool-root-key-0123456789")
        # 池换值必须走写后钩子（七个缓存）：⛔ 别只靠 `setattr` 就算生效
        called: list[list[str]] = []
        from octoever.utils import settings_overrides as _so
        monkeypatch.setattr(_so, "run_hooks",
                            lambda names: called.append(list(names)) or [])
        try:
            resp = sa_client.put("/api/v1/admin/config", json={"llm_models": [
                {"key": "k1", "provider": "openai", "model": "gpt-4o",
                 "api_key": "sk-pool"}]})
            assert resp.status_code == 200, resp.text
            stored = get_override("llm_models")
            assert stored is not None and stored.startswith("enc:"), "有根钥时池必须密文落库"
            assert "sk-pool" not in stored, "密文里不得出现明文密钥"
            assert "LLM_MODELS" not in dotenv_values(_env_path()), \
                "有根钥时再写 .env 等于留了一份明文池"
            assert json.loads(_config.settings.llm_models)[0]["api_key"] == "sk-pool"
            assert "llm_models" in resp.json()["updated"]
            assert "元库" in resp.json()["note"], "回执必须说清池落在哪"
            assert called == [["llm_models"]], "池落库后必须触发写后钩子（丢客户端缓存）"
        finally:
            delete_override("llm_models")

    def test_缺根钥时回执说明池写进env(self, sa_client, tmp_data_dir):
        """回落路径同样要报落点：⛔ 别让两种存储共用一句含糊的「已保存」。"""
        resp = sa_client.put("/api/v1/admin/config", json={"llm_models": [
            {"key": "k1", "provider": "openai", "model": "gpt-4o", "api_key": "sk"}]})
        assert resp.status_code == 200, resp.text
        assert ".env" in resp.json()["note"]
        assert "元库" not in resp.json()["note"]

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

    def test_pool_tags_roundtrip(self, sa_client, tmp_data_dir):
        """tags 端到端往返：GET 下发 → PUT 规范化持久化（数组/逗号字符串/去重）。"""
        import octoever.config as _config
        _config.settings.llm_models = json.dumps([
            {"key": "k1", "provider": "openai", "model": "gpt-4o", "api_key": "sk",
             "tags": ["light"]}
        ])
        pool = sa_client.get("/api/v1/admin/config").json()["config"]["llm_models"]
        assert pool[0]["tags"] == ["light"]
        # PUT：逗号字符串 + 重复/大写 应被规范化去重
        resp = sa_client.put("/api/v1/admin/config", json={"llm_models": [
            {"key": "k1", "provider": "openai", "model": "gpt-4o", "api_key": "***",
             "tags": "light,Light, fast "},
        ]})
        assert resp.status_code == 200
        parsed = json.loads(_config.settings.llm_models)
        assert parsed[0]["tags"] == ["light", "fast"]
        # GET 再下发一致
        pool2 = sa_client.get("/api/v1/admin/config").json()["config"]["llm_models"]
        assert pool2[0]["tags"] == ["light", "fast"]

    def test_as_main_roundtrip(self, sa_client, tmp_data_dir):
        """as_main（主模型开关）端到端往返：GET 下发 → PUT 持久化（缺省默认 True）。"""
        import octoever.config as _config
        _config.settings.llm_models = json.dumps([
            {"key": "k1", "provider": "openai", "model": "gpt-4o", "api_key": "sk",
             "as_main": False}
        ])
        pool = sa_client.get("/api/v1/admin/config").json()["config"]["llm_models"]
        assert pool[0]["as_main"] is False
        # PUT：不传 as_main → 默认 True 保留主链路语义
        resp = sa_client.put("/api/v1/admin/config", json={"llm_models": [
            {"key": "k1", "provider": "openai", "model": "gpt-4o", "api_key": "***"},
        ]})
        assert resp.status_code == 200
        parsed = json.loads(_config.settings.llm_models)
        assert parsed[0]["as_main"] is True
        # PUT：显式 False → 持久化
        resp = sa_client.put("/api/v1/admin/config", json={"llm_models": [
            {"key": "k1", "provider": "openai", "model": "gpt-4o", "api_key": "***",
             "as_main": False},
        ]})
        assert resp.status_code == 200
        assert json.loads(_config.settings.llm_models)[0]["as_main"] is False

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

    def test_non_sa_cannot_touch_pool_at_all(self, client):
        """租户 admin 带模型池（含全 masked）更新 → 403：全局配置整表超管专属，不再有「静默跳过」旁路。"""
        import octoever.config as _config
        _config.settings.llm_models = json.dumps([
            {"key": "k1", "provider": "openai", "model": "gpt-4o", "api_key": "secret"}
        ])
        resp = client.put("/api/v1/admin/config", json={
            "llm_models": [{"key": "k1", "provider": "openai", "model": "gpt-4o", "api_key": "***"}],
            "sql_gen_model": "gpt-4o-mini",
        })
        assert resp.status_code == 403
        assert json.loads(_config.settings.llm_models)[0]["api_key"] == "secret", "被拒后存量池不得被改动"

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


class TestSyncExtractionModels:
    """智能提取模型 → 模型池同步：全部模式映射、key 去重不重复追加、手动条目保留、超管专属。"""

    def _seed(self, *modes):
        """向 default 租户的提取模型 store 播种指定 mode 的模型。

        直接注入 store 内存缓存（get_extraction_store 是租户单例，list_models 走 _loaded 缓存）——
        避免走 DB create_model（其 created_at/updated_at 为字符串，SQLite DateTime 列拒绝写入，
        是既有测试基础设施缺口，与同步逻辑无关）。
        """
        from octoever.extraction.store import ModelConfig, get_extraction_store
        store = get_extraction_store("default")
        models = []
        for i, mode in enumerate(modes):
            if mode == "poweragent":
                models.append(ModelConfig(
                    id=f"pa{i}", name="PA模型", mode="poweragent", base_url="https://pa.example",
                    access_key="AK-1", secret_key="SK-1", agent_id="ag-1", model_name=""))
            elif mode == "dify":
                models.append(ModelConfig(
                    id=f"df{i}", name="Dify模型", mode="dify", base_url="https://dify.example",
                    authorization="Bearer x", dify_inputs='{"q":"{{content}}"}', model_name=""))
            else:
                models.append(ModelConfig(
                    id=f"op{i}", name="OpenAI模型", mode="public", base_url="https://api.openai.com/v1",
                    api_key="sk-openai", model_name="gpt-4o"))
        store._models = {m.id: m for m in models}
        store._loaded = True
        return store

    def _reset(self):
        """清空提取 store 单例缓存 + 池配置，保证用例间独立（store 单例跨测试存活）。"""
        import octoever.config as _config
        from octoever.extraction import store as _estore
        _estore._stores.clear()
        _config.settings.llm_models = ""

    def test_sync_appends_and_maps_all_modes(self, sa_client, tmp_data_dir):
        """三种模式全映射进池：poweragent 定制字段原样、public 走 openai。"""
        import octoever.config as _config
        self._reset()
        self._seed("poweragent", "public")
        resp = sa_client.post("/api/v1/admin/sync-extraction-models")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["added"] == 2
        parsed = json.loads(_config.settings.llm_models)
        assert len(parsed) == 2
        by_provider = {p["provider"]: p for p in parsed}
        pa = by_provider["poweragent"]
        assert pa["access_key"] == "AK-1"
        assert pa["secret_key"] == "SK-1"
        assert pa["agent_id"] == "ag-1"
        assert pa["model"] == "PA模型"  # 空 model_name → name 兜底
        assert by_provider["openai"]["api_key"] == "sk-openai"
        assert by_provider["openai"]["model"] == "gpt-4o"
        assert all(p["key"].startswith("ext-") for p in parsed)

    def test_sync_dify_carries_custom_fields(self, sa_client, tmp_data_dir):
        import octoever.config as _config
        self._reset()
        self._seed("dify")
        resp = sa_client.post("/api/v1/admin/sync-extraction-models")
        assert resp.status_code == 200
        parsed = json.loads(_config.settings.llm_models)
        assert len(parsed) == 1
        assert parsed[0]["provider"] == "dify"
        assert parsed[0]["authorization"] == "Bearer x"
        assert parsed[0]["dify_inputs"] == '{"q":"{{content}}"}'

    def test_sync_twice_no_duplicates(self, sa_client, tmp_data_dir):
        """重复同步按 key=ext-{id} 刷新，不无限堆重复。"""
        import octoever.config as _config
        self._reset()
        self._seed("public")
        sa_client.post("/api/v1/admin/sync-extraction-models")
        resp = sa_client.post("/api/v1/admin/sync-extraction-models")
        assert resp.json()["added"] == 0
        parsed = json.loads(_config.settings.llm_models)
        assert len(parsed) == 1

    def test_sync_preserves_manual_entries(self, sa_client, tmp_data_dir):
        """手动添加的池条目在同步后原样保留（只追加不覆盖）。"""
        import octoever.config as _config
        self._reset()
        _config.settings.llm_models = json.dumps([
            {"key": "manual-1", "name": "手动模型", "provider": "openai", "model": "gpt-4o",
             "api_key": "sk-manual", "priority": 0}
        ])
        self._seed("public")
        resp = sa_client.post("/api/v1/admin/sync-extraction-models")
        assert resp.status_code == 200
        parsed = json.loads(_config.settings.llm_models)
        assert len(parsed) == 2
        manual = [p for p in parsed if p["key"] == "manual-1"][0]
        assert manual["api_key"] == "sk-manual"
        assert manual["model"] == "gpt-4o"

    def test_sync_empty_extraction_noop(self, sa_client, tmp_data_dir):
        import octoever.config as _config
        self._reset()
        resp = sa_client.post("/api/v1/admin/sync-extraction-models")
        assert resp.status_code == 200
        assert resp.json()["added"] == 0
        assert json.loads(_config.settings.llm_models or "[]") == []

    def test_sync_requires_super_admin(self, client, tmp_data_dir):
        """租户 admin 调同步端点 → 403（模型池是全局超管配置）。"""
        resp = client.post("/api/v1/admin/sync-extraction-models")
        assert resp.status_code == 403


class TestPoolTestStatusPersist:
    """测试结果持久化：连通性测试写回模型池（.env + 内存），_normalize_pool 保存不丢。"""

    def _seed_pool(self):
        """在 settings.llm_models 播种一条 poweragent 池条目（含专属密钥字段）。"""
        import octoever.config as _config
        _config.settings.llm_models = json.dumps([
            {"key": "k1", "name": "PA", "provider": "poweragent", "model": "PA",
             "base_url": "https://pa.example", "access_key": "AK-1", "secret_key": "SK-1",
             "agent_id": "ag-1", "priority": 0}
        ])
        return _config

    def test_persist_pool_test_result_updates_pool(self, tmp_data_dir):
        """直接调用持久化辅助：.env + 内存里的 llm_models 都带上测试结果。"""
        from octoever.admin.routes import _persist_pool_test_result
        _config = self._seed_pool()
        at = _persist_pool_test_result("k1", True, "OK hi")
        assert at  # 返回时间戳
        parsed = json.loads(_config.settings.llm_models)
        assert len(parsed) == 1
        assert parsed[0]["last_test_ok"] is True
        assert parsed[0]["last_test_msg"] == "OK hi"
        assert parsed[0]["last_test_at"] == at
        # 密钥不受影响（未打码往返）
        assert parsed[0]["access_key"] == "AK-1"

    def test_persist_pool_test_result_unknown_key_noop(self, tmp_data_dir):
        """key 不存在 → 不改动池配置。"""
        from octoever.admin.routes import _persist_pool_test_result
        _config = self._seed_pool()
        _persist_pool_test_result("nope", False, "x")
        parsed = json.loads(_config.settings.llm_models)
        assert parsed[0].get("last_test_ok") is None

    def test_normalize_pool_preserves_last_test_fields(self, tmp_data_dir):
        """保存配置时白名单保留 last_test_*，状态不再被保存动作丢弃。"""
        import octoever.config as _config
        from octoever.admin.routes import _normalize_pool
        self._seed_pool()
        out = json.loads(_normalize_pool([
            {"key": "k1", "name": "PA", "provider": "poweragent", "model": "PA",
             "base_url": "https://pa.example", "access_key": "***", "secret_key": "***",
             "agent_id": "ag-1", "last_test_ok": False, "last_test_msg": "boom",
             "last_test_at": "2026-08-28T10:00:00"}
        ]))
        assert out[0]["last_test_ok"] is False
        assert out[0]["last_test_msg"] == "boom"
        assert out[0]["last_test_at"] == "2026-08-28T10:00:00"
        # 密钥回填不受影响
        assert out[0]["access_key"] == "AK-1"

    def _post_test_llm(self, sa_client, tmp_data_dir, monkeypatch, entry, fake_result):
        """POST /test-llm 带 entry；monkeypatch 定制 provider 免真实网络。"""
        import octoever.admin.routes as _routes

        async def fake_custom_provider(e, provider, model):
            if isinstance(fake_result, Exception):
                raise fake_result
            return dict(fake_result)

        monkeypatch.setattr(_routes, "_test_custom_provider", fake_custom_provider)
        resp = sa_client.post("/api/v1/admin/test-llm", json={"entry": entry})
        assert resp.status_code == 200
        return resp.json()

    def test_llm_connection_persists_on_success(self, sa_client, tmp_data_dir, monkeypatch):
        _config = self._seed_pool()
        entry = {"key": "k1", "provider": "poweragent", "model": "PA", "base_url": "https://pa.example",
                 "access_key": "AK-1", "secret_key": "SK-1", "agent_id": "ag-1"}
        d = self._post_test_llm(sa_client, tmp_data_dir, monkeypatch, entry,
                                {"ok": True, "response": "OK", "model": "PA"})
        assert d["ok"] is True
        assert d["msg"] == "OK"
        assert d["at"]
        parsed = json.loads(_config.settings.llm_models)
        assert parsed[0]["last_test_ok"] is True
        assert parsed[0]["last_test_msg"] == "OK"

    def test_llm_connection_persists_on_failure(self, sa_client, tmp_data_dir, monkeypatch):
        _config = self._seed_pool()
        entry = {"key": "k1", "provider": "poweragent", "model": "PA", "base_url": "https://pa.example",
                 "access_key": "AK-1", "secret_key": "SK-1", "agent_id": "ag-1"}
        d = self._post_test_llm(sa_client, tmp_data_dir, monkeypatch, entry,
                                RuntimeError("conn refused"))
        assert d["ok"] is False
        assert "conn refused" in d["error"]
        parsed = json.loads(_config.settings.llm_models)
        assert parsed[0]["last_test_ok"] is False   # 失败也持久化，供轮询沉底
        assert "conn refused" in parsed[0]["last_test_msg"]

    def test_single_quote_in_msg_survives_env_roundtrip(self, tmp_data_dir):
        """last_test_msg 含裸单引号（如 {'task_id': '...'}）→ .env 行仍可被 python-dotenv 解析，值不丢。

        回归：此前 _write_env_file 单引号包裹不转义值内裸引号，dotenv 提前闭合 → LLM_MODELS 解析失败 →
        模型池静默消失（启动时全空）。修复为转义 `'` → `\\u0027`（JSON 合法转义，json.loads 时还原）。
        """
        from dotenv import dotenv_values
        from octoever.admin.routes import _env_path, _persist_pool_test_result
        _config = self._seed_pool()
        msg = "Error: {'type': 'forbidden', 'message': 'Request not allowed'}"
        _persist_pool_test_result("k1", False, msg)
        # .env 行可被 python-dotenv 解析（此前在此抛 could not parse → LLM_MODELS 缺失）
        vals = dotenv_values(_env_path())
        assert "LLM_MODELS" in vals, "单引号未转义导致 dotenv 无法解析 LLM_MODELS"
        parsed = json.loads(vals["LLM_MODELS"])
        assert parsed[0]["last_test_msg"] == msg
        assert parsed[0]["last_test_ok"] is False
        # 内存态同样还原
        mem = json.loads(_config.settings.llm_models)
        assert mem[0]["last_test_msg"] == msg


# ── B2 生产就绪度端点（GET /api/v1/admin/readiness，超管控制台横幅数据源）──

def _ok_channel_store(tenant_id):
    """任何空间都返回一个「已启用且可用」的企微渠道 → alert_channels 缺口消解。"""
    from types import SimpleNamespace
    ch = SimpleNamespace(type="wecom", enabled=True, config={"webhook_url": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=x"})

    class _Store:
        def list_channels(self):
            return [ch]
    return _Store()


def test_readiness_rejects_non_super(client):
    """admin（非超管）访问 /readiness → 403，缺口信息不向非超管泄露。"""
    resp = client.get("/api/v1/admin/readiness")
    assert resp.status_code == 403


def test_readiness_super_returns_clean(sa_client, monkeypatch):
    """超管 + 全绿 → 200，{ready:true, items:[]}。

    ⚠️ 2026-10-21 起「绿」多一个条件：**最近演练过**（P0-3）。`_drill_overdue` 读的是
    备份目录里的 `.last_drill` 标记 —— 本用例不依赖仓库里有没有那个文件（谁跑一次演练
    就会变），直接把它钉成 False。
    """
    from octoever.admin import readiness
    monkeypatch.setattr(readiness.settings, "backup_enabled", True)
    monkeypatch.setattr(readiness, "_drill_overdue", lambda: False)
    monkeypatch.setattr(readiness, "_alertmanager_path",
                        lambda: Path("/nonexistent-deploy-dir/alertmanager.yml"))
    monkeypatch.setattr(readiness, "get_alert_store", _ok_channel_store)
    resp = sa_client.get("/api/v1/admin/readiness")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ready"] is True
    assert data["items"] == []


def test_readiness_surfaces_backup_gap_over_http(sa_client, monkeypatch):
    """超管 + 备份未开 → 200 且 backup 缺口在线暴露（顺序在前）。"""
    from octoever.admin import readiness
    monkeypatch.setattr(readiness.settings, "backup_enabled", False)
    monkeypatch.setattr(readiness, "_alertmanager_path",
                        lambda: Path("/nonexistent-deploy-dir/alertmanager.yml"))
    monkeypatch.setattr(readiness, "get_alert_store", _ok_channel_store)
    resp = sa_client.get("/api/v1/admin/readiness")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ready"] is False
    assert data["total"] >= 1
    assert data["items"][0]["key"] == "backup"


# ═══════════════════════════════════════════════════════════
#  备份 / 恢复收门（2026-09-26：`_require_admin` → `_require_super_admin`）
#
#  这两个 handler 整份读写的是**写死的** `data/default`（平台空间，不是「当前租户」的
#  目录），restore 收尾还会清掉**全部租户**的 LRU 缓存 ⇒ 门必须只到超管。
#  收门前：任何空间的 admin 都能下载 / 覆盖 default 的全量 JSON 状态。
# ═══════════════════════════════════════════════════════════


@pytest.fixture
def tmp_project_root(tmp_path, monkeypatch):
    """把两个 handler 眼里的 `project_root` 换到临时目录。

    🔴 **不是讲究，是安全**：`settings.project_root` 是**只读 property**（由 `__file__` 推，
    见 config.py:572-574）⇒ 换不掉实例属性；而这两个 handler 里 `settings` **只**用于
    `project_root`。不换的话，本组用例在做变异验证（把闸门降回 `_require_admin`）时
    会**真的写进仓库的 `data/default`** —— 那正是收门前的行为。
    """
    from octoever.admin import routes as admin_routes
    monkeypatch.setattr(admin_routes, "settings", SimpleNamespace(project_root=tmp_path))
    (tmp_path / "data" / "default").mkdir(parents=True, exist_ok=True)
    return tmp_path


def _tree(root: Path) -> dict:
    """整树快照 `{相对路径: sha256}` —— 判「有没有被写过」用整树，不抽查字段。"""
    return {str(f.relative_to(root)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(root.rglob("*")) if f.is_file()}


def _zip_of(entries: dict) -> bytes:
    """`{文件名: 文本}` ⇒ zip 字节（文本按 utf-8 编，别在字面量里写非 ASCII 的 bytes）。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, body in entries.items():
            zf.writestr(name, body.encode("utf-8"))
    return buf.getvalue()


def test_tenant_admin_cannot_download_backup(client, tmp_project_root):
    """租户 admin 下载 default 空间的备份 ⇒ 403，且响应体**不是一个 ZIP**。

    ⚠️ 光断 403 不够：`backupAll` 收门前是「拿 `r.blob()` 直接下载」—— 403 的错误 JSON
    会被存成 `nl2sql_backup_*.zip`。所以这里同时钉住"没吐出 zip"。
    （2026-09-27 起前端那句「备份已下载」已去掉 ⇒ 真下了个坏包是**完全静默**的，
    前端侧靠 `tests/test_admin_backup_ui_gate.py` 的早返回断言兜着。）

    变异：把 `backup_data` 的 `_require_super_admin` 改回 `_require_admin` ⇒ 200 + zip ⇒ 红。
    """
    (tmp_project_root / "data" / "default" / "secret.json").write_text('{"k": 1}')

    r = client.get("/api/v1/admin/backup")

    assert r.status_code == 403, r.text
    assert not r.content.startswith(b"PK"), "403 里不该有 zip 字节"
    assert b"secret" not in r.content


def test_tenant_admin_cannot_restore(client, tmp_project_root):
    """租户 admin 覆盖 default 空间的**合法 zip** ⇒ 403，且磁盘上**一个字节都没动**。

    🔴 用整树 sha256 快照判定，不抽查字段：写侧有两个后果（新增文件 + 覆盖既有文件），
    只断言其中一个都会漏。

    变异：把 `restore_data` 的 `_require_super_admin` 改回 `_require_admin`
    ⇒ 200 且树被改写 ⇒ 红。（本用例跑在 `tmp_project_root` 下，变异不会碰真实仓库。）
    """
    data_dir = tmp_project_root / "data" / "default"
    (data_dir / "keep.json").write_text('{"k": "原始内容"}')
    before = _tree(data_dir)

    r = client.post("/api/v1/admin/restore",
                    files={"file": ("b.zip",
                                    _zip_of({"keep.json": '{"k": "被覆盖"}',
                                             "pwned.json": '{"smtp_pass": "attacker"}'}),
                                    "application/zip")})

    assert r.status_code == 403, r.text
    assert _tree(data_dir) == before, "403 却动了磁盘"
    assert not (data_dir / "pwned.json").exists()
    assert (data_dir / "keep.json").read_text() == '{"k": "原始内容"}'


def test_viewer_cannot_download_backup(client, tmp_project_root):
    """viewer ⇒ 403（新闸门的**地板**：旧门拦 admin 以下的，新门也得拦）。

    ⚠️ 借 `client` 夹具先把 `jwt_secret` 铺好（夹具副作用），否则 viewer 的 token 签出来验不过。

    变异：把闸门放宽成只 `_get_auth(request)` ⇒ viewer 也能下 ⇒ 红。
    """
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create("vwr", "Viewer@12345", "default", role="viewer")
    c = TestClient(app, headers={"Authorization": f"Bearer {create_token('vwr', 'default', 'viewer')}"})

    assert c.get("/api/v1/admin/backup").status_code == 403


def test_super_admin_backup_restore_round_trip(sa_client, tmp_project_root):
    """超管：GET 下下来的 zip 就是那份目录，POST 回去能把它复原（收门没把超管一起挡了）。

    顺带钉住一条**不变式**：restore 是"按包内条目覆盖"，**不是整树替换** —— 包外的文件
    原样留着（收门前就是这个语义，本批不动）。

    变异：把闸门写成 `_require_admin` 之外的更严形式（如只认某个用户名）⇒ 200 变 403 ⇒ 红。
    """
    data_dir = tmp_project_root / "data" / "default"
    (data_dir / "foo.json").write_text('{"k": 1}')

    r = sa_client.get("/api/v1/admin/backup")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert zf.namelist() == ["foo.json"]
        assert zf.read("foo.json") == b'{"k": 1}'

    (data_dir / "foo.json").write_text('{"k": 2}')      # 篡改
    (data_dir / "other.json").write_text('{"k": 9}')    # 包外文件

    r2 = sa_client.post("/api/v1/admin/restore",
                        files={"file": ("b.zip", r.content, "application/zip")})

    assert r2.status_code == 200, r2.text
    assert r2.json()["restored"] == ["foo.json"]
    assert (data_dir / "foo.json").read_text() == '{"k": 1}'
    assert (data_dir / "other.json").read_text() == '{"k": 9}', "restore 不该删包外文件"


def test_non_zip_upload_is_rejected_as_bad_request(sa_client, tmp_project_root):
    """非 ZIP ⇒ 400 人话（此前 `BadZipFile` 冒泡成 **500**："服务端坏了"，其实是调用方给错了）。

    变异：删掉 `except zipfile.BadZipFile ⇒ 400` ⇒ 500 ⇒ 红。
    """
    r = sa_client.post("/api/v1/admin/restore",
                       files={"file": ("x.zip", b"this is not a zip", "application/zip")})

    assert r.status_code == 400, r.text
    assert "ZIP" in r.json()["detail"]


# ═══════════════════════════════════════════════════════════
#  2026-09-26 补：restore 的三道**既有**闸门此前一条用例都没有
#  （「9/9 变异全红」证明不了它们 —— 变异集里一条都没碰过这几行）
# ═══════════════════════════════════════════════════════════


def test_restore_rejects_sibling_directory_escape(sa_client, tmp_project_root):
    """条目名 `sub/../../default_evil/x.json` **不许**写到 `data/default` 的隔壁。

    🔴 这是该闸门此前唯一的漏法：越界判定写成字符串前缀
    （`str(target).startswith(str(data_dir.resolve()))` —— 前缀**没有分隔符**）⇒
    `data/default_evil/x.json` 被判成"在 data/default 里"。
    ⚠️ 别以为上面那条点号规则已经管了 —— 被挡的是 **`..` 开头**的名字，中间带 `..`
    的照样进来。所以判据必须是**路径层级**（`is_relative_to`）。

    变异：`target.is_relative_to(root)` 换回 `str(target).startswith(str(root))`
    ⇒ `evil.json` 落到隔壁 `data/default_evil/` ⇒ 红。
    """
    data_dir = tmp_project_root / "data" / "default"

    r = sa_client.post("/api/v1/admin/restore",
                       files={"file": ("b.zip",
                                       _zip_of({"sub/../../default_evil/evil.json": '{"pwned": 1}',
                                                "sub/ok.json": '{"k": 2}'}),
                                       "application/zip")})

    assert r.status_code == 200, r.text
    assert r.json()["restored"] == ["sub/ok.json"], "越界条目不该出现在 restored 里"
    assert not (tmp_project_root / "data" / "default_evil").exists(), "写到 data/default 隔壁去了"
    assert (data_dir / "sub" / "ok.json").read_text() == '{"k": 2}', "正常嵌套路径被一起挡掉了"


def test_restore_tolerates_directory_entries(sa_client, tmp_project_root):
    """`zip -r` 造的包一律带 `dir/` 条目 ⇒ 跳过，否则会先落一个同名**文件**顶死后面。

    变异：去掉 `if name.endswith("/"): continue` ⇒ `sub/` 先落成**文件**，
    随后 `sub/ok.json` 的 `target.parent.mkdir(parents=True, exist_ok=True)`
    撞上它（`exist_ok` 只对目录生效）⇒ FileExistsError ⇒ **500 且已恢复一半** ⇒ 红。
    """
    data_dir = tmp_project_root / "data" / "default"

    r = sa_client.post("/api/v1/admin/restore",
                       files={"file": ("b.zip", _zip_of({"sub/": "", "sub/ok.json": '{"k": 2}'}),
                                       "application/zip")})

    assert r.status_code == 200, r.text
    assert (data_dir / "sub").is_dir(), "`sub` 必须还是目录，不是同名文件"
    assert (data_dir / "sub" / "ok.json").read_text() == '{"k": 2}'


def test_restore_skips_entry_that_resolves_to_a_directory(sa_client, tmp_project_root):
    """条目名解析到一个**已存在的目录**（`x/..` 解析回 data_dir 本身）⇒ 跳过，别 500。

    变异：去掉 `or target.is_dir()` ⇒ `write_bytes` 打在目录上 ⇒ IsADirectoryError ⇒ 红。
    """
    data_dir = tmp_project_root / "data" / "default"
    (data_dir / "keep.json").write_text('{"k": 1}')

    r = sa_client.post("/api/v1/admin/restore",
                       files={"file": ("b.zip", _zip_of({"x/..": '{"x": 1}', "ok.json": '{"k": 2}'}),
                                       "application/zip")})

    assert r.status_code == 200, r.text
    assert r.json()["restored"] == ["ok.json"]
    assert (data_dir / "keep.json").read_text() == '{"k": 1}'


# ═══════════════════════════════════════════════════════════
#  2026-09-26 二轮（用户拍板 A① / B①）：总量上限 + **两遍法**
#  🔴 这两条是一体的：只加上限**不加两遍法**，任何"在后面才发现的"失败都会留下
#     **半还原**的盘面，而用户拿到的是一句 400 —— 他会以为"报错了，什么都没变"。
# ═══════════════════════════════════════════════════════════

_CAP_100 = 100  # 小到一条用例就能撞穿，不必真造 200MB


def test_restore_cap_constant_is_200mb():
    """钉住上限的**数值**：用户 2026-09-26 明确拍了 200MB，别被人顺手改成别的数。

    依据（写在这里免得下次重新论证）：`data/default` 里**会进包**的文件实测只有 4 个 json、
    共约 100K ⇒ 200MB 比真实包大两千倍，正常恢复碰不到它。
    变异：把 `_MAX_TOTAL_UNCOMPRESSED` 改成任何别的数 ⇒ 红。
    """
    from octoever.admin.routes import _MAX_TOTAL_UNCOMPRESSED

    assert _MAX_TOTAL_UNCOMPRESSED == 200 * 1024 * 1024


def test_restore_rejects_archive_exceeding_total_uncompressed_cap(
        sa_client, tmp_project_root, monkeypatch):
    """A①：整包**解压后总量**超上限 ⇒ 400 人话。

    🔴 为什么单条目比值不够（此前只有那一道）：50MB 的包可以塞 N 个各 ~490MB 的条目
    （deflate 上限约 1032:1）⇒ 几十 GB 落盘，而每条都"不比整包大 10 倍"。

    变异：删掉上限判定 ⇒ 200（文件全写下去）⇒ 红。
    """
    from octoever.admin import routes as admin_routes
    monkeypatch.setattr(admin_routes, "_MAX_TOTAL_UNCOMPRESSED", _CAP_100)
    data_dir = tmp_project_root / "data" / "default"

    r = sa_client.post("/api/v1/admin/restore",
                       files={"file": ("b.zip", _zip_of({"a.json": "A" * 60, "b.json": "B" * 60}),
                                       "application/zip")})

    assert r.status_code == 400, r.text
    assert "解压总量" in r.json()["detail"], "400 必须说清是总量超了，不是别的"
    assert _tree(data_dir) == {}, "判定失败时不许落下任何文件"


def test_restore_writes_nothing_when_a_later_entry_fails(sa_client, tmp_project_root, monkeypatch):
    """B① 两遍法：**前面那条是合法的、后面那条才炸** ⇒ 盘上必须一个字节都没动。

    🔴 这是「两遍法」唯一真正的判据。单遍「边校验边写」时 `a.json` **已经被写下去**，
    用户却只拿到 400 —— 他会以为"报错了，应该什么都没变"，而盘上已经是**半还原**态
    （实际后果：一部分文件是新的、一部分是旧的，彼此还互相引用）。

    ⚠️ 断言用**整树快照**而不是只看 `a.json` 在不在：后者在一个"先写全部、失败后回滚"
    的假实现上照样绿（回滚了），而"有没有落过盘"才是这条要钉的事实。

    变异：第一遍改成"边 append 边 write"（把第二遍的 `write_bytes` 挪进第一遍）⇒
    `a.json` 落到盘上 ⇒ 红。
    """
    from octoever.admin import routes as admin_routes
    monkeypatch.setattr(admin_routes, "_MAX_TOTAL_UNCOMPRESSED", _CAP_100)
    data_dir = tmp_project_root / "data" / "default"
    (data_dir / "before.json").write_text('{"orig": 1}')
    snapshot = _tree(tmp_project_root)

    # 顺序要紧：`a.json` 先过校验，`b.json` 在它之后才撞穿上限。
    r = sa_client.post("/api/v1/admin/restore",
                       files={"file": ("b.zip", _zip_of({"a.json": "A" * 60, "b.json": "B" * 60}),
                                       "application/zip")})

    assert r.status_code == 400, r.text
    assert not (data_dir / "a.json").exists(), "第一遍就落盘了 —— 这正是单遍法的病"
    assert _tree(tmp_project_root) == snapshot, "整树必须逐字节回到请求前的样子"


def test_restore_rejects_entry_whose_parent_is_also_a_file_in_the_zip(
        sa_client, tmp_project_root):
    """包内自冲突（`a` 与 `a/b.json` 同时存在）⇒ 400，别等到第二遍才 500。

    🔴 第一遍必须**替第二遍排掉所有能让它中途炸掉的东西**，否则"两遍法"是空话：
    第二遍写 `a` 之后再 `mkdir(a)` ⇒ FileExistsError（`exist_ok` **只对目录生效**）。
    ⚠️ 盘上此刻还没有 `a` ⇒ `is_file()` **看不见**它，只能靠第一遍的 planned 集合发现。
    （正常盘面造不出"同名文件又是目录"，`zip -r` 也造不出 ⇒ 只有手工包会走到这里。）

    变异：去掉那个祖先目录循环 ⇒ 第二遍 FileExistsError ⇒ 500 ⇒ 红。
    """
    data_dir = tmp_project_root / "data" / "default"

    r = sa_client.post("/api/v1/admin/restore",
                       files={"file": ("b.zip", _zip_of({"a": "not a dir", "a/b.json": '{"k": 2}'}),
                                       "application/zip")})

    assert r.status_code == 400, r.text
    assert "冲突" in r.json()["detail"]
    assert _tree(data_dir) == {}, "冲突包不许落下半个文件"


def test_restore_rejects_entry_whose_parent_is_a_file_on_disk(sa_client, tmp_project_root):
    """盘上已有**同名文件**挡在中间 ⇒ 400（同一张脸的另一面：内容与包无关，光查包查不出来）。

    变异：去掉祖先循环里的 `_p.is_file()` 分支 ⇒ 第二遍 `mkdir` 撞上那个文件 ⇒ 500 ⇒ 红。
    """
    data_dir = tmp_project_root / "data" / "default"
    (data_dir / "a").write_text("disk file, not a dir")
    snapshot = _tree(tmp_project_root)

    r = sa_client.post("/api/v1/admin/restore",
                       files={"file": ("b.zip", _zip_of({"a/b.json": '{"k": 2}'}),
                                       "application/zip")})

    assert r.status_code == 400, r.text
    assert "冲突" in r.json()["detail"]
    assert _tree(tmp_project_root) == snapshot, "判定失败时盘面必须不动"


def test_restore_allows_deeply_nested_paths(sa_client, tmp_project_root):
    """阳性对照：上面那道"祖先里不许有文件"的闸门**别把正常嵌套一起挡掉**。

    🔴 没有这条，一个"把所有带 `/` 的条目都拒掉"的实现也能让冲突用例全绿。
    变异（用来验它真在测东西）：去掉祖先循环 ⇒ 本用例仍绿（它测的是**反向**：
    闸门过宽）。所以本条的变异是**把闸门改成一律拒绝**（`raise` 无条件触发）⇒ 红。
    """
    data_dir = tmp_project_root / "data" / "default"

    r = sa_client.post("/api/v1/admin/restore",
                       files={"file": ("b.zip", _zip_of({"a/b/c.json": '{"k": 3}'}),
                                       "application/zip")})

    assert r.status_code == 200, r.text
    assert r.json()["restored"] == ["a/b/c.json"]
    assert (data_dir / "a" / "b" / "c.json").read_text() == '{"k": 3}'

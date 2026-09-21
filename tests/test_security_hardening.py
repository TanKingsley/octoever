"""P0 安全加固回归 —— CSV 公式注入防护 + /analyze 错误信息脱敏
+ 审计跨租户越权 + 模型测试端点的 SSRF 收口。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

_JWT = "test-secret-for-hardening-tests"


def _client(username: str, role: str, tenant: str = "default") -> TestClient:
    """建用户（幂等）+ 签 token + 造 TestClient。

    ⚠️ 必须在签 token **之前**设 `jwt_secret` —— 中间件是按当前 settings 验签的，
       两者不一致会直接 401（看起来像「用户不存在」，其实只是密钥不同）。
    """
    import octoever.config as _config
    _config.settings.jwt_secret = _JWT
    from octoever.auth.user_store import UserStore
    try:
        UserStore().create(username, "Pw@12345678", tenant, role=role)
    except Exception:
        pass  # 同进程内多次调用，重复用户名不是错误
    from octoever.auth.jwt_handler import create_token
    token = create_token(username, tenant, role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


@pytest.fixture
def auth_client():
    return _client("analyst", "analyst")


class TestCsvFormulaInjection:
    """恶意字段以 = + - @ 开头时导出 CSV 会被 Excel 当公式执行。"""

    def test_csv_cell_safe_escapes_formula(self):
        from octoever.api._shared import _csv_cell_safe
        assert _csv_cell_safe("=SUM(A1)") == "'=SUM(A1)"
        assert _csv_cell_safe("+cmd") == "'+cmd"
        assert _csv_cell_safe("-x") == "'-x"
        assert _csv_cell_safe("@evil") == "'@evil"
        assert _csv_cell_safe("\tlead") == "'\tlead"
        assert _csv_cell_safe("plain text") == "plain text"
        assert _csv_cell_safe(None) == ""
        assert _csv_cell_safe(123) == "123"

    def test_export_csv_sanitizes_formula_cells(self):
        from octoever.api._shared import export_results

        class FakeTask:
            name = "task"

        class FakeStore:
            def get_results(self, task_id, limit=99999):
                return [{
                    "index": 1, "source_ref": "data.csv",
                    "extracted": {"name": '=HYPERLINK("http://evil")', "note": "safe"},
                    "status": "success", "error": "",
                }]

            def get_task(self, task_id):
                return FakeTask()

        resp = export_results(FakeStore(), "t1", "csv")
        body = resp.body.decode()
        assert "'=HYPERLINK" in body
        assert "safe" in body


class TestAnalyzeErrorLeak:
    """/analyze 此前把底层异常 str(e)[:200] 回给客户端，泄漏内部配置/服务细节。"""

    def test_analyze_hides_internal_error_detail(self, auth_client, monkeypatch):
        def boom(*a, **k):
            raise RuntimeError("TOP_SECRET_INTERNAL")

        monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", boom)
        resp = auth_client.post("/api/v1/analyze", json={"prompt": "分析一下"})
        assert resp.status_code == 500
        assert "TOP_SECRET_INTERNAL" not in resp.json()["detail"]


@pytest.fixture
def two_tenants_audit():
    """在 default 与 tenant-b 各写一条审计（中间件 contextvar 决定归属）。"""
    from octoever.utils.audit_log import audit, set_tenant_context
    audit("alice", "test_auth", "DEFAULT 审计", "1.1.1.1")
    set_tenant_context("tenant-b")
    try:
        audit("bob", "test_auth", "TENANT_B 审计", "2.2.2.2")
    finally:
        set_tenant_context(None)


class TestAuditLogTenantIsolation:
    """`GET /api/v1/audit-log`（SPA 审计弹窗）此前**只挡角色、没有归属过滤**，
    于是租户 admin 能读到其他空间的 user / action / detail / ip。

    同一处越权在门户的 `/admin/audit` 早已修（`admin/routes.py` 的 `query_audit` 按
    `is_sa` 分流），这里是**漏掉的另一半** —— 两条出口必须同口径，改一条别忘另一条。
    """

    def test_tenant_admin_only_sees_own_tenant(self, two_tenants_audit):
        resp = _client("audit_admin", "admin", "default").get("/api/v1/audit-log?limit=200")
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body, list), "SPA 直接当数组用，不能改成 {entries} 外壳"
        details = [e["detail"] for e in body]
        assert any("DEFAULT 审计" in d for d in details), "本空间条目不能丢"
        assert not any("TENANT_B 审计" in d for d in details), "跨租户条目泄漏"

    def test_super_admin_still_sees_all_tenants(self, two_tenants_audit):
        """抬高门槛不能把超管的跨租户能力一起收掉（否则是回退，不是修复）。"""
        resp = _client("audit_sa", "super_admin", "default").get("/api/v1/audit-log?limit=200")
        assert resp.status_code == 200
        details = [e["detail"] for e in resp.json()]
        assert any("DEFAULT 审计" in d for d in details)
        assert any("TENANT_B 审计" in d for d in details)

    def test_non_admin_still_rejected(self, two_tenants_audit):
        assert _client("audit_viewer", "viewer").get("/api/v1/audit-log").status_code == 403


class TestModelTestEndpointSsrfGate:
    """`/models/_test_unsaved` 的 `base_url` **完全来自请求体**，函数体随后让服务端向它发请求
    并把响应回吐（`error` / `response_preview`）—— analyst 可把它当内网探测代理
    （`http://127.0.0.1:…`、云元数据 `169.254.169.254`…）。

    收口口径与数据源一致：**「引入任意出站目标」= admin+**，「测库里已存的目标」= analyst+。
    ⚠️ 只抬 `/models/_test_unsaved` 堵不住 —— `create_model`/`update_model` 也能写入任意
    `base_url`，所以这三处必须一起收（本组用例逐条钉住）。
    """

    def test_analyst_cannot_test_arbitrary_url(self):
        resp = _client("ssrf_analyst", "analyst").post(
            "/api/v1/extraction/models/_test_unsaved",
            json={"mode": "custom", "base_url": "http://127.0.0.1:9/v1",
                  "api_key": "sk-fake", "model_name": "gpt-4o-mini"})
        assert resp.status_code == 403

    def test_analyst_cannot_create_model(self):
        resp = _client("ssrf_analyst", "analyst").post(
            "/api/v1/extraction/models", json={"name": "m", "mode": "custom"})
        assert resp.status_code == 403

    def test_analyst_cannot_update_model_base_url(self):
        resp = _client("ssrf_analyst", "analyst").put(
            "/api/v1/extraction/models/whatever",
            json={"base_url": "http://127.0.0.1:9/v1"})
        assert resp.status_code == 403

    def test_admin_can_still_reach_the_unsaved_test(self):
        """抬门不是关功能：admin 仍要能走到「发出请求」那一步（这里断言不是 403）。"""
        resp = _client("ssrf_admin", "admin").post(
            "/api/v1/extraction/models/_test_unsaved",
            json={"mode": "custom", "base_url": "http://127.0.0.1:9/v1",
                  "api_key": "sk-fake", "model_name": "gpt-4o-mini", "timeout": 5})
        assert resp.status_code == 200
        assert resp.json()["status"] == "failed"  # 端口 9 必然连不上，但门已经放行

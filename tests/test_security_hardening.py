"""P0 安全加固回归 —— CSV 公式注入防护 + /analyze 错误信息脱敏。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

_JWT = "test-secret-for-hardening-tests"


@pytest.fixture
def auth_client():
    import octoever.config as _config
    _config.settings.jwt_secret = _JWT
    from octoever.auth.user_store import UserStore
    UserStore().create("analyst", "Analyst@123", "default", role="analyst")
    from octoever.auth.jwt_handler import create_token
    token = create_token("analyst", "default", "analyst")
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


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

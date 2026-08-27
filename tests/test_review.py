"""审核路由鉴权测试 —— 防普通用户读取审核规则/审核员名单信息泄露。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from octoever.main import app

_JWT = "test-secret-for-review-tests"


def _token(username: str, role: str) -> str:
    import octoever.config as _config
    _config.settings.jwt_secret = _JWT
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Review@123", "default", role=role)
    from octoever.auth.jwt_handler import create_token
    return create_token(username, "default", role)


def _client(role: str) -> TestClient:
    return TestClient(app, headers={"Authorization": f"Bearer {_token(f'user_{role}', role)}"})


class TestReviewAuth:
    """list_rules / list_auditors 此前无鉴权，普通用户可读审核规则与审核员名单。"""

    def test_list_rules_requires_analyst(self):
        resp = _client("viewer").get("/api/v1/review/rules")
        assert resp.status_code == 403

    def test_list_auditors_requires_analyst(self):
        resp = _client("viewer").get("/api/v1/review/auditors")
        assert resp.status_code == 403

    def test_analyst_can_list_rules(self):
        resp = _client("analyst").get("/api/v1/review/rules")
        assert resp.status_code == 200

    def test_analyst_can_list_auditors(self):
        resp = _client("analyst").get("/api/v1/review/auditors")
        assert resp.status_code == 200

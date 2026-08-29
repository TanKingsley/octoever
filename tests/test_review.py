"""审核路由鉴权测试 —— 防普通用户读取审核规则/审核员名单信息泄露。"""

from __future__ import annotations

from datetime import datetime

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


class TestSensitiveApproveFlip:
    """PIPL 敏感字段闸门放行：审核通过后结果从 pending_review 翻回 success，可正常落库。"""

    def _mk_task_and_result(self):
        from octoever.extraction.store import get_extraction_store
        store = get_extraction_store("default")
        # 不建任务行：update_record 只需 result 行（无外键依赖）
        store.save_results("t_flip_01", [
            {"id": "res_01", "index": 0, "status": "pending_review",
             "review_reason": "敏感字段命中（需人工确认）",
             "extracted": {"id_card": "330483199001011234"},
             "created_at": datetime(2026, 8, 29, 10, 0, 0)},
        ])
        return store

    def _add_sensitive_record(self) -> str:
        from octoever.review.store import ReviewRecord, get_review_store
        r = ReviewRecord(task_id="t_flip_01", result_id="res_01",
                         rule_id="sensitive", auditor_username="", status="pending")
        return get_review_store("default").add_record(r).id

    def test_approve_releases_pending_review_result(self):
        from octoever.extraction.store import get_extraction_store
        store = self._mk_task_and_result()
        record_id = self._add_sensitive_record()
        resp = _client("analyst").put(
            f"/api/v1/review/records/{record_id}", json={"action": "approve"})
        assert resp.status_code == 200
        assert resp.json()["record_status"] == "approved"
        res = next(r for r in store.get_results("t_flip_01", limit=99999) if r["id"] == "res_01")
        assert res["status"] == "success"
        assert res["review_reason"] == ""

    def test_correct_releases_pending_review_result(self):
        from octoever.extraction.store import get_extraction_store
        store = self._mk_task_and_result()
        record_id = self._add_sensitive_record()
        resp = _client("analyst").put(
            f"/api/v1/review/records/{record_id}",
            json={"action": "correct", "corrections": {"id_card": "33048319900101123X"}})
        assert resp.status_code == 200
        res = next(r for r in store.get_results("t_flip_01", limit=99999) if r["id"] == "res_01")
        assert res["status"] == "success"
        assert res["review_reason"] == ""
        assert res["extracted"]["id_card"] == "33048319900101123X"  # 修正已同步

    def test_reject_keeps_pending_review(self):
        store = self._mk_task_and_result()
        record_id = self._add_sensitive_record()
        resp = _client("analyst").put(
            f"/api/v1/review/records/{record_id}",
            json={"action": "reject", "reject_reason": "数据存疑"})
        assert resp.status_code == 200
        res = next(r for r in store.get_results("t_flip_01", limit=99999) if r["id"] == "res_01")
        assert res["status"] == "pending_review"  # 驳回不放行

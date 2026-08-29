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


class TestApproveReSave:
    """审批通过后重存目标库：敏感/抽样结果放行 → _save_results_to_db 补一次落库。

    引擎只在任务完成时落 success 结果，审批放行翻回 success 后必须重存目标库，
    否则敏感/抽样结果永远进不了目标库。
    """

    def _mk_task_and_result(self, task_id="t_save_01", save_to_db=True):
        from octoever.extraction.store import ExtractionTask, get_extraction_store
        store = get_extraction_store("default")
        # 必须先建任务行：update_record 的 get_task 只读内存缓存，不建行会返回 None
        store.create_task(ExtractionTask(
            id=task_id, name="重存任务", config_id="",
            source={"type": "file_upload"},
            exec_settings={"save_to_db": save_to_db, "target_table": "t_save_dst",
                           "conflict_strategy": "skip"},
            status="finished",
        ))
        store.save_results(task_id, [
            {"id": "res_sv_01", "index": 0, "status": "pending_review",
             "review_reason": "抽样人工确认", "source_ref": "src-1",
             "source_content": "文本", "extracted": {"name": "张三"},
             "created_at": datetime(2026, 8, 29, 10, 0, 0)},
        ])
        return store

    def _add_sample_record(self) -> str:
        from octoever.review.store import ReviewRecord, get_review_store
        r = ReviewRecord(task_id="t_save_01", result_id="res_sv_01",
                         rule_id="sample", auditor_username="", status="pending")
        return get_review_store("default").add_record(r).id

    async def test_approve_resaves_to_target_db(self, monkeypatch):
        store = self._mk_task_and_result()
        record_id = self._add_sample_record()
        calls = []

        async def fake_save(task, store, emit_log, result_ids=None, tenant_id="default"):
            calls.append({"result_ids": result_ids, "tenant_id": tenant_id})
            return 1

        monkeypatch.setattr("octoever.extraction.engine_persist._save_results_to_db", fake_save)
        resp = _client("analyst").put(
            f"/api/v1/review/records/{record_id}", json={"action": "approve"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["record_status"] == "approved"
        assert body["saved"] is True
        assert len(calls) == 1
        assert calls[0]["result_ids"] == ["res_sv_01"]
        assert calls[0]["tenant_id"] == "default"
        # 结果已翻回 success
        res = next(r for r in store.get_results("t_save_01", limit=99999)
                   if r["id"] == "res_sv_01")
        assert res["status"] == "success"

    async def test_approve_skips_resave_when_save_to_db_false(self, monkeypatch):
        store = self._mk_task_and_result(save_to_db=False)
        record_id = self._add_sample_record()
        calls = []

        async def fake_save(task, store, emit_log, result_ids=None, tenant_id="default"):
            calls.append(1)
            return 1

        monkeypatch.setattr("octoever.extraction.engine_persist._save_results_to_db", fake_save)
        resp = _client("analyst").put(
            f"/api/v1/review/records/{record_id}", json={"action": "approve"})
        assert resp.status_code == 200
        assert resp.json()["saved"] is False
        assert calls == []  # 未开落库 → 不重存

    async def test_approve_skips_dup_when_already_saved(self, monkeypatch):
        store = self._mk_task_and_result()
        store.update_result("t_save_01", "res_sv_01", {"saved_to_db": True})
        record_id = self._add_sample_record()
        calls = []

        async def fake_save(task, store, emit_log, result_ids=None, tenant_id="default"):
            calls.append(1)
            return 1

        monkeypatch.setattr("octoever.extraction.engine_persist._save_results_to_db", fake_save)
        resp = _client("analyst").put(
            f"/api/v1/review/records/{record_id}", json={"action": "approve"})
        assert resp.status_code == 200
        assert resp.json()["saved"] is True  # 已落过库 → 幂等短路视为成功
        assert calls == []  # 不重复落库

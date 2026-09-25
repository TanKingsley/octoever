"""审批测试 —— 存储层（`TestApprovalStore`）+ 提交入口准入（`TestSubmitGate`）。"""
import pytest
from octoever.utils.approval_store import ApprovalStore


class TestApprovalStore:
    def test_submit_and_list(self):
        store = ApprovalStore(tenant_id="test")

        entry = store.submit("update test", "UPDATE users SET name='x' WHERE id=1", "user1")
        assert entry.id
        assert entry.status == "pending"
        assert entry.submitter == "user1"

        pending = store.list_pending()
        assert len(pending) == 1
        assert pending[0].id == entry.id

    def test_approve_and_history(self):
        store = ApprovalStore(tenant_id="test")

        entry = store.submit("q", "UPDATE users SET name='x'", "user1")
        result = store.approve(entry.id, "admin1")
        assert result is not None
        assert result.status == "approved"

        history = store.history()
        assert len(history) == 1
        assert history[0].status == "approved"

    def test_reject(self):
        store = ApprovalStore(tenant_id="test")

        entry = store.submit("q", "DELETE FROM users", "user1")
        store.reject(entry.id, "admin1")

        pending = store.list_pending()
        assert len(pending) == 0

    def test_get_not_found(self):
        store = ApprovalStore(tenant_id="test")
        assert store.get("nonexistent") is None

    def test_persist_and_reload(self):
        store1 = ApprovalStore(tenant_id="test")
        store1.submit("q1", "SQL1", "user1")

        store2 = ApprovalStore(tenant_id="test")
        assert len(store2.list_pending()) == 1


class TestSubmitGate:
    """`POST /api/v1/dml/submit` 的准入 == 执行时的准入（都用 `validate(allow_dml=True)`）。

    🔴 少了这一层，`DELETE`/`ALTER`/`CREATE` 能进审批队列，而审批通过时**永远执行失败**
    （执行走同一个 `validate`）⇒ 队列里攒一批谁也批不动的僵尸条目。
    这正是「闸门 B 一起收紧」必须**连带**改提交入口的原因，不是顺手加的。
    """

    @pytest.fixture
    def client(self, monkeypatch):
        """真 `SQLExecutor`（`validate` 是纯 AST，不连库）—— ⛔ 不桩掉判据本身。"""
        from fastapi.testclient import TestClient
        from sqlalchemy import create_engine

        from octoever.db.executor import SQLExecutor
        from octoever.main import app

        monkeypatch.setattr(
            "octoever.api.routes_approval.get_executor",
            lambda tenant_id="default", **kw: SQLExecutor(create_engine("sqlite://")),
        )
        return TestClient(app)

    @pytest.fixture
    def headers(self):
        import octoever.config as _config
        _config.settings.jwt_secret = "test-secret-approval-submit-gate"
        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore
        UserStore().create("gate_adm", "Approval@12345", "default", role="admin")
        return {"Authorization": f"Bearer {create_token('gate_adm', 'default', 'admin')}"}

    def _submit(self, client, headers, sql):
        return client.post("/api/v1/dml/submit",
                           json={"question": "q", "sql": sql}, headers=headers)

    def test_insert_is_submittable(self, client, headers):
        """「增改」必须仍然能提交（收紧不能把正常流程一起收掉）。"""
        r = self._submit(client, headers, "INSERT INTO t (a) VALUES (1)")
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "submitted"

    def test_update_is_submittable(self, client, headers):
        r = self._submit(client, headers, "UPDATE t SET a = 1 WHERE id = 2")
        assert r.status_code == 200, r.text

    @pytest.mark.parametrize("sql", [
        "DELETE FROM t WHERE id = 1",          # 用户口径里唯一被点名的「删」
        "ALTER TABLE t ADD COLUMN b INT",
        "CREATE TABLE t (id INT)",
    ])
    def test_beyond_insert_update_rejected_at_submit(self, client, headers, sql):
        """🔴 本批核心：这几个**提交都提交不进去**，队列里不会攒僵尸条目。"""
        r = self._submit(client, headers, sql)
        assert r.status_code == 400, r.text
        assert "仅支持提交 INSERT/UPDATE" in r.json()["detail"]

    def test_select_still_rejected(self, client, headers):
        """只读走 `/execute`，不走审批 —— 这条口径没被本批改动。"""
        r = self._submit(client, headers, "SELECT * FROM t")
        assert r.status_code == 400
        assert "仅支持提交 INSERT/UPDATE" in r.json()["detail"]

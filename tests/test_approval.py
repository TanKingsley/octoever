"""审批存储测试。"""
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

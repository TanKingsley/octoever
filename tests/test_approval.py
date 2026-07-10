"""审批存储测试。"""
import json
import tempfile
from pathlib import Path
from octoever.utils.approval_store import ApprovalStore, ApprovalEntry


class TestApprovalStore:
    def test_submit_and_list(self):
        tmpdir = tempfile.mkdtemp()
        store = ApprovalStore(tenant_id="test")
        store._path = Path(tmpdir) / "approvals.json"

        entry = store.submit("update test", "UPDATE users SET name='x' WHERE id=1", "user1")
        assert entry.id
        assert entry.status == "pending"
        assert entry.submitter == "user1"

        pending = store.list_pending()
        assert len(pending) == 1
        assert pending[0].id == entry.id

    def test_approve_and_history(self):
        tmpdir = tempfile.mkdtemp()
        store = ApprovalStore(tenant_id="test")
        store._path = Path(tmpdir) / "approvals.json"

        entry = store.submit("q", "UPDATE users SET name='x'", "user1")
        result = store.approve(entry.id, "admin1")
        assert result is not None
        assert result.status == "approved"

        history = store.history()
        assert len(history) == 1
        assert history[0].status == "approved"

    def test_reject(self):
        tmpdir = tempfile.mkdtemp()
        store = ApprovalStore(tenant_id="test")
        store._path = Path(tmpdir) / "approvals.json"

        entry = store.submit("q", "DELETE FROM users", "user1")
        store.reject(entry.id, "admin1")

        pending = store.list_pending()
        assert len(pending) == 0

    def test_get_not_found(self):
        tmpdir = tempfile.mkdtemp()
        store = ApprovalStore(tenant_id="test")
        store._path = Path(tmpdir) / "approvals.json"
        assert store.get("nonexistent") is None

    def test_persist_and_reload(self):
        tmpdir = tempfile.mkdtemp()
        path = Path(tmpdir) / "approvals.json"

        store1 = ApprovalStore(tenant_id="test")
        store1._path = path
        store1.submit("q1", "SQL1", "user1")

        store2 = ApprovalStore(tenant_id="test")
        store2._path = path
        assert len(store2.list_pending()) == 1

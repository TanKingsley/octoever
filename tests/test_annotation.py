"""
AnnotationStore 测试。
"""

import tempfile
from pathlib import Path

import pytest

from octoever.annotation import Annotation, AnnotationStore


class TestAnnotationStore:
    """测试标注存储的 CRUD 操作。"""

    @pytest.fixture
    def store(self):
        with tempfile.TemporaryDirectory() as tmp:
            yield AnnotationStore(file_path=str(Path(tmp) / "test_annotations.json"))

    def test_add_pending(self, store):
        a = store.add("查询所有用户", "SELECT * FROM users")
        assert a.status == "pending"
        assert a.rating == 0
        assert a.corrected_sql is None

    def test_update_approve(self, store):
        a = store.add("查询", "SELECT 1")
        updated = store.update(a.id, status="approved", rating=4, comment="正确")
        assert updated is not None
        assert updated.status == "approved"
        assert updated.rating == 4
        assert updated.reviewed_at is not None

    def test_update_corrected_sql(self, store):
        a = store.add("查询", "SELEC * FROM users")  # typo
        updated = store.update(a.id, corrected_sql="SELECT * FROM users", status="corrected", rating=3)
        assert updated.corrected_sql == "SELECT * FROM users"

    def test_update_not_found(self, store):
        assert store.update("nonexistent", status="approved") is None

    def test_delete(self, store):
        a = store.add("test", "SELECT 1")
        assert store.delete(a.id) is True
        assert store.delete(a.id) is False

    def test_get(self, store):
        a = store.add("test", "SELECT 1")
        found = store.get(a.id)
        assert found.question == "test"
        assert store.get("nonexistent") is None

    def test_list_filter_by_status(self, store):
        a1 = store.add("q1", "SELECT 1")
        a2 = store.add("q2", "SELECT 2")
        store.update(a1.id, status="approved", rating=5)
        store.update(a2.id, status="rejected")

        pending = store.list_all(status="pending")
        approved = store.list_all(status="approved")
        rejected = store.list_all(status="rejected")

        assert len(pending) == 0
        assert len(approved) == 1
        assert len(rejected) == 1

    def test_list_filter_by_rating(self, store):
        a1 = store.add("q1", "SELECT 1")
        a2 = store.add("q2", "SELECT 2")
        store.update(a1.id, status="approved", rating=3)
        store.update(a2.id, status="approved", rating=5)

        high_rated = store.list_all(min_rating=4)
        assert len(high_rated) == 1
        assert high_rated[0].id == a2.id

    def test_list_search(self, store):
        store.add("用户查询", "SELECT * FROM users")
        store.add("订单查询", "SELECT * FROM orders")

        results = store.list_all(search="订单")
        assert len(results) == 1

    def test_count(self, store):
        assert store.count() == 0
        a = store.add("q", "SELECT 1")
        assert store.count() == 1
        store.update(a.id, status="approved")
        assert store.count(status="approved") == 1
        assert store.count(status="pending") == 0

    def test_stats(self, store):
        a1 = store.add("q1", "SELECT 1")
        a2 = store.add("q2", "SELECT 2")
        store.update(a1.id, status="approved", rating=5)
        store.update(a2.id, status="corrected", rating=4)

        s = store.stats()
        assert s["total"] == 2
        assert s["approved"] == 1
        assert s["corrected"] == 1
        assert s["pending"] == 0
        assert s["rated_count"] == 2
        assert s["avg_rating"] == 4.5

    def test_export_training_data(self, store):
        a1 = store.add("查询用户", "SELECT * FROM users")
        a2 = store.add("查询订单", "SELEC * FROM orders")
        store.update(a1.id, status="approved", rating=4)
        store.update(a2.id, status="corrected", corrected_sql="SELECT * FROM orders;", rating=5)

        data = store.export_training_data()
        assert len(data) == 2
        questions = {d["question"] for d in data}
        sqls = {d["sql"] for d in data}
        assert questions == {"查询用户", "查询订单"}
        assert sqls == {"SELECT * FROM users;", "SELECT * FROM orders;"}

    def test_export_excludes_pending(self, store):
        a = store.add("查询", "SELECT 1")
        # still pending
        data = store.export_training_data()
        assert len(data) == 0

    def test_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "persist.json")
            s1 = AnnotationStore(file_path=path)
            a = s1.add("持久化测试", "SELECT 1")
            s1.update(a.id, status="approved", rating=5)

            s2 = AnnotationStore(file_path=path)
            found = s2.get(a.id)
            assert found.status == "approved"
            assert found.rating == 5


class TestAnnotationModel:
    def test_to_dict(self):
        a = Annotation(
            id="abc", question="test", original_sql="SELECT 1",
            corrected_sql="SELECT 2", rating=4, comment="ok",
            reviewer="alice", tags=["finance"], status="corrected",
            created_at="2024-01-01T00:00:00", reviewed_at="2024-01-02T00:00:00",
        )
        d = a.to_dict()
        assert d["id"] == "abc"
        assert d["rating"] == 4
        assert d["tags"] == ["finance"]

    def test_from_dict_minimal(self):
        d = {"id": "xyz", "question": "minimal", "original_sql": "SELECT 1"}
        a = Annotation.from_dict(d)
        assert a.id == "xyz"
        assert a.status == "pending"
        assert a.rating == 0
        assert a.corrected_sql is None

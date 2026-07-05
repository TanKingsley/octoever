"""语义层存储测试 —— Term/Metric/Relation CRUD + 文件夹管理。"""

import tempfile
from pathlib import Path

import pytest

from octoever.semantic.store import (
    Metric, Relation, SemanticStore, Term, get_semantic_store,
)


@pytest.fixture
def store():
    """使用临时文件创建语义存储实例。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        # monkey-patch settings.project_root
        import octoever.config as _config
        old_root = _config.settings.project_root
        _config.settings._project_root_override = Path(tmpdir)
        # Instead use a store with explicit path
        data_dir = Path(tmpdir) / "data" / "default"
        data_dir.mkdir(parents=True, exist_ok=True)
        s = SemanticStore.__new__(SemanticStore)
        s._path = data_dir / "semantic.json"
        s._lock = __import__("threading").Lock()
        s.terms = []
        s.metrics = []
        s.relations = []
        s.term_folders = []
        s.metric_folders = []
        s._loaded = False
        yield s


class TestTermCRUD:
    def test_add_term(self, store):
        t = store.add_term("VIP客户", aliases="高价值客户", definition="消费>1万的客户", category="客户")
        assert t.name == "VIP客户"
        assert t.aliases == "高价值客户"
        assert t.category == "客户"
        assert len(t.id) == 8
        assert len(store.terms) == 1

    def test_add_term_dedup(self, store):
        t1 = store.add_term("VIP客户")
        t2 = store.add_term("VIP客户")
        assert t1.id == t2.id
        assert len(store.terms) == 1

    def test_add_term_persists(self, store):
        store.add_term("VIP客户")
        # Reload from same path
        s2 = SemanticStore.__new__(SemanticStore)
        s2._path = store._path
        s2._lock = store._lock
        s2.terms = []; s2.metrics = []; s2.relations = []
        s2.term_folders = []; s2.metric_folders = []
        s2._loaded = False
        s2._ensure_loaded()
        assert len(s2.terms) == 1
        assert s2.terms[0].name == "VIP客户"

    def test_update_term(self, store):
        t = store.add_term("VIP客户", definition="old")
        updated = store.update_term(t.id, definition="new", aliases="vip")
        assert updated is not None
        assert updated.definition == "new"
        assert updated.aliases == "vip"

    def test_update_term_not_found(self, store):
        assert store.update_term("nonexist", definition="x") is None

    def test_delete_term(self, store):
        t = store.add_term("VIP客户")
        assert store.delete_term(t.id) is True
        assert len(store.terms) == 0

    def test_delete_term_not_found(self, store):
        assert store.delete_term("nonexist") is False


class TestMetricCRUD:
    def test_add_metric(self, store):
        m = store.add_metric("毛利率", expr="(revenue-cost)/revenue*100", default_table="orders", category="财务")
        assert m.name == "毛利率"
        assert m.expr == "(revenue-cost)/revenue*100"
        assert len(store.metrics) == 1

    def test_add_metric_dedup(self, store):
        m1 = store.add_metric("DAU")
        m2 = store.add_metric("DAU")
        assert m1.id == m2.id

    def test_update_metric(self, store):
        m = store.add_metric("DAU", expr="COUNT(DISTINCT user_id)")
        updated = store.update_metric(m.id, expr="COUNT(*)", default_filter="active=1")
        assert updated.expr == "COUNT(*)"
        assert updated.default_filter == "active=1"

    def test_delete_metric(self, store):
        m = store.add_metric("DAU")
        assert store.delete_metric(m.id) is True
        assert len(store.metrics) == 0


class TestRelationCRUD:
    def test_add_relation(self, store):
        r = store.add_relation(from_col="orders.user_id", to_col="users.id", join_type="INNER JOIN")
        assert r.from_col == "orders.user_id"
        assert r.to_col == "users.id"
        assert r.join_type == "INNER JOIN"
        assert len(store.relations) == 1

    def test_update_relation(self, store):
        r = store.add_relation(from_col="a.x", to_col="b.y")
        updated = store.update_relation(r.id, description="外键关联")
        assert updated.description == "外键关联"

    def test_delete_relation(self, store):
        r = store.add_relation(from_col="a.x", to_col="b.y")
        assert store.delete_relation(r.id) is True


class TestFolders:
    def test_add_term_folder(self, store):
        assert store.add_folder("term", "客户维度") is True
        assert "客户维度" in store.term_folders

    def test_add_duplicate_folder(self, store):
        store.add_folder("term", "客户")
        # Adding same name again should return True but not duplicate
        store.add_folder("term", "客户")
        assert store.term_folders.count("客户") == 1

    def test_delete_folder_clears_category(self, store):
        store.add_folder("term", "客户")
        store.add_term("VIP", category="客户")
        store.delete_folder("term", "客户")
        assert "客户" not in store.term_folders
        assert store.terms[0].category == ""

    def test_metric_folder_independent(self, store):
        store.add_folder("term", "客户")
        store.add_folder("metric", "财务")
        assert "客户" in store.term_folders
        assert "客户" not in store.metric_folders
        assert "财务" in store.metric_folders


class TestThreadSafety:
    def test_concurrent_adds(self, store):
        import threading
        errors = []

        def add_term(i):
            try:
                store.add_term(f"Term_{i}")
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=add_term, args=(i,)) for i in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        assert len(store.terms) == 20

"""语义层存储测试 —— Term/Metric/Relation CRUD + 文件夹管理。"""

import pytest

from octoever.semantic.store import (
    SemanticStore,
)


@pytest.fixture
def store():
    """语义存储：走 MySQL 后端，使用独立租户保证每测试隔离。"""
    return SemanticStore(tenant_id="test-semantic")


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
        # 新实例从同一租户重新加载，验证持久化到 meta DB
        s2 = SemanticStore(tenant_id="test-semantic")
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

    def test_add_relation_dedup(self, store):
        """同一 (from_col, to_col) 只留一行 —— 与 add_term / add_metric 同款去重。"""
        r1 = store.add_relation(from_col="c.p", to_col="d.q")
        r2 = store.add_relation(from_col="c.p", to_col="d.q")
        assert r1.id == r2.id
        assert [x for x in store.relations if x.from_col == "c.p"] != []
        assert len([x for x in store.relations if x.from_col == "c.p"]) == 1


class TestPresetImportIdempotent:
    """预设包重复导入不产生重复行。

    回归：`add_relation` 曾缺去重检查（`add_term` / `add_metric` 早已有，
    见 test_add_term_dedup），重复导入带 relations 的预设包会让关联成倍增长。
    当前 6 个预设包中只有「公安」（2026-11-01 起含原反诈的 6 条关联）带 relations，
    所以这条洞长期没暴露。
    """

    def test_reimport_preset_keeps_relation_count(self):
        from octoever.semantic.presets import INDUSTRY_PRESETS

        relations = INDUSTRY_PRESETS["公安"].get("relations", [])
        assert relations, "「公安」包应含 relations，否则本回归测试失去意义"

        s = SemanticStore(tenant_id="test-semantic-preset")
        s._ensure_loaded()
        for r in list(s.relations):          # 清掉历史残留，保证断言可重复
            s.delete_relation(r.id)

        for _ in range(3):                   # 连导三次 = 模拟用户重复点「导入」
            for r in relations:
                s.add_relation(r.get("from_col", ""), r.get("to_col", ""),
                               join_type=r.get("join_type", "LEFT JOIN"),
                               description=r.get("description", ""))

        assert len(s.relations) == len(relations)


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
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=add_term, args=(i,)) for i in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        assert len(store.terms) == 20

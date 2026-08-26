"""
QueryHistoryStore 测试。
"""

import pytest
import tempfile
from pathlib import Path

from octoever.history.store import HistoryEntry, QueryHistoryStore


class TestQueryHistoryStore:
    """测试查询历史存储的 CRUD 操作。"""

    @pytest.fixture
    def store(self):
        """使用临时文件避免污染真实历史。"""
        with tempfile.TemporaryDirectory() as tmp:
            yield QueryHistoryStore(file_path=str(Path(tmp) / "test_history.json"))

    def test_add_entry(self, store):
        entry = store.add("查询所有用户", "SELECT * FROM users", dialect="SQLite")
        assert entry.id is not None
        assert entry.question == "查询所有用户"
        assert entry.sql == "SELECT * FROM users"
        assert entry.favorite is False
        assert entry.dialect == "SQLite"

    def test_add_entry_with_rag_meta(self, store):
        rag_meta = {
            "snippets": [{"doc_name": "风控手册", "chunk_index": 3, "source": "vector", "score": 0.92, "text": "命中片段"}],
            "sources": [{"source": "vector", "score": 0.92}],
            "reliability": {"level": "high", "score": 0.9, "basis": "rerank", "reason": "命中强"},
            "self_check": {"grounded": "命中片段", "confidence": 0.85, "used": ["片段1"], "reason": ""},
        }
        entry = store.add("华东区销售额", "", insight="答案", analysis_type="rag", rag_meta=rag_meta)
        assert entry.rag_meta == rag_meta
        # 从库重新读回
        found = store.get(entry.id)
        assert found.rag_meta == rag_meta
        assert found.rag_meta["snippets"][0]["doc_name"] == "风控手册"
        assert found.rag_meta["reliability"]["level"] == "high"

    def test_list_all(self, store):
        store.add("查询1", "SELECT 1")
        store.add("查询2", "SELECT 2")
        entries = store.list_all()
        assert len(entries) == 2
        # 最新的在前
        assert entries[0].question == "查询2"
        assert entries[1].question == "查询1"

    def test_list_with_search(self, store):
        store.add("用户查询", "SELECT * FROM users")
        store.add("订单查询", "SELECT * FROM orders")
        store.add("统计金额", "SELECT SUM(total)")

        results = store.list_all(search="订单")
        assert len(results) == 1
        assert results[0].question == "订单查询"

        results = store.list_all(search="SELECT")
        assert len(results) == 3  # 所有 SQL 都包含 SELECT

    def test_list_favorite_only(self, store):
        e1 = store.add("查询1", "SELECT 1")
        store.add("查询2", "SELECT 2")
        store.toggle_favorite(e1.id)

        entries = store.list_all(favorite_only=True)
        assert len(entries) == 1
        assert entries[0].id == e1.id

    def test_list_pagination(self, store):
        for i in range(5):
            store.add(f"查询{i}", f"SELECT {i}")

        entries = store.list_all(limit=2, offset=1)
        assert len(entries) == 2
        # 最新在前：4, 3, 2, 1, 0 → offset 1 得到 3, 2
        assert entries[0].question == "查询3"
        assert entries[1].question == "查询2"

    def test_get_entry(self, store):
        e = store.add("test", "SELECT 1")
        found = store.get(e.id)
        assert found is not None
        assert found.question == "test"

        not_found = store.get("nonexistent")
        assert not_found is None

    def test_delete_entry(self, store):
        e = store.add("test", "SELECT 1")
        assert store.count() == 1

        assert store.delete(e.id) is True
        assert store.count() == 0
        assert store.delete(e.id) is False  # 已删除

    def test_clear(self, store):
        store.add("q1", "SELECT 1")
        store.add("q2", "SELECT 2")
        assert store.count() == 2

        count = store.clear()
        assert count == 2
        assert store.count() == 0

    def test_toggle_favorite(self, store):
        e = store.add("test", "SELECT 1")
        assert e.favorite is False

        new_state = store.toggle_favorite(e.id)
        assert new_state is True

        # 验证持久化
        found = store.get(e.id)
        assert found.favorite is True

        new_state = store.toggle_favorite(e.id)
        assert new_state is False

    def test_toggle_favorite_not_found(self, store):
        assert store.toggle_favorite("nonexistent") is None

    def test_count(self, store):
        assert store.count() == 0
        e = store.add("test", "SELECT 1")
        assert store.count() == 1
        store.toggle_favorite(e.id)
        assert store.count(favorite_only=True) == 1
        assert store.count(favorite_only=False) == 1

    def test_max_entries_limit(self, store):
        # 添加超过上限的记录
        from octoever.history.store import MAX_HISTORY_ENTRIES
        for i in range(MAX_HISTORY_ENTRIES + 10):
            store.add(f"查询{i}", f"SELECT {i}")

        assert store.count() == MAX_HISTORY_ENTRIES

    def test_persistence_across_instances(self):
        """测试数据在实例间持久化。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "persist_test.json")
            store1 = QueryHistoryStore(file_path=path)
            e = store1.add("持久化测试", "SELECT 1")

            store2 = QueryHistoryStore(file_path=path)
            found = store2.get(e.id)
            assert found is not None
            assert found.question == "持久化测试"

    def test_history_entry_to_dict(self):
        entry = HistoryEntry(
            id="abc123",
            question="测试",
            sql="SELECT 1",
            created_at="2024-01-01T00:00:00",
            favorite=True,
            dialect="MySQL",
            row_count=10,
            from_cache=True,
        )
        d = entry.to_dict()
        assert d["id"] == "abc123"
        assert d["question"] == "测试"
        assert d["favorite"] is True
        assert d["dialect"] == "MySQL"
        assert d["row_count"] == 10
        assert d["from_cache"] is True

    def test_history_entry_from_dict(self):
        d = {
            "id": "xyz", "question": "from dict", "sql": "SELECT 2",
            "created_at": "2024-06-01T12:00:00", "favorite": False,
            "dialect": "SQL", "row_count": 0, "from_cache": False,
        }
        entry = HistoryEntry.from_dict(d)
        assert entry.id == "xyz"
        assert entry.question == "from dict"
        assert entry.favorite is False

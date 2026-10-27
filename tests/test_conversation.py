"""
ConversationStore 测试。
"""

import tempfile
from pathlib import Path

import pytest

from octoever.conversation.store import ConversationStore, MAX_CONTEXT_TURNS


class TestConversationStore:
    """测试多轮对话存储的 CRUD 操作。"""

    @pytest.fixture
    def store(self):
        with tempfile.TemporaryDirectory() as tmp:
            yield ConversationStore(file_path=str(Path(tmp)))

    def test_create_conversation(self, store):
        conv = store.create()
        assert conv.id is not None
        assert conv.title == "新对话"
        assert store.count_turns(conv.id) == 0

    def test_create_with_title(self, store):
        conv = store.create(title="测试对话")
        assert conv.title == "测试对话"

    def test_list_empty(self, store):
        assert store.list_all() == []

    def test_list_conversations(self, store):
        store.create(title="对话1")
        store.create(title="对话2")
        convs = store.list_all()
        assert len(convs) == 2

    def test_get_conversation(self, store):
        conv = store.create(title="my conv")
        found = store.get(conv.id)
        assert found.title == "my conv"
        assert store.get("nonexistent") is None

    def test_delete_conversation(self, store):
        conv = store.create()
        store.add_turn(conv.id, "q1", "SELECT 1")
        assert store.delete(conv.id) is True
        assert store.delete(conv.id) is False
        # Turns should be deleted too
        assert store.get_turns(conv.id) == []

    def test_update_title(self, store):
        conv = store.create(title="old")
        store.update_title(conv.id, "new title")
        found = store.get(conv.id)
        assert found.title == "new title"

    def test_add_turn_updates_title(self, store):
        conv = store.create()
        store.add_turn(conv.id, "查询所有用户的订单统计", "SELECT * FROM orders")
        found = store.get(conv.id)
        assert "查询所有用户的订单统计" in found.title

    def test_add_turn_invalid_conv(self, store):
        assert store.add_turn("nonexistent", "q", "SELECT 1") is None

    def test_get_turns(self, store):
        conv = store.create()
        store.add_turn(conv.id, "q1", "SELECT 1")
        store.add_turn(conv.id, "q2", "SELECT 2")
        turns = store.get_turns(conv.id)
        assert len(turns) == 2
        assert turns[0].question == "q1"
        assert turns[1].question == "q2"

    def test_add_turn_with_rag_meta(self, store):
        conv = store.create()
        rag_meta = {
            "snippets": [{"doc_name": "反诈手册", "chunk_index": 1, "source": "rerank", "score": 0.95, "text": "命中片段"}],
            "sources": [{"source": "rerank", "score": 0.95}],
            "reliability": {"level": "high", "score": 0.95, "basis": "rerank", "reason": "命中强"},
            "self_check": {"grounded": "命中片段", "confidence": 0.9, "used": ["片段1"], "reason": ""},
        }
        store.add_turn(conv.id, "RAG问题", "", insight="答案", analysis_type="rag", rag_meta=rag_meta)
        turns = store.get_all_turns(conv.id)
        assert len(turns) == 1
        assert turns[0].rag_meta == rag_meta
        assert turns[0].rag_meta["snippets"][0]["doc_name"] == "反诈手册"
        assert turns[0].rag_meta["reliability"]["level"] == "high"

    def test_get_turns_respects_limit(self, store):
        conv = store.create()
        for i in range(MAX_CONTEXT_TURNS + 3):
            store.add_turn(conv.id, f"q{i}", f"SELECT {i}")

        turns = store.get_turns(conv.id)
        # Should return only the last MAX_CONTEXT_TURNS
        assert len(turns) == MAX_CONTEXT_TURNS
        # Should be the most recent ones
        assert turns[0].question == "q3"
        assert turns[-1].question == f"q{MAX_CONTEXT_TURNS + 2}"

    def test_get_all_turns(self, store):
        conv = store.create()
        for i in range(5):
            store.add_turn(conv.id, f"q{i}", f"SELECT {i}")

        all_turns = store.get_all_turns(conv.id)
        assert len(all_turns) == 5

    def test_count_turns(self, store):
        conv = store.create()
        assert store.count_turns(conv.id) == 0
        store.add_turn(conv.id, "q", "SELECT 1")
        assert store.count_turns(conv.id) == 1

    def test_build_context_prompt(self, store):
        conv = store.create()
        store.add_turn(conv.id, "查询所有用户", "SELECT * FROM users")
        store.add_turn(conv.id, "筛选北京的", "SELECT * FROM users WHERE city='北京'")

        prompt = store.build_context_prompt(conv.id)
        # 最近一轮全量（问题 + SQL + 结果），标"重点参考"
        assert "最近一轮（最重要，重点参考）" in prompt
        assert "筛选北京的" in prompt
        assert "SELECT * FROM users WHERE city='北京'" in prompt
        # 更早轮次压缩为问题 + 结果摘要，不带 SQL（权重排版：最近全量、早前摘要）
        assert "查询所有用户" in prompt
        assert prompt.count("SQL:") == 1, "只有最近一轮带完整 SQL，早前轮次压缩掉"
        assert "早前第 1 轮" in prompt

    def test_get_query_turns_filters_chat(self, store):
        conv = store.create()
        store.add_turn(conv.id, "你好呀", "")  # 闲聊轮（无 SQL）
        store.add_turn(conv.id, "查询账户", "SELECT * FROM case_account")
        store.add_turn(conv.id, "谢谢", "")  # 无 SQL
        store.add_turn(conv.id, "按金额排序", "SELECT * FROM case_account ORDER BY total_in_flow")

        q = store.get_query_turns(conv.id, limit=5)
        assert [t.question for t in q] == ["查询账户", "按金额排序"]

    def test_get_query_turns_meta_only_empty(self, store):
        conv = store.create()
        store.add_turn(conv.id, "有哪些表", "")
        assert store.get_query_turns(conv.id) == []

    def test_context_turns_include_meta_but_query_turns_do_not(self, store):
        """「这张表」的指代只在 meta 轮里 ⇒ 上下文改写要它，`last_sql` **绝不能**要它。

        🔴 两个方法的分界线就是这一条：`get_context_turns` 收 meta 轮，
        `get_query_turns` 不收（编辑模式取 `last_sql` 走的是后者）。
        """
        conv = store.create()
        store.add_turn(conv.id, "介绍下 case_info 表", "", analysis_type="meta",
                       key_insight="表结构问答：case_info（20 个字段）")

        ctx = store.get_context_turns(conv.id, limit=5)
        assert [t.question for t in ctx] == ["介绍下 case_info 表"]
        assert "case_info" in (ctx[0].key_insight or ""), "上下文摘要里没有表名 ⇒ 改写阶段照样断链"
        # ⛔ 编辑模式的 last_sql 口径不变
        assert store.get_query_turns(conv.id, limit=5) == []

    def test_build_context_prompt_empty(self, store):
        conv = store.create()
        prompt = store.build_context_prompt(conv.id)
        assert prompt == ""

    def test_max_turns_limit(self, store):
        """超过 MAX_TURNS_PER_CONVERSATION 时，最旧的应被删除。"""
        from octoever.conversation.store import MAX_TURNS_PER_CONVERSATION
        conv = store.create()
        for i in range(MAX_TURNS_PER_CONVERSATION + 10):
            store.add_turn(conv.id, f"q{i}", f"SELECT {i}")

        all_turns = store.get_all_turns(conv.id)
        assert len(all_turns) == MAX_TURNS_PER_CONVERSATION

    def test_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp))
            s1 = ConversationStore(file_path=path)
            conv = s1.create(title="初始标题")
            s1.add_turn(conv.id, "持久化测试问题", "SELECT 1")

            s2 = ConversationStore(file_path=path)
            found = s2.get(conv.id)
            # 第一轮问题自动成为标题
            assert found.title == "持久化测试问题"
            turns = s2.get_all_turns(conv.id)
            assert len(turns) == 1
            assert turns[0].question == "持久化测试问题"

    def test_turn_to_dict(self):
        from octoever.conversation.store import ConversationTurn
        turn = ConversationTurn(
            id="t1", conversation_id="c1",
            question="test", sql="SELECT 1", created_at="2024-01-01",
        )
        d = turn.to_dict()
        assert d["id"] == "t1"
        assert d["question"] == "test"

    def test_turn_from_dict(self):
        from octoever.conversation.store import ConversationTurn
        d = {"id": "t2", "conversation_id": "c2", "question": "q", "sql": "SELECT 2", "created_at": ""}
        turn = ConversationTurn.from_dict(d)
        assert turn.id == "t2"
        assert turn.sql == "SELECT 2"


# ═══════════════════════════════════════════════════════════
# 变异装置（`.venv/bin/python scripts/mutate.py tests/test_conversation.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    # 上下文轮次不再收 meta 轮 ⇒「这张表」在改写阶段没有指代来源
    ("C1 上下文轮次丢掉 meta 轮", "src/octoever/conversation/store.py",
     'if (t.sql or "").strip() or t.analysis_type in ("rag", "meta")][-limit:]',
     'if (t.sql or "").strip() or t.analysis_type in ("rag",)][-limit:]',
     "tests/test_conversation.py::TestConversationStore"
     "::test_context_turns_include_meta_but_query_turns_do_not"),
]

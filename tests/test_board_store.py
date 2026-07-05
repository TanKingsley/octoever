"""业务看板存储测试 —— Board CRUD + Card 管理。"""

import tempfile
from pathlib import Path

import pytest

from octoever.utils.board_store import Board, BoardCard, BoardStore


@pytest.fixture
def store():
    """创建看板存储实例（使用临时文件）。"""
    import threading
    tmpdir = tempfile.mkdtemp()
    data_dir = Path(tmpdir) / "data" / "default"
    data_dir.mkdir(parents=True, exist_ok=True)
    s = BoardStore.__new__(BoardStore)
    s._path = data_dir / "boards.json"
    s._lock = threading.Lock()
    s._boards = []
    s._loaded = False
    yield s


class TestBoardCRUD:
    def test_create_board(self, store):
        b = store.create_board(name="销售看板")
        assert b.name == "销售看板"
        assert len(b.id) >= 8
        assert len(store.list_boards()) == 1

    def test_list_boards_empty(self, store):
        assert store.list_boards() == []

    def test_get_board(self, store):
        b = store.create_board(name="Test")
        found = store.get_board(b.id)
        assert found is not None
        assert found.name == "Test"

    def test_get_board_not_found(self, store):
        assert store.get_board("nonexistent") is None

    def test_delete_board(self, store):
        b = store.create_board(name="ToDelete")
        assert store.delete_board(b.id) is True
        assert len(store.list_boards()) == 0

    def test_add_card_to_board(self, store):
        b = store.create_board(name="With Cards")
        card = store.add_card(b.id, question="月销售额", sql="SELECT SUM(total) FROM orders")
        assert card is not None
        assert card.question == "月销售额"
        # Reload board to verify card is saved
        board = store.get_board(b.id)
        assert board is not None
        assert len(board.cards) == 1

    def test_delete_card_from_board(self, store):
        b = store.create_board(name="Card Test")
        card = store.add_card(b.id, question="Q", sql="SELECT 1")
        assert store.delete_card(b.id, card.id) is True
        board = store.get_board(b.id)
        assert board is not None
        assert len(board.cards) == 0


class TestBoardCardDataclass:
    def test_card_to_dict(self):
        c = BoardCard(id="c1", question="Q", sql="SELECT 1", chart_type="pie")
        d = c.to_dict()
        assert d["chart_type"] == "pie"
        assert d["question"] == "Q"

    def test_card_from_dict(self):
        d = {"id": "c1", "question": "Q", "sql": "SELECT 1", "chart_type": "bar",
             "x_col": 0, "y_col": 1, "width": 2, "position": 0, "created_at": ""}
        c = BoardCard.from_dict(d)
        assert c.id == "c1"
        assert c.chart_type == "bar"

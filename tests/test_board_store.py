"""业务看板存储测试 —— Board CRUD + Card 管理 + 策展属性(owner/可见性/发布状态)。"""

import pytest

from octoever.utils.board_store import (
    Board,
    BoardCard,
    BoardStore,
    board_can_edit,
    board_can_see,
)


@pytest.fixture
def store():
    """创建看板存储实例（meta DB 后端）。"""
    yield BoardStore(tenant_id="test-board")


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


def _mk(**kw):
    kw.setdefault("id", "b1")
    kw.setdefault("name", "B")
    return Board(**kw)


class TestBoardSeeMatrix:
    """board_can_see 纯函数矩阵：admin/owner 恒见；草稿仅数据团队；private 仅 owner；role 按白名单。"""

    def test_admin_and_super_always_see(self):
        b = _mk(owner="alice", visibility="private", status="draft")
        assert board_can_see(b, "root", "admin") is True
        assert board_can_see(b, "root", "super_admin") is True

    def test_owner_always_sees(self):
        b = _mk(owner="alice", visibility="private", status="draft")
        assert board_can_see(b, "alice", "viewer") is True  # owner 即使 viewer 角色也可见

    def test_draft_only_data_team(self):
        b = _mk(owner="alice", status="draft")
        assert board_can_see(b, "bob", "viewer") is False
        assert board_can_see(b, "bob", "editor") is True
        assert board_can_see(b, "bob", "analyst") is True

    def test_private_only_owner(self):
        b = _mk(owner="alice", visibility="private")
        assert board_can_see(b, "bob", "editor") is False
        assert board_can_see(b, "bob", "admin") is True
        assert board_can_see(b, "alice", "viewer") is True

    def test_role_whitelist(self):
        b = _mk(owner="alice", visibility="role", visible_roles=["viewer"])
        assert board_can_see(b, "bob", "viewer") is True
        assert board_can_see(b, "bob", "editor") is False
        # 白名单为空 → 谁都不符合（除 owner/admin）
        b2 = _mk(owner="alice", visibility="role", visible_roles=[])
        assert board_can_see(b2, "bob", "viewer") is False

    def test_team_and_legacy_ownerless_everyone_sees(self):
        assert board_can_see(_mk(visibility="team"), "bob", "viewer") is True
        assert board_can_see(_mk(owner=""), "bob", "viewer") is True  # 历史无主


class TestBoardEditMatrix:
    """board_can_edit 纯函数矩阵：admin/owner 恒可；历史无主 editor+ 可。"""

    def test_admin_and_owner_can_edit(self):
        b = _mk(owner="alice")
        assert board_can_edit(b, "root", "admin") is True
        assert board_can_edit(b, "alice", "viewer") is True  # owner 即使低角色也可编辑

    def test_non_owner_other_owner_cannot(self):
        b = _mk(owner="alice")
        assert board_can_edit(b, "bob", "admin") is True
        assert board_can_edit(b, "bob", "editor") is False
        assert board_can_edit(b, "bob", "viewer") is False

    def test_legacy_ownerless_editor_plus(self):
        b = _mk(owner="")
        assert board_can_edit(b, "editor1", "editor") is True
        assert board_can_edit(b, "analyst1", "analyst") is True
        assert board_can_edit(b, "viewer1", "viewer") is False
        assert board_can_edit(b, "bob", "user") is False  # 未知角色视为最低


class TestBoardOwnership:
    """store 层：创建写 owner/可见性/状态；list 按可见性过滤；无参路径向后兼容。"""

    def test_create_writes_owner_and_defaults(self, store):
        b = store.create_board(name="销售看板", owner="alice")
        assert b.owner == "alice"
        assert b.visibility == "team"
        assert b.status == "published"
        assert b.visible_roles == []
        got = store.get_board(b.id)
        assert got.owner == "alice"
        assert got.visibility == "team"
        assert got.status == "published"

    def test_create_legacy_no_owner(self, store):
        b = store.create_board(name="历史看板")
        assert b.owner == ""

    def test_list_filtered_by_visibility_status_owner(self, store):
        store.create_board(name="公开", owner="alice")                                    # team+published
        store.create_board(name="草稿", owner="bob", status="draft")                      # team+draft
        store.create_board(name="角色", owner="carol", visibility="role", visible_roles=["viewer"])
        store.create_board(name="私密", owner="dave", visibility="private")

        # viewer：公开 + 角色(白名单含viewer)；看不到草稿/私密
        names_viewer = {b.name for b in store.list_boards("eve", "viewer")}
        assert names_viewer == {"公开", "角色"}
        # editor：公开 + 草稿；看不到角色(viewer白名单) / 私密
        names_editor = {b.name for b in store.list_boards("eve", "editor")}
        assert names_editor == {"公开", "草稿"}
        # admin 全见
        assert len(store.list_boards("root", "admin")) == 4

    def test_list_no_args_backward_compat(self, store):
        store.create_board(name="A", owner="alice")
        store.create_board(name="B", owner="bob", visibility="private", status="draft")
        assert len(store.list_boards()) == 2

    def test_owner_always_in_list(self, store):
        # 私密看板 owner 即使在 viewer 角色也可见
        store.create_board(name="私密", owner="alice", visibility="private")
        names = {b.name for b in store.list_boards("alice", "viewer")}
        assert names == {"私密"}

    def test_update_board_curation_fields(self, store):
        b = store.create_board(name="T", owner="alice")
        assert store.update_board(b.id, visibility="role", visible_roles=["viewer"], status="draft") is True
        got = store.get_board(b.id)
        assert got.visibility == "role"
        assert got.visible_roles == ["viewer"]
        assert got.status == "draft"


class TestBoardGalleryFields:
    """画廊元数据：description/sort_order 往返、缺省递增、list 排序、update 持久化。"""

    def test_create_with_description_and_sort_order(self, store):
        b = store.create_board(name="经营日报", owner="alice",
                               description="每日GMV/订单趋势", sort_order=5)
        assert b.description == "每日GMV/订单趋势"
        assert b.sort_order == 5
        got = store.get_board(b.id)
        assert got.description == "每日GMV/订单趋势"
        assert got.sort_order == 5

    def test_defaults_empty_and_auto_increment(self, store):
        a = store.create_board(name="A", owner="alice")
        assert a.description == ""
        assert a.sort_order == 1
        b = store.create_board(name="B", owner="alice")
        assert b.sort_order == 2

    def test_explicit_zero_sort_order_respected(self, store):
        b = store.create_board(name="Z", owner="alice", sort_order=0)
        assert b.sort_order == 0

    def test_list_ordered_by_sort_order(self, store):
        store.create_board(name="A", owner="a", sort_order=1)
        store.create_board(name="B", owner="b", sort_order=0)
        store.create_board(name="C", owner="c", sort_order=2)
        names = [b.name for b in store.list_boards()]
        assert names == ["B", "A", "C"]

    def test_same_sort_order_breaks_by_updated_at_desc(self, store):
        import datetime
        a = store.create_board(name="A", owner="a", sort_order=5)
        b = store.create_board(name="B", owner="b", sort_order=5)
        assert store.update_board(b.id, updated_at=datetime.datetime.now() + datetime.timedelta(hours=1)) is True
        names = [x.name for x in store.list_boards()]
        assert names == ["B", "A"]

    def test_update_board_description_sort_order(self, store):
        b = store.create_board(name="T", owner="alice")
        assert store.update_board(b.id, description="新描述", sort_order=9) is True
        got = store.get_board(b.id)
        assert got.description == "新描述"
        assert got.sort_order == 9

    def test_from_dict_roundtrip_new_fields(self):
        d = {"id": "b1", "name": "N", "description": "desc", "sort_order": 3, "cards": []}
        b = Board.from_dict(d)
        assert b.description == "desc"
        assert b.sort_order == 3
        out = b.to_dict()
        assert out["description"] == "desc"
        assert out["sort_order"] == 3

"""看板 API 测试 —— owner / 可见范围 / 发布状态 权限。"""

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

USERS = [("admin", "admin"), ("editor1", "editor"), ("viewer1", "viewer"), ("viewer2", "viewer")]


@pytest.fixture
def tokens():
    """创建不同角色用户并签发 token。"""
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-board-tests"
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    for u, role in USERS:
        UserStore().create(u, "Board@12345", "default", role=role)
    return {u: create_token(u, "default", r) for u, r in USERS}


@pytest.fixture
def client(tokens):
    def _c(role: str):
        return TestClient(app, headers={"Authorization": f"Bearer {tokens[role]}"})
    return _c


def _post_board(c, name, **kw):
    return c.post("/api/v1/boards", json={"name": name, **kw})


class TestBoardCreate:
    def test_create_writes_owner_and_defaults(self, client):
        c = client("editor1")
        r = _post_board(c, "销售看板")
        assert r.status_code == 200
        data = r.json()
        assert data["owner"] == "editor1"
        assert data["visibility"] == "team"
        assert data["status"] == "published"
        assert data["visible_roles"] == []

    def test_create_respects_custom_visibility(self, client):
        c = client("editor1")
        r = _post_board(c, "仅业务", visibility="role", visible_roles=["viewer"], status="draft")
        assert r.status_code == 200
        data = r.json()
        assert data["visibility"] == "role"
        assert data["visible_roles"] == ["viewer"]
        assert data["status"] == "draft"

    def test_viewer_cannot_create(self, client):
        r = _post_board(client("viewer1"), "越权看板")
        assert r.status_code == 403


class TestBoardListVisibility:
    def _seed(self, client):
        c = client("admin")
        _post_board(c, "公开")                                                  # team + published
        _post_board(c, "草稿", status="draft")                                   # team + draft
        _post_board(c, "角色", visibility="role", visible_roles=["viewer"])      # role + published
        _post_board(c, "私密", visibility="private")                             # private + published

    def test_viewer_sees_published_and_role_whitelist(self, client):
        self._seed(client)
        names = {b["name"] for b in client("viewer1").get("/api/v1/boards").json()}
        assert names == {"公开", "角色"}  # 看不到草稿/私密

    def test_editor_sees_draft_but_not_role_whitelist(self, client):
        self._seed(client)
        names = {b["name"] for b in client("editor1").get("/api/v1/boards").json()}
        assert names == {"公开", "草稿"}  # 角色白名单=viewer，editor 不在其中；私密不可见

    def test_admin_sees_all(self, client):
        self._seed(client)
        assert len(client("admin").get("/api/v1/boards").json()) == 4


class TestBoardEditPermission:
    def test_non_owner_cannot_edit(self, client):
        bid = _post_board(client("admin"), "管理员的看板").json()["id"]
        r = client("editor1").put(f"/api/v1/boards/{bid}", json={"name": "改名"})
        assert r.status_code == 403
        assert client("viewer1").put(f"/api/v1/boards/{bid}", json={"name": "改名"}).status_code == 403
        # admin 可改
        assert client("admin").put(f"/api/v1/boards/{bid}", json={"name": "管理员的看板v2"}).status_code == 200

    def test_owner_can_edit_visibility_and_status(self, client):
        bid = _post_board(client("editor1"), "我的看板").json()["id"]
        r = client("editor1").put(
            f"/api/v1/boards/{bid}", json={"visibility": "role", "visible_roles": ["viewer"], "status": "draft"})
        assert r.status_code == 200
        # 发布为草稿 → viewer 列表不可见
        names = {b["name"] for b in client("viewer1").get("/api/v1/boards").json()}
        assert "我的看板" not in names
        # 重新发布 → viewer 可见
        client("editor1").put(f"/api/v1/boards/{bid}", json={"status": "published"})
        names = {b["name"] for b in client("viewer1").get("/api/v1/boards").json()}
        assert "我的看板" in names

    def test_legacy_ownerless_editor_editable_viewer_403(self, client):
        from octoever.utils.board_store import get_board_store
        legacy = get_board_store("default").create_board(name="历史无主")  # owner 空 = 全员可见
        bid = legacy.id
        # 历史无主：editor+ 可编辑
        assert client("editor1").put(f"/api/v1/boards/{bid}", json={"name": "历史无主·改名"}).status_code == 200
        # viewer 不可编辑
        assert client("viewer1").put(f"/api/v1/boards/{bid}", json={"name": "x"}).status_code == 403
        # viewer 仍可见（team 语义）
        names = {b["name"] for b in client("viewer1").get("/api/v1/boards").json()}
        assert "历史无主·改名" in names

    def test_non_owner_cannot_delete(self, client):
        bid = _post_board(client("admin"), "要删的看板").json()["id"]
        assert client("editor1").delete(f"/api/v1/boards/{bid}").status_code == 403
        assert client("admin").delete(f"/api/v1/boards/{bid}").status_code == 200


class TestBoardGalleryApi:
    """画廊元数据：description/sort_order 的 POST/PUT 持久化、list 排序、DELETE 持久删除。"""

    def test_create_echoes_description_and_sort_order(self, client):
        c = client("editor1")
        r = _post_board(c, "经营日报", description="每日GMV趋势", sort_order=3)
        assert r.status_code == 200
        data = r.json()
        assert data["description"] == "每日GMV趋势"
        assert data["sort_order"] == 3

    def test_create_default_sort_order_auto(self, client):
        # 缺省 sort_order 由后端自动 max+1，返回非 0
        r = _post_board(client("editor1"), "默认排序")
        assert r.status_code == 200
        assert r.json()["sort_order"] >= 1

    def test_put_updates_description_sort_order(self, client):
        c = client("editor1")
        bid = _post_board(c, "我的看板").json()["id"]
        r = c.put(f"/api/v1/boards/{bid}", json={"description": "更新后的描述", "sort_order": 7})
        assert r.status_code == 200
        found = next(b for b in client("editor1").get("/api/v1/boards").json() if b["id"] == bid)
        assert found["description"] == "更新后的描述"
        assert found["sort_order"] == 7

    def test_list_ordered_by_sort_order(self, client):
        c = client("admin")
        _post_board(c, "C", sort_order=2)
        _post_board(c, "A", sort_order=0)
        _post_board(c, "B", sort_order=1)
        names = [b["name"] for b in client("admin").get("/api/v1/boards").json()]
        assert names == ["A", "B", "C"]

    def test_viewer_cannot_put_description(self, client):
        bid = _post_board(client("admin"), "管理员的看板").json()["id"]
        r = client("viewer1").put(f"/api/v1/boards/{bid}", json={"description": "越权改描述"})
        assert r.status_code == 403

    def test_delete_persists(self, client):
        c = client("admin")
        bid = _post_board(c, "待删看板").json()["id"]
        assert c.delete(f"/api/v1/boards/{bid}").status_code == 200
        names = {b["name"] for b in client("admin").get("/api/v1/boards").json()}
        assert "待删看板" not in names


class TestBoardResultsVisibility:
    def test_viewer_cannot_read_draft_results(self, client):
        c = client("admin")
        bid = _post_board(c, "草稿看板", status="draft").json()["id"]
        card = c.post(f"/api/v1/boards/{bid}/cards", json={"question": "Q", "sql": "SELECT 1"}).json()
        # 数据团队(editor)可读草稿结果
        r = client("editor1").get(f"/api/v1/boards/{bid}/results", params={"card_ids": card["id"]})
        assert r.status_code == 200
        # viewer 不可见草稿 → 403
        r = client("viewer1").get(f"/api/v1/boards/{bid}/results", params={"card_ids": card["id"]})
        assert r.status_code == 403

    def test_team_published_results_viewer_can_read(self, client):
        c = client("admin")
        bid = _post_board(c, "公开看板").json()["id"]
        card = c.post(f"/api/v1/boards/{bid}/cards", json={"question": "Q", "sql": "SELECT 1"}).json()
        r = client("viewer1").get(f"/api/v1/boards/{bid}/results", params={"card_ids": card["id"]})
        assert r.status_code == 200

    def test_viewer_cannot_add_card(self, client):
        bid = _post_board(client("admin"), "公开看板").json()["id"]
        r = client("viewer1").post(f"/api/v1/boards/{bid}/cards", json={"question": "Q", "sql": "SELECT 1"})
        assert r.status_code == 403

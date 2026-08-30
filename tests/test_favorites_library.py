"""问题库测试 —— favorites 加 published 发布开关 + GET /favorites/library 端点。

问题库 = 收藏表的「已发布」子集：收藏本就租户共享（无 owner），
editor+ 在收藏面板打发布，业务(viewer)在 board.html 问题库页浏览并点击跳工作台执行。
默认 published=0 = 策展准入制（存量不自动进库）。复用 favorites 单一数据源。
"""

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

USERS = [("editor1", "editor"), ("viewer1", "viewer")]


@pytest.fixture
def tokens():
    """创建不同角色用户并签发 token。"""
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-lib-tests"
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    for u, role in USERS:
        UserStore().create(u, "Lib@12345", "default", role=role)
    return {u: create_token(u, "default", r) for u, r in USERS}


@pytest.fixture
def client(tokens):
    def _c(role: str):
        return TestClient(app, headers={"Authorization": f"Bearer {tokens[role]}"})
    return _c


@pytest.fixture
def store():
    from octoever.utils.favorites_store import get_favorites_store
    return get_favorites_store("default")


def _seed(store):
    """两条草稿 + 两条已发布收藏，分布在两个分组。"""
    store.add("本月销售额趋势", "本月销售额趋势如何", "SELECT month, SUM(total) FROM orders GROUP BY month",
              group="经营分析", published=True)
    store.add("上月成交订单数", "上月有多少成交订单", "SELECT COUNT(*) FROM orders WHERE status='completed'",
              group="经营分析")
    store.add("毛利率月度变化", "毛利率月度变化趋势", "SELECT month, (revenue-cost)/revenue FROM orders GROUP BY month",
              group="财务", published=True)
    store.add("待整理草稿", "随便看看", "SELECT 1", group="默认")


class TestFavoritePublished:
    """store 层：published 默认值与持久化 / 过滤。"""

    def test_add_defaults_draft(self):
        store = _Fav()
        f = store.add("问题", "问题内容", "SELECT 1")
        assert f.published is False

    def test_add_published_persists(self):
        store = _Fav()
        store.add("已发布", "问题A", "SELECT 1", published=True)
        s2 = _Fav()
        rows = s2.list_all(published=True)
        assert len(rows) == 1
        assert rows[0].published is True
        assert rows[0].name == "已发布"

    def test_list_all_filters_published(self):
        store = _Fav()
        store.add("发布", "问题A", "SELECT 1", published=True)
        store.add("草稿", "问题B", "SELECT 2")
        assert len(store.list_all(published=True)) == 1
        assert len(store.list_all(published=False)) == 1
        assert len(store.list_all()) == 2

    def test_update_published_flag(self):
        store = _Fav()
        f = store.add("问题", "问题内容", "SELECT 1")
        store.update(f.id, published=True)
        s2 = _Fav()
        assert s2.get(f.id).published is True
        s2.update(f.id, published=False)
        assert s2.get(f.id).published is False


class _Fav:
    """独立租户的 store 工厂，避免与其他测试共用 default 收藏。"""
    def __init__(self):
        from octoever.utils.favorites_store import FavoritesStore
        self._s = FavoritesStore(tenant_id="test-fav-lib")

    def add(self, *a, **k):
        return self._s.add(*a, **k)

    def list_all(self, **k):
        return self._s.list_all(**k)

    def get(self, fid):
        return self._s.get(fid)

    def update(self, fid, **k):
        return self._s.update(fid, **k)


class TestLibraryEndpoint:
    """API 层：library 只返回已发布收藏并分组。"""

    def test_returns_only_published_grouped(self, client, store):
        _seed(store)
        r = client("viewer1").get("/api/v1/favorites/library")
        assert r.status_code == 200
        d = r.json()
        names = [f["name"] for f in d["items"]]
        assert "本月销售额趋势" in names
        assert "毛利率月度变化" in names
        assert "上月成交订单数" not in names          # 草稿不进问题库
        assert "待整理草稿" not in names
        assert d["total"] == 2
        assert d["published_only"] is True
        assert {g["name"] for g in d["groups"]} == {"经营分析", "财务"}
        g0 = next(g for g in d["groups"] if g["name"] == "经营分析")
        assert g0["count"] == 1
        f0 = next(f for f in d["items"] if f["name"] == "本月销售额趋势")
        assert f0["question"].startswith("本月销售额")
        assert f0["sql"].startswith("SELECT month")

    def test_empty_library(self, client, store):
        d = client("viewer1").get("/api/v1/favorites/library").json()
        assert d["items"] == []
        assert d["groups"] == []
        assert d["total"] == 0

    def test_viewer_can_read(self, client, store):
        _seed(store)
        assert client("viewer1").get("/api/v1/favorites/library").status_code == 200

    def test_publish_requires_editor(self, client, store):
        f = store.add("待发布", "问题", "SELECT 1")
        # viewer 无策展权限 → 403
        assert client("viewer1").put(f"/api/v1/favorites/{f.id}/published",
                                     json={"published": True}).status_code == 403
        # editor 可发布
        r = client("editor1").put(f"/api/v1/favorites/{f.id}/published",
                                  json={"published": True})
        assert r.status_code == 200
        assert r.json()["published"] is True
        # 发布后进问题库
        assert f.name in [x["name"] for x in client("viewer1").get("/api/v1/favorites/library").json()["items"]]

    def test_unpublish_removes_from_library(self, client, store):
        f = store.add("即将下架", "问题", "SELECT 1", published=True)
        assert client("viewer1").get("/api/v1/favorites/library").json()["total"] == 1
        client("editor1").put(f"/api/v1/favorites/{f.id}/published", json={"published": False})
        assert client("viewer1").get("/api/v1/favorites/library").json()["total"] == 0

    def test_delete_published_favorite_protected(self, client, store):
        f = store.add("精选问题", "问题", "SELECT 1", published=True)
        # viewer 删除已发布收藏 → 403（保护策展库）
        assert client("viewer1").delete(f"/api/v1/favorites/{f.id}").status_code == 403
        # editor 可删除
        assert client("editor1").delete(f"/api/v1/favorites/{f.id}").status_code == 200
        assert client("viewer1").get("/api/v1/favorites/library").json()["total"] == 0

    def test_delete_draft_favorite_open(self, client, store):
        f = store.add("草稿", "问题", "SELECT 1")
        assert client("viewer1").delete(f"/api/v1/favorites/{f.id}").status_code == 200

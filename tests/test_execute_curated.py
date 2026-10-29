"""点选即查端点 /api/v1/execute-curated 测试。

验证「viewer 只能执行已发布策展来源」的安全边界：
- 问题库收藏：仅已发布 → 200；未发布/跨租户 → 404
- 看板卡片：仅 board_can_see 通过的看板 → 200；草稿/私密/他人不可见 → 403
- 永不接受前端任意 SQL（/execute 保持 analyst+ 不动，这里只测策展端点本身）
- 执行器用 fake spy：精确断言「到达执行器的 SQL = 策展来源的 SQL」，不依赖真实 DB 接线
"""

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

USERS = [("admin", "admin"), ("editor1", "editor"),
         ("viewer1", "viewer"), ("viewer2", "viewer")]

FAV_SQL = "SELECT name, COUNT(*) AS cnt FROM users GROUP BY name"
CARD_SQL = "SELECT name, COUNT(*) AS cnt FROM users GROUP BY name ORDER BY cnt DESC"


class _FakeResult:
    def __init__(self, columns=None, rows=None, error=None, truncated=False):
        self.success = error is None
        self.columns = columns or []
        self.rows = rows or []
        self.row_count = len(self.rows)
        self.truncated = truncated
        self.error = error


class _FakeExecutor:
    """记录到达执行器的 SQL，返回固定结果。

    `guards` 收的是成本闸判形状的那份（🔴 必须是**行级权限注入之前**的原文）。
    """
    def __init__(self):
        self.calls: list[str] = []
        self.guards: list[str | None] = []

    async def execute_async(self, sql, max_rows=None, *, guard_sql=None):
        self.calls.append(sql)
        self.guards.append(guard_sql)
        return _FakeResult(columns=["部门", "人数"],
                           rows=[["工程", 10], ["市场", 5]])


@pytest.fixture
def tokens():
    """创建不同角色用户并签发 token。"""
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-curated"
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    for u, role in USERS:
        UserStore().create(u, "Curated@12345", "default", role=role)
    return {u: create_token(u, "default", r) for u, r in USERS}


@pytest.fixture
def executor():
    return _FakeExecutor()


@pytest.fixture
def client(tokens, executor, monkeypatch):
    """TestClient + 把 execute-curated 的执行器换成 fake spy。

    ⚠️ 接缝在 `utils/curated_exec.py`（卡片取数的**唯一实现**，定时日报也走它）：
    替的是那一份，⛔ 不是 `routes_query` 里的同名再导出 —— 后者是"两份实现"的开头。
    """
    monkeypatch.setattr("octoever.utils.curated_exec.get_executor",
                        lambda tenant_id="default", **kw: executor)

    def _c(role: str | None):
        headers = {} if role is None else {"Authorization": f"Bearer {tokens[role]}"}
        return TestClient(app, headers=headers)

    return _c


# ── 种数据 ──

def _seed_favorite(published: bool = True, tenant: str = "default"):
    from octoever.utils.favorites_store import get_favorites_store
    fav = get_favorites_store(tenant).add(
        name="部门人数", question="各部门分别有多少人？", sql=FAV_SQL,
        group="默认", published=published)
    return fav.id


def _seed_card(board_kw: dict, tenant: str = "default"):
    from octoever.utils.board_store import get_board_store
    store = get_board_store(tenant)
    board = store.create_board(name=board_kw.get("name", "看板"),
                               owner=board_kw.get("owner", "editor1"),
                               visibility=board_kw.get("visibility", "team"),
                               visible_roles=board_kw.get("visible_roles", []),
                               status=board_kw.get("status", "published"))
    card = store.add_card(board.id, question="各部门人数 TOP", sql=CARD_SQL,
                          chart_type="bar", x_col=0, y_col=1)
    return board.id, card.id


# ── 问题库收藏来源 ──

class TestFavoriteSource:
    def test_viewer_executes_published_favorite(self, client, executor):
        fav_id = _seed_favorite(published=True)
        r = client("viewer1").post("/api/v1/execute-curated",
                                   json={"source_type": "favorite", "favorite_id": fav_id})
        assert r.status_code == 200
        data = r.json()
        assert data["executed"] is True
        assert data["columns"] == ["部门", "人数"]
        assert data["row_count"] == 2
        assert data["question"] == "各部门分别有多少人？"
        assert executor.calls == [FAV_SQL]  # 到达执行器的正是收藏里的 SQL

    def test_unpublished_favorite_404_for_viewer(self, client, executor):
        fav_id = _seed_favorite(published=False)
        r = client("viewer1").post("/api/v1/execute-curated",
                                   json={"source_type": "favorite", "favorite_id": fav_id})
        assert r.status_code == 404
        assert executor.calls == []  # 未发布 → 根本不执行

    def test_cross_tenant_favorite_404(self, client, executor):
        fav_id = _seed_favorite(published=True, tenant="other_tenant")
        # viewer1 在 default 租户，favorite 在 other_tenant → 租户作用域 store 查不到
        r = client("viewer1").post("/api/v1/execute-curated",
                                   json={"source_type": "favorite", "favorite_id": fav_id})
        assert r.status_code == 404
        assert executor.calls == []

    def test_missing_favorite_id_400(self, client, executor):
        r = client("viewer1").post("/api/v1/execute-curated",
                                   json={"source_type": "favorite"})
        assert r.status_code == 400


# ── 看板卡片来源 ──

class TestCardSource:
    def test_viewer_executes_card_on_visible_board(self, client, executor):
        bid, cid = _seed_card({"name": "公开看板", "owner": "editor1",
                               "visibility": "team", "status": "published"})
        r = client("viewer1").post("/api/v1/execute-curated",
                                   json={"source_type": "card", "board_id": bid, "card_id": cid})
        assert r.status_code == 200
        data = r.json()
        assert data["executed"] is True
        assert data["row_count"] == 2
        assert executor.calls == [CARD_SQL]
        # 🔴 成本闸判形状那份必须显式传（本用例没有行级策略 ⇒ 与执行版相同）。
        #    漏传 ⇒ `guards == [None]` ⇒ 有策略的数据源上防护会拿注入版判 FALSE。
        assert executor.guards == [CARD_SQL], executor.guards

    def test_viewer_executes_card_on_role_whitelist_board(self, client, executor):
        bid, cid = _seed_card({"name": "角色看板", "owner": "editor1",
                               "visibility": "role", "visible_roles": ["viewer"],
                               "status": "published"})
        r = client("viewer1").post("/api/v1/execute-curated",
                                   json={"source_type": "card", "board_id": bid, "card_id": cid})
        assert r.status_code == 200

    def test_viewer_draft_board_card_403(self, client, executor):
        bid, cid = _seed_card({"name": "草稿看板", "owner": "editor1",
                               "visibility": "team", "status": "draft"})
        r = client("viewer1").post("/api/v1/execute-curated",
                                   json={"source_type": "card", "board_id": bid, "card_id": cid})
        assert r.status_code == 403
        assert executor.calls == []

    def test_viewer_private_board_card_403(self, client, executor):
        bid, cid = _seed_card({"name": "私密看板", "owner": "editor1",
                               "visibility": "private", "status": "published"})
        r = client("viewer1").post("/api/v1/execute-curated",
                                   json={"source_type": "card", "board_id": bid, "card_id": cid})
        assert r.status_code == 403
        assert executor.calls == []

    def test_editor_can_run_draft_board_card(self, client, executor):
        bid, cid = _seed_card({"name": "草稿看板", "owner": "editor1",
                               "visibility": "team", "status": "draft"})
        r = client("editor1").post("/api/v1/execute-curated",
                                   json={"source_type": "card", "board_id": bid, "card_id": cid})
        assert r.status_code == 200

    def test_unknown_card_in_board_404(self, client, executor):
        bid, _ = _seed_card({"name": "公开看板", "owner": "editor1",
                             "visibility": "team", "status": "published"})
        r = client("viewer1").post("/api/v1/execute-curated",
                                   json={"source_type": "card", "board_id": bid, "card_id": "no-such"})
        assert r.status_code == 404

    def test_unknown_board_404(self, client, executor):
        r = client("viewer1").post("/api/v1/execute-curated",
                                   json={"source_type": "card", "board_id": "nope", "card_id": "nope"})
        assert r.status_code == 404


# ── 通用守卫 ──

class TestGuard:
    def test_anonymous_401(self, client, executor):
        r = client(None).post("/api/v1/execute-curated",
                              json={"source_type": "favorite", "favorite_id": "x"})
        assert r.status_code == 401

    def test_invalid_source_type_400(self, client, executor):
        r = client("viewer1").post("/api/v1/execute-curated",
                                   json={"source_type": "sql", "sql": "SELECT 1"})
        assert r.status_code == 400

    def test_endpoint_rejects_arbitrary_sql(self, client, executor):
        """端点结构上不接受前端传 SQL：传 sql 字段也不被使用，仍按来源解析。"""
        fav_id = _seed_favorite(published=True)
        r = client("viewer1").post("/api/v1/execute-curated",
                                   json={"source_type": "favorite", "favorite_id": fav_id,
                                         "sql": "SELECT malicious FROM evil"})
        assert r.status_code == 200
        assert executor.calls == [FAV_SQL]  # 用的是收藏里的 SQL，忽略前端 sql

    def test_validation_error_returns_validation_errors(self, client, executor):
        """SQL 语法不合法：与 /execute 一致返回 validation_errors（200），不执行。"""
        from octoever.utils.favorites_store import get_favorites_store
        fav = get_favorites_store("default").add(
            name="坏 SQL", question="问题", sql="SELEC 1 FROM", published=True)
        r = client("viewer1").post("/api/v1/execute-curated",
                                   json={"source_type": "favorite", "favorite_id": fav.id})
        assert r.status_code == 200
        data = r.json()
        assert data["executed"] is False
        assert data["validation_errors"]
        assert executor.calls == []


# ═══════════════════════════════════════════════════════════
# 变异（`python scripts/mutate.py tests/test_execute_curated.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("U1 不传判形状的原文（有 RLS 的数据源上成本闸永不生效）",
     "src/octoever/utils/curated_exec.py",
     "    result = await executor.execute_async(exec_sql, guard_sql=sql)",
     "    result = await executor.execute_async(exec_sql)",
     "tests/test_execute_curated.py::TestCardSource::test_viewer_executes_card_on_visible_board"),
]

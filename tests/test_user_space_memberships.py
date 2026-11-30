"""用户 × 空间成员关系（2026-11-30）：同一用户多空间不同角色。

判据集中在**会静默错**的五处：

1. 登录仍用全局 `User.role` ⇒ 用户在 B 空间拿到 A 空间的权限；
2. `switch-tenant` 不换角色 ⇒ 切换后界面说 analyst、后端还是 editor；
3. `refresh` 相信旧 token 的 role ⇒ 成员被降权后旧权限又续 24 小时；
4. 后台回环令牌用全局角色 ⇒ 任务以别的空间权限跑；
5. 管理员改「角色/空间」不碰成员表 ⇒ 登录读不到新值，界面改了个寂寞。

⚠️ 只跑本文件：`pytest tests/test_user_space_memberships.py --no-cov`
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

PW = "Membership@123"
SECRET = "membership-test-secret-0123456789"


def _seed():
    import octoever.config as _cfg
    from octoever.auth.user_store import UserStore
    from octoever.utils.tenant_store import get_tenant_store

    _cfg.settings.jwt_secret = SECRET
    _cfg.settings.test_auth_bypass = ""
    ts = get_tenant_store()
    ts.create("sp_a", "情报空间")
    ts.create("sp_b", "港口空间")
    ts.create("sp_c", "无成员空间")
    store = UserStore()
    store.create("multi", PW, "sp_a", ["sp_a", "sp_b"], role="editor")
    # 初始 create 写成 editor；按空间改成 analyst / editor。
    store.set_membership("multi", "sp_a", role="analyst",
                         department="情报研判部")
    store.set_membership("multi", "sp_b", role="editor",
                         department="港口业务部")
    return store


@pytest.fixture
def client():
    _seed()
    from octoever.main import app
    return TestClient(app)


def _login(client: TestClient, tenant: str | None = None) -> dict:
    r = client.post("/api/v1/auth/login",
                    json={"username": "multi", "password": PW})
    assert r.status_code == 200, r.text
    body = r.json()
    if tenant:
        r = client.post("/api/v1/auth/switch-tenant",
                        json={"tenant_id": tenant},
                        headers={"Authorization": "Bearer " + body["token"]})
        assert r.status_code == 200, r.text
        body = r.json()
    return body


def test_login_uses_membership_role_of_primary_space(client):
    body = _login(client)
    assert body["tenant_id"] == "sp_a"
    assert body["role"] == "analyst", "登录没用主空间成员角色"
    assert body["department"] == "情报研判部"
    assert body["role_label"]


def test_switch_tenant_changes_role_and_department(client):
    body = _login(client, tenant="sp_b")
    assert body["tenant_id"] == "sp_b"
    assert body["role"] == "editor", "切换空间后角色没有跟着换"
    assert body["department"] == "港口业务部"
    prof = client.get("/api/v1/auth/profile",
                      headers={"Authorization": "Bearer " + body["token"]})
    assert prof.status_code == 200, prof.text
    j = prof.json()
    assert j["role"] == "editor"
    assert j["department"] == "港口业务部"
    assert {m["tenant_id"] for m in j["memberships"]} == {"sp_a", "sp_b"}


def test_switch_rejects_space_without_membership(client):
    body = _login(client)
    r = client.post("/api/v1/auth/switch-tenant",
                    json={"tenant_id": "sp_c"},
                    headers={"Authorization": "Bearer " + body["token"]})
    assert r.status_code == 403, r.text


def test_refresh_does_not_trust_old_token_role():
    store = _seed()
    from octoever.auth.jwt_handler import create_token
    from octoever.models.base import get_meta_session
    from octoever.models.core import UserSpaceMembership

    user = store.get("multi")
    # 模拟「成员被降权但 token_version 还没被 bump」：只改成员行。
    s = get_meta_session()
    try:
        row = s.query(UserSpaceMembership).filter(
            UserSpaceMembership.username == "multi",
            UserSpaceMembership.tenant_id == "sp_a").first()
        row.role = "viewer"
        s.commit()
    finally:
        s.close()
    token = create_token("multi", "sp_a", "analyst",
                         token_version=user.token_version)
    from octoever.main import app
    r = TestClient(app).post("/api/v1/auth/refresh", headers={
        "Authorization": "Bearer " + token})
    assert r.status_code == 200, r.text
    assert r.json()["role"] == "viewer", "续签把旧 token 的 analyst 又续了"


def test_create_writes_memberships_for_every_space():
    store = _seed()
    rows = {m["tenant_id"]: m["role"] for m in store.memberships("multi")}
    assert rows == {"sp_a": "analyst", "sp_b": "editor"}


def test_task_token_uses_space_role():
    store = _seed()
    from octoever.auth.jwt_handler import create_task_token
    import jwt

    token = create_task_token("multi", "sp_b")
    payload = jwt.decode(token, SECRET, algorithms=["HS256"])
    assert payload["role"] == "editor", "后台回环令牌用了别的空间/全局角色"
    with pytest.raises(ValueError):
        create_task_token("multi", "sp_c")


def test_department_only_change_does_not_revoke_session():
    """只改部门不能 bump token_version —— 否则管理员保存自己的部门会当场掉线。"""
    store = _seed()
    before = store.get("multi").token_version
    rows = store.memberships("multi")
    rows[0]["department"] = "新部门"
    assert store.set_memberships("multi", rows)
    assert store.get("multi").token_version == before, (
        "只改部门 bump 了 token_version ⇒ 正在编辑自己的管理员被踢下线")
    # 角色变化仍必须 bump
    rows[0]["role"] = "admin"
    assert store.set_memberships("multi", rows)
    assert store.get("multi").token_version > before


def test_admin_role_change_updates_all_memberships():
    store = _seed()
    assert store.set_role_all_spaces("multi", "viewer")
    assert {m["role"] for m in store.memberships("multi")} == {"viewer"}


def test_admin_sync_spaces_keeps_existing_roles_and_adds_new():
    store = _seed()
    store.sync_spaces("multi", ["sp_a", "sp_c"], default_role="viewer")
    rows = {m["tenant_id"]: m["role"] for m in store.memberships("multi")}
    assert rows == {"sp_a": "analyst", "sp_c": "viewer"}, (
        "已有空间角色被整批覆盖了 / 新空间没建成员行")


def test_ensure_backfills_missing_rows_without_overwriting():
    from datetime import datetime

    from octoever.auth.user_store import UserStore
    from octoever.models.base import get_meta_engine, get_meta_session
    from octoever.models.core import User as UserModel
    from octoever.models.utilities import ensure_user_space_memberships_table

    s = get_meta_session()
    try:
        s.add(UserModel(
            username="legacy", password_hash="x", tenant_id="sp_a",
            tenant_ids=["sp_a", "sp_b"], role="analyst",
            created_at=datetime.now()))
        s.commit()
    finally:
        s.close()
    ensure_user_space_memberships_table(get_meta_engine())

    store = UserStore()
    rows = {m["tenant_id"]: m["role"] for m in store.memberships("legacy")}
    assert rows == {"sp_a": "analyst", "sp_b": "analyst"}
    # 上线后人工把 sp_a 改成 editor；再次回填不能按 User.role 覆盖回去。
    store.set_membership("legacy", "sp_a", role="editor")
    ensure_user_space_memberships_table(get_meta_engine())
    rows = {m["tenant_id"]: m["role"] for m in store.memberships("legacy")}
    assert rows["sp_a"] == "editor", "回填把人工改过的空间角色覆盖了"


def _token_client(username: str, tenant: str, role: str) -> TestClient:
    from octoever.auth.jwt_handler import create_token
    from octoever.main import app
    return TestClient(app, headers={
        "Authorization": "Bearer " + create_token(username, tenant, role)})


def test_admin_create_accepts_per_space_memberships():
    _seed()
    from octoever.auth.user_store import UserStore
    UserStore().create("sa_mem", PW, "sp_a", role="super_admin")
    c = _token_client("sa_mem", "sp_a", "super_admin")
    r = c.post("/api/v1/admin/users", json={
        "username": "new_mem", "password": PW,
        "memberships": [
            {"tenant_id": "sp_a", "role": "analyst", "department": "情报部"},
            {"tenant_id": "sp_b", "role": "viewer", "department": "港口部"},
        ],
    })
    assert r.status_code == 200, r.text
    rows = {m["tenant_id"]: m for m in r.json()["memberships"]}
    assert rows["sp_a"]["role"] == "analyst"
    assert rows["sp_a"]["department"] == "情报部"
    assert rows["sp_b"]["role"] == "viewer"
    # 登录主空间读的是 sp_a 的 analyst
    login = TestClient(__import__("octoever.main", fromlist=["app"]).app).post(
        "/api/v1/auth/login", json={"username": "new_mem", "password": PW})
    assert login.status_code == 200, login.text
    assert login.json()["role"] == "analyst"


def test_admin_update_memberships_replaces_set_and_roles():
    _seed()
    from octoever.auth.user_store import UserStore
    UserStore().create("sa_mem2", PW, "sp_a", role="super_admin")
    c = _token_client("sa_mem2", "sp_a", "super_admin")
    r = c.put("/api/v1/admin/users/multi", json={"memberships": [
        {"tenant_id": "sp_a", "role": "viewer", "department": "新部门"},
    ]})
    assert r.status_code == 200, r.text
    rows = r.json()["memberships"]
    assert [m["tenant_id"] for m in rows] == ["sp_a"]
    assert rows[0]["role"] == "viewer"
    assert rows[0]["department"] == "新部门"
    assert UserStore().role_for("multi", "sp_a") == "viewer"
    assert UserStore().role_for("multi", "sp_b") is None


def test_space_admin_cannot_write_another_space_membership():
    _seed()
    from octoever.auth.user_store import UserStore
    UserStore().create("admin_a", PW, "sp_a", role="admin")
    c = _token_client("admin_a", "sp_a", "admin")
    bad = c.put("/api/v1/admin/users/multi", json={"memberships": [
        {"tenant_id": "sp_b", "role": "viewer"},
    ]})
    assert bad.status_code == 403, bad.text
    ok = c.put("/api/v1/admin/users/multi", json={"memberships": [
        {"tenant_id": "sp_a", "role": "viewer", "department": "A 部门"},
    ]})
    assert ok.status_code == 200, ok.text
    assert UserStore().role_for("multi", "sp_a") == "viewer"
    # 其它空间的角色不能被一并删掉
    assert UserStore().role_for("multi", "sp_b") == "editor"

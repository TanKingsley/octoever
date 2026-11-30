"""② 的闸门用例 —— **本批最重要的一份测试**。

一把 `oct_` key 进了 `TenantMiddleware` 之后，必须精确地做到：验签、判吊销、
判过期、判绑定用户仍在、判租户归属、注入 scope、然后**交回**正常的租户分派。
多一步少一步都是安全洞（少判吊销 = 泄露的 key 永生有效），所以每条都单列。

🔴 **本文件必须跑在真 `jwt_secret` 下**：`TenantMiddleware` 的 test-bypass 分支
在 API-Key 分支**之上**（见 middleware/tenant.py），`jwt_secret == "test-bypass"`
时任何 `oct_` key 都会被那层绕过 —— 那样这 12 条用例会**全绿但什么都没测**。
`_real_jwt` fixture 就是为这件事存在的。

变异验证矩阵（2026-09-22 实跑；**没红的用例是空用例**）：

| 拆掉 tenant.py 的哪一行 | 必须变红 |
|---|---|
| `if key["revoked_at"] is not None:` | `test_revoked_key_immediately_401` |
| `if key["expires_at"] is not None and ...` | `test_expired_key_401` |
| `if key["tenant_id"] not in accessible:` | `test_key_with_out_of_scope_tenant_rejected` |
| `scope["tenant_id"] = key["tenant_id"]` → `user.tenant_id` | `test_key_tenant_drives_scope_not_user_default_tenant` |
| `scope["role"] = user.role` → 进程内缓存 | `test_key_role_is_read_live_not_snapshotted` |
| 整个 `if token.startswith(API_KEY_PREFIX):` 分支 | 本文件几乎所有用例 |

⚠️ 两个**看着像空用例、其实是靶子选错了**的坑（实跑踩过，记下来免得下个人再踩）：

1. `test_key_with_out_of_scope_tenant_rejected` **抓不住**「scope 租户取错」——
   它在归属判据处就 401 返回了，**根本走不到赋值那一行**。能抓住的是
   `test_key_tenant_drives_scope_not_user_default_tenant`（同一个人、两把钉在不同
   空间的 key、两个空间对模块开关给出相反结果）。
2. 「role 被快照」的靶子**不能**写成 `key.get("role")` —— key 行**压根没有 role 列**，
   那个表达式恒等于 `None`，写出来是个**永远绿的假变异**。真靶子是「进程内缓存」
   或写死值。
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from octoever.auth.api_key_store import get_api_key_store
from octoever.auth.user_store import UserStore
from octoever.main import app
from octoever.utils import tenant_features as tf
from octoever.utils.tenant_store import get_tenant_store

JWT_SECRET = "test-secret-for-api-key-gate-tests-0123456789"

#: 廉价且**不依赖任何业务模块**的已鉴权端点（用来测「key 通了」）。
_PROBE_PATH = "/api/v1/auth/profile"
#: 被 `require_module("nl2sql")` 闸住的端点（测 ① 自动叠加）。
_MODULE_PATH = "/api/v1/schema"
#: admin 专属（测角色的活值判定）。
_ADMIN_PATH = "/api/v1/admin/audit"


@pytest.fixture(autouse=True)
def _real_jwt(monkeypatch):
    """🔴 关掉测试旁路、用真密钥 —— 否则整个文件变成空用例（见模块 docstring）。"""
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "jwt_secret", JWT_SECRET, raising=False)
    monkeypatch.setattr(_config.settings, "test_auth_bypass", "", raising=False)
    tf._features_cache.clear()
    yield
    tf._features_cache.clear()


def _make_user(username: str, role: str = "analyst", tenant_id: str = "default",
               tenant_ids: list[str] | None = None):
    u = UserStore().get(username)
    if u is None:
        u = UserStore().create(username, "Dummy@12345", tenant_id,
                               tenant_ids=tenant_ids, role=role)
    return u


def _set_role(username: str, role: str):
    """直接改 User 行的角色（`UserStore` 没有 update_role —— 角色变更走管理面端点）。

    这里绕过端点直改库，是为了让本用例只测**中间件是否读活值**，不掺进
    「管理面端点能不能改角色」这另一件事。
    """
    from octoever.models.base import get_meta_session
    from octoever.models.core import User as UserModel
    from octoever.models.core import UserSpaceMembership
    session = get_meta_session()
    try:
        session.query(UserModel).filter(
            UserModel.username == username).update({"role": role})
        # 2026-11-30：空间角色以成员表为准；只改 users.role 中间件会仍读旧角色。
        member_role = "admin" if role == "super_admin" else role
        session.query(UserSpaceMembership).filter(
            UserSpaceMembership.username == username).update({"role": member_role})
        session.commit()
    finally:
        session.close()


def _issue(username: str, tenant_id: str = "default", **kw):
    """给 username 签一把 key，返回明文。"""
    _row, plain = get_api_key_store().generate(
        username=username, tenant_id=tenant_id, name=kw.pop("name", "门禁用例"), **kw
    )
    return plain


def _client(key: str) -> TestClient:
    return TestClient(app, headers={"Authorization": f"Bearer {key}"})


def _jwt_for(username: str, role: str, tenant_id: str = "default") -> str:
    from octoever.auth.jwt_handler import create_token
    return create_token(username, tenant_id, role)


# ══ 1. 基本可用 ═══════════════════════════════════════════════════════

def test_valid_key_is_accepted():
    _make_user("ak_ok")
    key = _issue("ak_ok")
    r = _client(key).get(_PROBE_PATH)
    assert r.status_code == 200, f"有效 key 应放行，实得 {r.status_code}: {r.text}"


# ══ 2. 吊销立即生效（无 TTL 可等）═════════════════════════════════════

def test_revoked_key_immediately_401():
    _make_user("ak_rev")
    row, plain = get_api_key_store().generate(
        username="ak_rev", tenant_id="default", name="待吊销")
    assert _client(plain).get(_PROBE_PATH).status_code == 200

    assert get_api_key_store().revoke(row["id"], revoked_by="tester") is True
    # 🔴 不 sleep、不等待：吊销是**立即**的，任何缓存 TTL 都是漏洞
    assert _client(plain).get(_PROBE_PATH).status_code == 401


# ══ 3. 与 JWT 互不连坐 ════════════════════════════════════════════════

def test_jwt_unaffected_by_key_revocation():
    """吊销 key **只**杀 key —— 同一个人的 JWT 照常可用。"""
    _make_user("ak_solo", role="analyst")
    row, plain = get_api_key_store().generate(
        username="ak_solo", tenant_id="default", name="互不连坐")
    jwt = _jwt_for("ak_solo", "analyst")

    assert get_api_key_store().revoke(row["id"], revoked_by="tester") is True
    assert _client(plain).get(_PROBE_PATH).status_code == 401
    r = TestClient(app, headers={"Authorization": f"Bearer {jwt}"}).get(_PROBE_PATH)
    assert r.status_code == 200, "吊销 key 把 JWT 也杀了（两者必须解耦）"


def test_key_survives_password_change():
    """🔴 D6 的断言：改密码推进 token_version ⇒ JWT 全灭，**key 照用**。"""
    _make_user("ak_d6", role="analyst")
    key = _issue("ak_d6")
    jwt = _jwt_for("ak_d6", "analyst")

    assert _client(key).get(_PROBE_PATH).status_code == 200
    assert TestClient(app, headers={"Authorization": f"Bearer {jwt}"}).get(_PROBE_PATH).status_code == 200

    # 改密码：token_version 前进
    UserStore().change_password("ak_d6", "Dummy@12345", "NewPass@98765")

    assert TestClient(app, headers={"Authorization": f"Bearer {jwt}"}).get(_PROBE_PATH).status_code == 401, (
        "改密码后旧 JWT 应失效"
    )
    assert _client(key).get(_PROBE_PATH).status_code == 200, (
        "改密码把 API key 也连坐吊销了 —— 与 D6 拍板相反"
    )


# ══ 4. 绑定用户消失 ⇒ key 失效（I1）══════════════════════════════════

def test_key_dies_when_bound_user_deleted():
    _make_user("ak_gone")
    key = _issue("ak_gone")
    assert _client(key).get(_PROBE_PATH).status_code == 200

    UserStore().delete("ak_gone")
    assert _client(key).get(_PROBE_PATH).status_code == 401, (
        "绑定用户已删除，key 仍然可用 —— I1 不变式被破坏"
    )


# ══ 5. 租户归属 ⇒ 越权 key 被拒 ═══════════════════════════════════════

def test_key_with_out_of_scope_tenant_rejected():
    """手插一把 tenant_id 不在该用户可达集合内的 key ⇒ 401，不是 200。"""
    _make_user("ak_scope", role="analyst", tenant_id="default")
    get_tenant_store().create("t_evil", "越权空间", "")

    # 直接写库造一把越权 key（绕过管理面 —— 管理面本来就拦这个）
    plain = "oct_" + "scope-violation-probe-000000000000"
    from octoever.models.base import get_meta_session
    from octoever.models.core import ApiKey as ApiKeyModel
    session = get_meta_session()
    try:
        session.add(ApiKeyModel(
            id="scope0000001", tenant_id="t_evil", username="ak_scope",
            key_hash=hashlib.sha256(plain.encode()).hexdigest(),
            key_prefix=plain[:12], name="越权", created_by="tester",
            created_at=datetime.now(),
        ))
        session.commit()
    finally:
        session.close()

    assert _client(plain).get(_PROBE_PATH).status_code == 401, (
        "租户越界的 key 被放行了 —— 那把用户身份平移到了别的空间"
    )


def test_key_tenant_drives_scope_not_user_default_tenant():
    """🔴 **本次调用看哪个空间，由 key 上的租户决定，不由用户的默认租户决定。**

    上面那条只证明「越界被拒」——它在归属判据处就返回了，**根本走不到赋值那一行**，
    所以它抓不住「把 `key["tenant_id"]` 写成 `user.tenant_id`」这个改动。这里补一条
    真能走到的：**用户默认在 default（nl2sql 开），同时是 t_alt 的成员（nl2sql 关）**，
    于是两个空间对同一把用户给出**相反的**闸门结果 —— 这正是可观测的差异来源。

    取到 user.tenant_id ⇒ 看到 default 的开关 ⇒ 200 ⇒ 本用例红。
    """
    get_tenant_store().create("t_alt", "备用空间", "")
    tf.invalidate_features("t_alt")
    _make_user("ak_scope2", role="admin", tenant_id="default",
               tenant_ids=["default", "t_alt"])
    key_alt = _issue("ak_scope2", tenant_id="t_alt")
    key_def = _issue("ak_scope2", tenant_id="default")

    # 两个空间都开着时都能过（否则下面的 403 可能只是别的原因）
    assert _client(key_alt).get(_MODULE_PATH).status_code == 200
    assert _client(key_def).get(_MODULE_PATH).status_code == 200

    # 只关 t_alt 的 nl2sql
    get_tenant_store().update("t_alt", features={"nl2sql": False})
    tf.invalidate_features("t_alt")

    assert _client(key_alt).get(_MODULE_PATH).status_code == 403, (
        "钉在 t_alt 的 key 看到了 default 的模块开关 —— scope['tenant_id'] 取的不是 key 的租户"
    )
    assert _client(key_def).get(_MODULE_PATH).status_code == 200, (
        "反向断言：default 的 key 不该受 t_alt 的开关影响"
    )


# ══ 6. 角色是活值：改角色立即生效 ════════════════════════════════════

def test_viewer_key_gets_403_on_admin_endpoint():
    """viewer 绑定的 key 打 admin 端点 ⇒ 403（而不是 200/401）。"""
    _make_user("ak_viewer", role="viewer")
    key = _issue("ak_viewer")
    r = _client(key).get(_ADMIN_PATH)
    assert r.status_code == 403, f"应 403（已鉴权但权限不足），实得 {r.status_code}"


def test_key_role_is_read_live_not_snapshotted():
    """🔴 角色从 **User 行**读，不在签发时快照 —— 提权后 key 立即拥有新权限。

    这条要是红的，说明实现把 role 存进了 key 行：那样降权后旧 key 仍是高权限，
    是最典型的「改了角色但没生效」安全事故。
    """
    _make_user("ak_live", role="viewer")
    key = _issue("ak_live")
    assert _client(key).get(_ADMIN_PATH).status_code == 403

    _set_role("ak_live", "admin")
    assert _client(key).get(_ADMIN_PATH).status_code == 200, (
        "改了角色后 key 仍按旧角色判 —— role 被快照进了 key 行"
    )


# ══ 7. 过期 ══════════════════════════════════════════════════════════

def test_expired_key_401():
    _make_user("ak_exp")
    key = _issue("ak_exp", expires_at=datetime.now() - timedelta(minutes=1))
    assert _client(key).get(_PROBE_PATH).status_code == 401


def test_not_yet_expired_key_ok():
    """反向断言：没过期的 key 不许被误杀（否则上面那条是空用例）。"""
    _make_user("ak_noexp")
    key = _issue("ak_noexp", expires_at=datetime.now() + timedelta(days=1))
    assert _client(key).get(_PROBE_PATH).status_code == 200


# ══ 8. 绝不下发会话凭据 ══════════════════════════════════════════════

def test_key_path_never_sets_cookie_or_refresh_header():
    """🔴 key 调用**不是浏览器会话**：不许下发 cookie、不许下发 X-Refresh-Token。

    下发 cookie 等于给外部 agent 一个可被浏览器复用的会话；下发 refresh token
    等于让一把 key 无限续期 —— 都绕开了「吊销」这个唯一的止损手段。
    """
    _make_user("ak_nocookie")
    key = _issue("ak_nocookie")
    r = _client(key).get(_PROBE_PATH)
    assert r.status_code == 200
    hdrs = {k.lower() for k in r.headers.keys()}
    assert "x-refresh-token" not in hdrs, "key 路径下发了 X-Refresh-Token"
    assert "set-cookie" not in hdrs, "key 路径下发了 Set-Cookie"


# ══ 9. ① 模块闸门自动叠加（零 MCP/零 key 层代码）══════════════════════

def test_module_gate_applies_to_key_calls():
    """把空间的 nl2sql 关掉 ⇒ **用 key 调 nl2sql 端点也 403**。

    这条是 ②③ 组合价值的直接体现：key 只是换了身份来源，模块闸门照常生效。
    """
    get_tenant_store().create("t_mod", "关模块空间", "")
    tf.invalidate_features("t_mod")
    # 🔴 用户必须**真的属于** t_mod（写进 tenant_ids）——否则会先被租户归属那道门
    # 拦成 401，测不到模块闸门，用例看着绿其实什么都没证明。
    _make_user("ak_mod", role="admin", tenant_id="t_mod",
               tenant_ids=["t_mod", "default"])
    key = _issue("ak_mod", tenant_id="t_mod")

    # 先确认模块开着时能过（去掉下面这半句，上面的 403 可能只是别的原因）
    assert _client(key).get(_MODULE_PATH).status_code == 200

    # 关模块走租户 store（`tenant_features` 只有读侧，没有 setter —— 写侧唯一
    # 入口是管理面 `PUT /admin/tenants/{id}`）
    get_tenant_store().update("t_mod", features={"nl2sql": False})
    tf.invalidate_features("t_mod")
    assert _client(key).get(_MODULE_PATH).status_code == 403, (
        "① 的模块闸门对 key 调用没有生效"
    )


# ══ 10. 匿名/公开路径与其它豁免不被新分支吞掉 ═════════════════════════

def test_public_paths_unaffected_by_bogus_oct_header():
    """伪造的 `oct_` 头不许把公开路径变成 401。

    新分支插在鉴权链的**前段**，最常见的回归就是它把本该匿名放行的路径
    （healthz / 登录 / 分享页 / 静态资源）也拉进了密钥校验。
    """
    # HTTP 头必须是 ASCII —— 这里用纯 ASCII 的假 key（中文会先在 httpx 层炸掉）
    c = _client("oct_this-is-not-a-real-key")
    assert c.get("/healthz").status_code == 200
    assert c.get("/api/v1/auth/login").status_code in (200, 400, 405, 422)
    assert c.get("/js/app.js").status_code == 200


# ══ 11. 无 key 时仍然 401（新分支没有变成放行口）═════════════════════

def test_missing_key_still_401():
    assert TestClient(app).get(_PROBE_PATH).status_code == 401


def test_garbage_oct_key_401():
    assert _client("oct_" + "x" * 40).get(_PROBE_PATH).status_code == 401

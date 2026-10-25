"""② 管理面（`/api/v1/admin/api-keys`）—— 签发 / 列表 / 吊销 / 连坐吊销。

这一层的价值全在**门槛**上：一把 key 的威力等于它绑定的那个用户在那个空间的全部
权限，所以「谁有资格给谁签」比「怎么签」重要得多。三条门槛逐条对应一个真实越权路径：

1. 给**不存在的用户**签 ⇒ 造出一把谁也吊销不掉的幽灵凭据（I1）；
2. 非超管给**级别更高的人**签 ⇒ admin 给自己造一把 super_admin 身份的长效钥匙；
3. 给用户的**可达集合之外**的空间签 ⇒ 把该用户的身份平移到别的租户。

另两条是 ② 的立身之本，各有一个专门的用例：明文**只在 create 响应里出现一次**；
非 admin 一律 403。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.auth.api_key_store import get_api_key_store
from octoever.auth.user_store import UserStore
from octoever.main import app
from octoever.utils import tenant_features as tf

JWT_SECRET = "test-secret-for-api-key-route-tests-0123456789"

_BASE = "/api/v1/admin/api-keys"


@pytest.fixture(autouse=True)
def _real_jwt(monkeypatch):
    """真 `jwt_secret` —— 否则 test-bypass 会把所有请求当成 admin，本文件全部空用例。"""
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


def _client(username: str, role: str, tenant_id: str = "default") -> TestClient:
    from octoever.auth.jwt_handler import create_token
    _make_user(username, role=role, tenant_id=tenant_id)
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(username, tenant_id, role)}"})


@pytest.fixture
def admin_client():
    """akadm 空间的管理员 —— 本文件大多数用例的调用者。"""
    return _client("r_admin", "admin", tenant_id="akadm")


@pytest.fixture
def sa_client():
    return _client("r_super", "super_admin", tenant_id="default")


@pytest.fixture(autouse=True)
def _seed_targets():
    """目标用户：同空间的分析师（可签）、以及一个 t_other 空间的成员。"""
    from octoever.utils.tenant_store import get_tenant_store
    get_tenant_store().create("akadm", "密钥管理测试空间", "")
    get_tenant_store().create("t_other", "另一个空间", "")
    _make_user("r_analyst", role="analyst", tenant_id="akadm")
    _make_user("r_outsider", role="analyst", tenant_id="akadm",
               tenant_ids=["akadm", "t_other"])


def _audits(action: str) -> list[dict]:
    """本进程内该 action 的审计条目（跨租户取，因为中间件在请求结束后会重置上下文）。"""
    from octoever.utils.audit_log import list_audit_logs
    return [e for e in list_audit_logs(limit=200, all_tenants=True) if e.get("action") == action]


# ══ 1. 正常路径 ═══════════════════════════════════════════════════════

def test_create_returns_plaintext_and_persists_only_hash(admin_client):
    r = admin_client.post(_BASE, json={"name": "给ETL的钥匙", "username": "r_analyst",
                                       "tenant_id": "akadm"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["key"].startswith("oct_"), f"明文前缀不对：{body['key'][:8]}"
    assert body["key_prefix"] == body["key"][:12]
    assert body["username"] == "r_analyst"
    assert body["tenant_id"] == "akadm"
    assert len(body["id"]) == 12

    # 库里只能找到 hash，找不到明文
    import hashlib
    row = get_api_key_store().get_by_hash(hashlib.sha256(body["key"].encode()).hexdigest())
    assert row is not None and row["id"] == body["id"]


def test_create_then_the_key_actually_works(admin_client):
    """端到端：管理面签出来的 key 真的能过中间件（两个模块之间唯一的接口契约）。"""
    key = admin_client.post(_BASE, json={"name": "端到端", "username": "r_analyst",
                                         "tenant_id": "akadm"}).json()["key"]
    r = TestClient(app, headers={"Authorization": f"Bearer {key}"}).get("/api/v1/auth/profile")
    assert r.status_code == 200, f"刚签发的 key 用不了：{r.status_code} {r.text}"


def test_plaintext_never_appears_in_any_list_response(admin_client):
    """🔴 列表是明文最可能回流的地方 —— 逐字节检查响应体里没有那把明文。"""
    key = admin_client.post(_BASE, json={"name": "不许回流", "username": "r_analyst",
                                         "tenant_id": "akadm"}).json()["key"]
    r = admin_client.get(_BASE)
    assert r.status_code == 200, r.text
    assert key not in r.text, "list 响应里出现了明文密钥"
    assert "key_hash" not in r.text, "list 响应里出现了 key_hash"
    assert any(k["name"] == "不许回流" for k in r.json()["keys"])


def test_meta_lists_scopes_for_the_create_form(admin_client):
    """作用域清单由服务端下发。

    🔴 前端抄一份清单 ⇒ 「界面能选、后端拒签」；新增作用域时只改 `ALLOWED_SCOPES`。
    变异：`"scopes": scope_catalog()` → `"scopes": []` ⇒ 本条红。
    """
    from octoever.utils.api_scopes import ALLOWED_SCOPES

    r = admin_client.get(f"{_BASE}/_meta")
    assert r.status_code == 200, r.text
    scopes = r.json()["scopes"]
    assert [s["id"] for s in scopes] == list(ALLOWED_SCOPES)
    assert all(s.get("hint") for s in scopes), "作用域没有说明文字，界面上只剩英文标识符"
    # 🔴 界面显示中文名：按钮上⛔ 不许直接印 `metrics:read` 这种标识符；
    #    `id` 仍是落库/鉴权/审计用的契约值（前端提交的也是它）。
    assert all(s.get("label") for s in scopes), "作用域没有中文名，按钮上会直接显示英文标识符"
    assert all(s["label"] != s["id"] for s in scopes), "label 回落到 id 等于没做中文"


def test_list_includes_metrics_usage_per_key(admin_client):
    """每行带「近 7 天指标调用 / 失败」—— 用量面的**展示侧**。

    🔴 没有用量的 key 也必须带 `usage` 零值，⛔ 不能缺字段：前端读到 `undefined`
    会渲染成空白，而空白读起来像「加载失败」（同 `last_used_at` 那条纪律）。
    变异：`list_api_keys` 不挂 `k["usage"]` ⇒ 本条红。
    """
    used = admin_client.post(_BASE, json={"name": "有用量", "username": "r_analyst",
                                          "tenant_id": "akadm"}).json()
    fresh = admin_client.post(_BASE, json={"name": "没用量", "username": "r_analyst",
                                           "tenant_id": "akadm"}).json()

    store = get_api_key_store()
    store.record_usage(used["id"], ok=True)
    store.record_usage(used["id"], ok=False)

    keys = {k["id"]: k for k in admin_client.get(_BASE).json()["keys"]}
    assert keys[used["id"]]["usage"]["calls"] == 2, keys[used["id"]]["usage"]
    assert keys[used["id"]]["usage"]["failures"] == 1, keys[used["id"]]["usage"]
    assert keys[fresh["id"]]["usage"] == {"calls": 0, "failures": 0, "last_at": None}


def test_list_shows_only_own_tenant_for_non_super(admin_client, sa_client):
    admin_client.post(_BASE, json={"name": "本租户", "username": "r_analyst", "tenant_id": "akadm"})
    sa_client.post(_BASE, json={"name": "别租户", "username": "r_outsider", "tenant_id": "t_other"})

    mine = admin_client.get(_BASE).json()["keys"]
    assert all(k["tenant_id"] == "akadm" for k in mine), "非超管看到了别的租户的密钥"
    assert any(k["name"] == "本租户" for k in mine)

    # 非超管**显式**点名别租户 ⇒ 403（不是静默返回空列表）
    assert admin_client.get(_BASE, params={"tenant_id": "t_other"}).status_code == 403


def test_revoke_then_key_stops_working(admin_client):
    body = admin_client.post(_BASE, json={"name": "待吊销", "username": "r_analyst",
                                          "tenant_id": "akadm"}).json()
    c = TestClient(app, headers={"Authorization": f"Bearer {body['key']}"})
    assert c.get("/api/v1/auth/profile").status_code == 200

    r = admin_client.delete(f"{_BASE}/{body['id']}")
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    assert c.get("/api/v1/auth/profile").status_code == 401

    # 二次吊销 ⇒ 409（幂等由 store 保证，路由层把它翻译成明确的状态码）
    assert admin_client.delete(f"{_BASE}/{body['id']}").status_code == 409
    assert admin_client.delete(f"{_BASE}/nosuchkey000").status_code == 404


def test_revoke_all_clears_only_that_user_in_that_tenant(admin_client):
    for i in range(2):
        admin_client.post(_BASE, json={"name": f"批量{i}", "username": "r_analyst",
                                       "tenant_id": "akadm"})
    admin_client.post(_BASE, json={"name": "别人的", "username": "r_outsider",
                                   "tenant_id": "akadm"})

    r = admin_client.post(f"{_BASE}/revoke-all",
                          json={"username": "r_analyst", "tenant_id": "akadm"})
    assert r.status_code == 200, r.text
    assert r.json()["revoked"] == 2, f"连坐吊销条数不对：{r.json()}"

    rows = get_api_key_store().list("akadm")
    assert all(k["revoked_at"] is not None for k in rows if k["username"] == "r_analyst")
    assert all(k["revoked_at"] is None for k in rows if k["username"] == "r_outsider"), (
        "连坐吊销波及了别的用户"
    )


# ══ 2. 三条门槛 ═══════════════════════════════════════════════════════

def test_cannot_issue_for_nonexistent_user(admin_client):
    r = admin_client.post(_BASE, json={"name": "幽灵", "username": "never_existed_xyz",
                                       "tenant_id": "akadm"})
    assert r.status_code == 404, f"给不存在的用户签了 key —— I1 被破坏：{r.text}"


def test_admin_cannot_issue_for_higher_role_user(admin_client):
    """🔴 非超管不能给**级别更高**的人签 —— 否则 admin 能造一把 super_admin 的长效凭据。"""
    _make_user("r_superadmin2", role="super_admin", tenant_id="akadm")
    r = admin_client.post(_BASE, json={"name": "越级", "username": "r_superadmin2",
                                       "tenant_id": "akadm"})
    assert r.status_code == 403, f"admin 给 super_admin 签出了 key：{r.status_code} {r.text}"

    # 反向断言：给**同级或更低**的人签是允许的（否则上面那条可能只是 403 到处都返回）
    _make_user("r_viewer2", role="viewer", tenant_id="akadm")
    assert admin_client.post(_BASE, json={"name": "平级", "username": "r_analyst",
                                          "tenant_id": "akadm"}).status_code == 200
    assert admin_client.post(_BASE, json={"name": "更低", "username": "r_viewer2",
                                          "tenant_id": "akadm"}).status_code == 200


def test_super_admin_can_issue_for_higher_role_user(sa_client):
    """超管不受级别门槛限制（否则没人能给自己人签发）。"""
    _make_user("r_superadmin3", role="super_admin", tenant_id="akadm")
    r = sa_client.post(_BASE, json={"name": "超管签超管", "username": "r_superadmin3",
                                    "tenant_id": "akadm"})
    assert r.status_code == 200, r.text


def test_cannot_issue_for_out_of_scope_tenant(admin_client):
    """目标租户不在**该用户**的可达集合内 ⇒ 403。

    ⚠️ 这里要点名一个**不属于 r_analyst** 的空间（它只有 akadm），否则用例会变成
    「因为别的原因 403」而看着绿其实什么都没证明。
    """
    r = admin_client.post(_BASE, json={"name": "平移", "username": "r_analyst",
                                       "tenant_id": "t_other"})
    assert r.status_code == 403, f"给用户签了其不可达空间的 key：{r.status_code} {r.text}"

    # 反向断言：r_outsider **确实**属于 t_other ⇒ 应当允许
    assert admin_client.post(_BASE, json={"name": "合法", "username": "r_outsider",
                                          "tenant_id": "t_other"}).status_code == 200


# ══ 3. 非管理员一律拒绝 ═══════════════════════════════════════════════

@pytest.mark.parametrize("method,path,payload", [
    ("post", _BASE, {"name": "x", "username": "r_analyst", "tenant_id": "akadm"}),
    ("get", _BASE, None),
    ("delete", f"{_BASE}/somekey00000", None),
    ("post", f"{_BASE}/revoke-all", {"username": "r_analyst", "tenant_id": "akadm"}),
    ("get", f"{_BASE}/_meta", None),
])
def test_non_admin_gets_403(method, path, payload):
    """analyst 与 viewer 对**每一个**端点都是 403 —— 漏一个就是一个自助提权口。"""
    for role in ("analyst", "viewer"):
        c = _client(f"r_low_{role}", role, tenant_id="akadm")
        r = getattr(c, method)(path, json=payload) if payload else getattr(c, method)(path)
        assert r.status_code == 403, f"{role} 拿到了 {method.upper()} {path} 的 {r.status_code}"


# ══ 4. 审计 ═══════════════════════════════════════════════════════════

def test_create_and_revoke_are_audited_with_key_name(admin_client):
    """签发与吊销各落一条审计；`detail` 里带 key 名与 id（否则事后查不出「吊销的是哪把」）。"""
    body = admin_client.post(_BASE, json={"name": "审计目标", "username": "r_analyst",
                                          "tenant_id": "akadm"}).json()
    creates = [e for e in _audits("创建API密钥") if f"id={body['id']}" in e.get("detail", "")]
    assert creates, "签发没有落审计"
    entry = creates[0]
    assert entry["user"] == "r_admin", f"审计用户名不对：{entry['user']}"
    assert "审计目标" in entry["detail"]

    admin_client.delete(f"{_BASE}/{body['id']}")
    revokes = [e for e in _audits("吊销API密钥") if f"id={body['id']}" in e.get("detail", "")]
    assert revokes, "吊销没有落审计"
    assert "审计目标" in revokes[0]["detail"]


def test_revoke_all_is_audited_with_count(admin_client):
    admin_client.post(_BASE, json={"name": "连坐", "username": "r_analyst", "tenant_id": "akadm"})
    admin_client.post(f"{_BASE}/revoke-all", json={"username": "r_analyst", "tenant_id": "akadm"})
    hits = [e for e in _audits("吊销API密钥") if "revoke-all" in e.get("detail", "") and "r_analyst" in e["detail"]]
    assert hits, "连坐吊销没有落审计（这是最需要留痕的一个操作）"


def test_failed_authorization_writes_no_audit(admin_client):
    """被拒的签发**不**该留下「创建API密钥」的审计 —— 否则审计表会被探测刷屏。"""
    before = len(_audits("创建API密钥"))
    admin_client.post(_BASE, json={"name": "幽灵", "username": "never_existed_xyz",
                                   "tenant_id": "akadm"})
    assert len(_audits("创建API密钥")) == before, "被拒的签发也落了审计"


MUTATIONS = [
    ("K1 作用域清单不下发（界面无法签发收窄的 key）",
     "src/octoever/admin/api_key_routes.py",
     '    return {"prefix": API_KEY_PREFIX, "scopes": scope_catalog()}\n',
     '    return {"prefix": API_KEY_PREFIX, "scopes": []}\n',
     "tests/test_api_key_routes.py::test_meta_lists_scopes_for_the_create_form"),

    ("K2 列表不带用量（管理页那一列永远是空的）",
     "src/octoever/admin/api_key_routes.py",
     '        k["usage"] = usage.get(k["id"], {"calls": 0, "failures": 0, "last_at": None})\n',
     '        k["usage"] = {}\n',
     "tests/test_api_key_routes.py::test_list_includes_metrics_usage_per_key"),

    ("K3 作用域中文名不下发（按钮退回英文标识符）",
     "src/octoever/utils/api_scopes.py",
     '"label": _SCOPE_LABELS.get(s, s),', '"label": s,',
     "tests/test_api_key_routes.py::test_meta_lists_scopes_for_the_create_form"),
]

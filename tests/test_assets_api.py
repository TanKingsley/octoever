"""资源目录对外读面（批 1-4 v1.2）—— `GET /api/v1/assets/*` **只对机器凭据开放**。

对应决定记录：`docs/pending-worklist.md` 批 1-4「仍延后两项」②。

🔴 本文件守的是**一条身份线**，其余都是它的推论：

    人类 JWT                    → 403（⛔ 哪怕他是 super_admin）
    API Key + 未收窄（NULL）     → 放行（「空 = 全权」的既有语义）
    API Key + 收窄但缺 assets:read → 403，且 detail 里**点名缺的是哪个 scope**

为什么第一条要判到「super_admin 也 403」：这条路径存在的**唯一理由**是「服务账号
不必被提权成 admin 也能读目录」。如果人类也能走，它就从「补一条机器读路径」变成了
「给资产台账开了第二个读面」—— 而管理端点本来就在那儿，人类没有拿不到的东西。

⚠️ 第二条与第三条的分界很容易写反：作用域「空」的历史语义是**全权**（老 key 全是
NULL，读成"什么都不能"会让升级那一刻所有集成断掉）。第三态的判据**必须看 detail**
而不是只看状态码 —— 缺 scope 与「未映射路径」**都是 403**，只有那句人话不同。

⚠️ 与 `tests/test_asset_catalog.py` 的分工：那份测**台账本体**（三条护栏），本份只测
**这道门**。⛔ 别在这里重复台账断言。

本仓铁律：**没红的用例是空用例** ⇒ 下面 `MUTATIONS` 每条都配了对应用例。
⚠️ 路径一律写**全字面量**（`scripts/mutate.py` 用 `ast.literal_eval` 读这张表）。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.models.base import get_meta_session
from octoever.models.core import Tenant
from octoever.utils.api_scopes import scope_for_path

JWT_SECRET = "test-secret-for-assets-api-tests-0123456789"
LIST = "/api/v1/assets"
TENANT = "default"


# ═══════════════════════════════════════════════════════════
#  装置
# ═══════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def _real_jwt(monkeypatch):
    """🔴 关掉测试旁路、用真密钥 —— 否则 API Key 分支会被旁路吃掉（空用例）。"""
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "jwt_secret", JWT_SECRET, raising=False)
    monkeypatch.setattr(_config.settings, "test_auth_bypass", "", raising=False)
    yield


def _seed_tenant(tenant_id: str = TENANT) -> None:
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=tenant_id, name=tenant_id, database_url=""))
        session.commit()
    finally:
        session.close()


def _tables(*names: str):
    from octoever.db.connector import TableInfo
    return [TableInfo(name=n, columns=[
        {"name": "id", "type": "INTEGER", "nullable": False,
         "primary_key": True, "comment": ""},
    ], foreign_keys=[], comment="", is_view=False) for n in names]


def _seed_assets(*names: str, tenant_id: str = TENANT, datasource_id: str = "ds1",
                 mark_missing: bool = False):
    from octoever.admin.asset_catalog import upsert_assets
    return upsert_assets(tenant_id, datasource_id, "shop.db", _tables(*names),
                         mark_missing=mark_missing)


def _jwt_client(username="human1", role="super_admin", tenant=TENANT) -> TestClient:
    """🔴 默认建**超管** —— 门若失效，他会 200（这正是 M1 要红的样子）。"""
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    if UserStore().get(username) is None:
        UserStore().create(username, "Test@12345", tenant, role=role)
    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(username, tenant, role)}"})


def _key_client(scopes, username="svc1", tenant=TENANT) -> TestClient:
    """签一把 API key 并以 `X-API-Key` 调用。

    ⚠️ 绑定用户的角色刻意给最低的 `viewer`：这条路径的授权凭据是**作用域**，
    不是角色。用例要是拿了 admin 用户，就证不出「不必提权」这件事。
    """
    from octoever.auth.api_key_store import get_api_key_store
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    if UserStore().get(username) is None:
        UserStore().create(username, "Test@12345", tenant, role="viewer")
    _row, plaintext = get_api_key_store().generate(
        username=username, tenant_id=tenant, name="t", scopes=scopes)
    return TestClient(app, headers={"X-API-Key": plaintext})


# ═══════════════════════════════════════════════════════════
#  一、身份线（本文件的主要理由）
# ═══════════════════════════════════════════════════════════

def test_human_jwt_is_rejected_even_for_super_admin():
    """🔴 人类一律 403，**超管也不例外** —— 人类走 `/api/v1/admin/catalog/*`。

    变异 M1：`if request.scope.get(_API_KEY_ID) is None:` 改成 `if False:`
    ⇒ 超管直接 200，本条红。
    """
    _seed_tenant()
    _seed_assets("orders")

    r = _jwt_client(role="super_admin").get(LIST)

    assert r.status_code == 403, r.text
    # 报错必须**指路**（人类该去哪儿），⛔ 别只说 "Forbidden"
    assert "API Key" in r.json()["detail"]
    assert "admin/catalog" in r.json()["detail"]


def test_api_key_with_assets_scope_can_list():
    """带 `assets:read` 的 key（绑 viewer 用户）能读到目录。

    ⚠️ 这条同时钉住「不必提权」：绑定用户是 `viewer`，`_require_admin` 那种门会 403。
    """
    _seed_tenant()
    _seed_assets("orders", "users")

    r = _key_client(["assets:read"]).get(LIST)

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 2
    assert {a["table_name"] for a in body["assets"]} == {"orders", "users"}
    # 台账的对外形状（机器契约）：`ref` 是跨系统引用的稳定键
    assert all(a["ref"] for a in body["assets"])


def test_api_key_without_assets_scope_is_rejected_by_name():
    """收窄过但缺 `assets:read` ⇒ 403，且 detail **点名**缺哪个 scope。

    🔴 必须断言 detail，⛔ 不能只断言 403：把 `_PATH_RULES` 里那行删掉（变异 M2）
    **照样是 403**（变成"未映射路径"），状态码一模一样，只有那句话变了。
    """
    _seed_tenant()
    _seed_assets("orders")

    r = _key_client(["metrics:read"]).get(LIST)

    assert r.status_code == 403, r.text
    assert "assets:read" in r.json()["detail"]


def test_unrestricted_api_key_can_list():
    """作用域 `NULL`（未收窄）= 全权 ⇒ 放行。这是**既有语义**，⛔ 别在这里另立一条。

    变异 M2 的另一种坏法：把 `_PATH_RULES` 那行写成带尾斜杠的
    `"/api/v1/assets/"` ⇒ 集合路径变成「未映射路径」⇒ 本条红。
    """
    _seed_tenant()
    _seed_assets("orders")

    r = _key_client(None).get(LIST)

    assert r.status_code == 200, r.text
    assert r.json()["total"] == 1


def test_scope_for_path_covers_collection_and_detail():
    """路径映射同时覆盖集合与明细（`startswith` + 无尾斜杠）。"""
    assert scope_for_path("/api/v1/assets") == "assets:read"
    assert scope_for_path("/api/v1/assets/abc") == "assets:read"
    assert scope_for_path("/api/v1/assets/abc/lineage") == "assets:read"


def test_another_tenant_cannot_see_my_assets():
    """🔴 目录按空间隔离：A 空间的 key 看不到 B 空间的资产（租户取自 key 行）。"""
    _seed_tenant("tenant_a")
    _seed_tenant("tenant_b")
    _seed_assets("a_table", tenant_id="tenant_a")

    r = _key_client(["assets:read"], username="svc_b", tenant="tenant_b").get(LIST)

    assert r.status_code == 200, r.text
    assert r.json()["total"] == 0
    assert r.json()["assets"] == []


# ═══════════════════════════════════════════════════════════
#  二、读面的两条语义（消失的表 / 404）
# ═══════════════════════════════════════════════════════════

def test_missing_assets_are_still_listed():
    """🔴 消失的表**仍然列出**（`status="missing"`），⛔ 不当成"读失败"或被过滤掉。

    目录的价值一半在「它曾经存在、现在不见了」。这条与台账那条「只标不删」是同一条
    纪律在这一层的体现；⛔ 别顺手加 `status="active"` 的默认过滤。
    """
    _seed_tenant()
    _seed_assets("orders", "legacy")
    # 第二次同步只见 orders ⇒ legacy 变 missing
    # 🔴 `mark_missing=True` 只有「拿到该数据源完整表清单」时才该用（同 `admin/asset_routes.py`）
    _seed_assets("orders", mark_missing=True)

    body = _key_client(["assets:read"]).get(LIST).json()

    assert body["total"] == 2
    assert {a["table_name"]: a["status"] for a in body["assets"]}["legacy"] == "missing"


def test_unknown_asset_is_404_not_empty_object():
    """不存在 ⇒ 404。⛔ 别回 200 + `{}`：机器调用方分不出"没有这个资产"与"读到了空壳"。

    变异 M5：那条 404 改成 `return {}` ⇒ 本条红。
    """
    _seed_tenant()
    _seed_assets("orders")

    r = _key_client(["assets:read"]).get(f"{LIST}/nope")

    assert r.status_code == 404, r.text
    assert r.json()["detail"] == "资产不存在"


def test_lineage_shape_and_bad_direction():
    """血缘：正常返回图；方向非法 ⇒ 400（⛔ 不是 404 —— 那是"资产不存在"的意思）。"""
    _seed_tenant()
    _seed_assets("orders", "dw_orders")
    from octoever.admin.asset_catalog import list_assets
    from octoever.admin.lineage import record_edge

    # ⚠️ 边两端是 **ref**（`asset_ref(...)`），⛔ 不是台账主键 —— 任务侧声明的是
    # 「这个库表流入那张库表」，用不稳定的行 id 记边会让重建台账后血缘全断。
    assets = {a["table_name"]: a for a in list_assets(TENANT)["assets"]}
    record_edge(TENANT, "manual", assets["dw_orders"]["ref"], assets["orders"]["ref"])

    c = _key_client(["assets:read"])
    ok = c.get(f"{LIST}/{assets['orders']['id']}/lineage?direction=up")
    assert ok.status_code == 200, ok.text
    assert ok.json()["nodes"], ok.text

    bad = c.get(f"{LIST}/{assets['orders']['id']}/lineage?direction=sideways")
    assert bad.status_code == 400, bad.text


# ═══════════════════════════════════════════════════════════
#  每条都打在**安静**的那几处：失败形态全是"门开了 / 码变了 / 压根没挂上"，
#  没有一种会表现为"请求失败"。
MUTATIONS = [
    ("M1 去掉「只认 API Key」那道判 ⇒ 人类（含超管）也能读，第二条读面静默出现",
     "src/octoever/api/routes_assets.py",
     "    if request.scope.get(_API_KEY_ID) is None:\n",
     "    if False:  # 变异：人类也放行\n",
     "tests/test_assets_api.py::test_human_jwt_is_rejected_even_for_super_admin"),

    ("M2 `_PATH_RULES` 少登记一行 ⇒ 收窄过的 key 变成「未映射路径」，**照样 403**、只有 detail 换了说法",
     "src/octoever/utils/api_scopes.py",
     '    ("/api/v1/assets", "assets:read"),\n',
     "",
     "tests/test_assets_api.py::test_api_key_without_assets_scope_is_rejected_by_name"),

    (("M3 映射写成带尾斜杠 ⇒ 集合路径 `/api/v1/assets` 变成「未映射路径」"
      "（只授 assets:read 的 key 读不了列表 —— 与 metrics 那次同一个坑）"),
     "src/octoever/utils/api_scopes.py",
     '    ("/api/v1/assets", "assets:read"),\n',
     '    ("/api/v1/assets/", "assets:read"),\n',
     "tests/test_assets_api.py::test_scope_for_path_covers_collection_and_detail"),

    ("M4 忘了挂进 `api/routes.py` ⇒ 应用照常启动、导入全绿，整条路径静默 404",
     "src/octoever/api/routes.py",
     "router.include_router(assets_router)\n",
     "# 变异：忘了挂资源目录读面\n",
     "tests/test_assets_api.py::test_api_key_with_assets_scope_can_list"),

    ("M5 未知资产回 200 + 空对象 ⇒ 机器调用方分不出「没有」与「读到了空壳」",
     "src/octoever/api/routes_assets.py",
     '    if item is None:\n        raise HTTPException(status_code=404, detail="资产不存在")\n    return item\n',
     '    if item is None:\n        return {}\n    return item\n',
     "tests/test_assets_api.py::test_unknown_asset_is_404_not_empty_object"),
]

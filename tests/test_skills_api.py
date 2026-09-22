"""技能的 HTTP 接入层（`api/routes_skills.py`）。

四条端点**权限刻意不对称**，本文件把这个不对称逐条钉死：

| 方法 | 权限 | 破了的后果 |
|---|---|---|
| GET | **无** | 挂上权限位 ⇒ MCP 的低权限探针拿到 403，把「有技能」**误报成「未开通」**（③ 明令禁止的谎报） |
| POST / PUT / DELETE | `skill` = **100** | 写成 60 ⇒ 任何 analyst 都能改**所有人**查询的输出口径（用户决策 3） |

另外钉两条**写侧口径**：id 一律服务端生成（不接受客户端指定）、删除幂等（200）。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.skills.catalog import BUILTIN_SKILLS
from octoever.utils import tenant_skills as ts

JWT_SECRET = "test-secret-for-skills-api-tests-0123456789"


def _token(username: str, role: str, tenant_id: str = "default") -> str:
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    from octoever.auth.jwt_handler import create_token
    return create_token(username, tenant_id, role)


def _client(username: str, role: str, tenant_id: str = "default") -> TestClient:
    return TestClient(app, headers={"Authorization": f"Bearer {_token(username, role, tenant_id)}"})


@pytest.fixture(autouse=True)
def _clear_skills_cache():
    ts._skills_cache.clear()
    yield
    ts._skills_cache.clear()


@pytest.fixture
def admin_client():
    return _client("admin_sk", "admin")


@pytest.fixture
def analyst_client():
    return _client("analyst_sk", "analyst")


@pytest.fixture
def viewer_client():
    return _client("viewer_sk", "viewer")


def _body(**kw) -> dict:
    base = {"name": "周报格式", "instruction": "按部门汇总。", "triggers": ["周报"]}
    base.update(kw)
    return base


# ══ 权限：GET 人人可读 ════════════════════════════════════════════════

def test_viewer_can_get_skills(viewer_client):
    """🔴 **GET 必须无权限位。**

    变异：给 `list_skills` 挂上 `require_permission(request, "skill")` ⇒ 403 ⇒ 红。
    理由见模块 docstring —— 它会直接把 MCP 探针的「有技能」谎报成「没开通」，
    而那种谎报**不会报错**，只会让能力发现给出错误结论。
    """
    r = viewer_client.get("/api/v1/skills")
    assert r.status_code == 200, r.text
    assert "skills" in r.json() and "builtin" in r.json()


def test_anonymous_cannot_get_skills():
    """仍需要登录（无权限位 ≠ 匿名可读）。"""
    assert TestClient(app).get("/api/v1/skills").status_code == 401


# ══ 权限：写侧 admin+ ════════════════════════════════════════════════

def test_analyst_cannot_write(analyst_client):
    """🔴 `analyst`(=60) **不能**写 —— 用户决策 3 的判据。

    变异：把 `PERMISSIONS["skill"]` 改成 60 ⇒ 红（这正是 ④ 技能包的档位，
    本功能刻意比它严一档：技能改变**每一次**查询的输出，而用户看不见提示词）。
    """
    assert analyst_client.post("/api/v1/skills", json=_body()).status_code == 403
    assert analyst_client.put("/api/v1/skills/sk_whatever", json={"name": "x"}).status_code == 403
    assert analyst_client.delete("/api/v1/skills/sk_whatever").status_code == 403


def test_editor_and_viewer_cannot_write(viewer_client):
    assert viewer_client.post("/api/v1/skills", json=_body()).status_code == 403


def test_permission_table_declares_admin_level():
    """权限表本身也断言一次 —— 免得只有端点测试绿、表却被人改成 60。"""
    from octoever.utils.permissions import PERMISSIONS, ROLES

    assert PERMISSIONS["skill"] == ROLES["admin"]["level"] == 100


# ══ 创建 ════════════════════════════════════════════════════════════

def test_create_then_list_roundtrip(admin_client):
    r = admin_client.post("/api/v1/skills", json=_body())
    assert r.status_code == 200, r.text
    created = r.json()
    assert created["skill_id"].startswith("sk_")
    assert created["builtin"] is False
    assert created["instruction_chars"] == len("按部门汇总。")

    got = admin_client.get("/api/v1/skills").json()["skills"]
    assert [s["skill_id"] for s in got] == [created["skill_id"]]


def test_server_generates_id_and_rejects_client_supplied_id(admin_client):
    """🔴 id 一律服务端生成。

    变异：请求模型加一个 `skill_id` 字段并透传 ⇒ 422 变成 200 ⇒ 红。
    **不是**过度谨慎：id 既是 `tenants.skills` 的键，又直接进 API 路径
    （`/api/v1/skills/{skill_id}`）—— 让客户端决定它，等于让它决定「覆盖哪条已有记录」。
    """
    r = admin_client.post("/api/v1/skills", json=_body(skill_id="sk_我指定的"))
    assert r.status_code == 422, f"客户端指定的 skill_id 被接受了：{r.text}"

    # 两次创建拿到不同 id（服务端生成、且本租户内唯一）
    a = admin_client.post("/api/v1/skills", json=_body(name="甲")).json()
    b = admin_client.post("/api/v1/skills", json=_body(name="乙")).json()
    assert a["skill_id"] != b["skill_id"] and b["skill_id"].startswith("sk_")


def test_unknown_body_field_is_rejected(admin_client):
    """`extra="forbid"`：未知字段 422，不静默忽略（静默忽略 = 「传了却没生效」永远查不出来）。"""
    assert admin_client.post("/api/v1/skills", json=_body(prompt="x")).status_code == 422


@pytest.mark.parametrize("payload,why", [
    ({"name": "缺正文", "triggers": ["周报"]}, "指令正文为空"),
    ({"name": "单字触发词", "instruction": "正文。", "triggers": ["周"]}, "触发词太短"),
    ({"name": "空触发词", "instruction": "正文。", "triggers": []}, "没有触发词"),
    ({"name": "方式写错", "instruction": "正文。", "triggers": ["周报"], "match_mode": "maybe"},
     "match_mode 非法"),
])
def test_validation_errors_are_400_not_500(admin_client, payload, why):
    """写侧校验失败 ⇒ **400 + 人话**（不是 500，也不是静默存进去半条）。"""
    r = admin_client.post("/api/v1/skills", json=payload)
    assert r.status_code == 400, f"{why}: {r.status_code} {r.text}"
    assert r.json()["detail"]


# ══ 内置种子 ═════════════════════════════════════════════════════════

def test_add_builtin_marks_source_and_removes_it_from_available(admin_client):
    r = admin_client.post("/api/v1/skills", json={"builtin_id": "yoy-mom"})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["builtin"] is True and got["builtin_id"] == "yoy-mom"
    assert got["instruction"] == BUILTIN_SKILLS["yoy-mom"]["instruction"]

    payload = admin_client.get("/api/v1/skills").json()
    available = {b["skill_id"] for b in payload["builtin"]}
    assert "yoy-mom" not in available, "已添加的种子仍出现在「可添加」列表里"
    assert 0 < len(available) < len(BUILTIN_SKILLS) or not available


def test_add_unknown_builtin_is_404(admin_client):
    r = admin_client.post("/api/v1/skills", json={"builtin_id": "no-such-pack"})
    assert r.status_code == 404, r.text


def test_add_same_builtin_twice_is_409(admin_client):
    """重复添加同一颗种子 ⇒ **409**（不是 400/500）。

    变异：`SkillAlreadyAdded` 的分支去掉（让它落到 `SkillValidationError`）⇒ 400 ⇒ 红。
    409 是「状态冲突」，前端据此给出「已经添加过了」而不是「你填错了」。
    """
    assert admin_client.post("/api/v1/skills", json={"builtin_id": "yoy-mom"}).status_code == 200
    r = admin_client.post("/api/v1/skills", json={"builtin_id": "yoy-mom"})
    assert r.status_code == 409, r.text


# ══ 更新 ════════════════════════════════════════════════════════════

def test_update_partial_fields_keep_the_rest(admin_client):
    created = admin_client.post("/api/v1/skills", json=_body()).json()
    r = admin_client.put(f"/api/v1/skills/{created['skill_id']}", json={"enabled": False})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["enabled"] is False
    assert got["name"] == created["name"], "只改 enabled 却把名字清掉了（未传字段语义写错）"
    assert got["instruction"] == created["instruction"]
    assert got["triggers"] == created["triggers"]


def test_update_unknown_id_is_404(admin_client):
    r = admin_client.put("/api/v1/skills/sk_missing", json={"name": "x"})
    assert r.status_code == 404, r.text


def test_update_cannot_forge_builtin_source(admin_client):
    """🔴 自建技能不能通过 PUT 把自己伪装成「内置来的」。

    变异：`SkillUpdate` 加 `builtin_id` 字段 ⇒ 422 变 200 ⇒ 红。
    伪装成内置的意义在于**绕过 `add_builtin` 的重复检查**（同一种子可以再塞一份）。
    """
    created = admin_client.post("/api/v1/skills", json=_body()).json()
    r = admin_client.put(f"/api/v1/skills/{created['skill_id']}",
                         json={"builtin_id": "yoy-mom", "version": "9.9"})
    assert r.status_code == 422, r.text


def test_update_bad_shape_is_400(admin_client):
    created = admin_client.post("/api/v1/skills", json=_body()).json()
    r = admin_client.put(f"/api/v1/skills/{created['skill_id']}", json={"triggers": ["周"]})
    assert r.status_code == 400, r.text


# ══ 删除（幂等）══════════════════════════════════════════════════════

def test_delete_is_idempotent_200(admin_client):
    """🔴 删除**已删过的**技能返回 **200**（幂等），不是 404。

    变异：`if not removed: raise HTTPException(404)` ⇒ 第二次 200 变 404 ⇒ 红。
    「已经删掉了，再点一次」不该弹错误 —— 与 ④ 卸载技能包的口径一致。
    """
    created = admin_client.post("/api/v1/skills", json=_body()).json()
    first = admin_client.delete(f"/api/v1/skills/{created['skill_id']}")
    assert first.status_code == 200 and first.json()["removed"] is True

    second = admin_client.delete(f"/api/v1/skills/{created['skill_id']}")
    assert second.status_code == 200, f"重复删除不再是 200：{second.status_code} {second.text}"
    assert second.json()["removed"] is False

    assert admin_client.get("/api/v1/skills").json()["skills"] == []


def test_delete_unknown_id_is_200(admin_client):
    assert admin_client.delete("/api/v1/skills/sk_never_existed").status_code == 200


# ══ 审计 ════════════════════════════════════════════════════════════

def test_writes_are_audited(admin_client):
    """🔴 建/改/删都必须留痕（技能改变所有人的查询输出，事后必须能查到是谁改的）。

    变异：去掉任一 `audit(...)` 调用 ⇒ 红。
    分类**刻意复用**「语义层配置」—— 新增分类要同步改 4 处注册表，漏一处就静默降级。
    """
    from octoever.utils.audit_log import list_audit_logs

    created = admin_client.post("/api/v1/skills", json=_body()).json()
    admin_client.put(f"/api/v1/skills/{created['skill_id']}", json={"name": "改过"})
    admin_client.delete(f"/api/v1/skills/{created['skill_id']}")

    entries = list_audit_logs(limit=200, all_tenants=True)
    details = " | ".join(e.get("detail", "") for e in entries)
    assert "创建技能" in details and created["skill_id"] in details
    assert "更新技能" in details
    assert "删除技能" in details
    assert any(e.get("action") == "语义层配置" for e in entries)


# ══ 隔离：不挂模块闸门 ═══════════════════════════════════════════════

def test_skills_endpoints_are_platform_level_not_module_gated():
    """🔴 关掉业务模块**不该**把技能锁上（D6）。

    变异：把 `/api/v1/skills` 从 `NON_MODULE_ROUTES` 里删掉 ⇒
    `test_module_routes_coverage.py::test_every_api_route_is_classified` 当场红
    （免费护栏，本文件只是把「同一个决定」在近处再写一遍）。
    """
    from octoever.cost.store import NON_MODULE_ROUTES

    assert "/api/v1/skills" in NON_MODULE_ROUTES
    assert "/api/v1/skill-packs" in NON_MODULE_ROUTES, "④ 的那条被误删了（两条长得像，别合并）"


# ══ 生效闭环 ═════════════════════════════════════════════════════════

def test_created_skill_matches_immediately(admin_client):
    """🔴 建完**立刻**参与匹配（走 HTTP 而不是直接调 store）。

    变异：写侧漏 `invalidate_skills` ⇒ 要等 45 秒 ⇒ 红。
    这条把「HTTP 写 → 匹配读」整条链走通，是用户能看到的最短闭环。
    """
    from octoever.skills.matcher import match_skills

    assert match_skills("上周各部门的订单量", "default").prompt == ""   # ← 先把缓存热起来
    admin_client.post("/api/v1/skills", json=_body(
        name="按部门汇总", instruction="按部门组织结果。", triggers=["各部门", "分部门"]))

    result = match_skills("各部门的订单量", "default")
    assert result.names == ["按部门汇总"], "建完没失效缓存，技能要等 45 秒才生效"
    assert "按部门组织结果。" in result.prompt
    # 不含触发词的问题不命中
    assert match_skills("昨天的订单量", "default").prompt == ""

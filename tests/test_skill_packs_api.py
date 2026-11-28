"""④ 技能包端点的权限与语义（`api/routes_skill_packs.py`）。

权限**刻意不对称**，两条都必须钉死：

1. **读侧无权限位**（`viewer` 能 GET）。给 GET 挂上 `require_permission` ⇒ MCP 的
   `describe_capabilities` 用低权限 key 回环探它时拿到 403，会把「已装技能包」
   误报成「未开通」—— 那正是 ③ 明令禁止的谎报。**判别力**：挂上即红。
2. **写侧 `analyst+`**（`viewer` 403）。去掉 `require_permission` ⇒ 这条红。

另外三条契约：未知包 404 / 卸载未装过的包 200 且 removed 全 0 / 旧端点
`POST /semantic/presets/{name}` 连调两次第二次 `changed == 0`。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

JWT_SECRET = "test-secret-for-skill-packs-api-0123456789"
USERS = [("pk_viewer", "viewer"), ("pk_analyst", "analyst"), ("pk_admin", "admin"),
         ("pk_sa", "super_admin")]


@pytest.fixture
def tokens():
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    for u, role in USERS:
        UserStore().create(u, "Pk@12345", "default", role=role)
    return {u: create_token(u, "default", r) for u, r in USERS}


@pytest.fixture
def client(tokens):
    def _c(username: str):
        return TestClient(app, headers={"Authorization": f"Bearer {tokens[username]}"})
    return _c


@pytest.fixture(autouse=True)
def _fresh_semantic_store():
    """每个用例前把 default 租户的语义层单例清空（本 store 是进程内缓存）。"""
    from octoever.semantic.store import get_semantic_store

    st = get_semantic_store("default")
    st.terms, st.metrics, st.relations = [], [], []
    st.term_folders, st.metric_folders = [], []
    st._loaded = True          # 别再去读库；下面的写入会走写穿透
    yield
    st.terms, st.metrics, st.relations = [], [], []


# ══ 1. 权限 ═══════════════════════════════════════════════════════════

def test_viewer_can_list_packs(client):
    """🔴 GET 必须 viewer 可达 —— 这条红了就是给 MCP 探针埋了谎报的雷。"""
    r = client("pk_viewer").get("/api/v1/skill-packs")
    assert r.status_code == 200, r.text
    body = r.json()
    # 2026-11-01 反诈并入公安（少一个包）；2026-11-28 新增港口包（多一个包）
    assert len(body["packs"]) == 7
    assert all(p["installed"] is False for p in body["packs"])
    assert body["installed"] == {}


def test_viewer_cannot_install(client):
    """🔴 写侧 = analyst+（`semantic` = 60）。去掉 require_permission 即红。"""
    r = client("pk_viewer").post("/api/v1/skill-packs/finance/install")
    assert r.status_code == 403, r.text


def test_viewer_cannot_uninstall(client):
    r = client("pk_viewer").delete("/api/v1/skill-packs/finance")
    assert r.status_code == 403, r.text


def test_analyst_can_install(client):
    r = client("pk_analyst").post("/api/v1/skill-packs/finance/install")
    assert r.status_code == 200, r.text
    assert r.json()["pack_id"] == "finance"
    assert r.json()["version_before"] == ""


# ══ 2. 列表状态 ═══════════════════════════════════════════════════════

def test_list_reports_installed_version_and_counts(client):
    c = client("pk_admin")
    # 🆕 2026-11-01：「反诈」包并入「公安」（pack_id 仍是 public-security）
    assert c.post("/api/v1/skill-packs/public-security/install").status_code == 200

    packs = {p["pack_id"]: p for p in c.get("/api/v1/skill-packs").json()["packs"]}
    ps = packs["public-security"]
    assert ps["installed"] is True
    assert ps["installed_version"] == "1.3.0"   # 🆕 2026-11-15 新增案件类型码表关联
    assert ps["updatable"] is False
    # 🆕 2026-11-15：表关联 24 → 25（新增 case_info.case_type → case_type_dict.type_code）
    assert ps["counts"] == {"terms": 62, "metrics": 32, "relations": 25}
    assert ps["installed_counts"] == {"terms": 62, "metrics": 32, "relations": 25}
    # 未装的包不能报实有行数
    assert packs["finance"]["installed_counts"] is None


def test_list_empty_state_then_after_uninstall(client):
    c = client("pk_admin")
    c.post("/api/v1/skill-packs/legal/install")
    c.delete("/api/v1/skill-packs/legal")
    packs = {p["pack_id"]: p for p in c.get("/api/v1/skill-packs").json()["packs"]}
    assert packs["legal"]["installed"] is False
    assert packs["legal"]["installed_version"] == ""


# ══ 3. 装卸语义 ═══════════════════════════════════════════════════════

def test_install_unknown_pack_is_404(client):
    assert client("pk_admin").post("/api/v1/skill-packs/nope/install").status_code == 404


def test_uninstall_never_installed_is_200_with_zero_removed(client):
    """🔴 幂等：卸载没装过的包不报 404（「已经卸干净了，再点一次」不该弹错误）。"""
    r = client("pk_admin").delete("/api/v1/skill-packs/healthcare")
    assert r.status_code == 200, r.text
    assert r.json()["removed"] == {"terms": 0, "metrics": 0, "relations": 0}
    assert r.json()["removed_total"] == 0


def test_install_then_uninstall_clears_semantic_list(client):
    """端到端：装完 `GET /semantic` 看得到，卸完看**不**到，且手工行还在。"""
    c = client("pk_admin")
    c.post("/api/v1/semantic/terms", json={"name": "我的术语", "definition": "手工"})
    c.post("/api/v1/skill-packs/legal/install")

    names = {t["name"] for t in c.get("/api/v1/semantic").json()["terms"]}
    assert "我的术语" in names and "合同" in names

    c.delete("/api/v1/skill-packs/legal")
    names = {t["name"] for t in c.get("/api/v1/semantic").json()["terms"]}
    assert names == {"我的术语"}, f"卸载后残留：{sorted(names)}"


def test_install_with_all_modules_disabled(client):
    """🔴 D6/§12-6：技能包**不挂 `require_module`** —— 三个模块全关也能装。

    给路由加 `dependencies=[Depends(require_module("nl2sql"))]` 即红。
    """
    # 改能力开关是超管专属（`PUT /admin/tenants/{id}`），所以这里用超管；
    # 装卸本身仍只要求 analyst+，见 test_analyst_can_install。
    c = client("pk_sa")
    # 测试库每次用例前清空全部 meta 表，所以租户行要自己建（生产里它必然已存在）。
    from octoever.utils.tenant_store import get_tenant_store

    get_tenant_store().create("default", "默认空间", "系统默认空间")
    for mod in ("nl2sql", "extraction", "crawl"):
        r = c.put("/api/v1/admin/tenants/default", json={"features": {mod: False}})
        assert r.status_code == 200, r.text
    from octoever.utils.tenant_features import invalidate_features

    invalidate_features("default")
    # 前置条件：三个模块确实是关的（否则「关着也能装」这句断言是空的）
    assert c.get("/api/v1/schema").status_code == 403

    assert c.post("/api/v1/skill-packs/legal/install").status_code == 200
    assert c.get("/api/v1/skill-packs").status_code == 200


def test_install_writes_audit_row(client):
    from octoever.models.utilities import AuditLogEntry
    from octoever.models.base import get_meta_session

    client("pk_analyst").post("/api/v1/skill-packs/finance/install")

    session = get_meta_session()
    try:
        rows = session.query(AuditLogEntry).filter(
            AuditLogEntry.detail.like("%技能包%")).all()
    finally:
        session.close()
    assert rows, "装卸没有落审计"
    assert "finance" in rows[-1].detail


# ══ 4. 旧端点向后兼容 ═════════════════════════════════════════════════

def test_presets_list_keeps_old_shape_and_adds_installed(client):
    """老键（`name`/`terms`/`metrics`）一字不改，新键追加。"""
    c = client("pk_admin")
    c.post("/api/v1/skill-packs/finance/install")

    rows = c.get("/api/v1/semantic/presets").json()
    assert len(rows) == 7   # 2026-11-01 反诈并入公安；2026-11-28 新增港口
    fin = next(r for r in rows if r["name"] == "金融")
    assert fin["terms"] == 16 and fin["metrics"] == 6      # 旧键仍在
    assert fin["pack_id"] == "finance"
    assert fin["installed"] is True
    assert fin["installed_version"] == "1.1.0"   # E1b：金融包加表关联


def test_import_preset_twice_second_changed_zero(client):
    """🔴 旧入口的诚实计数：第二次导入必须报 `changed == 0`。

    沿用旧实现的「循环计数」⇒ 第二次仍报 `imported.terms == 62` ⇒ 红。
    """
    c = client("pk_analyst")
    first = c.post("/api/v1/semantic/presets/公安")
    assert first.status_code == 200, first.text
    assert first.json()["imported"]["terms"] == 62   # 2026-11-14 新增 10 张案件域表

    second = c.post("/api/v1/semantic/presets/公安")
    assert second.status_code == 200, second.text
    assert second.json()["changed"] == 0
    assert second.json()["imported"] == {"terms": 0, "metrics": 0, "relations": 0}
    assert second.json()["skipped"]["terms"] == 62


def test_import_preset_unknown_is_404(client):
    assert client("pk_analyst").post("/api/v1/semantic/presets/不存在").status_code == 404


def test_import_preset_requires_analyst(client):
    assert client("pk_viewer").post("/api/v1/semantic/presets/公安").status_code == 403


# ══ 5. 用户不能给自己手工行打标（schema 白名单）═══════════════════════

def test_user_cannot_stamp_pack_id_via_semantic_api(client):
    """🔴 `pack_id`/`pack_version` 绝不出现在用户可写的 schema 里。

    否则用户能给自己手工行打标 ⇒ 卸载一个包会**删掉他的行**。
    """
    c = client("pk_admin")
    r = c.post("/api/v1/semantic/terms",
               json={"name": "伪装成包行的术语", "pack_id": "finance", "pack_version": "1.0.0"})
    assert r.status_code in (200, 201), r.text

    from octoever.models.semantic import SemanticTerm as STModel

    rows = c.get("/api/v1/semantic").json()["terms"]
    row = next(t for t in rows if t["name"] == "伪装成包行的术语")
    assert row["pack_id"] == "", f"用户写进了来源列：{row['pack_id']}"

    from octoever.models.base import get_meta_session
    session = get_meta_session()
    try:
        db_row = session.query(STModel).filter(STModel.name == "伪装成包行的术语").first()
    finally:
        session.close()
    assert db_row is not None and db_row.pack_id is None

    # 卸载「finance」不能带走它
    c.delete("/api/v1/skill-packs/finance")
    names = {t["name"] for t in c.get("/api/v1/semantic").json()["terms"]}
    assert "伪装成包行的术语" in names

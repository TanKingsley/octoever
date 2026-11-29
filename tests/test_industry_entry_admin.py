"""空间「行业类型」= 研判领域包（2026-11-28）。

## 判定的是什么

创建空间时选行业（下拉），后端只写 `Tenant.config["entity_graph"]["pack"]`：

- 研判入口 `/investigation`（干净地址）据此**直接进壳**；
- 没选过行业的空间仍然看到行业选择页（`configured` 为空串）；
- 行业**只决定研判界面与图谱/归一/标签的领域口径**，⛔ 不接数据源、
  ⛔ 不碰 `config` 里的其它键、⛔ 不自动装业务语义包。

## 四条不许回退

1. **未知行业 400**（创建时也不留下半建好的空间）：静默忽略 = 「保存成功、界面没变」。
2. **读-改-写** `config`：整块替换会把数据源一起抹掉，而接口照样 200。
3. **`""` = 删除覆盖**，不是写空串：库里留一个空串会让两个读函数各行其是。
4. **一个字段三档**（`space` / `default` / `invalid`）：只给生效值的话，
   「没选过」与「显式选了公安」长得一模一样，`invalid` 也看不见。

变异 I1~I5 见文件尾。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.entity_graph.domain_pack import DEFAULT_PACK
from octoever.main import app
from octoever.utils.tenant_store import get_tenant_store

JWT_SECRET = "test-secret-for-industry-entry-tests-0123456789"


def _token(username: str, role: str, tenant_id: str = "default") -> str:
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    return create_token(username, tenant_id, role)


@pytest.fixture
def sa_client():
    return TestClient(
        app, headers={"Authorization": f"Bearer {_token('sa_industry', 'super_admin')}"})


@pytest.fixture
def admin_client():
    return TestClient(
        app, headers={"Authorization": f"Bearer {_token('admin_industry', 'admin')}"})


def _make_tenant(tid: str, name: str = "行业测试空间") -> str:
    get_tenant_store().create(tid, name, "")
    return tid


def _cfg(tid: str) -> dict:
    """直接读 ORM 行 —— 判据必须是**库里真有的东西**，不是接口的回显。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    session = get_meta_session()
    try:
        row = session.query(TenantModel).filter(
            TenantModel.tenant_id == tid).first()
        return dict(row.config) if row is not None and row.config else {}
    finally:
        session.close()


def _set_cfg(tid: str, cfg: dict) -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    session = get_meta_session()
    try:
        row = session.query(TenantModel).filter(
            TenantModel.tenant_id == tid).first()
        row.config = cfg
        session.commit()
    finally:
        session.close()


# ── 创建 ─────────────────────────────────────────────────────────────

def test_create_with_industry_writes_only_the_pack_key(sa_client):
    r = sa_client.post("/api/v1/admin/tenants", json={
        "id": "t_ind_create", "name": "港口空间", "industry": "port"})
    assert r.status_code == 200, r.text
    ind = r.json()["industry"]
    assert ind["pack"] == "port" and ind["effective"] == "port"
    assert ind["source"] == "space" and "港口" in ind["label"]

    cfg = _cfg("t_ind_create")
    assert cfg["entity_graph"] == {"pack": "port"}, (
        "创建时只该写 entity_graph.pack；多写别的键说明顺手碰了 config 的其它部分")


def test_create_without_industry_leaves_no_override(sa_client):
    r = sa_client.post("/api/v1/admin/tenants", json={
        "id": "t_ind_none", "name": "未选行业"})
    assert r.status_code == 200, r.text
    ind = r.json()["industry"]
    assert ind["pack"] == "" and ind["source"] == "default"
    assert ind["effective"] == DEFAULT_PACK.pack_id
    assert "entity_graph" not in _cfg("t_ind_none")


def test_create_rejects_unknown_industry_and_creates_nothing(sa_client):
    r = sa_client.post("/api/v1/admin/tenants", json={
        "id": "t_ind_bad", "name": "拼错的行业", "industry": "no-such-pack"})
    assert r.status_code == 400, r.text
    assert get_tenant_store().get("t_ind_bad") is None, (
        "校验必须发生在建空间之前 —— 否则会留下一个没有删除入口的半成品")


# ── 更新 ─────────────────────────────────────────────────────────────

def test_update_sets_then_clears_override(sa_client):
    tid = _make_tenant("t_ind_set")
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"industry": "port"})
    assert r.status_code == 200, r.text
    assert r.json()["industry"]["source"] == "space"
    assert _cfg(tid)["entity_graph"]["pack"] == "port"

    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"industry": ""})
    assert r.status_code == 200, r.text
    ind = r.json()["industry"]
    assert ind["pack"] == "" and ind["source"] == "default"
    assert ind["effective"] == DEFAULT_PACK.pack_id
    block = _cfg(tid).get("entity_graph") or {}
    assert "pack" not in block, (
        "`\"\"` 必须是**删除**这个键；留一个空串会让 tenant_pack_override 与 "
        "resolve_pack_id 对同一个库状态给出两种解释")


def test_update_without_industry_does_not_touch_it(sa_client):
    tid = _make_tenant("t_ind_keep")
    sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"industry": "port"})
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"name": "改个名字"})
    assert r.status_code == 200, r.text
    assert _cfg(tid)["entity_graph"]["pack"] == "port", (
        "`None` = 这一次不动它；改名字的请求顺手把行业清掉就是静默失败")


def test_update_keeps_other_config_keys(sa_client):
    """🔴 行业 ≠ 数据源：读-改-写只动 `entity_graph.pack`，别的键一个都不能少。"""
    tid = _make_tenant("t_ind_cfg")
    _set_cfg(tid, {"datasources": [{"id": "ds_stay", "name": "本地库"}],
                   "crawl": {"enabled": True}})
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"industry": "port"})
    assert r.status_code == 200, r.text
    cfg = _cfg(tid)
    assert cfg["entity_graph"]["pack"] == "port"
    assert cfg["datasources"] == [{"id": "ds_stay", "name": "本地库"}], (
        "写行业把数据源配置抹掉了 —— 整块替换 config 的典型症状")
    assert cfg["crawl"] == {"enabled": True}


def test_update_rejects_unknown_industry(sa_client):
    tid = _make_tenant("t_ind_reject")
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"industry": "no-such-pack"})
    assert r.status_code == 400, r.text
    assert "entity_graph" not in _cfg(tid)


def test_stored_unknown_pack_is_flagged_not_hidden(sa_client):
    """库里存了已下线的包：生效值回落，但 `source=invalid` 必须让超管看见。"""
    tid = _make_tenant("t_ind_invalid")
    _set_cfg(tid, {"entity_graph": {"pack": "gone-pack"}})
    r = sa_client.get("/api/v1/admin/tenants")
    assert r.status_code == 200, r.text
    row = [t for t in r.json() if t["id"] == tid][0]
    ind = row["industry"]
    assert ind["pack"] == "gone-pack" and ind["source"] == "invalid"
    assert ind["effective"] == DEFAULT_PACK.pack_id


# ── 名单 / 入口 ──────────────────────────────────────────────────────

def test_industries_endpoint_lists_backend_packs(sa_client):
    r = sa_client.get("/api/v1/admin/tenants/industries")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["default"] == DEFAULT_PACK.pack_id
    ids = [x["id"] for x in body["items"]]
    assert "port" in ids and DEFAULT_PACK.pack_id in ids
    port = [x for x in body["items"] if x["id"] == "port"][0]
    assert "港口" in port["label"] and port["version"]


def test_industries_endpoint_is_super_admin_only(admin_client):
    assert admin_client.get("/api/v1/admin/tenants/industries").status_code == 403


def test_pack_endpoint_exposes_configured_override(sa_client):
    """研判入口据 `configured` 判「空间选过行业」—— 只看生效包永远分不出来。"""
    tid = _make_tenant("t_ind_pack")
    sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"industry": "port"})
    client = TestClient(
        app, headers={"Authorization": f"Bearer {_token('u_ind_pack', 'analyst', tid)}"})
    body = client.get("/api/v1/entity-graph/pack").json()
    assert body["configured"] == "port"
    assert body["pack"]["pack_id"] == "port"

    plain = _make_tenant("t_ind_pack_none")
    client2 = TestClient(
        app, headers={"Authorization": f"Bearer {_token('u_ind_none', 'analyst', plain)}"})
    body2 = client2.get("/api/v1/entity-graph/pack").json()
    assert body2["configured"] == ""
    assert body2["pack"]["pack_id"] == DEFAULT_PACK.pack_id


MUTATIONS = [
    ("I1 未知行业不再被拒（保存成功、界面没变）",
     "src/octoever/admin/tenant_routes.py",
     "    if pid not in ids:",
     "    if False:",
     "tests/test_industry_entry_admin.py::test_create_rejects_unknown_industry_and_creates_nothing"),

    ("I2 写行业时整块替换 config（数据源静默消失）",
     "src/octoever/entity_graph/domain_pack.py",
     "        cfg = dict(row.config) if row.config else {}",
     "        cfg = {}",
     "tests/test_industry_entry_admin.py::test_update_keeps_other_config_keys"),

    ("I3 清除覆盖写成空串（库里留一个解释不了的键）",
     "src/octoever/entity_graph/domain_pack.py",
     "            block.pop(\"pack\", None)",
     "            block[\"pack\"] = \"\"",
     "tests/test_industry_entry_admin.py::test_update_sets_then_clears_override"),

    ("I4 入口按生效包自动进入（没选行业的空间也进公安壳）",
     "src/octoever/static/investigation-dist/boot.js",
     '      var pid = String((d && d.configured) || "");',
     '      var pid = String((d && d.pack && d.pack.pack_id) || "");',
     "tests/test_investigation_industry_entry.py::test_clean_entry_auto_enters_configured_industry"),

    ("I5 左下角「返回工作台」做成「切换行业」死链",
     "src/octoever/static/investigation-dist/framework/framework.js",
     '<a class="side-back" href="/"',
     '<a class="side-back" href="/investigation?pick=1"',
     "tests/test_investigation_industry_entry.py::"
     "test_shell_returns_to_workbench_from_sidebar"),
]

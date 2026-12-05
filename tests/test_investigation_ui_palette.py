"""研判壳的**空间默认配色**（`Tenant.config["investigation"]["palette"]`，B 批）。

四条语义，每条都对应一种"看起来配上了、其实没有"的失败：

1. **缺键 = `archive`**（前端 `:root` 就是档案台），⛔ 不是"没有配色"；
2. **存了白名单外的值 ⇒ 回落 `archive`，但来源必须回 `invalid`** ——
   静默当成"没配过"，管理员会以为配上了（同 `/entity-graph/pack` 对不存在的包的口径）；
3. **写内层块是读-改-写**：`cfg["investigation"] = {...}` 属整块替换，
   会顺手抹掉这条块里别的键（`_merge_block` 那个坑的同款）；
4. **写面是空间管理员**，未知值 400（⛔ 静默回落）。

前端侧（开屏优先级、切换器显示来源）见 `tests/test_investigation_shell_palette.py`。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.utils.tenant_store import get_tenant_store

URL = "/api/v1/investigation/ui"
TENANT = "t_ui_palette"
JWT_SECRET = "test-secret-ui-palette-0123456789abcdef"


def _raw_config() -> dict:
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    s = get_meta_session()
    try:
        row = s.query(TenantModel).filter(TenantModel.tenant_id == TENANT).first()
        return dict(row.config or {}) if row else {}
    finally:
        s.close()


def _write_raw_config(cfg: dict) -> None:
    """直接改库（模拟"手改过库 / 早期版本写坏"与"别的写面留下的键"）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    s = get_meta_session()
    try:
        row = s.query(TenantModel).filter(TenantModel.tenant_id == TENANT).first()
        row.config = cfg  # 新对象 ⇒ SQLAlchemy 记为变更
        s.commit()
    finally:
        s.close()


def _reset() -> None:
    cfg = _raw_config()
    cfg.pop("investigation", None)
    _write_raw_config(cfg)


def _client(role: str = "analyst", username: str = "") -> TestClient:
    import uuid

    import octoever.config as _config
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    _config.settings.jwt_secret = JWT_SECRET
    # ⚠️ 每次一个新用户名：`UserStore.create` 对重名抛 IntegrityError（同文件多条用例会撞）
    username = username or ("ui_pal_" + uuid.uuid4().hex[:8])
    UserStore().create(username, "Dummy@12345", TENANT, role=role)
    token = create_token(username, TENANT, role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


@pytest.fixture(autouse=True)
def _tenant():
    get_tenant_store().create(TENANT, "配色测试空间", "")
    _reset()
    yield
    _reset()


def test_missing_key_means_archive():
    """没配过 ⇒ `archive` + `source=default`（⛔ 不是 404 / 不是空串）。"""
    body = _client().get(URL).json()
    assert body["palette"] == "archive"
    assert body["source"] == "default"
    assert body["palettes"] == ["archive", "command", "gov", "plain"]


def test_personnel_raw_defaults_true_and_space_can_turn_off():
    """重点人员标识默认明文：缺键=True；空间关掉后读回 False，且不抹掉别的键。"""
    from octoever.utils.investigation_config import get_investigation_config_store

    body = _client().get(URL).json()
    assert body["personnel_identifiers_default_raw"] is True
    assert body["personnel_victim_identifiers_default_raw"] is True
    store = get_investigation_config_store()
    store.set_palette(TENANT, "command")
    store.set_personnel_default_raw(TENANT, False)
    store.set_personnel_victim_raw(TENANT, False)
    body = _client().get(URL).json()
    assert body["personnel_identifiers_default_raw"] is False
    assert body["personnel_victim_identifiers_default_raw"] is False
    assert body["palette"] == "command", "写明文开关把 palette 抹掉了"
    raw = _raw_config().get("investigation") or {}
    assert raw.get("personnel_identifiers_default_raw") is False
    assert raw.get("personnel_victim_identifiers_default_raw") is False


def test_space_value_reads_back():
    r = _client("admin").put(URL, json={"palette": "command"})
    assert r.status_code == 200, r.text
    body = _client().get(URL).json()
    assert body["palette"] == "command", "写进去的空间默认读不回来"
    assert body["source"] == "space"


def test_invalid_stored_value_falls_back_but_says_so():
    """库里存了白名单外的值 ⇒ 生效 `archive`，**来源必须是 `invalid`**。

    变异 UV1：让 `palette_of_cfg` 永远回 default ⇒ 红（管理员永远看不到自己配错了）。
    """
    cfg = _raw_config()
    cfg["investigation"] = {"palette": "neon"}
    _write_raw_config(cfg)
    body = _client().get(URL).json()
    assert body["palette"] == "archive"
    assert body["source"] == "invalid", "无效值被静默当成「没配过」"


def test_put_requires_admin():
    r = _client("analyst").put(URL, json={"palette": "gov"})
    assert r.status_code == 403, r.text
    assert _client().get(URL).json()["source"] == "default"


def test_put_rejects_unknown_value():
    """未知值 ⇒ 400，且库里**一个字节都不动**（⛔ 静默回落 = 管理员以为配上了）。"""
    r = _client("admin").put(URL, json={"palette": "neon"})
    assert r.status_code == 400, r.text
    assert "neon" in r.json()["detail"]
    assert _raw_config().get("investigation") is None


def test_put_merges_block_and_keeps_other_config():
    """写内层块是读-改-写：块里别的键、以及 `Tenant.config` 别的顶层键都必须原封不动。

    变异 UV2：改成整块替换 `cfg[_BLOCK] = {...}` ⇒ 红（顺手抹掉别的写面的键）。
    """
    cfg = _raw_config()
    cfg["investigation"] = {"palette": "gov", "future_key": 1}
    cfg["agent_config"] = {"context_turns": 5}
    _write_raw_config(cfg)

    assert _client("admin").put(URL, json={"palette": "command"}).status_code == 200
    after = _raw_config()
    assert after["investigation"] == {"palette": "command", "future_key": 1}, (
        "内层块被整块替换了 —— 块里别的键被抹掉")
    assert after["agent_config"] == {"context_turns": 5}, (
        "写配色把 `Tenant.config` 的其它顶层键也改了")


# ── 超管门户的空间配置面：`PUT /admin/tenants/{id}` 带 `investigation` ──
# 这条面与壳里的 `PUT /investigation/ui` 改**同一列**（`Tenant.config["investigation"]`）：
# 壳里那个只能设**自己所在空间**，门户这个能跨空间 —— 两者互为镜像，与 mcp_ext 的两个写面同形。

def _sa() -> TestClient:
    import octoever.config as _config
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    _config.settings.jwt_secret = JWT_SECRET
    name = "ui_pal_sa"
    UserStore().create(name, "Dummy@12345", "default", role="super_admin")
    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(name, 'default', 'super_admin')}"})


def test_admin_tenant_put_sets_space_palette():
    """门户空间配置面写 `investigation.palette`，壳的 `GET /ui` 必须当场读得到。

    变异 IV3：`TenantOut` 不回 `investigation` ⇒ 红（门户保存后列表里看不到新值）。
    """
    r = _sa().put(f"/api/v1/admin/tenants/{TENANT}",
                  json={"investigation": {"palette": "gov"}})
    assert r.status_code == 200, r.text
    assert r.json()["investigation"]["palette"] == "gov"
    assert _client().get(URL).json()["palette"] == "gov"


def test_admin_tenant_put_rejects_unknown_palette():
    """未知值 ⇒ 400，库里不动（变异 IV1：去掉白名单 ⇒ 红）。"""
    _client("admin").put(URL, json={"palette": "command"})
    r = _sa().put(f"/api/v1/admin/tenants/{TENANT}",
                  json={"investigation": {"palette": "neon"}})
    assert r.status_code == 400, r.text
    assert _client().get(URL).json()["palette"] == "command"


def test_admin_tenant_put_rejects_unknown_keys():
    r = _sa().put(f"/api/v1/admin/tenants/{TENANT}",
                  json={"investigation": {"dark": True}})
    assert r.status_code == 400, r.text
    assert "dark" in r.json()["detail"]


def test_admin_tenant_put_absent_investigation_keeps_value():
    """只改名字的脚本 ⛔ 不该把空间默认配色顺手恢复成档案台（缺键 = 不动）。

    变异 IV2：`investigation = None` 改成 `investigation = "archive"` ⇒ 红。
    """
    _client("admin").put(URL, json={"palette": "gov"})
    r = _sa().put(f"/api/v1/admin/tenants/{TENANT}",
                  json={"name": "配色测试空间（改名）"})
    assert r.status_code == 200, r.text
    assert _client().get(URL).json()["palette"] == "gov", (
        "不带 investigation 的保存把空间默认配色改掉了")


def test_admin_list_reports_invalid_source():
    """列表里 `source=invalid` 必须如实下发（⛔ 只回生效值 ⇒ 超管看不出配错了）。"""
    cfg = _raw_config()
    cfg["investigation"] = {"palette": "neon"}
    _write_raw_config(cfg)
    items = _sa().get("/api/v1/admin/tenants").json()
    mine = next(x for x in items if x["id"] == TENANT)
    assert mine["investigation"] == {"palette": "archive", "source": "invalid"}


MUTATIONS = [
    ("UV1 存了无效值也报成「没配过」（管理员以为配上了）",
     "src/octoever/utils/investigation_config.py",
     '    if raw in PALETTES:\n        return raw, "space"\n    return DEFAULT_PALETTE, "invalid"',
     '    return DEFAULT_PALETTE, "default"',
     "tests/test_investigation_ui_palette.py::test_invalid_stored_value_falls_back_but_says_so"),

    ("UV2 写配色整块替换 investigation 块（抹掉块里别的键）",
     "src/octoever/utils/investigation_config.py",
     "            cfg[_BLOCK] = {**block, PALETTE_SUBKEY: value}",
     "            cfg[_BLOCK] = {PALETTE_SUBKEY: value}",
     "tests/test_investigation_ui_palette.py::test_put_merges_block_and_keeps_other_config"),

    ("UV3 写面不收白名单（未知值静默落库）",
     "src/octoever/api/routes_investigation.py",
     '    if req.palette not in PALETTES:\n'
     "        raise HTTPException(\n"
     "            status_code=400,\n"
     "            detail=f\"未知的运行配色：{req.palette}（可用：{'/'.join(PALETTES)}）\")\n",
     "",
     "tests/test_investigation_ui_palette.py::test_put_rejects_unknown_value"),

    ("IV1 门户写面不收白名单（未知配色静默落库）",
     "src/octoever/admin/tenant_routes.py",
     '            if value not in PALETTES:\n'
     "                raise HTTPException(\n"
     '                    status_code=400,\n'
     "                    detail=f\"未知的运行配色: {value}（可用: {'/'.join(PALETTES)}）\")\n"
     "            investigation = value",
     "            investigation = value",
     "tests/test_investigation_ui_palette.py::test_admin_tenant_put_rejects_unknown_palette"),

    ("IV2 不带 investigation 的保存把空间默认恢复成档案台",
     "src/octoever/admin/tenant_routes.py",
     "    investigation = None\n",
     '    investigation = "archive"\n',
     "tests/test_investigation_ui_palette.py::test_admin_tenant_put_absent_investigation_keeps_value"),

    ("IV3 TenantOut 不回 investigation（门户保存后看不到新值）",
     "src/octoever/admin/tenant_routes.py",
     "        subagents_parallel_on=subagents_parallel_on,\n"
     "        investigation=_investigation_out(tenant_id),\n",
     "        subagents_parallel_on=subagents_parallel_on,\n",
     "tests/test_investigation_ui_palette.py::test_admin_tenant_put_sets_space_palette"),
]

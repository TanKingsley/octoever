"""空间级角色**显示名**：只改名字，不改权限码。

判据集中在**会静默错**的三处：

1. 未知角色码被收下 ⇒ 界面多一个假角色、保存 200；
2. 空名字落库 ⇒ 成员列表出现空白徽章；
3. 角色名按空间隔离失效 ⇒ 港口改了，公安跟着变。

⚠️ 只跑本文件：`pytest tests/test_role_labels.py --no-cov`
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

PW = "RoleLabel@12345"
SECRET = "role-label-test-secret-0123456789"


def _tenant(tid: str, name: str):
    from octoever.utils.tenant_store import get_tenant_store
    get_tenant_store().create(tid, name)


def test_normalize_defaults_and_rejects_blanks():
    from octoever.utils.role_labels import DEFAULT_LABELS, normalize

    out = normalize({"analyst": "风险研判员", "admin": ""})
    assert out["analyst"] == "风险研判员"
    assert out["admin"] == DEFAULT_LABELS["admin"], "空名字没有回落默认"
    assert set(out) == set(DEFAULT_LABELS), "五个权限码必须恒在"


def test_store_is_per_space_and_defaults_are_independent():
    from octoever.utils.role_labels import get_role_label_store

    _tenant("sp_lab_a", "A 空间")
    _tenant("sp_lab_b", "B 空间")
    store = get_role_label_store()
    saved = store.save("sp_lab_a", {"analyst": "风险研判员"})
    assert saved["analyst"] == "风险研判员"
    assert store.get("sp_lab_b")["analyst"] == "分析师", (
        "A 空间的角色名漏到 B 空间了")
    assert store.label("sp_lab_a", "analyst") == "风险研判员"


def _client() -> TestClient:
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app
    import octoever.config as cfg

    cfg.settings.jwt_secret = SECRET
    _tenant("sp_lab_api", "API 空间")
    UserStore().create("lab_sa", PW, "sp_lab_api", role="super_admin")
    token = create_token("lab_sa", "sp_lab_api", "super_admin")
    return TestClient(app, headers={"Authorization": "Bearer " + token})


def test_tenant_out_and_put_round_trip_role_labels():
    c = _client()
    rows = c.get("/api/v1/admin/tenants").json()
    row = next(t for t in rows if t["id"] == "sp_lab_api")
    assert row["role_labels"]["analyst"] == "分析师"

    r = c.put("/api/v1/admin/tenants/sp_lab_api",
              json={"role_labels": {"analyst": "风险研判员",
                                    "viewer": "只读访客"}})
    assert r.status_code == 200, r.text
    got = r.json()["role_labels"]
    assert got["analyst"] == "风险研判员"
    assert got["viewer"] == "只读访客"
    assert got["admin"] == "管理员", "没传的码没有回落默认"

    rows = c.get("/api/v1/admin/tenants").json()
    row = next(t for t in rows if t["id"] == "sp_lab_api")
    assert row["role_labels"]["analyst"] == "风险研判员"


def test_unknown_code_or_blank_label_is_400():
    c = _client()
    bad = c.put("/api/v1/admin/tenants/sp_lab_api",
                json={"role_labels": {"god": "神"}})
    assert bad.status_code == 400, bad.text
    blank = c.put("/api/v1/admin/tenants/sp_lab_api",
                  json={"role_labels": {"analyst": "   "}})
    assert blank.status_code == 400, blank.text

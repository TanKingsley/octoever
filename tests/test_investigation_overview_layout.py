"""研判总览布局（`/investigation/overview/layout`）—— 块集合 / 顺序 / 窗口天数。

本批咬住四处**会静默错**的地方：

1. **坏配置把整屏变白**：读面必须 fail-open（`trend` 缺 ⇒ 补回首位），⛔ 抛错；
2. **写面"尽量修好再存"**：未知块 / 重复块 / 隐藏主图 / 非法窗口 ⇒ 一律 400，
   ⛔ 存进去后下次打开才发现少块、且没人报错；
3. **非管理员改全空间的屏**：PUT 必须服务端判角色（前端隐藏按钮不算门）；
4. **目录两份**：前端若另抄名单，加块/改名后前后端漂移且零报错 ——
   `catalog` 必须来自服务端 `WIDGETS`。
"""

from __future__ import annotations

T = "default"


def _client(role: str = "admin", username: str = "cl_lay"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    UserStore().create(username, "Dummy@12345", "default", role=role)
    token = create_token(username, "default", role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def _seed_tenant(tenant_id: str = T) -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

    s = get_meta_session()
    try:
        if s.query(Tenant).filter(Tenant.tenant_id == tenant_id).first() is None:
            s.add(Tenant(tenant_id=tenant_id, name=tenant_id, database_url=""))
            s.commit()
    finally:
        s.close()


def _reset_layout(tenant_id: str = T) -> None:
    from octoever.utils.investigation_layout_store import invalidate_layout_cache

    invalidate_layout_cache(tenant_id)


def test_normalize_is_fail_open_and_repairs_trend():
    from octoever.utils.investigation_layout_store import (
        DEFAULT_WIDGETS, normalize_layout)

    for raw in (None, [], "x", {"widgets": "x"}, {"widgets": []}):
        lay, _ = normalize_layout(raw)
        assert lay["widgets"] == list(DEFAULT_WIDGETS), (
            f"坏配置 {raw!r} 没回落默认 ⇒ 整屏可能变白")
        assert lay["window_days"] == 14

    lay, dropped = normalize_layout({
        "widgets": ["types", "nope", "types", "sources"],
        "window_days": 9})
    assert lay["widgets"] == ["trend", "types", "sources"], (
        "未知/重复块没丢，或 `trend` 缺了没补回首位")
    assert "nope" in dropped and "types" in dropped, "被丢掉的键要回吐"
    assert lay["window_days"] == 14, "非法窗口天数没回落 14"


def test_normalize_accepts_dict_items_and_truncates():
    from octoever.utils.investigation_layout_store import normalize_layout

    lay, dropped = normalize_layout({
        "widgets": [{"key": "trend"}, {"key": "alerts"}],
        "window_days": 30})
    assert lay["widgets"] == ["trend", "alerts"]
    assert lay["window_days"] == 30
    assert dropped == []


def test_validate_is_strict():
    from octoever.utils.investigation_layout_store import validate_layout

    ok = validate_layout({"widgets": ["trend", "alerts"], "window_days": 7})
    assert ok == {"widgets": ["trend", "alerts"], "window_days": 7}

    bad = [
        None,
        {},
        {"widgets": []},
        {"widgets": ["nope"]},
        {"widgets": ["trend", "trend"]},
        {"widgets": ["types"]},                      # 隐藏主图
        {"widgets": ["trend"], "window_days": 9},
        {"widgets": ["trend"], "window_days": "14"},
    ]
    for raw in bad:
        try:
            validate_layout(raw)
        except ValueError:
            continue
        raise AssertionError(f"写面接受了不合规布局：{raw!r}")


def test_get_layout_default_and_catalog_comes_from_server():
    from octoever.utils.investigation_layout_store import (
        DEFAULT_WIDGETS, WIDGETS)

    _seed_tenant()
    _reset_layout()
    body = _client().get("/api/v1/investigation/overview/layout").json()
    assert body["widgets"] == list(DEFAULT_WIDGETS), "默认布局漂了"
    assert body["window_days"] == 14
    assert body["can_edit"] is True
    assert [c["key"] for c in body["catalog"]] == [w["key"] for w in WIDGETS], (
        "catalog 不是服务端目录（前端会自己抄名单）")
    assert [o["days"] for o in body["window_days_options"]] == [7, 14, 30]
    assert all(c.get("label") and c.get("slot") for c in body["catalog"])

    analyst = _client(role="analyst", username="cl_lay_an").get(
        "/api/v1/investigation/overview/layout").json()
    assert analyst["can_edit"] is False, "分析员不该看到布局入口"


def test_put_requires_admin_and_persists():
    _seed_tenant()
    _reset_layout()
    payload = {"widgets": ["trend", "alerts", "runs"], "window_days": 7}

    r = _client(role="analyst", username="cl_lay_an2").put(
        "/api/v1/investigation/overview/layout", json=payload)
    assert r.status_code == 403, "非管理员能改全空间的布局"

    c = _client(username="cl_lay_admin")
    r = c.put("/api/v1/investigation/overview/layout", json=payload)
    assert r.status_code == 200, r.text
    assert r.json() == {"widgets": ["trend", "alerts", "runs"],
                        "window_days": 7}

    got = c.get("/api/v1/investigation/overview/layout").json()
    assert got["widgets"] == ["trend", "alerts", "runs"]
    assert got["window_days"] == 7

    layer = c.put("/api/v1/investigation/overview/layout",
                  json={"widgets": ["types"], "window_days": 14})
    assert layer.status_code == 400, "隐藏主图没有 400"

    bad = c.put("/api/v1/investigation/overview/layout",
                json={"widgets": ["trend", "nope"], "window_days": 14})
    assert bad.status_code == 400, "未知块没有 400"


def test_save_layout_unknown_tenant_is_none():
    from octoever.utils.investigation_layout_store import save_layout

    assert save_layout("ghost_tenant_no_such", {
        "widgets": ["trend"], "window_days": 14}) is None


def test_store_round_trip_and_cache_invalidation():
    from octoever.utils.investigation_layout_store import (
        DEFAULT_WIDGETS, load_layout, save_layout)

    _seed_tenant()
    _reset_layout()
    assert load_layout(T)["widgets"] == list(DEFAULT_WIDGETS)
    saved = save_layout(T, {"widgets": ["trend", "sources", "runs"],
                            "window_days": 30})
    assert saved["widgets"] == ["trend", "sources", "runs"]
    got = load_layout(T)
    assert got["widgets"] == ["trend", "sources", "runs"], (
        "保存后读缓存没失效 ⇒ 界面刷新回到旧布局")
    # 还原，免得住进库里影响别的用例
    save_layout(T, {"widgets": list(DEFAULT_WIDGETS), "window_days": 14})


MUTATIONS = [
    ("L1 读面不再补回主图（坏配置 ⇒ 空屏）",
     "src/octoever/utils/investigation_layout_store.py",
     '    if "trend" not in seen:\n        out.insert(0, "trend")',
     '    if False:\n        out.insert(0, "trend")',
     "tests/test_investigation_overview_layout.py::"
     "test_normalize_is_fail_open_and_repairs_trend"),

    ("L2 写面允许隐藏主图（一屏主图没了）",
     "src/octoever/utils/investigation_layout_store.py",
     '    if "trend" not in seen:\n        raise ValueError("主图（警情趋势）不能隐藏")',
     '    if False:\n        raise ValueError("主图（警情趋势）不能隐藏")',
     "tests/test_investigation_overview_layout.py::test_validate_is_strict"),

    ("L3 PUT 去掉管理员门（任何登录用户能改全空间布局）",
     "src/octoever/api/routes_investigation.py",
     '    _require_role(request, "admin")\n    tenant_id = get_tenant(request)',
     '    tenant_id = get_tenant(request)',
     "tests/test_investigation_overview_layout.py::test_put_requires_admin_and_persists"),

    ("L4 写面放过非法窗口天数（存进去、界面显示 9 天、无人报错）",
     "src/octoever/utils/investigation_layout_store.py",
     "    if wd not in WINDOW_DAYS:\n        raise ValueError(",
     "    if False:\n        raise ValueError(",
     "tests/test_investigation_overview_layout.py::test_validate_is_strict"),
]

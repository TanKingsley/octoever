"""操作审计的板块 / 颜色 / 空间归属 + 新增写操作的审计（2026-10-25）。

判据三条（对应用户拍板的三个设计选择）：

1. 新模块有自己的板块：**数据采集 / 智能调度 / 数据治理 / 告警与通知**；
2. 颜色三级回落：单动作色 > 板块底色 > 未知色 —— 新动作**不会一律灰**；
3. `action_types()` 按**当前空间**统计（原先固定读单例的 `default` ⇒ 其他空间
   的筛选项静默缺项）。

另加两条「补了审计」的落点判据：资产 PUT / 同步、评估用例删除。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from octoever.db.connector import TableInfo
from octoever.utils import audit_log as AL
from octoever.utils.audit_log import (
    CATEGORY_COLORS,
    CATEGORY_ORDER,
    LEGACY_MAP,
    category_for_action,
    color_for_action,
    get_audit_log,
    set_tenant_context,
)


def _req(tenant_id: str = "default"):
    """路由函数只读 `scope` + `client`，不需要真 Request。"""
    return SimpleNamespace(
        scope={"username": "u", "tenant_id": tenant_id, "role": "admin"},
        client=None,
    )


@pytest.fixture(autouse=True)
def _reset_tenant_context():
    yield
    set_tenant_context(None)


def _actions() -> list[AL.AuditEntry]:
    return get_audit_log().list(all_tenants=True)


def _seed_tenant(tenant_id: str = "default") -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

    session = get_meta_session()
    try:
        if session.query(Tenant).filter(Tenant.tenant_id == tenant_id).first() is None:
            session.add(Tenant(tenant_id=tenant_id, name=tenant_id, database_url=""))
            session.commit()
    finally:
        session.close()


def _tables(*names: str) -> list[TableInfo]:
    return [TableInfo(name=n, columns=[
        {"name": "id", "type": "INTEGER", "nullable": False, "primary_key": True, "comment": ""},
    ], foreign_keys=[], comment="", is_view=False) for n in names]


# ═══════════════════════════════════════════════════════════
#  板块与颜色
# ═══════════════════════════════════════════════════════════


def test_new_boards_are_present_and_ordered():
    for board in ("数据采集", "智能调度", "数据治理", "告警与通知"):
        assert board in CATEGORY_ORDER
    assert len(CATEGORY_ORDER) == len(set(CATEGORY_ORDER)) == 11
    assert CATEGORY_ORDER[-1] == "其他"
    # 前端 `user.html` 的 `categoryOrder` 与本表同序（手工同步，改一处要改两处）
    assert CATEGORY_ORDER.index("智能提取") < CATEGORY_ORDER.index("数据采集")
    assert CATEGORY_ORDER.index("数据治理") < CATEGORY_ORDER.index("告警与通知")


@pytest.mark.parametrize("action, board", [
    ("采集源创建", "数据采集"),
    ("栏目词表保存", "数据采集"),
    ("暂停智能调度任务", "智能调度"),
    ("修改智能调度提示词", "智能调度"),
    ("行级权限配置", "数据治理"),
    ("采纳评估用例", "数据治理"),
    ("创建告警规则", "告警与通知"),
    ("更新邮件推送配置", "系统配置"),
])
def test_actions_map_to_their_board(action: str, board: str):
    assert category_for_action(action) == board


def test_legacy_english_names_still_resolve():
    """旧英文 action 必须先归并成中文名再查板块（否则历史数据全落「其他」）。"""
    english, chinese = next(
        (k, v) for k, v in LEGACY_MAP.items()
        if category_for_action(v) != "其他")
    assert category_for_action(english) == category_for_action(chinese)
    assert category_for_action(english) != "其他"


def test_uncolored_action_uses_board_color():
    """未单独配色的动作 ⇒ 板块底色。🔴 灰 = 「分类失败」的观感，就是这条在防的事。"""
    color = color_for_action("栏目词表保存")
    assert color == CATEGORY_COLORS["数据采集"]
    assert color != AL._UNKNOWN_COLOR


def test_explicit_action_color_beats_board_color():
    override = {"bg": "#000001", "fg": "#ffffff"}
    assert color_for_action("采集源创建", {"采集源创建": override}) == override


def test_unknown_action_still_gets_a_color():
    assert color_for_action("从未登记过的动作") == AL._UNKNOWN_COLOR


# ═══════════════════════════════════════════════════════════
#  空间归属
# ═══════════════════════════════════════════════════════════


def test_action_types_is_scoped_to_the_current_tenant():
    set_tenant_context("space-a")
    AL.audit("u", "采集源创建", "a")
    set_tenant_context("space-b")
    AL.audit("u", "指标查询", "b")

    names_b = {t["action"] for t in get_audit_log().action_types()}
    assert "指标查询" in names_b
    assert "采集源创建" not in names_b, "⛔ B 空间不该看到 A 空间的动作类型"

    set_tenant_context("space-a")
    names_a = {t["action"] for t in get_audit_log().action_types()}
    assert "采集源创建" in names_a
    assert "指标查询" not in names_a


def test_action_types_carries_board_and_fallback_color():
    set_tenant_context("space-c")
    AL.audit("u", "栏目词表保存", "x")
    item = next(t for t in get_audit_log().action_types()
                if t["action"] == "栏目词表保存")
    assert item["category"] == "数据采集"
    assert item["bg"] == CATEGORY_COLORS["数据采集"]["bg"]
    assert item["fg"] == CATEGORY_COLORS["数据采集"]["fg"]


# ═══════════════════════════════════════════════════════════
#  新增写操作的审计
# ═══════════════════════════════════════════════════════════


def test_asset_update_writes_audit():
    from octoever.admin.asset_catalog import list_assets, upsert_assets
    from octoever.admin.asset_routes import AssetPatch, update_data_asset

    _seed_tenant()
    upsert_assets("default", "ds-a", "", _tables("orders"))
    asset_id = list_assets("default")["assets"][0]["id"]

    set_tenant_context("default")
    asyncio.run(update_data_asset(asset_id, AssetPatch(owner="数据组"), _req()))

    entries = [e for e in _actions() if e.action == "更新数据资产"]
    assert len(entries) == 1
    assert asset_id in entries[0].detail
    assert "owner" in entries[0].detail
    assert "数据组" not in entries[0].detail, "detail 只记字段名，⛔ 不记值"


def test_asset_sync_writes_one_summary_audit(monkeypatch):
    import octoever.admin.asset_routes as routes
    import octoever.admin.datasource_routes as dr

    class _Store:
        def list(self, tenant_id):
            return [{"id": "ds-a", "name": "S", "db_type": "sqlite", "db_name": "x.db"}]

    monkeypatch.setattr(routes, "get_datasource_store", lambda: _Store())
    monkeypatch.setattr(dr, "_introspect_tables",
                        lambda *a, **k: (_tables("orders", "users"), "2026-10-25 10:00:00"))

    _seed_tenant()
    set_tenant_context("default")
    body = asyncio.run(routes.sync_data_assets(_req(), None))
    assert body["results"][0]["ok"] is True

    entries = [e for e in _actions() if e.action == "同步数据资产"]
    # 🔴 一次同步可能几百张表 ⇒ 只记一条汇总，不逐表记
    assert len(entries) == 1
    assert "数据源 1/1 成功" in entries[0].detail


def test_eval_delete_case_writes_audit():
    from octoever import nl2sql_eval as ev
    from octoever.admin import nl2sql_eval_routes as routes

    s = ev.create_set("集", "t-eval", cases=[
        {"question": "有多少用户", "expected_sql": "SELECT COUNT(*) FROM users"},
    ])
    case_id = ev.list_cases(s["id"], "t-eval")[0]["id"]

    set_tenant_context("t-eval")
    routes.delete_case(_req("t-eval"), s["id"], case_id)

    entries = [e for e in _actions() if e.action == "删除评估用例"]
    assert len(entries) == 1
    assert entries[0].tenant_id == "t-eval"
    assert case_id in entries[0].detail
    assert "有多少用户" not in entries[0].detail, "detail ⛔ 不放业务问题原文"


# ═══════════════════════════════════════════════════════════
#  变异（scripts/mutate.py tests/test_audit_taxonomy.py）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("T1 类型清单改回只看单例的默认空间",
     "src/octoever/utils/audit_log.py",
     "        tenant_id = _current_tenant.get() or self._tenant_id\n"
     "        session = get_meta_session()\n"
     "        try:\n"
     "            rows = session.query(AuditModel.action)",
     "        tenant_id = self._tenant_id\n"
     "        session = get_meta_session()\n"
     "        try:\n"
     "            rows = session.query(AuditModel.action)",
     "tests/test_audit_taxonomy.py::test_action_types_is_scoped_to_the_current_tenant"),

    ("T2 去掉板块底色回落（新动作一律灰）",
     "src/octoever/utils/audit_log.py",
     "    return (overrides or {}).get(name) or CATEGORY_COLORS.get(category) or _UNKNOWN_COLOR",
     "    return (overrides or {}).get(name) or _UNKNOWN_COLOR",
     "tests/test_audit_taxonomy.py::test_uncolored_action_uses_board_color"),

    ("T3 资产同步不落审计",
     "src/octoever/admin/asset_routes.py",
     '        request, "同步数据资产",',
     '        request, "同步数据资产（未记录）",',
     "tests/test_audit_taxonomy.py::test_asset_sync_writes_one_summary_audit"),

    ("T4 删评估用例不落审计",
     "src/octoever/admin/nl2sql_eval_routes.py",
     '    _audit(request, "删除评估用例", f"set={set_id} case={case_id}")',
     '    _audit(request, "删除评估用例（未记录）", f"set={set_id} case={case_id}")',
     "tests/test_audit_taxonomy.py::test_eval_delete_case_writes_audit"),
]

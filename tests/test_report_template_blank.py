"""从零新建报告模板（`base_id` 留空）+ 模板自身结构的读写。

背景（2026-11-01，用户原话）：「不只是管理员，我是希望用户都可以去建一份全新模板」。
原先 `POST /templates` 只接受**出厂模板 id** 作 `base_id`（"另存一份副本"），
用户没法建一份平台里原本没有的模板。

## 这一批治的失败形态（都不会报错，只会在别处炸）

1. **从零建的模板取不到**：若 `base_id` 留空却被当成"基础模板不存在"，
   存进去的模板在 `materialize` / `resolve_for_tenant` 上直接 400 ——
   而列表里那行明明还在，显示「结构不可用」。
2. **存了假 id**：`base_id` 写成 `"blank"` 而不是空串 ⇒ `get_report("blank")` 返回
   None ⇒ 同一份模板**每次读都失败**，且错误信息说"基础出厂模板 blank 已不存在"。
3. **改结构改不动**：`update()` 里对空 `base_id` 仍去 `get_report("")` ⇒
   任何"编辑模板结构"的保存都报"基础出厂模板已不存在"。

🔴 每条判据都配了变异（文件末尾 `MUTATIONS`）。
"""

from __future__ import annotations

import pytest

from octoever.report.spec import REPORTS, get_report
from octoever.report.template_store import (
    ReportTemplateStore,
    TemplateError,
    materialize,
    resolve_for_tenant,
)

_TID = "t_report_blank"


def _store() -> ReportTemplateStore:
    return ReportTemplateStore(_TID)


def _struct(title: str = "我的周报（{period}）", heading: str = "总览") -> dict:
    """从零建模板时**自己写全**的结构（没有底座可继承）。"""
    return {
        "title_template": title,
        "sections": [
            {"heading": heading, "slots": ["核心指标"], "narrative": True,
             "narrative_hint": "说总体情况"},
            {"heading": "结论", "slots": [], "narrative": True,
             "narrative_hint": "写两三句结论"},
        ],
    }


# ══════════════════════════════════════════════════════════
#  ① 从零新建
# ══════════════════════════════════════════════════════════

def test_create_blank_template_from_scratch():
    """`base_id=""` ⇒ 一份全新模板；结构逐字来自用户写的那份。"""
    tpl = _store().create(base_id="", name="我的周报", structure=_struct(),
                          created_by="u1", visibility="private")

    assert tpl.base_id == ""
    # 存的是**空串**（不是 "blank"）：解析时"空 ⇒ 空底座"，见文件头失败形态 2。
    assert _store().get(tpl.id).base_id == ""

    spec = materialize(tpl)
    assert [s.heading for s in spec.sections] == ["总览", "结论"]
    assert spec.title_template == "我的周报（{period}）"
    # 没有底座 ⇒ 没有可继承的域/模块/视觉 ⇒ 界面归「我的模板」
    assert spec.domain == ""
    assert spec.requires_modules == ()
    assert spec.visual == "" and spec.cover is False


def test_blank_template_is_not_a_factory_template():
    """从零建的那份**只**在本空间的自定义表里 —— ⛔ 别顺手注册进出厂表。"""
    tpl = _store().create(base_id="", name="我的周报", structure=_struct())
    assert tpl.id.startswith("tpl_")
    assert get_report(tpl.id) is None
    assert tpl.id not in REPORTS


def test_blank_template_resolves_for_tenant():
    """计划链路的唯一入口必须认它（否则"存了却用不上"，且不报错）。"""
    tpl = _store().create(base_id="", name="我的周报", structure=_struct())

    spec, err = resolve_for_tenant(_TID, tpl.id)
    assert err == ""
    assert spec is not None and spec.name == "我的周报"
    assert [s.heading for s in spec.sections] == ["总览", "结论"]


def test_blank_create_fills_title_from_name_when_missing():
    """结构里没写标题 ⇒ 按模板名补 `（{period}）`。

    ⛔ 否则 400「标题模板不能为空」—— 而"标题模板"这个字段界面上**根本没让人填**。
    """
    tpl = _store().create(base_id="", name="周报 A", structure={"sections": [
        {"heading": "总览", "slots": ["核心指标"]}]})
    assert tpl.structure["title_template"] == "周报 A（{period}）"
    assert materialize(tpl).title_template == "周报 A（{period}）"


def test_update_blank_template_fills_title_when_omitted():
    """改结构时漏了标题，同理按**库里那份**的名字补 —— ⛔ 别变成空标题。"""
    tpl = _store().create(base_id="", name="我的周报", structure=_struct())
    updated = _store().update(tpl.id, structure={"sections": [
        {"heading": "总览", "slots": ["核心指标"]}]})
    assert updated is not None
    assert materialize(updated).title_template == "我的周报（{period}）"


def test_blank_template_requires_at_least_one_slot():
    """服务端自检：只有叙述、一个槽位都没有 ⇒ 不是报告，是文章。"""
    bad = {"sections": [{"heading": "结论", "slots": []}]}
    with pytest.raises(TemplateError, match="槽位"):
        _store().create(base_id="", name="只有结论", structure=bad)


def test_blank_template_name_cannot_shadow_builtin():
    """和出厂模板同名照旧要拒（下拉里两行同名叫「数据概览报告」，分不出哪行会跟改）。"""
    with pytest.raises(TemplateError, match="出厂模板同名"):
        _store().create(base_id="", name=REPORTS["data_overview"].name,
                        structure=_struct())


def test_blank_template_cannot_be_used_as_base():
    """⛔ 也不能从**别的自定义模板**派生（链式继承说不清继承了什么）—— 从零建请留空。"""
    tpl = _store().create(base_id="", name="我的周报", structure=_struct())
    with pytest.raises(TemplateError, match="不是出厂模板"):
        _store().create(base_id=tpl.id, name="我的周报 v2", structure=_struct())


# ══════════════════════════════════════════════════════════
#  ② 改结构（模板自身；⛔ 不是计划覆盖）
# ══════════════════════════════════════════════════════════

def test_update_blank_template_structure():
    """从零建的那份必须改得动：`update()` 不能对空 `base_id` 报"基础模板已不存在"。"""
    tpl = _store().create(base_id="", name="我的周报", structure=_struct())

    updated = _store().update(tpl.id, structure=_struct(heading="本期概览"))
    assert updated is not None
    assert [s.heading for s in materialize(updated).sections] == ["本期概览", "结论"]


def test_update_blank_template_keeps_slot_object_extras():
    """槽位写成对象时（维度/图），改章节⛔ 不能把那些键弄丢。"""
    struct = {
        "title_template": "带图周报",
        "sections": [{
            "heading": "总览",
            "slots": [{"label": "核心指标", "dimensions": ["happen_time@month"],
                       "chart": {"type": "bar", "auto": True}}],
            "narrative": True,
        }],
    }
    tpl = _store().create(base_id="", name="带图周报", structure=struct)
    spec = materialize(tpl)
    slot = spec.sections[0].metrics[0]
    assert slot.dimensions == ("happen_time@month",)
    assert slot.chart and slot.chart.get("type") == "bar"


# ══════════════════════════════════════════════════════════
#  ③ HTTP：任何登录用户都能建，默认个人模板
# ══════════════════════════════════════════════════════════

def _users():
    from octoever.auth.user_store import UserStore

    store = UserStore()
    for name, role in (("blk_analyst", "analyst"), ("blk_admin", "admin")):
        if store.get(name) is None:
            store.create(name, "Report@12345", "default", role=role)


def _client(user: str, role: str):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.main import app

    return TestClient(
        app, headers={"Authorization": f"Bearer {create_token(user, 'default', role)}"})


@pytest.fixture
def _api(monkeypatch):
    import octoever.config as _config

    _config.settings.jwt_secret = "test-secret-for-blank-templates-0123456789"
    _users()
    import octoever.utils.tenant_features as tf

    monkeypatch.setattr(tf, "get_features",
                        lambda _tid: {"agent": True, "nl2sql": True})
    yield
    _config.settings.jwt_secret = ""


def test_analyst_can_create_a_blank_template_over_http(_api):
    """不带 `base_id` 也要能建（Pydantic 默认空串）—— 普通用户存下来是**个人模板**。"""
    c = _client("blk_analyst", "analyst")
    r = c.post("/api/v1/reports/templates",
               json={"name": "分析师的周报", "structure": _struct()})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["base_id"] == ""
    assert body["visibility"] == "private" and body["mine"] is True

    rows = {t["id"]: t for t in c.get("/api/v1/reports/templates").json()["templates"]}
    row = rows[body["id"]]
    assert row["custom"] is True and row["editable"] is True
    assert row["domain"] == ""
    # 结构原样回传（结构编辑器靠它初始化，⛔ 别让前端从 sections 反推）
    assert row["structure"]["title_template"] == "我的周报（{period}）"
    assert [s["heading"] for s in row["sections"]] == ["总览", "结论"]


def test_blank_template_structure_bad_over_http_is_400(_api):
    """结构不合法（一章都没有数据槽位）⇒ 400 + 原因，⛔ 不是 500。"""
    c = _client("blk_analyst", "analyst")
    r = c.post("/api/v1/reports/templates",
               json={"name": "只有文章", "structure": {"sections": [
                   {"heading": "结论", "slots": []}]}})
    assert r.status_code == 400, r.text
    assert "槽位" in r.json()["detail"]


MUTATIONS = [
    ("BL-1 材料化不认空 base_id（从零建的模板每次都「基础模板不存在」）",
     "src/octoever/report/template_store.py",
     ("    base = get_report(tpl.base_id) if tpl.base_id else blank_base()\n"
      "    if base is None:\n"
      "        raise TemplateError(f\"基础出厂模板「{tpl.base_id}」已不存在\")"),
     ("    base = get_report(tpl.base_id)\n"
      "    if base is None:\n"
      "        raise TemplateError(f\"基础出厂模板「{tpl.base_id}」已不存在\")"),
     "tests/test_report_template_blank.py::test_blank_template_resolves_for_tenant"),

    ("BL-2 新建时把空 base_id 当成非法（从零建直接被拒）",
     "src/octoever/report/template_store.py",
     "        base = (get_report(bid) if bid else blank_base())",
     "        base = get_report(bid)",
     "tests/test_report_template_blank.py::test_create_blank_template_from_scratch"),

    ("BL-3 库里存成假 id「blank」（之后每次读都失败）",
     "src/octoever/report/template_store.py",
     "                base_id=bid and base.id,",
     "                base_id=base.id,",
     "tests/test_report_template_blank.py::test_create_blank_template_from_scratch"),

    ("BL-4 改结构时不认空 base_id（编辑模板结构永远 400）",
     "src/octoever/report/template_store.py",
     ("        base = get_report(tpl.base_id) if tpl.base_id else blank_base()\n"
      "        if base is None:\n"
      "            raise TemplateError(\n"
      "                f\"基础出厂模板「{tpl.base_id}」已不存在，请删掉这份自定义模板后重建\")"),
     ("        base = get_report(tpl.base_id)\n"
      "        if base is None:\n"
      "            raise TemplateError(\n"
      "                f\"基础出厂模板「{tpl.base_id}」已不存在，请删掉这份自定义模板后重建\")"),
     "tests/test_report_template_blank.py::test_update_blank_template_structure"),

    ("BL-5 不校验结构（空模板/坏槽位直接进库，到出报告才炸）",
     "src/octoever/report/template_store.py",
     ("        check_structure(base, structure)\n"
      "        if len(self.list()) >= MAX_CUSTOM_TEMPLATES:"),
     "        if len(self.list()) >= MAX_CUSTOM_TEMPLATES:",
     "tests/test_report_template_blank.py::test_blank_template_requires_at_least_one_slot"),

    ("BL-6 从零建不补默认标题（400「标题模板不能为空」，界面上没这个字段）",
     "src/octoever/report/template_store.py",
     ("        if not bid:\n"
      "            structure = fill_blank_title(structure, clean)"),
     "        pass",
     "tests/test_report_template_blank.py::test_blank_create_fills_title_from_name_when_missing"),

    ("BL-7 改结构时不补默认标题（从零建的模板一保存就 400）",
     "src/octoever/report/template_store.py",
     ("            if not tpl.base_id:\n"
      "                structure = fill_blank_title(structure, data.get(\"name\") or tpl.name)"),
     "            pass",
     "tests/test_report_template_blank.py::test_update_blank_template_fills_title_when_omitted"),
]

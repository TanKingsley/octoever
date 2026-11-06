"""S4：报告模板**另存为自定义模板** + 计划二态（跟随 / fork）+ 出厂模板只读。

设计：`docs/report-pipeline-design.md` §11 / §5 S4。

## 这一批治的三个失败形态（全都**没有报错**）

1. **"我改了模板，报告却没变"** —— 计划 fork 之后，改模板当然不影响它；
   而屏幕上两种状态本来长得一模一样。⇒ 后端必须把 `follows_template`
   显式下发，界面那一行才写得出来。
2. **"另存的模板取不到"** —— 自定义 id 与出厂 id 撞车时若让自定义赢，
   改一次出厂模板会突然变脸；若让出厂赢而**不说明**，用户会以为"保存没成功"。
   ⇒ 解析顺序写死（出厂 → 自定义）并用用例钉住。
3. **"删模板把定期报告删哑了"** —— 删除时不看引用，引用它的计划每一期都以
   「模板不存在」失败，而用户当时只是在清理列表。

🔴 每条判据都配了变异（文件末尾 `MUTATIONS`）。
"""

from __future__ import annotations

import pytest

from octoever.report.spec import REPORTS, get_report
from octoever.report.template_store import (
    MAX_CUSTOM_TEMPLATES,
    ReportTemplateStore,
    TemplateError,
    materialize,
    resolve_for_tenant,
)

TENANT = "default"
_TID = "t_report_s4"
_BASE = "data_overview"


def _store(tenant_id: str = _TID) -> ReportTemplateStore:
    return ReportTemplateStore(tenant_id)


def _struct(title: str = "我们的周报（{period}）", extra: str = "本周重点") -> dict:
    """一份合法的差量：改标题、在总览与结论之间插一章。"""
    return {
        "title_template": title,
        "sections": [
            {"heading": "总览", "slots": ["核心指标"], "narrative": True,
             "narrative_hint": "说总体情况"},
            {"heading": extra, "slots": [], "narrative": True,
             "narrative_hint": "点出本周重点"},
            {"heading": "结论", "slots": [], "narrative": True,
             "narrative_hint": "写两三句结论"},
        ],
    }


def _headings(spec) -> list[str]:
    return [s.heading for s in spec.sections]


# ══════════════════════════════════════════════════════════
#  ① 另存得到自定义模板
# ══════════════════════════════════════════════════════════

def test_save_as_creates_a_custom_template():
    tpl = _store().create(base_id=_BASE, name="我的周报", structure=_struct())
    assert tpl.id.startswith("tpl_"), "自定义 id 必须带前缀（解析顺序的判据）"
    assert tpl.id not in REPORTS

    got = _store().get(tpl.id)
    assert got is not None and got.name == "我的周报" and got.base_id == _BASE

    spec = materialize(got)
    assert spec.id == tpl.id and spec.name == "我的周报"
    assert _headings(spec) == ["总览", "本周重点", "结论"]
    assert spec.title_template == "我们的周报（{period}）"
    # 🔴 差量里**没有**的项从出厂模板继承：否则出厂日后修了依赖清单，
    #    自定义模板会安静地继续按旧清单跑。
    assert spec.requires_modules == get_report(_BASE).requires_modules
    assert spec.visual == get_report(_BASE).visual


def test_custom_templates_are_tenant_scoped():
    tpl = _store().create(base_id=_BASE, name="我的周报", structure=_struct())
    assert _store("t_other_space").get(tpl.id) is None
    assert _store("t_other_space").list() == []
    assert [t.id for t in _store().list()] == [tpl.id]


def test_the_base_must_be_a_factory_template():
    """⛔ 不支持"从自定义再另存"：链式继承答不出「这一份到底继承了什么」。"""
    tpl = _store().create(base_id=_BASE, name="我的周报", structure=_struct())
    with pytest.raises(TemplateError, match="不是出厂模板"):
        _store().create(base_id=tpl.id, name="我的周报 v2", structure=_struct())


def test_duplicate_names_are_rejected():
    _store().create(base_id=_BASE, name="我的周报", structure=_struct())
    with pytest.raises(TemplateError, match="已经有"):
        _store().create(base_id=_BASE, name="我的周报", structure=_struct())


def test_a_factory_name_cannot_be_reused():
    """同名会让选模板的下拉里两行看不出区别，而它们的行为不同（一份活、一份死）。"""
    with pytest.raises(TemplateError, match="与出厂模板同名"):
        _store().create(base_id=_BASE, name=REPORTS[_BASE].name, structure=_struct())


def test_quota_is_enforced(monkeypatch):
    import octoever.report.template_store as ts

    monkeypatch.setattr(ts, "MAX_CUSTOM_TEMPLATES", 1)
    _store().create(base_id=_BASE, name="第一份", structure=_struct())
    with pytest.raises(TemplateError, match="最多"):
        _store().create(base_id=_BASE, name="第二份", structure=_struct())
    assert MAX_CUSTOM_TEMPLATES >= 1, "常量本身还得是个正经上限"


def test_a_broken_structure_is_rejected_and_not_stored():
    broken = {"sections": [{"heading": "总览", "slots": ["核心指标", "核心指标"]}]}
    with pytest.raises(TemplateError, match="结构不合法"):
        _store().create(base_id=_BASE, name="坏结构", structure=broken)
    assert _store().list() == [], "校验没过就⛔ 不能留下半份"


def test_update_rejects_a_broken_structure_and_keeps_the_old_one():
    tpl = _store().create(base_id=_BASE, name="我的周报", structure=_struct())
    with pytest.raises(TemplateError, match="结构不合法"):
        _store().update(tpl.id, structure={"sections": [{"heading": "总览"}]})
    assert _headings(materialize(_store().get(tpl.id))) == ["总览", "本周重点", "结论"]


# ══════════════════════════════════════════════════════════
#  ② 跟随态自动生效 / fork 态不再跟随
# ══════════════════════════════════════════════════════════

def test_a_following_plan_picks_up_template_edits():
    """验收②：**计划行一个字节都没改**，改模板 ⇒ 下一期就是新结构。"""
    tpl = _store().create(base_id=_BASE, name="我的周报", structure=_struct())
    before, err = resolve_for_tenant(_TID, tpl.id)
    assert err == "" and _headings(before) == ["总览", "本周重点", "结论"]

    _store().update(tpl.id, structure=_struct(extra="本周要闻"))

    after, err = resolve_for_tenant(_TID, tpl.id)
    assert err == ""
    assert _headings(after) == ["总览", "本周要闻", "结论"], "跟随态必须自动生效"


def test_a_forked_plan_does_not_follow_template_edits():
    """验收②后半：fork 态用的是计划自己那一份结构。"""
    tpl = _store().create(base_id=_BASE, name="我的周报", structure=_struct())
    fork = {"sections": [{"heading": "只按计划来", "slots": ["核心指标"]}]}

    before, err = resolve_for_tenant(_TID, tpl.id, fork)
    assert err == "" and _headings(before) == ["只按计划来"]

    _store().update(tpl.id, structure=_struct(extra="本周要闻"))

    after, err = resolve_for_tenant(_TID, tpl.id, fork)
    assert err == ""
    assert _headings(after) == ["只按计划来"], "fork 态⛔ 不许跟着模板变"


def test_resolution_order_is_factory_first():
    """🔴 万一自定义行与出厂 id 撞了，必须**出厂赢**。

    反过来（自定义赢）的话：用户另存时起个和出厂一样的 id（或早期数据迁移撞上），
    改一次出厂模板就会突然"变脸"，而界面上选的是出厂那一份。
    """
    from octoever.models.base import get_meta_session
    from octoever.models.report_template import ReportTemplate as Model

    session = get_meta_session()
    try:
        session.add(Model(id=_BASE, tenant_id=_TID, name="冒名顶替", base_id=_BASE,
                          structure_json='{"sections": [{"heading": "冒名", "slots": []}]}',
                          created_by="x"))
        session.commit()
    finally:
        session.close()

    spec, err = resolve_for_tenant(_TID, _BASE)
    assert err == ""
    assert spec.name == REPORTS[_BASE].name, "出厂模板必须赢"
    assert "冒名" not in _headings(spec)


def test_unknown_id_reports_missing_template():
    spec, err = resolve_for_tenant(_TID, "nope_nope")
    assert spec is None and "模板不存在" in err


def test_a_template_whose_base_disappeared_fails_loudly():
    """出厂模板下线后，引用它的自定义模板必须**如实失败**，⛔ 不回落。"""
    tpl = _store().create(base_id=_BASE, name="我的周报", structure=_struct())
    import octoever.report.spec as spec_mod

    # ⚠️ 两处 `get_report` 都是**函数内惰性 import** 的 ⇒ 补丁要打在 `spec` 模块上。
    real = spec_mod.get_report
    try:
        spec_mod.get_report = lambda rid: None      # 出厂模板"下线"
        spec, err = resolve_for_tenant(_TID, tpl.id)
    finally:
        spec_mod.get_report = real
    assert spec is None
    assert "已不存在" in err and "我的周报" in err


def test_plan_payload_shows_the_two_state():
    """验收：界面要能**显式**写出「跟随模板 / 自定义」——判据是这一行，不是文案。"""
    from octoever.api.routes_reports import _plan_dict
    from octoever.report.plan_store import ReportPlan

    following = ReportPlan(id="p1", report_id=_BASE, name="跟随", cron="0 8 * * 1")
    forked = ReportPlan(id="p2", report_id=_BASE, name="fork", cron="0 8 * * 1",
                        spec_override={"sections": [{"heading": "A", "slots": []}]})

    assert _plan_dict(following)["follows_template"] is True
    assert _plan_dict(forked)["follows_template"] is False


# ══════════════════════════════════════════════════════════
#  ③ 出厂模板只读
# ══════════════════════════════════════════════════════════

def _users():
    from octoever.auth.user_store import UserStore

    store = UserStore()
    for name, role in (("rep_analyst", "analyst"), ("rep_admin", "admin")):
        if store.get(name) is None:
            store.create(name, "Report@12345", TENANT, role=role)


def _client(user: str = "rep_admin", role: str = "admin"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.main import app

    return TestClient(
        app, headers={"Authorization": f"Bearer {create_token(user, TENANT, role)}"})


@pytest.fixture
def _api(monkeypatch):
    import octoever.config as _config

    _config.settings.jwt_secret = "test-secret-for-reports-api-0123456789"
    _users()
    import octoever.utils.tenant_features as tf

    monkeypatch.setattr(tf, "get_features",
                        lambda _tid: {"agent": True, "nl2sql": True})
    yield
    _config.settings.jwt_secret = ""


def test_factory_templates_are_read_only_over_http(_api):
    c = _client()
    r = c.put(f"/api/v1/reports/templates/{_BASE}", json={"name": "改个名"})
    assert r.status_code == 400 and "出厂模板" in r.json()["detail"]

    r = c.delete(f"/api/v1/reports/templates/{_BASE}")
    assert r.status_code == 400 and "出厂模板" in r.json()["detail"]


def test_save_and_delete_over_http(_api):
    c = _client()
    r = c.post("/api/v1/reports/templates",
               json={"base_id": _BASE, "name": "屏幕上的那一份", "structure": _struct()})
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    assert tid.startswith("tpl_")

    # 列表里能看见它，并带 `editable` —— 界面据此决定"能不能改"，
    # ⛔ 别让前端去比对 id 前缀。
    items = {t["id"]: t for t in c.get("/api/v1/reports/templates").json()["templates"]}
    assert items[tid]["custom"] is True and items[tid]["editable"] is True
    assert items[tid]["structure"]["title_template"] == "我们的周报（{period}）"
    assert items[_BASE]["custom"] is False and items[_BASE]["editable"] is False

    r = c.delete(f"/api/v1/reports/templates/{tid}")
    assert r.status_code == 200
    assert _store(TENANT).get(tid) is None


# ══════════════════════════════════════════════════════════
#  ③b 个人模板（2026-10-31 用户拍板「支持自建，所有用户」）
# ══════════════════════════════════════════════════════════

def _new_user(name: str, role: str = "analyst"):
    from octoever.auth.user_store import UserStore

    store = UserStore()
    if store.get(name) is None:
        store.create(name, "Report@12345", TENANT, role=role)


def test_analyst_creates_a_private_template_only_they_see(_api):
    """🔴 普通用户建的是**私有**：他自己看得到，别人（含管理员）要看全部才看得见。

    「别人看不见」是这条用例的判据 —— 静默降级成空间级不会报错，只会让
    同事某天在列表里多出一份"不知道谁建的"模板。
    """
    c = _client("rep_analyst", "analyst")
    r = c.post("/api/v1/reports/templates",
               json={"base_id": _BASE, "name": "普通用户的周报", "structure": _struct()})
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    assert r.json()["visibility"] == "private"
    assert r.json()["mine"] is True and r.json()["owner"] == "rep_analyst"

    theirs = {t["id"]: t for t in c.get("/api/v1/reports/templates").json()["templates"]}
    assert tid in theirs and theirs[tid]["mine"] is True

    _new_user("rep_other")
    other = _client("rep_other", "analyst")
    others = {t["id"]: t for t in other.get("/api/v1/reports/templates").json()["templates"]}
    assert tid not in others, "别人的私有模板⛔ 不该出现在我的列表里"

    # 管理员看全部（这样才有"提升为空间模板"这一步）。
    admin = {t["id"]: t for t in _client().get("/api/v1/reports/templates").json()["templates"]}
    assert tid in admin and admin[tid]["visibility"] == "private"
    assert admin[tid]["mine"] is False


def test_analyst_asking_for_a_space_template_is_rejected(_api):
    """🔴 明确要「全空间可见」却做不到 ⇒ **403**，⛔ 静默降成私有。

    静默降级 + 200 会让用户以为同事也能用，直到同事说"我这儿没有"才发现。
    """
    c = _client("rep_analyst", "analyst")
    r = c.post("/api/v1/reports/templates",
               json={"base_id": _BASE, "name": "想给全空间用", "structure": _struct(),
                     "visibility": "space"})
    assert r.status_code == 403, r.text
    assert _store(TENANT).list() == []


def test_admin_saves_a_space_template_by_default(_api):
    r = _client().post("/api/v1/reports/templates",
                       json={"base_id": _BASE, "name": "空间级那一份", "structure": _struct()})
    assert r.status_code == 200, r.text
    assert r.json()["visibility"] == "space"

    _new_user("rep_other")
    other = _client("rep_other", "analyst")
    ids = {t["id"] for t in other.get("/api/v1/reports/templates").json()["templates"]}
    assert r.json()["id"] in ids


def test_owner_manages_own_private_template_but_not_someone_elses(_api):
    """自己的私有模板：改名/删掉都行；**别人的**：403（管理员除外）。"""
    owner_c = _client("rep_analyst", "analyst")
    r = owner_c.post("/api/v1/reports/templates",
                     json={"base_id": _BASE, "name": "我的私有", "structure": _struct()})
    tid = r.json()["id"]

    r = owner_c.put(f"/api/v1/reports/templates/{tid}", json={"name": "我的私有（改）"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "我的私有（改）"

    _new_user("rep_other")
    other = _client("rep_other", "analyst")
    assert other.put(f"/api/v1/reports/templates/{tid}",
                     json={"name": "我改别人的"}).status_code == 403
    assert other.delete(f"/api/v1/reports/templates/{tid}").status_code == 403
    assert _store(TENANT).get(tid) is not None

    # 管理员能改（运维兜底：某人离职/建错了要有人收）。
    assert _client().put(f"/api/v1/reports/templates/{tid}",
                         json={"name": "管理员改的"}).status_code == 200
    assert _client().delete(f"/api/v1/reports/templates/{tid}").status_code == 200


def test_only_admin_can_promote_a_private_template_to_space(_api):
    """「设为空间模板」：只有管理员能拨，拨完别人立刻看得见。"""
    c = _client("rep_analyst", "analyst")
    tid = c.post("/api/v1/reports/templates",
                 json={"base_id": _BASE, "name": "先私有后共享",
                       "structure": _struct()}).json()["id"]
    assert c.put(f"/api/v1/reports/templates/{tid}",
                 json={"visibility": "space"}).status_code == 403

    r = _client().put(f"/api/v1/reports/templates/{tid}", json={"visibility": "space"})
    assert r.status_code == 200, r.text
    assert r.json()["visibility"] == "space"

    _new_user("rep_other")
    ids = {t["id"] for t in _client("rep_other", "analyst")
           .get("/api/v1/reports/templates").json()["templates"]}
    assert tid in ids


def test_promotion_refuses_a_name_collision_in_the_new_scope(_api):
    """🔴 两个人的私有模板可以同名；把其中一份提升成空间级前要在**新范围**里重查。

    不查的后果：空间里两份都叫「周报」，选模板的人分不出哪份是哪份 ——
    而它们的内容可能完全不同。
    """
    _new_user("rep_other")
    a = _client("rep_analyst", "analyst")
    b = _client("rep_other", "analyst")
    ta = a.post("/api/v1/reports/templates",
                json={"base_id": _BASE, "name": "同名的周报",
                      "structure": _struct()}).json()["id"]
    tb = b.post("/api/v1/reports/templates",
                json={"base_id": _BASE, "name": "同名的周报",
                      "structure": _struct()}).json()["id"]

    assert _client().put(f"/api/v1/reports/templates/{ta}",
                         json={"visibility": "space"}).status_code == 200
    r = _client().put(f"/api/v1/reports/templates/{tb}", json={"visibility": "space"})
    assert r.status_code == 400, r.text
    assert "空间模板" in r.json()["detail"]
    assert _store(TENANT).get(tb).visibility == "private"


def test_private_names_collide_only_within_the_same_owner(_api):
    """同名只在**同一个人**的私有范围内算撞车（彼此看不见，全局唯一只会增加猜谜）。"""
    a = _store(TENANT).create(base_id=_BASE, name="周报", structure=_struct(),
                              created_by="alice", visibility="private")
    b = _store(TENANT).create(base_id=_BASE, name="周报", structure=_struct(),
                              created_by="bob", visibility="private")
    assert a.name == b.name == "周报"
    with pytest.raises(TemplateError):
        _store(TENANT).create(base_id=_BASE, name="周报", structure=_struct(),
                              created_by="alice", visibility="private")


def test_delete_is_refused_while_a_plan_uses_it(_api):
    """🔴 删了模板 ⇒ 引用它的计划每一期都以「模板不存在」失败。

    用户当时只是在清理模板列表 —— 所以必须**当场拒绝并点名**，⛔ 不级联。
    """
    from octoever.report.plan_store import get_plan_store

    tpl = _store(TENANT).create(base_id=_BASE, name="我的周报", structure=_struct())
    get_plan_store(TENANT).create(
        report_id=tpl.id, cron="0 8 * * 1", created_by="rep_admin",
        name="每周那份", bindings={})

    r = _client().delete(f"/api/v1/reports/templates/{tpl.id}")
    assert r.status_code == 400
    assert "每周那份" in r.json()["detail"]
    assert _store(TENANT).get(tpl.id) is not None


MUTATIONS = [
    ("S4-1 解析顺序改成「自定义优先」（出厂模板被顶掉）",
     "src/octoever/report/template_store.py",
     '''    rid = str(report_id or "").strip()
    spec = get_report(rid)
    if spec is None:
        tpl = ReportTemplateStore(tenant_id).get(rid)
        if tpl is None:
            return None, f"模板不存在：{rid}"
        try:
            spec = materialize(tpl)
        except TemplateError as e:
            return None, f"自定义模板「{tpl.name}」不可用：{e}"''',
     '''    rid = str(report_id or "").strip()
    tpl = ReportTemplateStore(tenant_id).get(rid)
    if tpl is not None:
        try:
            spec = materialize(tpl)
        except TemplateError as e:
            return None, f"自定义模板「{tpl.name}」不可用：{e}"
    else:
        spec = get_report(rid)
        if spec is None:
            return None, f"模板不存在：{rid}"''',
     "tests/test_report_templates_s4.py::test_resolution_order_is_factory_first"),

    ("S4-2 解析完全不认自定义模板（另存白存）",
     "src/octoever/report/template_store.py",
     '''    rid = str(report_id or "").strip()
    spec = get_report(rid)
    if spec is None:
        tpl = ReportTemplateStore(tenant_id).get(rid)''',
     '''    rid = str(report_id or "").strip()
    spec = get_report(rid)
    if spec is None:
        return None, f"模板不存在：{rid}"
        tpl = ReportTemplateStore(tenant_id).get(rid)''',
     "tests/test_report_templates_s4.py::test_a_following_plan_picks_up_template_edits"),

    ("S4-3 材料化不叠差量（照着出厂结构跑）",
     "src/octoever/report/template_store.py",
     "        spec = apply_override(base, tpl.structure or {})",
     '''        spec = apply_override(base, {"sections": [
            {"heading": s.heading, "slots": [m.label for m in s.metrics]}
            for s in base.sections]})''',
     "tests/test_report_templates_s4.py::test_save_as_creates_a_custom_template"),

    ("S4-4 计划二态恒显示「跟随」（屏幕上分不出 fork）",
     "src/octoever/api/routes_reports.py",
     '        "follows_template": not bool(plan.spec_override),',
     '        "follows_template": True,',
     "tests/test_report_templates_s4.py::test_plan_payload_shows_the_two_state"),

    ("S4-5 出厂模板可以被写（只读变可写）",
     "src/octoever/api/routes_reports.py",
     '''    rid = str(template_id or "").strip()
    if get_report(rid) is not None:''',
     '''    rid = str(template_id or "").strip()
    if False:''',
     "tests/test_report_templates_s4.py::test_factory_templates_are_read_only_over_http"),

    ("S4-6 允许从自定义再另存（链式继承说不清继承了什么）",
     "src/octoever/report/template_store.py",
     '''        if base is None:
            # 🔴 只许从**出厂**模板另存：链式继承答不出「这一份到底继承了什么」。
            raise TemplateError(
                f"「{base_id}」不是出厂模板，不能作为另存的基础（请直接改它本身）")''',
     '''        if base is None:
            from .spec import REPORTS as _R
            base = list(_R.values())[0]''',
     "tests/test_report_templates_s4.py::test_the_base_must_be_a_factory_template"),

    ("S4-7 删模板不看计划引用（定期报告被删哑）",
     "src/octoever/api/routes_reports.py",
     '''    users = plans_using(tenant_id, template_id)
    if users:''',
     '''    users: list[str] = []
    if users:''',
     "tests/test_report_templates_s4.py::test_delete_is_refused_while_a_plan_uses_it"),

    ("S4-8 另存不查重名（下拉里两个「我的周报」）",
     "src/octoever/report/template_store.py",
     '''        clean = clean_name(name, tenant_id=self._tenant_id,
                           owner=created_by, visibility=visibility)''',
     '        clean = str(name or "").strip() or "未命名"',
     "tests/test_report_templates_s4.py::test_duplicate_names_are_rejected"),

    # ── 个人模板（2026-10-31）────────────────────────────────
    ("VIS-1 普通用户另存也存成空间级（私有模板塞满同事的列表）",
     "src/octoever/api/routes_reports.py",
     '    visibility = wanted or ("space" if is_admin else "private")',
     '    visibility = wanted or "space"',
     "tests/test_report_templates_s4.py::test_analyst_creates_a_private_template_only_they_see"),

    ("VIS-2 普通用户要空间级不拒，静默存成空间级",
     "src/octoever/api/routes_reports.py",
     "    if wanted == \"space\" and not is_admin:",
     "    if False:",
     "tests/test_report_templates_s4.py::test_analyst_asking_for_a_space_template_is_rejected"),

    ("VIS-3 列表不过滤私有（别人的私有模板出现在我的列表里）",
     "src/octoever/report/template_store.py",
     "            if not is_admin:",
     "            if False:",
     "tests/test_report_templates_s4.py::test_analyst_creates_a_private_template_only_they_see"),

    ("VIS-4 改别人私有模板不拦（谁都能改谁）",
     "src/octoever/api/routes_reports.py",
     '''    if not is_admin and (current.created_by or "") != username:
        raise HTTPException(status_code=403,
                            detail="这是别人建的个人模板，只有他自己或空间管理员能改")''',
     "    if False:\n        pass",
     "tests/test_report_templates_s4.py::test_owner_manages_own_private_template_but_not_someone_elses"),

    ("VIS-5 非管理员也能提升为空间模板",
     "src/octoever/api/routes_reports.py",
     '''    if req.visibility is not None and not is_admin:
        raise HTTPException(status_code=403,
                            detail="只有空间管理员能改模板的可见范围")''',
     "    if False:\n        pass",
     "tests/test_report_templates_s4.py::test_only_admin_can_promote_a_private_template_to_space"),

    ("VIS-6 提升时不按新范围重查重名（空间里两份同名）",
     "src/octoever/report/template_store.py",
     "        elif target_vis != tpl.visibility:",
     "        elif False:",
     "tests/test_report_templates_s4.py::test_promotion_refuses_a_name_collision_in_the_new_scope"),

    ("VIS-7 私有名全局唯一（bob 建不了 alice 用过的名字）",
     "src/octoever/report/template_store.py",
     '''            if visibility == "private" and other.created_by != (owner or ""):
                continue''',
     "            if False:\n                continue",
     "tests/test_report_templates_s4.py::test_private_names_collide_only_within_the_same_owner"),
]

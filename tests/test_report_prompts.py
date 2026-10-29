"""报告叙述的三层提示词（批 3）：① 红线在代码 / ② 文风可建可管 / ③ 一次口味不落库。

## 本文件守的不变式（每条都点名了"变异成什么会变红"）

1. 🔴 **任何登录用户都能建自己的文风** —— 建成 `scope=personal`，`owner=自己`。
   变异：把 `is_admin` 当建模板的门 ⇒ 普通用户那几条 403 变红。
2. 🔴 **个人模板对别人不出现**（不是"出现但不可点"）—— 列表里没有、按 id 取 404、
   改/删也 404（同一个答案，⛔ 别泄露"这条存在"）。
3. 🔴 **共享到空间要管理员** —— 变异：去掉 `if not is_admin` ⇒ 普通用户共享那条变红。
4. 🔴 **两个提示词列表不串味**：报告文风模板⛔ 出现在 `/api/v1/prompts`（问数屏），
   问数模板也⛔ 出现在 `/api/v1/reports/prompts`。变异：去掉 `kind` 过滤 ⇒ 变红。
5. 🔴 **① 合规红线永远在最后**且**原文一字不改** —— `compose_system` 的拼接顺序
   反过来（红线在前）⇒ 用户提示词就能把红线"覆盖"掉，那是把 BR-2 刚补的诚实性拆了。
6. 🔴 **计划钉版本、运行时用当前版本，漂移要写出来** —— 变异：漂移判据改成
   `version != version`（恒假）⇒ 漂移那条变红；改成静默用新版 ⇒ 也是变红。
7. 🔴 **选了一条自己看不见的提示词 ⇒ 400**，⛔ 不静默降级成"没有文风"。

## ⚠️ 每个用例前清 `_get_prompt_store_cached`（与 `test_agent_prompt_api.py` 同一条理由）

`PromptTemplateStore` 是每租户进程级单例，自带内存模板表；不清的话上一条用例
写进去的模板在下一条里照样生效（症状像"磁盘没落库"）。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

JWT_SECRET = "test-secret-for-report-prompts-0123456789"
TENANT = "default"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    """清进程级缓存 + 打开 agent/nl2sql 两个模块（报告闸门 = `agent`）。"""
    from octoever.api import deps as _deps
    from octoever.utils import tenant_features as tf

    _deps._get_prompt_store_cached.cache_clear()
    tf._features_cache.clear()
    monkeypatch.setattr(tf, "get_features",
                        lambda _tid: {"agent": True, "nl2sql": True})
    # 语义库里放一条已确认的「起数」：批 A 之后「开定时 + 解析不到的绑定」是 400，
    # 而这里考的是文风钉版本，⛔ 不该被绑定确认挡住（那条拦法见 test_report_audit_batch_a.py）。
    import octoever.semantic.store as _sem

    class _Store:
        metrics = [SimpleNamespace(id="m_ids", name="起数", expr="COUNT(*)",
                                   default_table="case_info")]

        def ensure_loaded(self):
            pass

    monkeypatch.setattr(_sem, "get_semantic_store", lambda _tid="default": _Store())
    yield
    _deps._get_prompt_store_cached.cache_clear()
    tf._features_cache.clear()


def _client(username: str, role: str) -> TestClient:
    import octoever.config as _config
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    _config.settings.jwt_secret = JWT_SECRET
    if UserStore().get(username) is None:
        UserStore().create(username, "Report@12345", TENANT, role=role)
    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(username, TENANT, role)}"})


def _analyst() -> TestClient:
    return _client("rp_analyst", "analyst")


def _admin() -> TestClient:
    return _client("rp_admin", "admin")


def _create(client: TestClient, name: str, body: str = "用公文口吻，先结论后数据。"):
    resp = client.post("/api/v1/reports/prompts",
                       json={"name": name, "system_prompt": body})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _ids(client: TestClient) -> set[str]:
    body = client.get("/api/v1/reports/prompts").json()
    return {p["id"] for p in body["prompts"]}


# ══════════════════════════════════════════════════════════
#  ② 文风层：谁能建、谁能看、谁能改
# ══════════════════════════════════════════════════════════

def test_any_user_can_create_a_style_prompt():
    """🔴 用户原话「提示词应该任何一个用户都可以自行创建」—— 分析师也能建。"""
    tpl = _create(_analyst(), "我的公文腔")
    assert tpl["scope"] == "personal"
    assert tpl["owner"] == "rp_analyst"
    assert tpl["mine"] is True
    assert tpl["version"] == 1


def test_personal_prompt_is_invisible_to_other_users():
    """个人模板对**平级用户**：列表里没有、按 id 取 404、改删也 404（同一个答案）。"""
    mine = _create(_analyst(), "只给我自己看")
    other = _client("rp_other", "analyst")
    assert mine["id"] not in _ids(other)
    assert other.get(f"/api/v1/reports/prompts/{mine['id']}").status_code == 404
    assert other.patch(f"/api/v1/reports/prompts/{mine['id']}",
                       json={"name": "抢过来"}).status_code == 404
    assert other.delete(f"/api/v1/reports/prompts/{mine['id']}").status_code == 404


def test_an_admin_can_see_a_personal_prompt_but_not_take_it_over():
    """🔴 管理员看得见别人的个人模板，**只为**把它们共享到空间；
    看得见 ≠ 能改（⛔ 别让管理员顺手改掉别人的口径）。"""
    mine = _create(_analyst(), "待推广的文风")
    admin = _admin()
    assert mine["id"] in _ids(admin), "看不见就没人能推广它（作者自己没有这道权限）"
    assert admin.patch(f"/api/v1/reports/prompts/{mine['id']}",
                       json={"name": "改掉"}).status_code == 403
    assert admin.delete(f"/api/v1/reports/prompts/{mine['id']}").status_code == 403


def test_a_prompt_created_by_an_admin_is_space_wide_but_only_admins_edit_it():
    tpl = _create(_admin(), "空间公文腔")
    assert tpl["scope"] == "tenant"
    analyst = _analyst()
    listed = {p["id"]: p for p in
              analyst.get("/api/v1/reports/prompts").json()["prompts"]}
    assert tpl["id"] in listed, "空间公共模板必须对所有人可见"
    assert listed[tpl["id"]]["mine"] is False
    # 能看见、能选用，但改不了（403 而不是 404：它确实存在）
    assert analyst.patch(f"/api/v1/reports/prompts/{tpl['id']}",
                         json={"name": "改掉"}).status_code == 403
    assert analyst.delete(f"/api/v1/reports/prompts/{tpl['id']}").status_code == 403


def test_sharing_to_the_space_needs_an_admin():
    """🔴 共享 = 把一段文风推给全空间 ⇒ 这一步要管理员（建的时候不要求）。"""
    mine = _create(_analyst(), "我想推给大家")
    assert _analyst().post(
        f"/api/v1/reports/prompts/{mine['id']}/share").status_code == 403

    shared = _admin().post(f"/api/v1/reports/prompts/{mine['id']}/share")
    assert shared.status_code == 200, shared.text
    assert shared.json()["scope"] == "tenant"
    # 共享后**别人**看得见了 —— 这是"共享成功"唯一可观测的证据
    other = _client("rp_other", "analyst")
    assert mine["id"] in _ids(other)


def test_deleting_your_own_prompt_removes_it():
    tpl = _create(_analyst(), "临时用一下")
    client = _analyst()
    assert client.delete(f"/api/v1/reports/prompts/{tpl['id']}").status_code == 200
    assert client.get(f"/api/v1/reports/prompts/{tpl['id']}").status_code == 404


def test_editing_content_bumps_the_version():
    """版本来自 `prompt_template_history`；不升版本 ⇒ 计划永远显示不出漂移。"""
    tpl = _create(_analyst(), "初稿", "第一版文风")
    client = _analyst()
    resp = client.patch(f"/api/v1/reports/prompts/{tpl['id']}",
                        json={"system_prompt": "第二版文风"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["version"] == 2
    assert resp.json()["system_prompt"] == "第二版文风"


def test_an_empty_style_is_refused():
    """空文风存进去等于"我选了提示词但什么都没生效"，两侧都要 400。"""
    assert _analyst().post(
        "/api/v1/reports/prompts",
        json={"name": "空的", "system_prompt": "   "}).status_code == 400
    tpl = _create(_analyst(), "有内容")
    assert _analyst().patch(f"/api/v1/reports/prompts/{tpl['id']}",
                            json={"system_prompt": ""}).status_code == 400


def test_the_list_also_hands_over_the_read_only_redline():
    """用户必须能看见"哪些话不是他能改的"，否则改完不生效只会以为平台坏了。"""
    from octoever.report.narrative import REDLINE

    body = _analyst().get("/api/v1/reports/prompts").json()
    assert body["redline"] == REDLINE


# ══════════════════════════════════════════════════════════
#  kind：两个列表不串味
# ══════════════════════════════════════════════════════════

def test_style_prompts_do_not_leak_into_the_nl2sql_prompt_screen():
    tpl = _create(_admin(), "报告用文风")
    ids = {p["id"] for p in _admin().get("/api/v1/prompts").json()}
    assert tpl["id"] not in ids, "报告文风模板⛔ 出现在问数提示词下拉里（选了也用不上）"


def test_nl2sql_prompts_do_not_show_up_among_report_styles(monkeypatch):
    """反向也不能串：问数链自建的模板⛔ 变成"报告文风"的候选。"""
    from octoever.prompt.store import PromptTemplateStore

    tpl = PromptTemplateStore(tenant_id=TENANT).create(
        name="问数用的", system_prompt="生成 SQL 时……", kind="nl2sql")
    assert tpl.id not in _ids(_admin())


# ══════════════════════════════════════════════════════════
#  ① 红线 + ③ 口味：拼接顺序
# ══════════════════════════════════════════════════════════

def test_without_style_the_system_prompt_is_exactly_the_redline():
    """今天的样子必须逐字节不变（行为零漂移）。"""
    from octoever.report.narrative import REDLINE, compose_system

    assert compose_system() == REDLINE
    assert compose_system("", "  ") == REDLINE


def test_the_redline_is_appended_last_and_never_rewritten():
    """🔴 红线在**最后**且**原文照抄**：写成"随便编"的用户提示词也越不过它。"""
    from octoever.report.narrative import REDLINE, compose_system

    text = compose_system("用公文体。", "短一点。")
    assert text.endswith(REDLINE), "红线必须是最后一块（变异：拼到前面 ⇒ 变红）"
    assert text.count(REDLINE) == 1
    style_at = text.index("用公文体。")
    tone_at = text.index("短一点。")
    assert style_at < tone_at < text.index(REDLINE)


def test_an_overlong_tone_is_refused_before_any_work(monkeypatch):
    from octoever.report.prompts import MAX_TONE_CHARS

    resp = _analyst().post("/api/v1/reports/generate", json={
        "report_id": "data_overview", "tone": "长" * (MAX_TONE_CHARS + 1)})
    assert resp.status_code == 400, resp.text
    assert str(MAX_TONE_CHARS) in resp.json()["detail"]


# ══════════════════════════════════════════════════════════
#  计划的钉版本与漂移
# ══════════════════════════════════════════════════════════

def _plan_body(**kw) -> dict:
    # 收件人留空 = 发给自己（同生产默认）；写一个不存在的人会被 `_recipients_error` 400。
    body = {"report_id": "data_overview", "cron": "0 8 * * 1",
            "bindings": {"总览.起数": "起数"}, "recipients": []}
    body.update(kw)
    return body


def test_a_plan_pins_the_prompt_version_and_then_reports_drift():
    """钉 v1、编辑到 v2 之后：计划仍记 v1（当时那版），但列表要说出"现在是 v2"。"""
    tpl = _create(_admin(), "计划用文风", "第一版")
    admin = _admin()
    plan = admin.post("/api/v1/reports/plans",
                      json=_plan_body(prompt_id=tpl["id"])).json()
    assert plan["prompt_id"] == tpl["id"]
    assert plan["prompt_version"] == 1
    assert plan["prompt_name"] == "计划用文风"
    assert plan["prompt_drift"] == ""

    admin.patch(f"/api/v1/reports/prompts/{tpl['id']}",
                json={"system_prompt": "第二版"})
    listed = {p["id"]: p for p in
              admin.get("/api/v1/reports/plans").json()["plans"]}
    again = listed[plan["id"]]
    assert again["prompt_version"] == 1, "计划存的是**保存时**那一版"
    assert "v1" in again["prompt_drift"] and "v2" in again["prompt_drift"]


def test_a_plan_cannot_pin_a_prompt_you_cannot_see():
    mine = _create(_analyst(), "我的私房文风")
    resp = _admin().post("/api/v1/reports/plans",
                         json=_plan_body(prompt_id=mine["id"]))
    assert resp.status_code == 400, resp.text


def test_patching_the_prompt_re_pins_the_version():
    tpl = _create(_admin(), "换文风用")
    admin = _admin()
    plan = admin.post("/api/v1/reports/plans",
                      json=_plan_body(prompt_id=tpl["id"])).json()
    admin.patch(f"/api/v1/reports/prompts/{tpl['id']}",
                json={"system_prompt": "第二版"})
    admin.put(f"/api/v1/reports/plans/{plan['id']}",
                json={"prompt_id": tpl["id"]})
    listed = {p["id"]: p for p in
              admin.get("/api/v1/reports/plans").json()["plans"]}
    assert listed[plan["id"]]["prompt_version"] == 2
    assert listed[plan["id"]]["prompt_drift"] == ""


def test_generate_refuses_a_prompt_you_cannot_see():
    """🔴 400 而不是静默"没有文风"：后者会让用户以为文风生效了。"""
    mine = _create(_analyst(), "私房文风")
    resp = _admin().post("/api/v1/reports/generate",
                         json={"report_id": "data_overview",
                               "prompt_id": mine["id"]})
    assert resp.status_code == 400, resp.text


# ══════════════════════════════════════════════════════════
#  运行时解析（`resolve_for_run`）：不抛、如实说
# ══════════════════════════════════════════════════════════

def test_resolve_tells_the_truth_when_the_prompt_is_gone():
    from octoever.report.prompts import resolve_for_run

    style, info = resolve_for_run(TENANT, "rp_analyst", "does-not-exist", 3)
    assert style == ""
    assert info["found"] is False
    assert info["prompt_id"] == "does-not-exist"
    assert "不存在" in info["note"]


def test_resolve_returns_the_current_text_and_notes_the_drift():
    from octoever.report.prompts import resolve_for_run

    tpl = _create(_analyst(), "漂流测试", "第一版")
    _analyst().patch(f"/api/v1/reports/prompts/{tpl['id']}",
                     json={"system_prompt": "第二版"})

    style, info = resolve_for_run(TENANT, "rp_analyst", tpl["id"], 1)
    assert style == "第二版", "运行时用**当前**版本（编辑立刻生效）"
    assert info["found"] is True
    assert info["prompt_version"] == 2
    assert "v1" in info["note"] and "v2" in info["note"]

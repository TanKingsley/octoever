"""报告叙述的提示词层：① 红线在代码 / ③ 一次口味不落库。

🆕 2026-10-31（用户：「这个口味就是文风」）：原来的 ② **文风提示词**整层下线
—— `/reports/prompts` 一整套端点、计划上的 `prompt_id`/`prompt_version`、运行时
`resolve_for_run` 全部移除。库里已有的行**保留不动**（不删数据、不迁移），
只是不再有任何入口生效。⇒ 本文件从"三层"改成"两层"，文件名保留（避免四处计数乱跳）。

## 本文件守的不变式（每条都点名了"变异成什么会变红"）

1. 🔴 **① 合规红线永远在最后**且**原文一字不改** —— `compose_system` 的拼接顺序
   反过来（红线在前）⇒ 口味就能把红线"覆盖"掉，那是把 BR-2 刚补的诚实性拆了。
2. 🔴 **红线丢了严谨口径 ⇒ 所有行业一起退化**（叙述是模型自由文本，没有代码闸）。
3. 🔴 **三档存的是键、进提示词的是那段话** —— 直接拼 key ⇒ 模型只看到两个字。
4. 🔴 **旧入口真的没了** —— `/api/v1/reports/prompts` 再被接出来（或前端还有人调）
   ⇒ 用户以为能配文风、跑起来没有，且两处都不报错。
5. 🔴 **红线只读端点必须由服务端给** —— 前端写死一份 ⇒ 改了代码屏上还是旧的。

## ⚠️ 每个用例前清 `_get_prompt_store_cached`

`PromptTemplateStore` 是每租户进程级单例（问数那边仍在用），不清的话上一条用例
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
    # 而这里考的是口味，⛔ 不该被绑定确认挡住（那条拦法见 test_report_audit_batch_a.py）。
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


def _plan_body(**kw) -> dict:
    # 收件人留空 = 发给自己（同生产默认）；写一个不存在的人会被 `_recipients_error` 400。
    body = {"report_id": "data_overview", "cron": "0 8 * * 1",
            "bindings": {"总览.起数": "起数"}, "recipients": []}
    body.update(kw)
    return body


# ══════════════════════════════════════════════════════════
#  ② 文风层已下线：旧入口不许再活着
# ══════════════════════════════════════════════════════════

def test_the_style_prompt_endpoints_are_gone():
    """🔴 2026-10-31 整层下线：`/reports/prompts` 三个面都不许再应。

    ⛔ 别"留着但没人用"：留着就是下一批有人接回去的入口，而接回去的表现是
    「界面配了文风、跑起来没有」—— 两处都不报错。
    变异：把 `/reports/narrative` 改回 `/prompts` ⇒ 这里 404 变 200，变红。
    """
    c = _admin()
    assert c.get("/api/v1/reports/prompts").status_code == 404
    assert c.post("/api/v1/reports/prompts",
                  json={"name": "x", "system_prompt": "y"}).status_code == 404
    assert c.post("/api/v1/reports/prompts/abc/share").status_code == 404


def test_the_read_only_redline_comes_from_the_server():
    """用户必须能看见"哪些话不是他能改的"，否则改完不生效只会以为平台坏了。

    🔴 而且必须由服务端给：前端写死一份 ⇒ 改了 `REDLINE`、屏上还是旧的，
    而屏上正是**用户学习它**的地方（变异：端点返回 `{"redline": ""}` ⇒ 变红）。
    """
    from octoever.report.narrative import MAX_TONE_CHARS, REDLINE

    body = _analyst().get("/api/v1/reports/narrative").json()
    assert body["redline"] == REDLINE
    assert body["max_tone_chars"] == MAX_TONE_CHARS


# ══════════════════════════════════════════════════════════
#  ① 红线 + ③ 口味：拼接顺序
# ══════════════════════════════════════════════════════════

def test_without_tone_the_system_prompt_is_exactly_the_redline():
    """今天的样子必须逐字节不变（行为零漂移）。"""
    from octoever.report.narrative import REDLINE, compose_system

    assert compose_system() == REDLINE
    assert compose_system("  ") == REDLINE


def test_the_redline_is_appended_last_and_never_rewritten():
    """🔴 红线在**最后**且**原文照抄**：写成"随便编"的口味也越不过它。"""
    from octoever.report.narrative import REDLINE, compose_system

    text = compose_system("短一点。")
    assert text.endswith(REDLINE), "红线必须是最后一块（变异：拼到前面 ⇒ 变红）"
    assert text.count(REDLINE) == 1
    assert text.index("短一点。") < text.index(REDLINE)


def test_the_redline_keeps_the_rigor_rules():
    """🆕 2026-10-31（用户：「默认的提示词…各个行业都需要严谨切实」）。

    不选口味时**这份红线就是全部提示词** ⇒ 它丢一条口径，所有行业一起退化；
    而报告照出、测试照绿（叙述是模型自由文本，没有代码闸能发现"变得不严谨了"）。
    """
    from octoever.report.narrative import REDLINE

    for needle, why in [
        ("逐字一致", "数字与表里逐字一致（不换算、不改小数位、不四舍五入）"),
        ("先结论", "先结论、后依据"),
        ("不猜原因", "不推测原因、动机或责任人"),
        ("不预测", "不预测下一期"),
        ("程度词", "没有依据的程度词（大幅/显著）不许用"),
        ("最多引用 5 个数字", "不重复整张表"),
        ("统计口径", "口径或范围没给就不许自己补"),
    ]:
        assert needle in REDLINE, f"红线丢了「{why}」：找不到「{needle}」"


MUTATIONS = [
    ("RL1 🔴 红线丢掉「先结论、后依据」（每段退回流水账，各行业一起退化）",
     "src/octoever/report/narrative.py",
     "先结论、后依据：", "",
     "tests/test_report_prompts.py::test_the_redline_keeps_the_rigor_rules"),
    ("STYLE1 🔴 旧「文风提示词」入口被接回来（界面又能配、跑起来没有）",
     "src/octoever/api/routes_reports.py",
     '@router.get("/narrative", dependencies=_GATE)',
     '@router.get("/prompts", dependencies=_GATE)',
     "tests/test_report_prompts.py::test_the_style_prompt_endpoints_are_gone"),
    ("REDLINE1 🔴 红线只读端点不再给正文（屏上一片空白，用户没法学）",
     "src/octoever/api/routes_reports.py",
     'return {"redline": REDLINE, "max_tone_chars": MAX_TONE_CHARS}',
     'return {"redline": "", "max_tone_chars": MAX_TONE_CHARS}',
     "tests/test_report_prompts.py::test_the_read_only_redline_comes_from_the_server"),
]


def test_tone_tiers_are_translated_not_pasted_verbatim():
    """🆕 批 C③：三档存的是**键**，进提示词的必须是**那段话**。

    变异：`compose_system` 直接拼 `tone`（不过 `resolve_tone`）⇒ 提示词里只剩
    「简明」两个字，模型没有任何可执行的指示，而屏上一切正常。
    """
    from octoever.report.narrative import TONES, compose_system, resolve_tone

    # 标准 / 空 = 与加三档之前**逐字节一致**（只走红线）
    assert resolve_tone("") == ""
    assert resolve_tone("标准") == ""
    # 自由措辞原样透传（向导那条路）
    assert resolve_tone("面向管理者，先说结论") == "面向管理者，先说结论"
    # 键 ⇒ 那段话
    assert resolve_tone("简明") == TONES["简明"]
    text = compose_system("简明")
    assert TONES["简明"] in text
    assert "简明" not in text.replace(TONES["简明"], ""), \
        "键本身⛔ 不许出现在提示词里（变异：直接拼 key ⇒ 变红）"


def test_an_unknown_tone_is_refused_on_the_plan():
    """⛔ 不认识的档位不静默当标准：用户以为设了，跑出来是另一回事。"""
    resp = _admin().post("/api/v1/reports/plans",
                         json=_plan_body(tone="随意"))
    assert resp.status_code == 400, resp.text
    assert "简明" in resp.json()["detail"]


def test_a_plan_stores_the_tone_key_and_can_reset_to_standard():
    """计划里存的是键（不是整段话术），`标准` 归一成空串 —— 只有一种"标准"。"""
    admin = _admin()
    plan = admin.post("/api/v1/reports/plans",
                      json=_plan_body(tone="详实")).json()
    assert plan["tone"] == "详实"
    # 列表读回同一条（`_plan_dict` 必须下发它，否则"保存成功、重开就没了"）
    got = [p for p in admin.get("/api/v1/reports/plans").json()["plans"]
           if p["id"] == plan["id"]][0]
    assert got["tone"] == "详实"
    # 改回标准：库里必须落 `""`，⛔ 不是 `"标准"`
    assert admin.put(f"/api/v1/reports/plans/{plan['id']}",
                     json={"tone": "标准"}).status_code == 200
    got = [p for p in admin.get("/api/v1/reports/plans").json()["plans"]
           if p["id"] == plan["id"]][0]
    assert got["tone"] == ""


def test_an_overlong_tone_is_refused_before_any_work(monkeypatch):
    from octoever.report.narrative import MAX_TONE_CHARS

    resp = _analyst().post("/api/v1/reports/generate", json={
        "report_id": "data_overview", "tone": "长" * (MAX_TONE_CHARS + 1)})
    assert resp.status_code == 400, resp.text
    assert str(MAX_TONE_CHARS) in resp.json()["detail"]

"""规则模板库（v0.99）—— 内置预设播种 + CRUD + 「模板 → 规则」的零翻译层。

模板是**纯草稿**：`alerts/trigger.py` 只读 `alert_rules`，这里没有任何路径能让模板
自己变成一条会发消息的规则。本文件钉住三件事：

1. **播种幂等**，且判据是「整表为空」而**不是**逐条 INSERT-IF-MISSING ——
   逐条判的话，管理员删掉一条不想要的预设，下次打开它就会**复活**；
2. 🔴 **预设里各条 `operator` 的默认值逐个照 `_match_single_cond` 的分支取**
   （`quality` 是 `<`，其余是 `>`）—— 写成统一的 `>` 会得到一条「读起来通顺、
   方向正好相反」的模板，且不报任何错。这里用 `summarize_conditions`（写侧唯一实现）
   反读一遍：模板自己说的话与求值器说的话必须是同一句；
3. 🔴 **payload 的键与 `_rule_from_body` 逐字一致** —— 任何一处改名都会让模板
   **静默丢字段**（预填出来少一块，而不是报错）。
"""

import pytest
from fastapi.testclient import TestClient

from octoever.alerts.store import AlertRuleTemplate, get_alert_store
from octoever.main import app

TENANT = "default"
_PRESETS = 5


@pytest.fixture(autouse=True)
def _reset_alert_store():
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    yield
    _astore._stores.clear()


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-templates-0123456789"


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    us = UserStore()
    us.create("tpl_ed", "Ed@12345", TENANT, role="editor")
    us.create("tpl_an", "An@12345", TENANT, role="analyst")
    us.create("tpl_admin", "Admin@12345", TENANT, role="admin")
    us.create("tpl_viewer", "V@12345", TENANT, role="viewer")


def _client(user: str, role: str) -> TestClient:
    from octoever.auth.jwt_handler import create_token
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, TENANT, role)}"})


# ═══════════════════════════════════════════════════════════
# 播种：幂等 + 删掉的不复活
# ═══════════════════════════════════════════════════════════


def test_seeding_is_idempotent():
    """首次读取播种 5 条内置预设；再读不会翻倍。"""
    store = get_alert_store(TENANT)
    first = store.list_templates()
    assert len(first) == _PRESETS
    assert len(store.list_templates()) == _PRESETS
    assert [t.sort_order for t in first] == [1, 2, 3, 4, 5]


def test_deleting_a_preset_does_not_resurrect_it():
    """🔴 判据是「整表为空」而非逐条 —— 否则管理员删掉的预设下次打开就回来了。"""
    store = get_alert_store(TENANT)
    victim = store.list_templates()[0]
    assert store.delete_template(victim.id)

    after = store.list_templates()
    assert len(after) == _PRESETS - 1
    assert victim.id not in {t.id for t in after}
    # 再读几次也不会复活
    assert len(store.list_templates()) == _PRESETS - 1


def test_seeding_is_per_tenant():
    """每个租户各有一套预设 —— 种子 id 里拌了 tenant，互不覆盖。"""
    a = {t.id for t in get_alert_store(TENANT).list_templates()}
    b = {t.id for t in get_alert_store("huggingbe").list_templates()}
    assert len(b) == _PRESETS
    assert not (a & b)


def test_disabled_templates_are_hidden_by_default():
    """`include_disabled=False`（「从模板新建」用）看不到停用的；维护屏看得到。"""
    store = get_alert_store(TENANT)
    victim = store.list_templates()[0]
    assert store.update_template(victim.id, {"enabled": False})

    assert victim.id not in {t.id for t in store.list_templates()}
    assert victim.id in {t.id for t in store.list_templates(include_disabled=True)}


def test_template_crud():
    store = get_alert_store(TENANT)
    store.list_templates()          # 触发播种，确认新增排在预设之后

    tpl = store.create_template(AlertRuleTemplate(
        name="我的自定义模板", description="说明",
        payload={"condition_groups": [[{"type": "task_status", "status": "completed"}]]}))
    assert tpl.id and store.get_template(tpl.id).name == "我的自定义模板"
    assert tpl.sort_order == _PRESETS + 1

    assert store.update_template(tpl.id, {"name": "改个名", "ID": "hack"}) is True
    assert store.get_template(tpl.id).name == "改个名"
    assert store.get_template(tpl.id).id == tpl.id          # 白名单外改不动

    assert store.delete_template(tpl.id) is True
    assert store.get_template(tpl.id) is None
    assert store.delete_template(tpl.id) is False           # 已删


def test_templates_are_tenant_scoped():
    mine = get_alert_store(TENANT).list_templates()[0]
    assert get_alert_store("huggingbe").get_template(mine.id) is None
    assert get_alert_store("huggingbe").update_template(mine.id, {"name": "越权"}) is False
    assert get_alert_store("huggingbe").delete_template(mine.id) is False


# ═══════════════════════════════════════════════════════════
# 🔴 预设内容：operator 方向 + payload 键名
# ═══════════════════════════════════════════════════════════


def test_preset_operators_match_the_evaluator():
    """用**写侧唯一实现** `summarize_conditions` 反读预设，逐条比对方向。

    这是「模板自己说的话」与「求值器实际算的东西」必须一致的那条不变式。
    `quality` 那条写成 `>` 时，这里会红在「置信度 < 80%」上 ——
    而线上只会静静地把告警发反，不报任何错。
    """
    from octoever.alerts.store import AlertRule
    from octoever.alerts.trigger import summarize_conditions

    store = get_alert_store(TENANT)
    by_name = {t.name: t for t in store.list_templates()}

    def _summary(name: str) -> str:
        payload = by_name[name].payload
        rule = AlertRule(name=name, channels=[],
                         condition_groups=payload.get("condition_groups") or [],
                         trigger_type=payload.get("trigger_type", "task_status"),
                         trigger_config=payload.get("trigger_config") or {})
        return summarize_conditions(rule)

    assert _summary("任务失败告警") == "任务失败"
    assert _summary("失败率过高") == "失败占比 > 30%"
    assert _summary("任务部分完成") == "任务部分完成"
    assert _summary("结果置信度偏低") == "置信度 < 80%"      # 🔴 不是 "> 80%"
    assert _summary("Token 用量超限") == "Token 用量 > 1000000"


def test_preset_payload_keys_survive_the_rule_parser():
    """🔴 payload 的键与 `_rule_from_body` 逐字一致 —— 改名的后果是**静默丢字段**。

    这里走一遍真实的解析函数：模板 payload 直接喂给它，条件组必须原样活下来。
    """
    from octoever.api.routes_alerts import _rule_from_body

    store = get_alert_store(TENANT)
    for tpl in store.list_templates():
        rule = _rule_from_body({"name": tpl.name, **tpl.payload}, owner_user_id="tpl_ed")
        assert rule.name == tpl.name
        assert rule.condition_groups == tpl.payload["condition_groups"], \
            f"模板「{tpl.name}」的条件组在解析时丢了 —— payload 键名与 _rule_from_body 对不上"
        assert rule.channels == tpl.payload["channels"] == []
        assert rule.owner_user_id == "tpl_ed"


# ═══════════════════════════════════════════════════════════
# 端点与角色门
# ═══════════════════════════════════════════════════════════


def test_read_is_editor_write_is_admin(_users):
    """读 editor+（它服务的正是「从模板新建个人规则」那个人）；维护 admin+。"""
    editor, analyst, admin, viewer = (_client(u, r) for u, r in (
        ("tpl_ed", "editor"), ("tpl_an", "analyst"),
        ("tpl_admin", "admin"), ("tpl_viewer", "viewer")))

    assert editor.get("/api/v1/alerts/rule-templates").status_code == 200
    assert analyst.get("/api/v1/alerts/rule-templates").status_code == 200
    assert viewer.get("/api/v1/alerts/rule-templates").status_code == 403

    body = {"name": "新模板", "payload": {"condition_groups": []}}
    assert editor.post("/api/v1/alerts/rule-templates", json=body).status_code == 403
    assert analyst.post("/api/v1/alerts/rule-templates", json=body).status_code == 403
    r = admin.post("/api/v1/alerts/rule-templates", json=body)
    assert r.status_code == 200, r.text
    tid = r.json()["id"]

    assert admin.put(f"/api/v1/alerts/rule-templates/{tid}", json={"name": "改名"}).status_code == 200
    assert editor.put(f"/api/v1/alerts/rule-templates/{tid}", json={"name": "改名"}).status_code == 403
    assert admin.delete(f"/api/v1/alerts/rule-templates/{tid}").status_code == 200
    assert admin.delete(f"/api/v1/alerts/rule-templates/{tid}").status_code == 404


def test_endpoint_seeds_presets_on_first_read(_users):
    """首次 GET 就拿到 5 条预设 —— 开箱可用，不需要管理员先动手。"""
    editor = _client("tpl_ed", "editor")
    rows = editor.get("/api/v1/alerts/rule-templates").json()["templates"]
    assert len(rows) == _PRESETS
    assert all(r["payload"]["condition_groups"] for r in rows)
    assert [r["sort_order"] for r in rows] == [1, 2, 3, 4, 5]


def test_include_disabled_flag(_users):
    admin = _client("tpl_admin", "admin")
    tid = admin.get("/api/v1/alerts/rule-templates").json()["templates"][0]["id"]

    assert admin.put(f"/api/v1/alerts/rule-templates/{tid}", json={"enabled": False}).status_code == 200
    ids = lambda q: {t["id"] for t in                      # noqa: E731
                     admin.get(f"/api/v1/alerts/rule-templates{q}").json()["templates"]}
    assert tid not in ids("")
    assert tid in ids("?include_disabled=true")


def test_template_name_is_validated(_users):
    admin = _client("tpl_admin", "admin")
    for bad in ({"name": ""}, {"name": "   "}, {"name": "x" * 65}, {}):
        assert admin.post("/api/v1/alerts/rule-templates", json=bad).status_code == 400


def test_creating_a_template_does_not_create_a_rule(_users):
    """🔴 模板**永远**变不成一条会发消息的规则 —— 它落在别的表里。"""
    admin = _client("tpl_admin", "admin")
    admin.post("/api/v1/alerts/rule-templates",
               json={"name": "不该变成规则", "payload": {"channels": ["wecom"]}})

    from octoever.alerts.store import get_alert_store as _gs
    assert _gs(TENANT).list_rules() == []

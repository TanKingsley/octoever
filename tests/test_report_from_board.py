"""BR-3：看板 → 正式报告（`POST /api/v1/reports/from-board`）。

## 这一批钉住的是"数是谁算的"

看板侧是**草稿件**（自己的卡、自己的提示词模板、裸 LLM 拼文字），报告侧是**正式件**。
把卡带进正式件时，唯一不能错的是：**每一格数都用当前用户的身份重算**。

🔴 三条反面（都能通过"看起来正常"的验收，所以必须有用例）：
1. 读 `board_card_result` 缓存 ⇒ 那是**别人**按**别人的**权限算的行列，
   界面上被裁掉的行会在报告里全在，而且不报错；
2. 卡片跑失败就"跳过这张继续生成" ⇒ 交出一份少一章的报告，调用方以为全带上了；
3. 把 `{槽位: 卡片 id}` 原样当指标绑定传下去 ⇒ 每个槽位都变成
   「未绑定指标」的缺口，同样不报错。

⚠️ 这套用例**不跑真生成**：`generate_report` 与 `run_card` 都是替身。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.report.spec import ReportSpec, ResultSlot, SectionSpec

TENANT = "default"
ADMIN = "pr_fb_admin"
VIEWER = "pr_fb_viewer"


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config

    _config.settings.jwt_secret = "test-secret-for-from-board-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore

    store = UserStore()
    for name, role in ((ADMIN, "admin"), (VIEWER, "viewer")):
        if store.get(name) is None:
            store.create(name, "From@Board12345", TENANT, role=role)
    yield


@pytest.fixture(autouse=True)
def _gate(monkeypatch):
    import octoever.utils.tenant_features as tf

    monkeypatch.setattr(tf, "get_features", lambda _tid: {"agent": True, "nl2sql": True})


@pytest.fixture
def _board():
    """一张带两张卡的看板（用完删掉）。"""
    from octoever.utils.board_store import get_board_store

    store = get_board_store(TENANT)
    board = store.create_board(name="销售周会", owner="")
    c1 = store.add_card(board.id, "月度立案数", "SELECT 1 AS a", chart_type="bar")
    c2 = store.add_card(board.id, "破案率", "SELECT 2 AS b", chart_type="bar")
    yield {"id": board.id, "c1": str(c1.id), "c2": str(c2.id)}
    store.delete_board(board.id)


def _spec(*labels: str, with_results: bool = True) -> ReportSpec:
    return ReportSpec(
        id="fb_fixture", name="夹具", description="",
        sections=(SectionSpec(
            heading="数据",
            results=tuple(ResultSlot(label=l) for l in labels) if with_results else (),
        ),),
        title_template="夹具（{period}）", requires_modules=())


def _client(user: str, role: str = "viewer") -> TestClient:
    from octoever.auth.jwt_handler import create_token

    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, TENANT, role)}"})


_OK_CARD = {"ok": True, "status": 200, "detail": "", "executed": True,
            "question": "", "sql": "SELECT 1 AS a", "columns": ["a"],
            "rows": [[1]], "row_count": 1, "truncated": False,
            "execution_error": None, "validation_errors": [],
            "rls_applied": False, "rls_rule_details": []}

_GEN = {"ok": True, "status": "ok", "title": "夹具（未识别时间区间）", "report_id": "fb_fixture",
        "report_version": "1.0.0", "gaps": [], "chart_failures": [], "filename": "a.docx",
        "attachment_id": "att-1", "conversation_id": "c-1", "bytes": 10, "run_id": "run-1",
        "error": ""}


def _patch(monkeypatch, spec, *, gen_calls: list | None = None, card_result=None):
    """替掉模板解析 / 模块闸 / 取数 / 生成 —— 端点本身一行不改。"""
    import octoever.api.routes_reports as rr
    import octoever.utils.curated_exec as ce

    monkeypatch.setattr(rr, "_require_spec", lambda _tid, _rid: spec)
    monkeypatch.setattr(rr, "_require_modules", lambda _tid, _spec: None)

    calls = gen_calls if gen_calls is not None else []

    async def _fake_run_card(tenant, username, role, board_id, card_id, **kw):
        calls.append(("card", username, role, card_id, kw))
        base = dict(_OK_CARD)
        if card_result is not None:
            base = dict(card_result) if not callable(card_result) else dict(card_result(card_id))
        base["sql"] = f"SELECT '{card_id}' AS a"
        return base

    async def _fake_generate(spec_arg, **kw):
        calls.append(("generate", kw))
        return dict(_GEN)

    monkeypatch.setattr(ce, "run_card", _fake_run_card)
    import octoever.report.runner as rn

    monkeypatch.setattr(rn, "generate_report", _fake_generate)
    return calls


def _post(client, body):
    return client.post("/api/v1/reports/from-board", json=body)


# ══════════════════════════════════════════════════════════
#  拒绝面（都是"不报错就会悄悄交出一份错报告"的形状）
# ══════════════════════════════════════════════════════════

def test_没有结果槽位的模板直接400(_users, _board, monkeypatch):
    _patch(monkeypatch, _spec(with_results=False))
    r = _post(_client(VIEWER), {"board_id": _board["id"], "report_id": "fb_fixture",
                                "card_ids": [_board["c1"]]})
    assert r.status_code == 400
    assert "结果槽位" in r.json()["detail"]


def test_看板不存在是404(_users, _board, monkeypatch):
    _patch(monkeypatch, _spec("月度立案数"))
    r = _post(_client(VIEWER), {"board_id": "nope-0000", "report_id": "fb_fixture",
                                "card_ids": [_board["c1"]]})
    assert r.status_code == 404


def test_看不见这张看板是403(_users, _board, monkeypatch):
    from octoever.utils.board_store import get_board_store

    store = get_board_store(TENANT)
    store.update_board(_board["id"], owner="someone_else", visibility="private")
    _patch(monkeypatch, _spec("月度立案数"))
    r = _post(_client(VIEWER), {"board_id": _board["id"], "report_id": "fb_fixture",
                                "card_ids": [_board["c1"]]})
    assert r.status_code == 403


def test_一张卡都不选是400(_users, _board, monkeypatch):
    _patch(monkeypatch, _spec("月度立案数"))
    r = _post(_client(VIEWER), {"board_id": _board["id"], "report_id": "fb_fixture",
                                "card_ids": []})
    assert r.status_code == 400


def test_绑定指向指标槽位是400并点名可选槽位(_users, _board, monkeypatch):
    """🔴 卡片只能填结果槽位。静默忽略 ⇒ 用户以为绑上了，报告里却全是缺口。"""
    _patch(monkeypatch, _spec("月度立案数"))
    r = _post(_client(VIEWER), {"board_id": _board["id"], "report_id": "fb_fixture",
                                "card_ids": [_board["c1"]],
                                "bindings": {"数据.不存在的槽位": _board["c1"]}})
    assert r.status_code == 400
    assert "数据.月度立案数" in r.json()["detail"], "拒绝时必须告诉用户能选什么"


# ══════════════════════════════════════════════════════════
#  成功面：身份 / 重算 / 映射
# ══════════════════════════════════════════════════════════

def test_卡片按当前用户重算并落成结果槽位(_users, _board, monkeypatch):
    calls = _patch(monkeypatch, _spec("月度立案数"))
    r = _post(_client(VIEWER), {"board_id": _board["id"], "report_id": "fb_fixture",
                                "card_ids": [_board["c1"]],
                                "bindings": {"月度立案数": _board["c1"]},
                                "period": "2026 年第 44 周"})
    assert r.status_code == 200, r.text
    card_calls = [c for c in calls if c[0] == "card"]
    assert len(card_calls) == 1
    assert card_calls[0][1] == VIEWER, "🔴 必须用**调用方**身份取数（不是看板 owner）"
    gen = [c for c in calls if c[0] == "generate"][0][1]
    assert gen["trigger"] == "board"
    assert gen["username"] == VIEWER
    assert gen["bindings"] == {}, "🔴 卡片 id ⛔ 不许当指标绑定传下去"
    assert gen["sources"] == {"数据.月度立案数": f"card:{_board['c1']}"}
    assert gen["results"][0]["qid"] == f"card:{_board['c1']}"
    assert gen["results"][0]["rows"] == [[1]]
    assert gen["period"] == "2026 年第 44 周"
    assert "第 1 张卡" in gen["source_note"], "脚注要能指出这份数来自看板第几张卡"


def test_没给绑定时只认同名自动配(_users, _board, monkeypatch):
    calls = _patch(monkeypatch, _spec("破案率"))
    r = _post(_client(VIEWER), {"board_id": _board["id"], "report_id": "fb_fixture",
                                "card_ids": [_board["c1"], _board["c2"]]})
    assert r.status_code == 200, r.text
    gen = [c for c in calls if c[0] == "generate"][0][1]
    assert gen["sources"] == {"数据.破案率": f"card:{_board['c2']}"}, (
        "🔴 自动匹配只认**同名**（卡片问题 ≡ 槽位名）；第 1 张卡是「月度立案数」，不许被拿来顶")


def test_卡片跑不通就留缺口而不是整单失败(_users, _board, monkeypatch):
    calls = _patch(monkeypatch, _spec("月度立案数"))
    import octoever.utils.curated_exec as ce

    async def _bad(tenant, username, role, board_id, card_id, **kw):
        calls.append(("card", username, role, card_id, kw))
        out = dict(_OK_CARD)
        out.update(ok=False, executed=True, columns=[], rows=[], row_count=0,
                   detail="", execution_error="no such table: x")
        return out

    monkeypatch.setattr(ce, "run_card", _bad)
    r = _post(_client(VIEWER), {"board_id": _board["id"], "report_id": "fb_fixture",
                                "card_ids": [_board["c1"]],
                                "bindings": {"月度立案数": _board["c1"]}})
    assert r.status_code == 200, "卡片跑不通是**缺口**，不是整单失败"
    body = r.json()
    assert body["unbound_slots"] == ["数据.月度立案数"]
    assert body["sources"] == {}
    assert body["cards"][0]["ok"] is False and body["cards"][0]["error"]
    gen = [c for c in calls if c[0] == "generate"][0][1]
    assert gen["results"] == [], "🔴 跑不通的卡⛔ 不许拿别的结果顶"


def test_卡片越权整单打回不跳过(_users, _board, monkeypatch):
    """⛔ "跳过这张继续生成" = 交出一份少一章的报告，而调用方以为全带上了。"""
    calls = _patch(monkeypatch, _spec("月度立案数"))
    import octoever.utils.curated_exec as ce

    async def _denied(tenant, username, role, board_id, card_id, **kw):
        calls.append(("card", username, role, card_id, kw))
        out = dict(_OK_CARD)
        out.update(ok=False, status=403, detail="无权查看该看板")
        return out

    monkeypatch.setattr(ce, "run_card", _denied)
    r = _post(_client(VIEWER), {"board_id": _board["id"], "report_id": "fb_fixture",
                                "card_ids": [_board["c1"]],
                                "bindings": {"月度立案数": _board["c1"]}})
    assert r.status_code == 403
    assert not [c for c in calls if c[0] == "generate"], "越权时一份报告都不该生成"


MUTATIONS = [
    ("F-1 用看板 owner 的身份取数（换一个人的权限视野，而两份报告长得一样）",
     "src/octoever/api/routes_reports.py",
     "        r = await run_card(tenant_id, username, role, board.id, cid,",
     '        r = await run_card(tenant_id, board.owner or "", role, board.id, cid,',
     "tests/test_report_from_board.py::test_卡片按当前用户重算并落成结果槽位"),

    ("F-2 卡片 id 当成指标绑定传下去（每个槽位都变成「未绑定指标」，不报错）",
     "src/octoever/api/routes_reports.py",
     "        bindings={},",
     "        bindings=dict(sources),",
     "tests/test_report_from_board.py::test_卡片按当前用户重算并落成结果槽位"),

    ("F-3 自动匹配不再只认同名（随便抓一张卡顶上去）",
     "src/octoever/api/routes_reports.py",
     '            if str(cards[cid].question or "").strip() == want:',
     "            if True:",
     "tests/test_report_from_board.py::test_没给绑定时只认同名自动配"),

    ("F-4 跑不通的卡也当成有数（缺口消失，读者以为这一章是空的）",
     "src/octoever/api/routes_reports.py",
     '        if not r.get("ok"):',
     "        if False:",
     "tests/test_report_from_board.py::test_卡片跑不通就留缺口而不是整单失败"),

    ("F-5 卡片越权时跳过继续生成（交出一份少一章的报告）",
     "src/octoever/api/routes_reports.py",
     '        if r["status"] != 200:',
     "        if False:",
     "tests/test_report_from_board.py::test_卡片越权整单打回不跳过"),
]


def test_同一张卡只跑一次(_users, _board, monkeypatch):
    calls = _patch(monkeypatch, _spec("月度立案数", "破案率"))
    r = _post(_client(VIEWER), {"board_id": _board["id"], "report_id": "fb_fixture",
                                "card_ids": [_board["c1"]],
                                "bindings": {"月度立案数": _board["c1"],
                                             "破案率": _board["c1"]}})
    assert r.status_code == 200
    assert len([c for c in calls if c[0] == "card"]) == 1
    gen = [c for c in calls if c[0] == "generate"][0][1]
    assert set(gen["sources"].values()) == {f"card:{_board['c1']}"}

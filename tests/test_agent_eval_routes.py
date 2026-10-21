"""批 12 · 效果评估的 **HTTP 读面/发起端点**（`admin/agent_routes.py` 的 `/eval/*`）。

🔴 本文件盯的是四件**路由层独有的**事 —— 口径层（`tests/test_agent_eval_report.py`）
碰不到它们，而它们每一条都能静默出错：

1. **只在调用者自己的空间里跑**。`/stats` 是跨空间的（`tenant_id` 留空 = 全平台），
   本组端点**刻意相反** —— 回放会真的烧模型配额、按调用者身份读业务数据。
   把 `/stats` 那条口径抄过来 = 超管能拿一个 id 在别人空间里跑。
2. **上限在「追加用例」那一刻就拦**，⛔ 不是等到发起回放。晚拦的话用户已经录进去的那
   十几条正文得自己回去删。
3. **报告里的 `max_iters` 来自快照，⛔ 不是"此刻的配置"**。这是本仓反复踩的那个坑的
   同款：读时现取 ⇒ 配置一改，历史回放的触顶判定就跟着漂。
4. **发起回放那条必须是 `async def`**。同步 `def` 会被丢进线程池，那里没有事件循环，
   `asyncio.ensure_future` 当场 RuntimeError —— 而它在类型检查和 lint 下**全绿**，
   只有真打一次 HTTP 才看得见。本文件那条用例就是那个"真打一次"。
"""

from __future__ import annotations

import pytest

from octoever.agent import evaluation as ev
from octoever.agent.evaluation import EvalStore

JWT_SECRET = "test-secret-for-agent-eval-routes-0123456789"
BASE = "/api/v1/admin/agent/eval"
TENANT = "default"
OTHER = "other-tenant"


def _token(username: str, role: str, tenant_id: str = TENANT) -> str:
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    return create_token(username, tenant_id, role)


def _client(role: str = "super_admin", tenant_id: str = TENANT):
    from fastapi.testclient import TestClient

    from octoever.main import app
    return TestClient(app, headers={
        "Authorization": f"Bearer {_token(f'u_{role}_{tenant_id}', role, tenant_id)}"})


def _make_set(tenant_id: str = TENANT, name: str = "改指令前", questions=("q1", "q2")) -> str:
    """直接走 store 造一个评估集（本文件测的是**路由**，造数据不必绕 HTTP）。"""
    store = EvalStore()
    sid = store.create_set(tenant_id, name)
    if questions:
        store.add_cases(tenant_id, sid, list(questions))
    return sid


# ═══════════════════════════════════════════════════════════
# 1. 权限门 + 空间绑定
# ═══════════════════════════════════════════════════════════

def test_eval_endpoints_require_super_admin():
    """🔴 与 `/stats` 同门。低于 `super_admin` 一律 403。"""
    sid = _make_set()
    for role in ("viewer", "analyst", "admin"):
        c = _client(role)
        assert c.get(f"{BASE}/sets").status_code == 403, role
        assert c.post(f"{BASE}/sets", json={"name": "x"}).status_code == 403, role
        assert c.get(f"{BASE}/sets/{sid}").status_code == 403, role
        assert c.post(f"{BASE}/items/nope/rating",
                      json={"rating": "good"}).status_code == 403, role
        assert c.delete(f"{BASE}/runs/nope").status_code == 403, role


def test_另一个空间的评估集看不见也发不起():
    """🔴 本组端点**不跨空间**（与上面 `/stats` 的 `tenant_id` 下钻刻意相反）。

    跨空间时回 **404** 而不是 403：403 等于承认"这个 id 存在"（同 `_require_task`）。

    变异：把 `_set_or_404` 里的 `row.get("tenant_id") != tenant_id` 删掉 ⇒ 本用例红。
    """
    sid = _make_set(tenant_id=OTHER)
    c = _client("super_admin", tenant_id=TENANT)
    assert c.get(f"{BASE}/sets/{sid}").status_code == 404
    assert c.post(f"{BASE}/sets/{sid}/cases",
                  json={"questions": ["偷加一条"]}).status_code == 404
    assert c.post(f"{BASE}/sets/{sid}/runs", json={"label": "x"}).status_code == 404


def test_列表只回自己空间的():
    mine = _make_set(name="我的")
    _make_set(tenant_id=OTHER, name="别人的")
    rows = _client().get(f"{BASE}/sets").json()["sets"]
    assert [r["id"] for r in rows] == [mine]


def test_回放不属于本空间时看不见():
    """⚠️ `run` 那一侧也得校 —— 只有 `set` 校了的话，拿到一个 run_id 就能读别人空间
    的回放报告（里面有答案正文与工具序列）。"""
    set_id = _make_set(tenant_id=OTHER)
    rid = EvalStore().create_run(set_id=set_id, tenant_id=OTHER, username="someone",
                                 label="别人的", config_snapshot={}, total_items=1)
    c = _client("super_admin", tenant_id=TENANT)
    assert c.get(f"{BASE}/runs/{rid}").status_code == 404
    assert c.post(f"{BASE}/runs/{rid}/stop").status_code == 404
    assert c.get(f"{BASE}/runs/{rid}/report").status_code == 404


# ═══════════════════════════════════════════════════════════
# 2. 评估集的读写与**早拦**的上限
# ═══════════════════════════════════════════════════════════

def _seed_turn(question: str, *, tenant_id: str = TENANT, unfinished: str = "",
               age_days: float = 0.0) -> None:
    """直接落一行 `agent_turns` —— 「从历史挑」的取源。"""
    import uuid
    from datetime import datetime, timedelta

    from octoever.models.agent import AgentTurn
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        session.add(AgentTurn(id=uuid.uuid4().hex[:12], tenant_id=tenant_id,
                              conversation_id="c1", seq=1,
                              question=question, answer="答案",
                              iters=1, unfinished=unfinished,
                              created_at=datetime.now() - timedelta(days=age_days)))
        session.commit()
    finally:
        session.close()


def test_从历史挑只回本空间的问题():
    """🔴 问题正文是业务数据 —— 不因为调用者是超管就变成可以跨空间捞的东西。

    变异：把 `AgentTurn.tenant_id == tenant_id` 那个 filter 删掉 ⇒ 本用例红。
    """
    _seed_turn("我的问题")
    _seed_turn("别人的问题", tenant_id=OTHER)
    qs = [x["question"] for x in _client().get(f"{BASE}/questions").json()["questions"]]
    assert qs == ["我的问题"]


def test_从历史挑按正文去重且保序():
    """同一句话问过多次只出一条（评估集一条 case 只该跑一遍，重复是白烧配额）。"""
    _seed_turn("重复的", age_days=2)
    _seed_turn("重复的", age_days=0)
    _seed_turn("另一句", age_days=1)
    qs = [x["question"] for x in _client().get(f"{BASE}/questions").json()["questions"]]
    assert qs == ["重复的", "另一句"], "最新的在前，且重复的只留一条"


def test_从历史挑把洞随数据一起发出去():
    """🔴 设计稿 §3.2 洞①：没出过答案的提问**根本不在这张表里**。

    这句话必须**服务端**发（口径的唯一真值），⛔ 不是前端自己编一句 ——
    不说的话，管理员会把"没出现在列表里"读成"没人问过"，
    而真相是"问了、答不出来"（后者恰恰最该进评估集）。
    """
    body = _client().get(f"{BASE}/questions").json()
    assert "出过答案" in body["note"] and "不会出现" in body["note"]


def test_从历史挑保留做不完的标记():
    """⚠️ `unfinished` 原样透出，⛔ 别 `or "答完了"`：那会让"没采到"与"真没问题"长得一样。"""
    _seed_turn("做不完的", unfinished="已达到最大工具调用轮次（8 轮）仍未得出结论。")
    row = _client().get(f"{BASE}/questions").json()["questions"][0]
    assert row["unfinished"].startswith("已达到最大工具调用轮次")


def test_从历史挑要超管():
    for role in ("viewer", "analyst", "admin"):
        assert _client(role).get(f"{BASE}/questions").status_code == 403, role

def test_建集与读回():
    c = _client()
    r = c.post(f"{BASE}/sets", json={"name": "登录改造", "note": "备注",
                                     "questions": ["问题一", "问题二"]})
    assert r.status_code == 200, r.text
    sid = r.json()["set_id"]
    assert r.json()["max_cases"] == ev.MAX_CASES

    body = c.get(f"{BASE}/sets/{sid}").json()
    assert body["set"]["name"] == "登录改造"
    assert [x["seq"] for x in body["cases"]] == [1, 2]


def test_空白用例被丢掉而不是占位():
    c = _client()
    sid = c.post(f"{BASE}/sets", json={"questions": ["真的", "   ", ""]}).json()["set_id"]
    assert len(c.get(f"{BASE}/sets/{sid}").json()["cases"]) == 1


def test_追加用例超过上限当场400():
    """🔴 **在追加那一刻就拦**（`start_replay` 里也会拦，但那太晚了）。

    变异：把 `eval_add_cases` 里那段 `have + len(incoming) > MAX_CASES` 删掉 ⇒
    本用例红，而 `start_replay` 那条闸门**兜得住**（发起时仍会 400）——
    这正是本用例存在的理由：**光看"发起失败"是发现不了这条退化的**。
    """
    c = _client()
    sid = c.post(f"{BASE}/sets", json={
        "questions": [f"q{i}" for i in range(ev.MAX_CASES)]}).json()["set_id"]
    r = c.post(f"{BASE}/sets/{sid}/cases", json={"questions": ["再来一条"]})
    assert r.status_code == 400, r.text
    assert "最多" in r.json()["detail"]
    # ⛔ 被拒的那条**不许**落库（400 之后数量必须原样）
    assert len(c.get(f"{BASE}/sets/{sid}").json()["cases"]) == ev.MAX_CASES


def test_建集时就超上限也400():
    c = _client()
    r = c.post(f"{BASE}/sets", json={
        "questions": [f"q{i}" for i in range(ev.MAX_CASES + 1)]})
    assert r.status_code == 400, r.text


def test_空集发回放是400不是500():
    """⚠️ `start_replay` 用 `ValueError` 表达"这个集合没法跑" ⇒ 路由必须翻成 400。

    没翻的话会变成 500 —— 那会让用户以为服务坏了，而其实是他自己点了个空集。
    """
    sid = _make_set(questions=())
    r = _client().post(f"{BASE}/sets/{sid}/runs", json={"label": "x"})
    assert r.status_code == 400, r.text
    assert "一条用例都没有" in r.json()["detail"]


# ═══════════════════════════════════════════════════════════
# 3. 发起回放（async 那条路 + 快照）
# ═══════════════════════════════════════════════════════════

@pytest.fixture()
def _no_drive(monkeypatch):
    """把执行体换掉：本文件测**路由**，⛔ 不真的跑模型。

    ⚠️ 换的是 `evaluation._drive`（模块全局）—— `start_replay` 在**调用时**才取它，
    所以 `monkeypatch.setattr(ev, "_drive", …)` 打得中。
    """
    started: list[tuple] = []

    async def _fake(store, run_id, ctx, cases, repeat):
        started.append((run_id, ctx, list(cases), repeat))

    monkeypatch.setattr(ev, "_drive", _fake)
    return started


def test_发起回放走得通且落库了租户与身份(_no_drive):
    """🔴 这条用例是「发起回放那条必须是 `async def`」的**唯一闸门**。

    写成同步 `def` 时 `asyncio.ensure_future` 在线程池里没有事件循环 ⇒ 500，
    而 ruff / mypy / 静态检查**全绿**。变异：把 `async def eval_start_run` 的
    `async` 删掉 ⇒ 本用例红。
    """
    sid = _make_set()
    r = _client().post(f"{BASE}/sets/{sid}/runs", json={"label": "改指令前"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_items"] == 2 and body["repeat"] == ev.MAX_REPEAT
    assert body["status"] == ev.STATUS_RUNNING

    row = EvalStore().get_run(body["run_id"])
    # 🔴 租户与身份**继承发起者**并**落进行里**（设计稿 §4.1）—— 回放跑在后台 task 里，
    #    那时 HTTP 请求已经结束，读不到了。
    assert row["tenant_id"] == TENANT
    assert row["username"].startswith("u_super_admin")
    assert row["label"] == "改指令前"


def test_快照落库的是发起那一刻的配置(_no_drive):
    """🔴 快照必须**落库**，⛔ 不读"此刻"的配置（设计稿 §4.3）。

    与 `agent_turns.scenario_ids` 那条同源：配置是读时解析的 ⇒ 管理员改一次勾选，
    所有历史回放都会被按新配置解释，等于给过去**编造**归因。
    """
    sid = _make_set()
    c = _client()
    rid = c.post(f"{BASE}/sets/{sid}/runs",
                 json={"label": "A", "enable_masking": True, "max_rows": 50}).json()["run_id"]
    snap = EvalStore().get_run(rid)["config_snapshot"]
    assert snap["ctx"] == {"enable_masking": True, "max_rows": 50, "as_of": None}
    assert snap["budgets"]["max_iters"] >= 1
    assert "agent_config" in snap, "整块落库，⛔ 不许挑键"
    # 回放真的用的 ctx 也来自快照，⛔ 不是路由层再读一次活配置
    assert snap["ctx"]["enable_masking"] is True


def test_V10_快照与对比都带上上下文上限(_no_drive):
    """🆕 批 9：`context_input_max` 必须**进快照**，**并且**进 `budgets_differ`。

    🔴 两件事各是一个**静默**失败面，缺任何一个都不会报错：
    ① **不进快照** ⇒ 两次回放可以一组跑在 48000、另一组跑在 16000 上，
       而对比页一个字都不说 —— 读到的是「同一个问题，第二次差很多」，
       真凶却是"第二次装不下、丢了三条早期结果"（设计稿 §6 那条；
       批 9 的 `omitted` 是另一半，两边要能对上）。
    ② **进了快照但不进 `budgets_differ`** ⇒ 字段在库里躺着、界面上不提醒，
       **等于没进**。那条判据原来只比 `max_iters` —— 而它当时是对的（预算那时
       确实只有一对）；预算不止一对之后，它就是本条要修的那个缺口。

    ⚠️ 断言放在**同一个用例**里是有意的：这两件事只在"放在一起看"时才成立
    （快照里有、对比不说 ⇒ 复盘的人根本不会去翻那个字段）。
    """
    sid = _make_set()
    # ⚠️ `_client()` **只能调一次**：它内部会 `create_token` ⇒ 再建一遍同一个用户，
    # 而 `users.username` 是唯一的 ⇒ `UNIQUE constraint failed`。
    # 🔴 这个坑的**症状**尤其阴：那条用例是真的红，于是配的变异看着"如期红了"，
    # 而它红的原因跟变异一点关系都没有（基线本来就是红的）。
    c = _client()
    rid = c.post(f"{BASE}/sets/{sid}/runs", json={"label": "A"}).json()["run_id"]
    budgets = EvalStore().get_run(rid)["config_snapshot"]["budgets"]
    assert isinstance(budgets["context_input_max"], int), "上下文上限没进快照"

    # ② 两组**只差这一项**时也要说出来（其余两项照抄 A 组）
    other = EvalStore().create_run(
        set_id=sid, tenant_id=TENANT, username="u", label="B",
        config_snapshot={"budgets": {
            "max_iters": budgets["max_iters"],
            "total_timeout": budgets["total_timeout"],
            "context_input_max": budgets["context_input_max"] + 1}},
        total_items=1)

    body = c.get(f"{BASE}/compare", params={"a": rid, "b": other}).json()

    assert body["budgets_differ"] is True, "只差上下文上限 ⇒ 对比页一声不响"
    assert body["a"]["context_input_max"] == budgets["context_input_max"]
    assert body["b"]["context_input_max"] == budgets["context_input_max"] + 1


def test_不接受repeat入参():
    """⚠️ v1 的 R 恒为 1 ⇒ **刻意不收**这个字段。

    收一个会被静默忽略的入参比不收更坏：界面会让管理员以为"我跑了 3 次"，
    而库里只有 1 次的样本。Pydantic 默认忽略多余字段 ⇒ 这里断言的是
    **落库的 repeat 仍然是 1**，而不是"请求被拒"。
    """
    sid = _make_set()
    c = _client()
    r = c.post(f"{BASE}/sets/{sid}/runs", json={"label": "x", "repeat": 3})
    assert r.status_code == 200, r.text
    assert EvalStore().get_run(r.json()["run_id"])["repeat"] == 1


def test_读回放时快照整块不发():
    """⚠️ `agent_config` 可能很大，而"这次跑得怎么样"用不到它 ⇒ 读面只发两小块。
    但**本空间的 `agent_config` 仍然发**（对比视图要显示"两组配置差在哪"）。"""
    sid = _make_set()
    rid = EvalStore().create_run(
        set_id=sid, tenant_id=TENANT, username="u", label="A",
        config_snapshot={"agent_config": {"skill_ids": ["s1"]},
                         "budgets": {"max_iters": 8}, "ctx": {"enable_masking": False}},
        total_items=2)
    body = _client().get(f"{BASE}/runs/{rid}").json()["run"]
    assert body["config_snapshot"] is None
    assert body["budgets"]["max_iters"] == 8
    assert body["agent_config"] == {"skill_ids": ["s1"]}


# ═══════════════════════════════════════════════════════════
# 4. 报告 / 对比
# ═══════════════════════════════════════════════════════════

def _seed_item(store: EvalStore, rid: str, case_id: str, *, out=None, error="",
               tenant_id: str = TENANT, repeat_idx: int = 0) -> str:
    # ⚠️ 返回 item id：人工评分的写入键是**条目**（⛔ 不是 case_id / 配对）
    return store.add_item(run_id=rid, tenant_id=tenant_id, case_id=case_id,
                          repeat_idx=repeat_idx, out=out, error=error)


def test_报告的max_iters来自快照不是此刻的配置(monkeypatch):
    """🔴 本仓反复踩的那个坑的同款：**读时现取** ⇒ 配置一改，历史数据的分桶就全漂。

    变异：把 `eval_report_of_run` 里的
    `max_iters = (snap.get("budgets") or {}).get("max_iters")` 换成
    `settings.agent_max_iters` ⇒ 本用例红。
    """
    from octoever.config import settings

    sid = _make_set()
    rid = EvalStore().create_run(set_id=sid, tenant_id=TENANT, username="u", label="A",
                                 config_snapshot={"budgets": {"max_iters": 8}},
                                 total_items=1)
    store = EvalStore()
    # 一条"触顶"：文案 + 数值都指向 8
    _seed_item(store, rid, "c1", out={
        "unfinished": "已达到最大工具调用轮次（8 轮）仍未得出结论。", "iters": 8,
        "agent_trace": []})

    # 🔴 先证明变异**真的生效** —— 否则 monkeypatch 静默没打上，这条就成了空用例
    monkeypatch.setattr(settings, "agent_max_iters", 99)
    assert settings.agent_max_iters == 99

    body = _client().get(f"{BASE}/runs/{rid}/report").json()
    assert body["max_iters"] == 8, "报告的预算跟着当前配置漂了"
    assert body["summary"]["cross_check"] == {"iters_exhausted": 1}
    assert body["summary"]["enough"] is False, "1 条 < MIN_CASES ⇒ 样本不足"


def test_报告里的判不了单独一档且排除出分母():
    sid = _make_set()
    rid = EvalStore().create_run(set_id=sid, tenant_id=TENANT, username="u", label="A",
                                 config_snapshot={"budgets": {"max_iters": 8}},
                                 total_items=2)
    store = EvalStore()
    _seed_item(store, rid, "c1", out={"unfinished": "", "iters": 2, "agent_trace": []})
    _seed_item(store, rid, "c2", error="RuntimeError: boom")

    s = _client().get(f"{BASE}/runs/{rid}/report").json()["summary"]
    assert s["total"] == 2 and s["judged"] == 1 and s["unknown"] == 1
    assert "unknown" not in s["buckets"]


def test_对比要同一批问题():
    """🔴 配对的分组键是 `case_id` —— 两个集合的 case 是两批不同的问题，
    配出来的表是**假的对应关系**，而它在界面上长得跟真的一模一样。"""
    a = _make_set(name="A")
    b = _make_set(name="B", questions=("别的1", "别的2"))
    store = EvalStore()
    rid_a = store.create_run(set_id=a, tenant_id=TENANT, username="u", label="A",
                             config_snapshot={}, total_items=1)
    rid_b = store.create_run(set_id=b, tenant_id=TENANT, username="u", label="B",
                             config_snapshot={}, total_items=1)
    r = _client().get(f"{BASE}/compare", params={"a": rid_a, "b": rid_b})
    assert r.status_code == 400, r.text
    assert "同一个评估集" in r.json()["detail"]


def test_对比同一批问题的两组是逐条并列():
    sid = _make_set(questions=("q1", "q2"))
    store = EvalStore()
    rid_a = store.create_run(set_id=sid, tenant_id=TENANT, username="u", label="改前",
                             config_snapshot={"budgets": {"max_iters": 8}}, total_items=2)
    rid_b = store.create_run(set_id=sid, tenant_id=TENANT, username="u", label="改后",
                             config_snapshot={"budgets": {"max_iters": 8}}, total_items=2)
    cases = store.cases_of(sid)
    for c in cases:
        _seed_item(store, rid_a, c["id"], out={"unfinished": "", "iters": 2,
                                               "answer": f"a-{c['seq']}", "agent_trace": []})
    # B 组只跑了第一条 —— ⛔ 第二条**照样要出现在表上**（缺行不许静默消失）
    _seed_item(store, rid_b, cases[0]["id"], out={"unfinished": "", "iters": 1,
                                                  "answer": "b-1", "agent_trace": []})

    body = _client().get(f"{BASE}/compare", params={"a": rid_a, "b": rid_b}).json()
    pairs = body["compare"]["pairs"]
    assert [p["seq"] for p in pairs] == [1, 2]
    assert pairs[1]["b"] is None, "B 组没跑的那条必须留一行"
    assert [p["a"]["answer"] for p in pairs] == ["a-1", "a-2"]
    # 🔴 只有事实，没有结论（§5.4）
    assert "winner" not in body and "delta" not in body


def test_对比自己跟自己400():
    sid = _make_set()
    rid = EvalStore().create_run(set_id=sid, tenant_id=TENANT, username="u", label="A",
                                 config_snapshot={}, total_items=1)
    r = _client().get(f"{BASE}/compare", params={"a": rid, "b": rid})
    assert r.status_code == 400, r.text


def test_对比把两组预算不同说出来():
    """⚠️ 两侧预算不同时，`iters == max_iters` 是两个不同的数 ⇒ 数值列**不可直接比**。

    ⛔ 不在这里拦（对比配置正是本功能的用途之一），但必须**如实上报**，
    否则读的人会把"A 触顶更多"当成结论。
    """
    sid = _make_set(questions=("q1",))
    store = EvalStore()
    rid_a = store.create_run(set_id=sid, tenant_id=TENANT, username="u", label="8轮",
                             config_snapshot={"budgets": {"max_iters": 8}}, total_items=1)
    rid_b = store.create_run(set_id=sid, tenant_id=TENANT, username="u", label="16轮",
                             config_snapshot={"budgets": {"max_iters": 16}}, total_items=1)
    body = _client().get(f"{BASE}/compare", params={"a": rid_a, "b": rid_b}).json()
    assert body["budgets_differ"] is True
    assert (body["a"]["max_iters"], body["b"]["max_iters"]) == (8, 16)


def test_停一次不存在的回放是404():
    assert _client().post(f"{BASE}/runs/nope/stop").status_code == 404


def test_停已经跑完的回放返回false而不是报错():
    """⚠️ `request_stop` 用 `False` 表达"这条已经不在跑了"（终局）。

    这不是错误 —— 用户手快点了两次，第二次应该是个平静的 False，⛔ 不是 400/500。
    """
    sid = _make_set()
    store = EvalStore()
    rid = store.create_run(set_id=sid, tenant_id=TENANT, username="u", label="A",
                           config_snapshot={}, total_items=1)
    store.finish_run(rid, ev.STATUS_DONE)
    r = _client().post(f"{BASE}/runs/{rid}/stop")
    assert r.status_code == 200 and r.json()["stopped"] is False


# ═══════════════════════════════════════════════════════════
# 5. 人工评分（§5.4「哪边好由人看」）
# ═══════════════════════════════════════════════════════════

def test_人评可以打分清除并计入覆盖度():
    """🔴 评分**可选** ⇒ 摘要必须同时给三档计数与 `rated/unrated` 覆盖度。

    变异：`summarize` 里去掉 `human["unrated"]` ⇒ 两条已评看起来像评了全部。
    """
    sid = _make_set(questions=("q1", "q2"))
    store = EvalStore()
    rid = store.create_run(set_id=sid, tenant_id=TENANT, username="u", label="A",
                           config_snapshot={"budgets": {"max_iters": 8}}, total_items=2)
    i1 = _seed_item(store, rid, "c1", out={"unfinished": "", "iters": 1, "agent_trace": []})
    _seed_item(store, rid, "c2", out={"unfinished": "", "iters": 2, "agent_trace": []})

    c = _client()
    r = c.post(f"{BASE}/items/{i1}/rating", json={"rating": "good"})
    assert r.status_code == 200, r.text
    assert r.json()["rating"] == "good" and r.json()["rated_by"]
    assert r.json()["rated_at"], "打分必须记下时间"

    human = c.get(f"{BASE}/runs/{rid}/report").json()["summary"]["human"]
    assert human == {"good": 1, "fair": 0, "bad": 0, "rated": 1, "unrated": 1}

    # 清除：三列**同进同退**（⛔ 别留下"有评分人但没有评分"的幽灵行）
    cleared = c.post(f"{BASE}/items/{i1}/rating", json={"rating": ""}).json()
    assert cleared["rating"] == "" and cleared["rated_by"] == ""
    assert cleared["rated_at"] is None
    human = c.get(f"{BASE}/runs/{rid}/report").json()["summary"]["human"]
    assert human["rated"] == 0 and human["unrated"] == 2


def test_对比每一侧都带出item_id与评分():
    """界面逐格打分拿的是 `item_id`（⛔ 不是 `(case_id, 侧)` 自己拼）。"""
    sid = _make_set(questions=("q1",))
    store = EvalStore()
    rid_a = store.create_run(set_id=sid, tenant_id=TENANT, username="u", label="A",
                             config_snapshot={}, total_items=1)
    rid_b = store.create_run(set_id=sid, tenant_id=TENANT, username="u", label="B",
                             config_snapshot={}, total_items=1)
    case = store.cases_of(sid)[0]
    ia = _seed_item(store, rid_a, case["id"],
                    out={"unfinished": "", "iters": 1, "answer": "a", "agent_trace": []})
    ib = _seed_item(store, rid_b, case["id"],
                    out={"unfinished": "", "iters": 1, "answer": "b", "agent_trace": []})

    c = _client()
    c.post(f"{BASE}/items/{ia}/rating", json={"rating": "bad"})
    body = c.get(f"{BASE}/compare", params={"a": rid_a, "b": rid_b}).json()
    pair = body["compare"]["pairs"][0]
    assert pair["a"]["item_id"] == ia and pair["a"]["rating"] == "bad"
    assert pair["b"]["item_id"] == ib and pair["b"]["rating"] == ""
    # 🔴 仍然没有结论：评分只是并排的事实
    assert "winner" not in body and "delta" not in body


def test_打分只认三档且不跨空间():
    """非法档位 400；别人的条目 404（403 等于承认这个 id 存在）。"""
    sid = _make_set(questions=("q1",))
    store = EvalStore()
    rid = store.create_run(set_id=sid, tenant_id=TENANT, username="u", label="A",
                           config_snapshot={}, total_items=1)
    iid = _seed_item(store, rid, "c1",
                     out={"unfinished": "", "iters": 1, "agent_trace": []})

    c = _client()
    assert c.post(f"{BASE}/items/{iid}/rating",
                  json={"rating": "great"}).status_code == 400
    other = _client("super_admin", tenant_id=OTHER)
    assert other.post(f"{BASE}/items/{iid}/rating",
                      json={"rating": "bad"}).status_code == 404


def test_V11_时间线按时间升序且带上当时用的正文与勾选():
    """🆕 批 14 §4.2：**"这两次之间发生了什么"** 要答得出来。

    光把两次 run 并排（`compare`）不够 —— 还得知道两次之间能变的那两样东西：
    **技能正文**（`agent_eval_items.skill_versions` 的值，批 14 起带内容摘要）
    与**勾选**（run 行上**发起时**落的 `config_snapshot`，⛔ 不是此刻的配置）。

    🔴 三段判据，各自对应一处会静默出错的写法：
    1. **两个列表的顺序互为倒序**（`runs` 降序给挑选、`timeline` 升序给读线）——
       ⚠️ 不断言"谁在前"，因为两次 run 的 `created_at` 是**秒级**、同秒时靠 id 决胜
       （`items_of` 的 docstring 记着这同一个坑）⇒ 只钉**关系**，不钉具体次序；
    2. **正文汇总取自逐条条目**，⛔ 不是 run 级快照（那是第二份真值）；
    3. **快照里没有这个键 ⇒ `None`（未知）**，⛔ 不是 `[]`（"当时没勾"）——
       本批之前的旧 run 就是这种，把它读成"没勾"等于给过去编造归因。
    """
    sid = _make_set()
    store = EvalStore()
    with_cfg = store.create_run(
        set_id=sid, tenant_id=TENANT, username="u", label="改指令前",
        config_snapshot={"agent_config": {"scenario_ids": ["data_qa"],
                                          "uploaded_skill_ids": []}},
        total_items=1)
    store.add_item(run_id=with_cfg, tenant_id=TENANT, case_id="q1", repeat_idx=0,
                   out={"answer": "a", "skill_versions": {"up_1": "1.0.0+0a1b2c3d"}})
    # 旧 run：快照是个空块（本批之前落的，或者建快照时读配置失败）
    no_cfg = store.create_run(set_id=sid, tenant_id=TENANT, username="u", label="改指令后",
                              config_snapshot={}, total_items=1)
    store.add_item(run_id=no_cfg, tenant_id=TENANT, case_id="q1", repeat_idx=0,
                   out={"answer": "b", "skill_versions": {}})

    body = _client().get(f"{BASE}/sets/{sid}/runs").json()
    tl, runs = body["timeline"], body["runs"]
    assert [t["id"] for t in runs] == list(reversed([t["id"] for t in tl])), (
        "`runs`（挑选用）与 `timeline`（读线用）不再是互为倒序的两个顺序 —— "
        "界面得自己 reverse，于是多出一份'谁负责顺序'的实现")

    by_id = {t["id"]: t for t in tl}
    a, b = by_id[with_cfg], by_id[no_cfg]
    assert a["versions"] == ["1.0.0+0a1b2c3d"], (
        "这一跑用过的正文指纹没汇总上（⛔ 也别拿 run 级快照顶 —— 那是第二份真值）")
    assert a["enabled_scenarios"] == ["data_qa"] and a["enabled_uploaded"] == []
    assert b["versions"] == [], "一条都没挂的那一跑应当汇总成空表（知道、且没有）"
    assert b["enabled_scenarios"] is None and b["enabled_uploaded"] is None, (
        "快照里没有这个键被兜成了空表 —— 「当时不知道」与「当时没勾」塌成一档")


# ═══════════════════════════════════════════════════════════
# 6. 删除回放（连带条目；进行中删不掉）
# ═══════════════════════════════════════════════════════════

def test_删除回放连同条目一起删干净():
    """🔴 **没有外键、没有 CASCADE**（`models/agent_eval.py` 抬头第 1 条）⇒ 条目必须
    **显式删**。只 `session.delete(run)` 的话，这一屏照常工作（读过 run 的路径都查不到
    孤儿），而那批行永远占着库 —— 没有任何读路径会报错。

    ⛔ 删的是一次回放，**不是**这个评估集：用例是长期资产，回放只是它的一次读数。
    """
    sid = _make_set(questions=("q1", "q2"))
    store = EvalStore()
    rid = store.create_run(set_id=sid, tenant_id=TENANT, username="u", label="A",
                           config_snapshot={}, total_items=2)
    i1 = _seed_item(store, rid, "c1",
                    out={"unfinished": "", "iters": 1, "agent_trace": []})
    _seed_item(store, rid, "c2",
               out={"unfinished": "", "iters": 2, "agent_trace": []})
    # 人评分落在条目上 ⇒ 条目没了，它也没有承载物
    store.rate_item(item_id=i1, tenant_id=TENANT, rating="good", username="admin")
    store.finish_run(rid, ev.STATUS_DONE)

    c = _client()
    r = c.delete(f"{BASE}/runs/{rid}")
    assert r.status_code == 200, r.text
    assert r.json() == {"deleted": True, "run_id": rid, "items": 2}
    assert EvalStore().get_run(rid) is None
    assert EvalStore().items_of(rid) == [], "条目没跟着删（孤儿行）"
    # 评估集与用例**不动**
    assert c.get(f"{BASE}/sets/{sid}").status_code == 200


def test_进行中的回放删不掉():
    """🔴 执行体还在往 `agent_eval_items` 里写，删完那几行会变成挂在不存在的 run 上的
    孤儿 —— 界面上永远不出现，却一直占着库，而且**没有任何读路径会报错**。

    变异：去掉 `delete_run` 里 `if r.status == STATUS_RUNNING: raise ValueError(...)`
    ⇒ 本用例红（409 变成 200）。
    """
    sid = _make_set(questions=("q1",))
    store = EvalStore()
    rid = store.create_run(set_id=sid, tenant_id=TENANT, username="u", label="跑着",
                           config_snapshot={}, total_items=1)
    _seed_item(store, rid, "c1",
               out={"unfinished": "", "iters": 1, "agent_trace": []})

    r = _client().delete(f"{BASE}/runs/{rid}")
    assert r.status_code == 409, r.text
    assert EvalStore().get_run(rid) is not None
    assert len(EvalStore().items_of(rid)) == 1, "拒删的那一刻就已经动过条目了"


def test_删别的空间的回放是404且真没删():
    """跨空间回 404（403 等于承认这个 id 存在，同 `_set_or_404` 的口径）。
    变异：`if r is None or r.tenant_id != tenant_id` 去掉后半句 ⇒ 本用例红。
    """
    sid = _make_set(tenant_id=OTHER, questions=("q1",))
    store = EvalStore()
    rid = store.create_run(set_id=sid, tenant_id=OTHER, username="u", label="别人的",
                           config_snapshot={}, total_items=1)
    store.finish_run(rid, ev.STATUS_DONE)

    assert _client().delete(f"{BASE}/runs/{rid}").status_code == 404
    assert EvalStore().get_run(rid) is not None, "回了 404 却已经删掉了"
    # 本空间的人删得掉它
    assert _client("super_admin", tenant_id=OTHER).delete(
        f"{BASE}/runs/{rid}").status_code == 200


def test_删不存在的回放是404():
    assert _client().delete(f"{BASE}/runs/nope").status_code == 404


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
MUTATIONS = [
    ("R1 丢掉空间校验（跨空间可读可发）", "src/octoever/admin/agent_routes.py",
     ('    if row is None or row.get("tenant_id") != tenant_id:\n'
      '        raise HTTPException(status_code=404, detail="评估集不存在")\n'),
     ('    if row is None:\n'
      '        raise HTTPException(status_code=404, detail="评估集不存在")\n'),
     "tests/test_agent_eval_routes.py::test_另一个空间的评估集看不见也发不起"),
    ("R2 上限只留给发起回放（追加时不拦）", "src/octoever/admin/agent_routes.py",
     "    if have + len(incoming) > MAX_CASES:\n",
     "    if False:\n",
     "tests/test_agent_eval_routes.py::test_追加用例超过上限当场400"),
    ("R3 报告读此刻的预算而不是快照", "src/octoever/admin/agent_routes.py",
     ('    max_iters = (snap.get("budgets") or {}).get("max_iters")\n'
      "    items = store.items_of(run_id)\n"
      '    return {"run": {k: row[k] for k in\n'),
     ('    max_iters = settings.agent_max_iters\n'
      "    items = store.items_of(run_id)\n"
      '    return {"run": {k: row[k] for k in\n'),
     "tests/test_agent_eval_routes.py::test_报告的max_iters来自快照不是此刻的配置"),
    ("R4 「从历史挑」丢掉空间过滤（捞到别人的问题正文）", "src/octoever/admin/agent_routes.py",
     "                .filter(AgentTurn.tenant_id == tenant_id,\n"
     "                        AgentTurn.created_at.isnot(None),\n",
     "                .filter(AgentTurn.created_at.isnot(None),\n",
     "tests/test_agent_eval_routes.py::test_从历史挑只回本空间的问题"),

    # 🆕 批 9（V10）：上下文上限的两半，各一条 —— 缺任何一半都是**静默**的。
    ("R5 上下文上限不进快照（两次回放跑在不同上限上而对比页不说）",
     "src/octoever/admin/agent_routes.py",
     ('                    "context_input_max": int(_effective_context_input_max(tenant_id))},\n'),
     "                    },\n",
     "tests/test_agent_eval_routes.py::test_V10_快照与对比都带上上下文上限"),
    ("R6 进了快照但不进 budgets_differ（字段在、界面不提醒 = 等于没进）",
     "src/octoever/admin/agent_routes.py",
     '                           or ba.get("context_input_max") != bb.get("context_input_max")),\n',
     "                           ),\n",
     "tests/test_agent_eval_routes.py::test_V10_快照与对比都带上上下文上限"),

    # 🆕 批 14（V11）：时间线的两半 —— 顺序与三态，缺任何一半都是**静默**的。
    ("R7 时间线跟挑选那一列同向（界面得自己 reverse）",
     "src/octoever/agent/evaluation.py",
     ("                    .order_by(AgentEvalRun.created_at.asc(), AgentEvalRun.id.asc())\n"),
     ("                    .order_by(AgentEvalRun.created_at.desc(), AgentEvalRun.id.desc())\n"),
     "tests/test_agent_eval_routes.py::test_V11_时间线按时间升序且带上当时用的正文与勾选"),
    ("R8 快照缺键被兜成空表（把『当时不知道』读成『当时没勾』）",
     "src/octoever/agent/evaluation.py",
     ('                    if _cfg is None or key not in _cfg:\n'
      '                        return None\n'),
     ('                    if _cfg is None or key not in _cfg:\n'
      '                        return []\n'),
     "tests/test_agent_eval_routes.py::test_V11_时间线按时间升序且带上当时用的正文与勾选"),

    # 🆕 删除回放（2026-10-21）三条：跨空间、进行中、孤儿条目。
    ("R9 删除丢空间校验（拿一个 id 就能删别人的回放）",
     "src/octoever/agent/evaluation.py",
     ('            if r is None or r.tenant_id != tenant_id:\n'
      '                return None\n'),
     ('            if r is None:\n'
      '                return None\n'),
     "tests/test_agent_eval_routes.py::test_删别的空间的回放是404且真没删"),
    ("R10 进行中的回放也删（执行体随后写出挂在不存在的 run 上的孤儿行）",
     "src/octoever/agent/evaluation.py",
     ('            if r.status == STATUS_RUNNING:\n'
      '                raise ValueError("这次回放还在跑，先「停止」它、等它结束后再删除")\n'),
     ('            if False:\n'
      '                raise ValueError("这次回放还在跑，先「停止」它、等它结束后再删除")\n'),
     "tests/test_agent_eval_routes.py::test_进行中的回放删不掉"),
    ("R11 只删 run 行、不显式删条目（无外键 ⇒ 孤儿行永远占着库，且没有任何读路径报错）",
     "src/octoever/agent/evaluation.py",
     ('            n = (session.query(AgentEvalItem)\n'
      '                 .filter(AgentEvalItem.run_id == run_id)\n'
      '                 .delete(synchronize_session=False))\n'),
     ('            n = 0\n'),
     "tests/test_agent_eval_routes.py::test_删除回放连同条目一起删干净"),
]

"""按任务维度回放轨迹 —— `turns_by_task` 与 `GET /agent/tasks/{id}/trace`。

本批补的是**读面**，不加数据源（`agent_turns.task_id` 从阶段 2 起就在写、还带索引，
但全仓**零读取点**）。权威设计稿：`docs/archive/agent-task-trace-replay-design.md`。

守三件事，彼此不重叠：

1. 🔴 **作用域**：`task_id` 从 URL 来。`_require_task` 先钉任务归属，而 `turns_by_task`
   内部**再**按 `JOIN agent_conversations + username` 收一次 —— 两道判据不同源时，
   第二道才是唯一的护栏。漏了 = 同租户的另一个用户拿到一个 12 位 hex 就能读到
   别人的问答原文（而它会进模型上下文并合成进答案）。
2. 🔴 **空串那一句**：`task_id` 为空的行（阶段 1 存量 + 降级路径）**必须排除**。
   少了它，`turns_by_task("")` 会捞回**所有历史无任务轮次** —— 与越权同一个形状。
3. **窄投影**：快照只回 `steps` / `iters` / `created_at`，⛔ 不回 `messages` / `ctx` /
   `tool_names`（恢复用的内部形状，且 `messages` 是整段上下文）。
   🔴 **`steps` 里的每一行同样要收窄**（`args` / `out_final` 也不回）—— 只做顶层那一层，
   未脱敏的原始入参就会**从步级绕上来**，而断面看起来"已经收窄过了"。

🔴 每条标了「变异」的用例都做过变异验证 —— 本仓铁律：**没红的用例是空用例**。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from octoever.agent.conversation_store import AgentConversationStore
from octoever.agent.task_store import AgentTaskStore

# 变异清单：每条都必须让本文件的用例**当场红**。
# 跑法：`.venv/bin/python scripts/mutate.py tests/test_agent_task_trace.py`
# 🔴 原文必须在目标文件里**恰好出现一次**（`count(old) == 1`）—— 装置会拒掉不唯一的锚。
#    ⚠️ 本清单写的时候就撞了一次：`ConvModel.tenant_id + username` 那两行与 `turns()`
#    的过滤尾**逐字相同** ⇒ 只写那两行的话，变异会改到**另一个方法**里
#    （`false-green-test-traps` 第 21 条）⇒ T1 的锚必须带上 `task_id != ""` 那一行。
MUTATIONS = [
    ("T1 越权：`turns_by_task` 去掉 `ConvModel.username`（只留 tenant）",
     "src/octoever/agent/conversation_store.py",
     '                        TurnModel.task_id != "",\n'
     '                        TurnModel.tenant_id == self._tenant_id,\n'
     '                        ConvModel.tenant_id == self._tenant_id,\n'
     '                        ConvModel.username == self._username)\n',
     '                        TurnModel.task_id != "",\n'
     '                        TurnModel.tenant_id == self._tenant_id,\n'
     '                        ConvModel.tenant_id == self._tenant_id)\n'),
    ("T2 空串：`turns_by_task` 不再排除 `task_id` 为空的行",
     "src/octoever/agent/conversation_store.py",
     '                        TurnModel.task_id != "",\n', ''),
    ("T3 排序：`ORDER BY` 只留 `seq`（丢掉 `created_at` 那一半）",
     "src/octoever/agent/conversation_store.py",
     '                .order_by(TurnModel.created_at.asc(), TurnModel.seq.asc())\n',
     '                .order_by(TurnModel.seq.asc())\n'),
    ("T4 窄投影：`checkpoint_for_trace` 直接回吐整个 payload",
     "src/octoever/agent/task_store.py",
     '            return {\n'
     '                "steps": [_step_for_trace(s) for s in (payload.get("steps") or [])\n'
     '                          if isinstance(s, dict)],\n'
     '                "iters": int(payload.get("iters") or 0),\n'
     '                "created_at": _iso(row.created_at),\n'
     '            }\n',
     '            return payload\n'),
    ("T5 契约：`interrupted_snapshot` 改名成 `snapshot`",
     "src/octoever/api/routes_agent.py",
     '        "interrupted_snapshot": _task_store(request).checkpoint_for_trace(task_id),\n',
     '        "snapshot": _task_store(request).checkpoint_for_trace(task_id),\n'),
    ("T6 归属：端点不再调 `_require_task`（越权回 200 + 空数组）",
     "src/octoever/api/routes_agent.py",
     '    _require_task(request, task_id)\n    return {\n',
     '    return {\n'),
    ("T7 闸门：轨迹端点不再挂 `_GATE`（关掉模块仍然可读）",
     "src/octoever/api/routes_agent.py",
     '@router.get("/tasks/{task_id}/trace", dependencies=_GATE)\n',
     '@router.get("/tasks/{task_id}/trace")\n'),
    # T4 只够守住**顶层**那一层收窄。它改成 `return payload` 会红，但「顶层收窄了、
    # 步级没管」这个**具体形状**它一样是绿的 —— 而那正是 `args`/`out_final` 绕上来的路。
    ("T8 步级：`steps` 逐行不再收窄（`args` / `out_final` 原样回给浏览器）",
     "src/octoever/agent/task_store.py",
     '                "steps": [_step_for_trace(s) for s in (payload.get("steps") or [])\n'
     '                          if isinstance(s, dict)],\n',
     '                "steps": list(payload.get("steps") or []),\n'),
    ("T9 步级：缺席的 `ok` 被兜底成 `False`（「没跑完」渲染成「失败」）",
     "src/octoever/agent/task_store.py",
     '        "ok": row.get("ok") if isinstance(row.get("ok"), bool) else None,\n',
     '        "ok": bool(row.get("ok")),\n'),
]

TENANT = "default"


def _conv(user: str = "alice") -> AgentConversationStore:
    return AgentConversationStore(TENANT, user)


def _tasks(user: str = "alice") -> AgentTaskStore:
    return AgentTaskStore(TENANT, user)


def _task_with_turns(user: str = "alice", *, task_id: str | None = None,
                     questions: list[str] | None = None) -> tuple[str, str]:
    """建一条线程（+ 任务行）+ N 轮，都链到同一个 `task_id`。返回 `(task_id, conv_id)`。

    ⚠️ `task_id` 给定时**不建任务行**（store 层用例不需要它，而轮次行的 `task_id`
    只是个字符串列）。走**端点**的用例必须让它建 —— `_require_task` 查的是
    `agent_tasks`，没有那一行就是 404，与「作用域不对」长得一样。
    """
    conv = _conv(user)
    cid = conv.create()
    if task_id is None:
        task_id = _tasks(user).create(cid, "问一", owner="ghost")
    for q in (questions or ["问一", "问二"]):
        conv.append_turn(cid, question=q, answer=f"答：{q}", task_id=task_id)
    return task_id, cid


# ═══════════════════════════════════════════════════════════
# 1. 🔴 隔离与空串（本批的安全面）
# ═══════════════════════════════════════════════════════════

def test_turns_by_task_returns_only_this_tasks_turns():
    """只有本任务的轮次，别的任务（同一个线程里）不出现。"""
    conv = _conv()
    cid = conv.create()
    conv.append_turn(cid, question="甲任务的问句", answer="答", task_id="t0000000000a")
    conv.append_turn(cid, question="乙任务的问句", answer="答", task_id="t0000000000b")

    got = conv.turns_by_task("t0000000000a")
    assert [t["question"] for t in got] == ["甲任务的问句"]


def test_turns_by_task_hides_another_users_turns():
    """🔴 越权：同租户的**另一个用户**拿同一个 `task_id` 取不到任何东西。

    变异：删掉 `turns_by_task` 里的 `ConvModel.username == self._username`
    （只留 `tenant_id`）⇒ 变红。
    为什么这一条不能只靠 `_require_task`：端点那道判据盯的是**任务行**，
    而这里读的是**轮次行** —— 两者的作用域今天恰好同源，不同源时这一条才是护栏。
    """
    _task_with_turns("alice", task_id="t0000000000a", questions=["机密问句"])

    assert _conv("bob").turns_by_task("t0000000000a") == [], (
        "另一个用户按 task_id 读到了别人的问答原文 —— 隔离破了"
    )


def test_turns_by_task_excludes_rows_with_an_empty_task_id():
    """🔴 `task_id` 为空串的行**必须不出现** —— 包括「传进来的就是空串」。

    变异：删掉 `TurnModel.task_id != ""` 那一句 ⇒ 变红。

    ⚠️ 空串是**真实存在**的一档（`models/agent.py` 的 `TaskId` 列注释：阶段 1 的
    存量行与「任务行建不出来」的降级路径都留空），不是防御性编程。
    """
    conv = _conv()
    cid = conv.create()
    conv.append_turn(cid, question="没有任务的问句", answer="答")          # task_id=""
    conv.append_turn(cid, question="有任务的问句", answer="答", task_id="t0000000000a")

    assert conv.turns_by_task("") == [], (
        "`task_id` 为空串的行被捞回来了 —— 一次查询就能读出所有历史无任务轮次"
    )
    assert [t["question"] for t in conv.turns_by_task("t0000000000a")] == ["有任务的问句"]


def test_turns_by_task_is_empty_for_an_unknown_task():
    """不存在的任务 ⇒ 空列表（⛔ 不是抛异常）。"""
    _task_with_turns("alice", task_id="t0000000000a")
    assert _conv().turns_by_task("t0000000000z") == []


# ═══════════════════════════════════════════════════════════
# 2. 排序：`created_at, seq` 双键
# ═══════════════════════════════════════════════════════════

def _backdate(task_id: str, *, seconds: int) -> None:
    """把这个任务所有轮次的 `created_at` 往前挪 —— 只为把排序判据做得出来。

    ⚠️ `append_turn` 用的是 `datetime.now()`（**秒级**），同一秒里落的行
    `created_at` 逐字相同 ⇒ 不手工错开就**分不出**「双键」与「只按 seq」。
    """
    from octoever.models.agent import AgentTurn as TurnModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        rows = session.query(TurnModel).filter(TurnModel.task_id == task_id).all()
        for r in rows:
            r.created_at = r.created_at - timedelta(seconds=seconds)
        session.commit()
    finally:
        session.close()


def test_turns_by_task_sorts_by_time_then_seq():
    """🔴 排序是 `(created_at, seq)` **双键**，⛔ 不是只按 `seq`。

    变异：`order_by(created_at.asc(), seq.asc())` 改成只留 `seq.asc()` ⇒ 变红。

    ## 为什么需要「跨会话」这个形状（⚠️ 如实登记：它是个合成形状）

    `seq` 是**线程内**自增（`models/agent.py` 的 `Seq` 列注释）⇒ 跨会话不单调。
    一个任务的轮次**理论上**只落在一个会话里（`runner.py` 传的 `task_id` 唯一对应
    一次建行），所以这个形状今天**在线上到不了**。本用例守的是**性质**：
    「排序不依赖 `seq` 全局有序」这个前提一旦被将来的改动破坏（比如任务改成跨会话
    续写），双键那一半就是唯一还站着的兜底。

    构造：A 线程两轮（seq=1,2）+ B 线程一轮（seq=1），把 **B 那一轮的时间推到最晚**
    ⇒ 正确顺序 = A1, A2, B1；只按 `seq` 会得到 A1, B1, A2（seq=1 的两条并列）。
    """
    conv = _conv()
    cid_a, cid_b = conv.create(), conv.create()
    conv.append_turn(cid_a, question="A1", answer="答", task_id="t0000000000a")
    conv.append_turn(cid_a, question="A2", answer="答", task_id="t0000000000a")
    conv.append_turn(cid_b, question="B1", answer="答", task_id="t0000000000a")

    # B 线程那一轮的 `seq` 最小（1），但时间最晚 —— 两个判据就此分道扬镳。
    _backdate("t0000000000a", seconds=0)
    from octoever.models.agent import AgentTurn as TurnModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        row = session.query(TurnModel).filter(TurnModel.question == "B1").first()
        row.created_at = datetime.now() + timedelta(seconds=30)
        session.commit()
    finally:
        session.close()

    got = [t["question"] for t in conv.turns_by_task("t0000000000a")]
    assert got == ["A1", "A2", "B1"], (
        f"顺序是 {got} —— 只按 `seq` 排序会在**跨会话**时把先发生的轮次排到后面"
    )


def test_turns_by_task_respects_the_limit():
    """`limit` 是硬上限（沿用 `MAX_RESTORE_TURNS` 的调用口径，⛔ 不新造一个数）。"""
    _task_with_turns("alice", task_id="t0000000000a", questions=[f"问{i}" for i in range(5)])
    assert len(_conv().turns_by_task("t0000000000a", limit=2)) == 2


# ═══════════════════════════════════════════════════════════
# 3. 端点的形状（`GET /agent/tasks/{id}/trace`）
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-trace-0123456789abc"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _user(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("trace_user", "Trace@12345", TENANT, role="analyst")


def _client(user: str = "trace_user", role: str = "analyst") -> TestClient:
    from octoever.auth.jwt_handler import create_token
    from octoever.main import app
    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(user, TENANT, role)}"})


def test_trace_returns_turns_and_a_null_snapshot(_user):
    """正常任务的形状：`turns` 按时间正序，**没有快照时是 `null`**（不是 `{}` / `[]`）。

    变异：`interrupted_snapshot` 写成 `{}` 或 `[]` ⇒ 变红。
    为什么这一条值得钉：前端要按 `interrupted_snapshot !== null` 决定**是否另起一段**
    —— 空对象/空数组都是**真值**，画出来会是一段没有内容的「中断时的快照」。
    """
    tid, _cid = _task_with_turns("trace_user", questions=["问一", "问二"])

    r = _client().get(f"/api/v1/agent/tasks/{tid}/trace")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["task_id"] == tid
    assert [t["question"] for t in body["turns"]] == ["问一", "问二"]
    assert body["interrupted_snapshot"] is None


def test_trace_carries_the_snapshot_but_not_the_heavy_keys(_user):
    """有快照时回**三个键**；🔴 `messages` / `ctx` / `tool_names` **一个都不许出现**；
    并且 🔴 **`steps` 逐行也要收窄**（`args` / `out_final` 同样不许出现）。

    变异：`checkpoint_for_trace` 改成 `return dict(row.payload)` ⇒ 变红
    （`messages` 是**整段** langchain 上下文，一次回放就把它全吐给浏览器）。
    变异：`"steps"` 改回 `list(payload.get("steps") or [])` ⇒ 变红
    （`args` 是**未截断、未脱敏**的原始入参 —— 顶层收窄挡不住它，它从步级那一层绕上来）。
    """
    st = _tasks("trace_user")
    tid, _cid = _task_with_turns("trace_user")
    st.save_checkpoint(tid, {"messages": [{"secret": "整段上下文"}],
                             "steps": [{"id": "call_0_0", "iter": 0, "slot": 0, "tool": "sql_query",
                                        "args": {"sql": "SELECT * FROM 机密表"},
                                        "state": "done", "ok": True, "elapsed_ms": 7,
                                        "out_final": "完整结果原文"},
                                       # 「没跑完」那一档：**没有 `ok` / `elapsed_ms` 键**
                                       # （`loop.py` 建行时就不写它们）—— 回放必须如实回 `None`。
                                       {"id": "call_1_0", "iter": 1, "slot": 0, "tool": "crawl_run",
                                        "args": {"url": "http://内网/机密"},
                                        "state": "interrupted_unknown", "out_final": ""}],
                             "tool_names": ["sql_query"],
                             "iters": 3,
                             "ctx": {"tenant_id": TENANT, "db_name": "机密库"},
                             "question": "问一"})

    body = _client().get(f"/api/v1/agent/tasks/{tid}/trace").json()
    snap = body["interrupted_snapshot"]
    assert snap is not None, "落过断点却回 null —— 回放拿不到中断那一刻的步级状态"
    assert set(snap) == {"steps", "iters", "created_at"}, f"多回了：{set(snap)}"
    assert snap["iters"] == 3
    assert snap["created_at"], "快照时间戳是**行**上的列 —— 空串说明没从行上取"

    s0, s1 = snap["steps"]
    assert set(s0) == {"iter", "slot", "tool", "state", "ok", "elapsed_ms"}, f"多回了：{set(s0)}"
    assert (s0["tool"], s0["state"], s0["ok"], s0["elapsed_ms"]) == ("sql_query", "done", True, 7)
    # 🔴 缺席的 `ok` 回 `None`（**不是** `False`）—— `False` 在界面上是"红 = 需要你处理"。
    assert (s1["state"], s1["ok"], s1["elapsed_ms"]) == ("interrupted_unknown", None, None), (
        "没跑完的那一步被兜底成了 `ok=False` —— 界面会把它画成一次失败调用")
    assert "args" not in s0 and "out_final" not in s0, (
        "步级没收到 `args` 会把**未脱敏**的原始入参回给浏览器")
    assert "messages" not in body and "ctx" not in body, (
        "端点在回吐恢复用的内部形状（整段上下文 / 服务端口径）")


def test_trace_is_404_for_a_task_of_another_user(_user):
    """🔴 别人的任务 ⇒ **404**（与既有端点同一条教义：不承认这个 id 存在）。

    变异：把 `_require_task(request, task_id)` 换成直接读 `turns_by_task` ⇒ 变红
    （轮次那层虽然也拦得住，但会回 200 + 空数组 —— 等于承认「这个 id 存在，只是不归你」，
    拿 id 试一遍就能枚举出别人建了哪些任务）。

    ⚠️ **本用例打不到 `turns_by_task` 里的那一半**（路由先 404，请求到不了 store）——
    那是上面 `test_turns_by_task_hides_another_users_turns` 的职责。两条**都必须有**：
    这是 `c-debt-batch-landed` 记着的那条「HTTP 用例打不红 store 里那道判断」。
    """
    tid = "t0000000000c"
    _task_with_turns("someone_else", task_id=tid, questions=["别人的问句"])

    r = _client().get(f"/api/v1/agent/tasks/{tid}/trace")
    assert r.status_code == 404, f"{r.status_code} —— 越权必须与「不存在」同形"


def test_trace_is_404_for_an_unknown_task(_user):
    """不存在的任务 ⇒ 404（与上面那条**同一个**出口）。"""
    assert _client().get("/api/v1/agent/tasks/t0000000000z/trace").status_code == 404


def test_trace_is_gated_by_the_agent_module(_user, monkeypatch):
    """🔴 关掉智能调度 ⇒ 这个端点 **403**。

    变异：去掉路由上的 `dependencies=_GATE` ⇒ 变红。
    与「站内通知中心」刻意不同：收件箱是平台设施（关掉模块**不该** 403 掉已收到的通知），
    而任务轨迹是**本模块的核心读面** ⇒ 它就该跟着模块一起关。
    `tests/test_module_routes_coverage.py` 的 `MODULE_GATE_FLOOR["agent"]` 也同步 +1。
    """
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: {"agent": False})

    tid, _cid = _task_with_turns("trace_user")
    r = _client().get(f"/api/v1/agent/tasks/{tid}/trace")
    assert r.status_code == 403, f"{r.status_code} —— 模块关了但端点还开着"

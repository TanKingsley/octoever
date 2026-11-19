"""智能调度会话 store —— 🔴 **本批唯一的安全面** + 三条回灌护栏。

这个文件守两件事，缺一不可：

1. **隔离**：`conversation_id` 从客户端来，所以每个查询都必须自带
   `(tenant_id, username)` 作用域。漏了 = 猜 12 位 hex 就能读别人的问答原文，
   而它会被**注入模型并合成进你的答案** —— 比直接回显更隐蔽。
2. **回灌历史的正确性**：`unfinished` 轮次必须剔除（截断结论当完整答案回灌，
   模型会把半截当事实继续推）；超长答案必须截断**且标注**；只取最近 N 轮。

🔴 每条标了「变异」的用例都做过变异验证 —— 本仓铁律：**没红的用例是空用例**。
"""

from __future__ import annotations

import pytest

from octoever.agent.conversation_store import AgentConversationStore

TENANT = "default"


def _store(user: str = "alice", tenant: str = TENANT) -> AgentConversationStore:
    return AgentConversationStore(tenant, user)


# ═══════════════════════════════════════════════════════════
# 1. 🔴 隔离（本批唯一的安全面）
# ═══════════════════════════════════════════════════════════

def test_owns_is_false_for_another_users_conversation():
    """🔴 越权：别人的 `conversation_id` 在当前作用域里「不存在」。

    变异：`owns()` 改成只按 `id` 查（去掉 `username` 条件）⇒ 变红。
    这是本批最该防的一条 —— 端点层靠这个布尔值翻译成 404。
    """
    alice = _store("alice")
    cid = alice.create()

    assert alice.owns(cid) is True
    assert _store("bob").owns(cid) is False, "另一个用户能认领别人的线程 —— 隔离破了"


def test_owns_is_false_across_tenants():
    """🔴 跨租户同理。

    变异：只保留 `username` 条件、去掉 `tenant_id` ⇒ 变红。
    """
    cid = _store("alice", "default").create()
    assert _store("alice", "other-tenant").owns(cid) is False


def test_another_user_cannot_read_turns():
    """🔴 越权的 id 取轮次必须**取不到任何东西**（不是「取到了但被拦」）。"""
    alice = _store("alice")
    cid = alice.create()
    alice.append_turn(cid, question="机密问句", answer="机密答案")

    assert _store("bob").turns(cid) == []
    assert _store("bob").history(cid) == []
    # 线程本身也不可见
    other_cid, other_turns = _store("bob").current()
    assert (other_cid, other_turns) == ("", [])


def test_append_turn_refuses_a_conversation_outside_the_scope():
    """🔴 越权的 id **不能落库** —— 否则等于往别人的线程里写东西。

    变异：`append_turn` 只按 `id` 找线程、不校验归属 ⇒ 变红。
    """
    alice = _store("alice")
    cid = alice.create()

    assert _store("bob").append_turn(cid, question="注入的问句", answer="注入的答案") is False
    assert alice.turns(cid) == [], "别人的 store 竟然往这条线程里写进了内容"


# ═══════════════════════════════════════════════════════════
# 2. 轮次顺序与落库
# ═══════════════════════════════════════════════════════════

def test_seq_is_thread_local_and_monotonic():
    """`seq` 线程内自增，从 1 开始；**新线程从 1 重新开始**（不是全局计数器）。"""
    s = _store("alice")
    c1 = s.create()
    for _ in range(3):
        s.append_turn(c1, question="问", answer="答")
    assert [t["seq"] for t in s.turns(c1)] == [1, 2, 3]

    c2 = s.create()
    s.append_turn(c2, question="问", answer="答")
    assert [t["seq"] for t in s.turns(c2)] == [1], "seq 应在线程内独立计数"


def test_turns_are_ordered_by_seq_not_created_at():
    """🔴 `created_at` 是秒级：同一秒落的多轮，`ORDER BY created_at` 顺序不确定。

    这条直写同一秒（不 sleep），所以**只要实现退化成按 `created_at` 排序就可能红** ——
    它不是「靠运气绿」的用例，而是把「排序依据是 seq」这件事钉在断言里：
    插入时**故意倒着**给 `created_at`，只有按 `seq` 排才会得到正确的先后。
    """
    from datetime import datetime, timedelta

    from octoever.models.base import get_meta_session
    from octoever.models.agent import AgentTurn

    s = _store("alice")
    cid = s.create()
    s.append_turn(cid, question="第一问", answer="a")
    s.append_turn(cid, question="第二问", answer="b")

    # 把「第二问」的 created_at 改到「第一问」之前 —— 按时间排会颠倒，按 seq 排不会
    session = get_meta_session()
    try:
        later = session.query(AgentTurn).filter(AgentTurn.seq == 2).one()
        later.created_at = datetime.now() - timedelta(hours=1)
        session.commit()
    finally:
        session.close()

    assert [t["question"] for t in s.turns(cid)] == ["第一问", "第二问"]


def test_append_turn_sets_title_from_the_first_question():
    """首轮问句前 40 字成为标题；后续轮次**不再改**标题。"""
    s = _store("alice")
    cid = s.create()
    assert s.current()[0] == cid  # 空线程也算「当前」，标题是占位

    s.append_turn(cid, question="本月案件同比上升多少？按现行规程该走什么处置流程？" * 3,
                  answer="答")
    first_title = _title_of(cid)
    assert first_title and len(first_title) == 40

    s.append_turn(cid, question="换一个完全不同的问句", answer="答")
    assert _title_of(cid) == first_title, "标题被后来的轮次覆盖了"


def _title_of(conv_id: str) -> str:
    from octoever.models.base import get_meta_session
    from octoever.models.agent import AgentConversation

    session = get_meta_session()
    try:
        return session.query(AgentConversation).filter(
            AgentConversation.id == conv_id).one().title
    finally:
        session.close()


def test_append_turn_records_trace_and_unfinished_text():
    """`trace` 与 `unfinished`（**文本**，不是 bool）都要原样回来 —— 刷新恢复要靠它们。"""
    s = _store("alice")
    cid = s.create()
    trace = [{"tool": "sql_query", "ok": True, "elapsed_ms": 120}]
    s.append_turn(cid, question="问", answer="答", trace=trace,
                  unfinished="达到最大轮次（4）", iters=4, elapsed_ms=999)

    t = s.turns(cid)[0]
    assert t["trace"] == trace
    assert t["unfinished"] == "达到最大轮次（4）"
    assert (t["iters"], t["elapsed_ms"]) == (4, 999)


def test_append_turn_records_the_rounds_and_the_rest_payload_carries_them():
    """🆕 `rounds`（每轮模型正文）落库 + 从 REST 载荷里原样读回。

    🔴 两个断言都要：**键在**（`ChatView.restore` 依赖它 —— 少键会让刷新后
    每轮的说明全没了，而实时那一遍有）与**值对**（前端按 `iter` 归组）。
    变异：`_turn_dict` 里去掉 `"rounds": list(row.rounds or [])` ⇒ 键断言变红。
    """
    s = _store("alice")
    cid = s.create()
    rounds = [{"iter": 0, "text": "知识库里没有，我改查业务库。"},
              {"iter": 1, "text": "业务库只回了条数。"}]
    s.append_turn(cid, question="问", answer="答", rounds=rounds)

    t = s.turns(cid)[0]
    assert t["rounds"] == rounds
    assert "rounds" in t


def test_a_legacy_row_without_rounds_reads_back_as_an_empty_list():
    """🔴 存量行（这一列加之前落的）是 `NULL` ⇒ REST 载荷里读成 `[]`，**键仍在**。

    变异：`_turn_dict` 里写成 `list(row.rounds)`（不兜 `or []`）⇒ 存量行
    `TypeError: 'NoneType' object is not iterable` ⇒ 整个会话恢复接口 500 ⇒ 红。
    ⚠️ `NULL`（没有这个信息）与 `[]`（有这个信息、但每轮都没说话）在**库里**
    是两件事，到载荷这一层被有意收敛成一件 —— 见 `append_turn` 的形参说明。
    """
    s = _store("alice")
    cid = s.create()
    s.append_turn(cid, question="问", answer="答")     # 不传 rounds ⇒ 列是 NULL

    t = s.turns(cid)[0]
    assert t["rounds"] == []
    assert "rounds" in t

    # 🔴 库里必须是 **NULL**，不是 `'[]'`：这一列的可空性正是「不知道」的唯一表达。
    # 变异：`append_turn` 里写成 `rounds=list(rounds or [])` ⇒ 这里读出 `[]`（不是 None）
    # ⇒ 红。线上形态：将来有人按这一列统计「模型在多少轮里说了话」，存量行会被
    # 计成"说了 0 句"，而真相是"当时根本没记"。
    from octoever.models.agent import AgentTurn as TurnModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        row = (session.query(TurnModel)
               .filter(TurnModel.conversation_id == cid).one())
        assert row.rounds is None, "不传 `rounds` 时列上被写了空数组 —— 「没有这个信息」丢了"
    finally:
        session.close()


def test_append_turn_records_the_graphs_and_the_rest_payload_carries_them():
    """🆕 P2-①（2026-11-15）：研判图落库 + 从 REST 载荷里原样读回。

    🔴 这是「刷新之后图还在」这条承诺的**唯一**判据：实时那一遍走 SSE
    `entity_graph` 帧（不经过这里），刷新那一遍走 `agent_turns.graphs`。
    变异：`_turn_dict` 里去掉 `"graphs": list(row.graphs or [])` ⇒ 键断言变红
    （前端 `restore()` 拿不到图，界面看起来只是"这轮没画图"）。
    """
    s = _store("alice")
    cid = s.create()
    graphs = [{
        "idx": "0.0", "question": "这几个号怎么连起来的", "seeds": 1,
        "graph": {"nodes": [{"id": "a", "type": "phone"}], "edges": []},
        "legend": {"nodes": [{"key": "phone", "label": "手机号", "token": "p1"}]},
        "stats": {"nodes": 1, "edges": 0, "steps_used": 2},
        "steps": 2, "truncated": False, "brief": "没有直接关系。",
        "termination": {"reason": "done", "message": ""},
    }]
    s.append_turn(cid, question="问", answer="答", graphs=graphs)

    t = s.turns(cid)[0]
    assert t["graphs"] == graphs, "研判图没有原样读回 —— 刷新后那张卡就是空的"
    assert "graphs" in t


def test_a_legacy_row_without_graphs_reads_back_as_an_empty_list_and_stays_null():
    """🔴 没传 `graphs` ⇒ 库里是 **NULL**（= 没有这个信息），载荷里读成 `[]`。

    变异：`append_turn` 里写成 `graphs=list(graphs or [])` ⇒ 最后那条
    `row.graphs is None` 变红 —— 「不知道」被写成「知道、这一轮没有图」。
    ⚠️ 与 `rounds` / `charts` 同一条三态纪律（见 `AgentTurn.graphs` 的注释）。
    """
    s = _store("alice")
    cid = s.create()
    s.append_turn(cid, question="问", answer="答")     # 不传 graphs ⇒ 列是 NULL

    t = s.turns(cid)[0]
    assert t["graphs"] == []
    assert "graphs" in t

    from octoever.models.agent import AgentTurn as TurnModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        row = (session.query(TurnModel)
               .filter(TurnModel.conversation_id == cid).one())
        assert row.graphs is None, "不传 `graphs` 时列上被写了空数组 —— 「没有这个信息」丢了"
    finally:
        session.close()


def test_append_turn_persists_the_skill_versions_map_and_keeps_null_distinct():
    """🆕 批 13：这一轮用的是**哪一版** —— 逐字落库，且 `NULL` / `{}` 分得开。

    判据是**库里那一行**，不是函数返回值：V1 的全部承诺是"同一条历史任务答得出
    它当时跑的是哪一版"，而这个承诺唯一的兑现处就是这一列。⚠️ 只在 `run_agent`
    的返回值上断言是**不够**的 —— 值算出来了、一路传到了 `append_turn`，
    却在 INSERT 那句话里被丢掉，任何只看返回值的用例都照样绿
    （"值接上了 ≠ 这一行会去写它"）。所以这里直查 ORM 行，绕过载荷组装层。

    ⚠️ 与 `rounds` 那条**不重复**：那条钉的是"不传 ⇒ `NULL`"，这条钉的是
    "传了 ⇒ 逐字进去"，并且**同一列上**三态里的两态都能分得开。

    变异：INSERT 写成 `skill_versions=None`（不落值）⇒ 第 1 段红；
    写成 `dict(skill_versions or {})`（兜空表）⇒ 第 2 段红。
    """
    from octoever.models.agent import AgentTurn as TurnModel
    from octoever.models.base import get_meta_session

    s = _store("alice")
    cid = s.create()

    # 1. 传了 ⇒ 逐字（**不是**只留键、也不是重新算一遍）
    s.append_turn(cid, question="问", answer="答",
                  scenario_ids=["data_qa", "report"],
                  skill_versions={"data_qa": "1.2.0", "report": "0.0.9"})
    # 2. 没传 ⇒ `NULL`（= 不知道），⛔ 不是 `{}`（= 知道、且一条都没挂上）
    s.append_turn(cid, question="问2", answer="答2", scenario_ids=[])

    session = get_meta_session()
    try:
        rows = (session.query(TurnModel)
                .filter(TurnModel.conversation_id == cid)
                .order_by(TurnModel.seq).all())
        assert rows[0].skill_versions == {"data_qa": "1.2.0", "report": "0.0.9"}, (
            "版本 map 没有逐字落库 —— 「这条历史任务跑的是哪一版」就答不出来了")
        assert rows[1].skill_versions is None, (
            "不传版本时列上被写了空表 —— 「不知道」与「知道、没有」在库里必须是两件事")
        # 两列同源：id 列与版本列的键**必须对得上**（一行里不许出现没有版本的 id）
        assert sorted(rows[0].skill_versions) == sorted(rows[0].scenario_ids)
    finally:
        session.close()


# ═══════════════════════════════════════════════════════════
# 变异清单（本仓铁律：**没红的用例是空用例**）
# ═══════════════════════════════════════════════════════════
#
#     .venv/bin/python scripts/mutate.py tests/test_agent_conversation_store.py
#
# ⚠️ 锚点必须在目标文件里**恰好出现一次**（这条 INSERT 断言只此一处）。
MUTATIONS = [
    # 值一路传到了这里，却在 INSERT 那句被丢掉
    ("S1 版本 map 不落库", "src/octoever/agent/conversation_store.py",
     'skill_versions=None if skill_versions is None else dict(skill_versions),',
     'skill_versions=None,'),

    # 把「不知道」兜成「知道、且为空」
    ("S2 版本列把 NULL 兜成空表", "src/octoever/agent/conversation_store.py",
     'skill_versions=None if skill_versions is None else dict(skill_versions),',
     'skill_versions=dict(skill_versions or {}),'),
]


# ═══════════════════════════════════════════════════════════
# 3. 🔴 回灌历史的三条护栏
# ═══════════════════════════════════════════════════════════

def test_history_excludes_unfinished_turns():
    """🔴 护栏 2：`unfinished` 非空的轮次**整条不进历史**。

    它是超时/迭代耗尽的**截断**答案，当完整答案回灌会让模型把半截结论当事实继续推 ——
    这比注入更常见。

    变异：`history()` 里去掉 `if t["unfinished"]: continue` ⇒ 变红。
    """
    s = _store("alice")
    cid = s.create()
    s.append_turn(cid, question="完整问", answer="完整答")
    s.append_turn(cid, question="半截问", answer="半截答", unfinished="超时")

    assert s.history(cid) == [("完整问", "完整答")]


def test_history_truncates_long_answers_and_marks_them(monkeypatch):
    """🔴 护栏 3：超长答案截断**且带标注** —— 不标注的话模型以为说完了。

    变异：去掉 `+ "…（答案过长已截断）"` ⇒ 变红（截断本身还在，但模型不知道）。
    """
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_context_answer_max", 10)
    s = _store("alice")
    cid = s.create()
    s.append_turn(cid, question="问", answer="A" * 50)

    q, a = s.history(cid)[0]
    assert q == "问"
    assert a.startswith("A" * 10)
    assert a.endswith("…（答案过长已截断）"), f"截断了但没有标注：{a!r}"


def test_history_keeps_only_the_last_n_turns(monkeypatch):
    """只取最近 `agent_context_turns` 轮，且**保持时间顺序**（最旧的在前）。

    变异：`return out[-n:]` 改成 `return out[:n]` ⇒ 变红（会把最旧的几轮喂进去）。
    """
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_context_turns", 2)
    s = _store("alice")
    cid = s.create()
    for i in range(1, 5):
        s.append_turn(cid, question=f"问{i}", answer=f"答{i}")

    assert s.history(cid) == [("问3", "答3"), ("问4", "答4")]


def test_history_is_empty_when_no_turns():
    """空线程的历史是 `[]`，不是异常。"""
    s = _store("alice")
    assert s.history(s.create()) == []


def test_history_only_returns_question_answer_pairs():
    """🔴 护栏：历史里**只有** `(问句, 答案)` —— 没有工具轮次、没有 trace、没有 sql。

    变异：把 trace 或别的字段也拼进历史 ⇒ 变红。

    这条守的是「绝不回灌工具轮次」：历史里若出现**没有对应请求的工具结果**，
    模型会把它当成事实（见 `agent/loop.py` 与 `models/agent.py` 的说明）。
    """
    s = _store("alice")
    cid = s.create()
    s.append_turn(cid, question="问", answer="答",
                  trace=[{"tool": "sql_query", "ok": True, "elapsed_ms": 1}])

    h = s.history(cid)
    assert h == [("问", "答")]
    assert all(isinstance(x, tuple) and len(x) == 2 for x in h)


# ═══════════════════════════════════════════════════════════
# 4. `current()` —— 刷新恢复的取数口
# ═══════════════════════════════════════════════════════════

def test_current_is_empty_for_a_brand_new_user():
    """没有线程 ⇒ `("", [])`。**不是异常** —— 新用户首屏就是这个状态。"""
    assert _store("brand-new-user").current() == ("", [])


def test_current_returns_the_newest_thread_even_when_it_is_empty():
    """🔴 「新对话」之后不提问直接刷新 ⇒ 拿到的必须是**新的空线程**。

    这条钉死一个**秒级并列**的坑：用户点完「新对话」，新线程的 `updated_at` 与旧线程
    很可能**落在同一秒**。只按 `updated_at DESC` 排序时谁在前面由库的偶然行序决定
    ⇒ 「新对话」静默失效。实现用 `updated_at DESC, seq DESC` 兜底。

    🔴 这里**显式把两条线程的 `updated_at` 改成同一个值**，而不是「指望它们碰巧同秒」——
    后者会让本用例变成靠 SQLite 行序绿的空用例（首版就是这么写的，
    变异验证时 `seq` 去掉它**仍然绿**，等于什么都没测）。
    制造真并列之后，`seq DESC` 就是唯一能给出正确答案的判据。

    变异：`current()` 的排序去掉 `seq` ⇒ 变红。
    """
    from datetime import datetime

    from octoever.models.base import get_meta_session
    from octoever.models.agent import AgentConversation

    s = _store("alice")
    old = s.create()
    s.append_turn(old, question="旧线程的问句", answer="旧答案")
    new = s.create()
    assert new != old

    tie = datetime(2026, 9, 23, 12, 0, 0)
    session = get_meta_session()
    try:
        session.query(AgentConversation).update({"updated_at": tie})
        session.commit()
    finally:
        session.close()

    cid, turns = s.current()
    assert cid == new, "「新对话」之后刷新拿回了旧线程（updated_at 并列时没有兜底判据）"
    assert turns == [], "新线程应该是空的"


def test_current_follows_the_most_recently_used_thread():
    """`updated_at` 仍是**语义**上的判据：谁最近被用过，谁就是「当前」。"""
    s = _store("alice")
    a = s.create()
    b = s.create()
    # 回头继续用 a（模拟另一个标签页）—— 之后 a 才是「当前」
    s.append_turn(a, question="问", answer="答")

    cid, _ = s.current()
    assert cid == a


def test_current_is_scoped_per_user():
    """两个用户各自有「当前线程」，互不干扰。"""
    alice, bob = _store("alice"), _store("bob")
    ca, cb = alice.create(), bob.create()

    assert alice.current()[0] == ca
    assert bob.current()[0] == cb


def test_rotation_keeps_the_old_thread_in_the_database():
    """轮转**不删**旧线程 —— 为将来做会话列表预留（本批只是没有 UI 走到它）。

    变异：`create()` 改成先删旧线程 ⇒ 变红。
    """
    s = _store("alice")
    old = s.create()
    s.append_turn(old, question="旧问", answer="旧答")
    s.create()

    from octoever.models.base import get_meta_session
    from octoever.models.agent import AgentConversation

    session = get_meta_session()
    try:
        n = session.query(AgentConversation).filter(
            AgentConversation.id == old).count()
    finally:
        session.close()
    assert n == 1, "旧线程被删了 —— 「新对话」应该是轮转不是清空"


def test_restore_caps_the_number_of_turns(monkeypatch):
    """`turns()` 有硬上限，防长线程整表回吐 answer + trace JSON。

    变异：去掉 `.limit(limit)` ⇒ 变红。
    """
    s = _store("alice")
    cid = s.create()
    for i in range(5):
        s.append_turn(cid, question=f"问{i}", answer=f"答{i}")

    assert len(s.turns(cid, limit=3)) == 3
    # 「最近 3 轮」且仍是时间顺序
    assert [t["question"] for t in s.turns(cid, limit=3)] == ["问2", "问3", "问4"]


@pytest.mark.parametrize("n", [0, -1])
def test_history_of_zero_turns_is_empty(monkeypatch, n):
    """`agent_context_turns <= 0` ⇒ 空历史（关掉多轮的开关），不能是「全部」。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_context_turns", n)
    s = _store("alice")
    cid = s.create()
    s.append_turn(cid, question="问", answer="答")

    assert s.history(cid) == []


# ═══════════════════════════════════════════════════════════
# 5. 会话列表 / 改名 / 删除（2026-10-05 新增）
# ═══════════════════════════════════════════════════════════

def test_list_threads_excludes_empty_threads():
    """🔴 **零轮次的线程不进列表** —— 「新对话」每点一次就留一条这样的行。

    ⛔ **不能反过来靠"把 `create()` 改成懒建"消灭这些行**：那是 P1-E1 修掉的
    可复现 bug（点完「新对话」不提问就刷新 ⇒ 被 `current()` 拉回旧线程）。

    🔴🔴 **变异要两处改动，⛔ 不是「join 改 outerjoin」**（2026-10-05 当场跑过：
    只改 `join()` ⇒ 本用例**照绿**）。原因：`WHERE` 里的
    `TurnModel.tenant_id == self._tenant_id` 压在右侧表上，SQL 语义会把外连接
    拽回内连接（NULL 行上 `=` 求值为 NULL ⇒ 整行被刷掉）。
    真弄坏：**同时**把租户条件从 `WHERE` 挪进 `ON`（= 人做外连接时的自然写法）⇒ 变红。
    """
    s = _store("alice")
    with_turn = s.create()
    s.append_turn(with_turn, question="有轮次", answer="答")
    empty = s.create()  # 点了一次「新对话」但没提问
    s.create()          # 再点一次

    ids = [c["conversation_id"] for c in s.list_threads()]
    assert ids == [with_turn], "零轮次线程混进列表了"
    assert empty not in ids


def test_list_threads_is_scoped_to_the_current_user():
    """🔴 列表与其它读路径**同一条作用域纪律**（`_conv_query` 那一处定义）。

    变异：`list_threads` 去掉 `username` 条件 ⇒ 变红。
    """
    alice = _store("alice")
    cid = alice.create()
    alice.append_turn(cid, question="机密问句", answer="机密答案")

    assert _store("bob").list_threads() == []
    assert [c["conversation_id"] for c in _store("alice", "other-tenant").list_threads()] == []


def test_list_threads_breaks_same_second_ties_by_seq():
    """🔴 同秒并列时靠 `seq` 兜底 —— 只按 `updated_at` 排会**随机**（照抄 `current()` 的理由）。

    `updated_at` 是**秒级** `DateTime`：用例里两条线程必然落在同一秒，
    于是能稳定地复现「只按 `updated_at` 排 = 顺序不确定」这个前提。
    ⚠️ 这也是为什么本用例的预期是 `[second, first]`（`seq` 大的在前），
    **不是**"先建的在前" —— 后者是 `ORDER BY created_at ASC` 的语义，不是这里的。

    变异：排序只留 `updated_at`（去掉 `seq` / `id` 两个兜底键）⇒ 变红。
    """
    s = _store("alice")
    first = s.create()
    s.append_turn(first, question="早", answer="答")
    second = s.create()
    s.append_turn(second, question="晚", answer="答")

    assert [c["conversation_id"] for c in s.list_threads()] == [second, first]


def test_list_threads_counts_turns_by_sql_not_by_the_restore_cap():
    """🔴🔴 轮次数必须是 **SQL `COUNT`**，⛔ 不是 `len(self.turns(id))`。

    `turns()` 有 `limit=MAX_RESTORE_TURNS`（200）⇒ 数到 200 就停。
    而**"算少"正好把「轮次跳号」这个事实藏起来** —— 前端要靠这个数提示
    「更早的记录已按留存策略清理」。所以这里刻意造到 **201** 轮：
    前 200 条与第 201 条在 `len(turns())` 那条错实现下**完全一样**，只有 COUNT 能分开。

    变异：改成 `len(self.turns(c["conversation_id"]))` ⇒ 断言 201 处变红（得到 200）。
    """
    from octoever.agent.conversation_store import MAX_RESTORE_TURNS

    s = _store("alice")
    cid = s.create()
    for i in range(MAX_RESTORE_TURNS + 1):
        s.append_turn(cid, question=f"问{i}", answer=f"答{i}")

    (row,) = s.list_threads()
    assert row["turns"] == MAX_RESTORE_TURNS + 1, "轮次数被 MAX_RESTORE_TURNS 截断了"
    assert len(s.turns(cid)) == MAX_RESTORE_TURNS, "前提变了：turns() 不再截断"


def test_rename_does_not_bump_updated_at():
    """🔴 改名 **不碰 `updated_at`** ⇒ 那一行不当着用户的面跳到最上面。

    变异：`rename` 里加 `row.updated_at = datetime.now()` ⇒ 变红（第 2 条会跑到前面）。
    """
    s = _store("alice")
    older = s.create()
    s.append_turn(older, question="早", answer="答")
    newer = s.create()
    s.append_turn(newer, question="晚", answer="答")

    assert [c["conversation_id"] for c in s.list_threads()] == [newer, older]
    assert s.rename(older, "改了名") is True
    assert [c["conversation_id"] for c in s.list_threads()] == [newer, older], \
        "改名把那一行顶到最前面了 —— 用户会看到它在眼皮底下跳走"
    assert [c["title"] for c in s.list_threads()] == ["晚", "改了名"]


def test_rename_refuses_a_conversation_outside_the_scope():
    """🔴 越权改名必须**改不动**（不是「改了但被拦」）。

    变异：`rename` 只按 `id` 找行、不校验归属 ⇒ 变红。
    """
    alice = _store("alice")
    cid = alice.create()
    alice.append_turn(cid, question="原名", answer="答")

    assert _store("bob").rename(cid, "被别人改了") is False
    assert alice.list_threads()[0]["title"] == "原名"


def test_rename_survives_the_next_turn():
    """🔴🔴 改过的名字**下一轮提问不许被覆盖** —— 这是 §2.6 焊死「拒绝空串」的目的。

    `append_turn:202` 的写入条件是 `if not conv.title or conv.title == "新对话"`：
    改名一旦允许存空串，下一轮提问就会把它当"还没起过名"覆盖回 `question[:40]`，
    用户看到**「我改的名字自己变回去了」**，且不报错。

    变异：`rename` 里改成 `row.title = (title or "").strip()` 且不拦空串 ⇒
    端点层的 400 就成了唯一防线；本用例守的是**非空**那一半
    （`test_rename_rejects_blank_*` 守空的那一半）。
    """
    s = _store("alice")
    cid = s.create()
    s.append_turn(cid, question="帮我看看这个", answer="答")
    s.rename(cid, "案件同比口径确认")
    s.append_turn(cid, question="再算一次", answer="答")

    assert s.list_threads()[0]["title"] == "案件同比口径确认"


def test_delete_removes_the_thread_and_all_its_turns():
    """🔴 删线程**连同它的轮次**，且**在同一个事务里**（照 `retention.py:28-31`）。

    `conversation_id` 是普通列、**没有外键也没有 CASCADE**（`models/agent.py:18`）
    ⇒ ⛔ 别以为数据库会帮着删轮次。

    变异：`delete` 里去掉 `.delete()`（只删线程行）⇒ 变红；
    或把两句拆到两个事务、中间 `commit` ⇒ 中途失败会留下"点进去是空的"线程。
    """
    s = _store("alice")
    cid = s.create()
    for i in range(3):
        s.append_turn(cid, question=f"问{i}", answer=f"答{i}")

    assert s.delete(cid) == 3, "返回值就是审计要的轮次数"
    assert s.turns(cid) == []
    assert s.list_threads() == []
    # 🔴 线程行本身也没了（不是只清了轮次）
    assert s.owns(cid) is False


def test_delete_refuses_a_conversation_outside_the_scope():
    """🔴 越权删必须**删不掉**，且返回 `None`（端点据此翻 404，⛔ 不是 403）。

    变异：`delete` 的 `_conv_query` 换成裸 `session.query(ConvModel)` ⇒ 变红。
    """
    alice = _store("alice")
    cid = alice.create()
    alice.append_turn(cid, question="机密问句", answer="答")

    assert _store("bob").delete(cid) is None
    assert _store("alice", "other-tenant").delete(cid) is None
    assert alice.owns(cid) is True, "别人的删除请求把这条线程删掉了"
    assert len(alice.turns(cid)) == 1

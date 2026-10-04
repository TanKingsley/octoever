"""批 12 · 效果评估：**回放拒绝闸门** + **用量合计** + 回放器的口径。

🔴 本文件盯的是三件**静默失效**的事：

1. **`deny_approval` 真的拦得住 `needs_approval` 的工具** —— 不传它时那个人工确认
   闸门（K1′）在"不带 store"的路上**根本不存在**（`controllable=False`），
   于是回放会**真的执行** `crawl_run`（不可撤销、烧当日配额）。
2. **`_MSG_REPLAY_DENIED` 的前缀与 `DENY_MARK` 是同一件事** —— 漂了之后
   `denied_tools` 会**静默全空**，而空列表的语义是"没有工具需要人工确认"。
3. **`usage` 含零工具的答案轮**（`rounds` 不含）—— 这正是回放相对线上统计的
   优势（设计稿 §4.4 洞②），也是它**唯一**的存在理由。
"""

from __future__ import annotations

import pytest

from octoever.agent import evaluation as ev
from octoever.agent.loop import _MSG_REPLAY_DENIED, _accrue_usage

# ═══════════════════════════════════════════════════════════
# 1. 拒绝文案的前缀 = 机器判据（漂了就静默全空）
# ═══════════════════════════════════════════════════════════

def test_the_deny_mark_is_the_prefix_of_the_message():
    """🔴 这条用例是 `_assert_deny_mark_in_sync` 的**可读版本**。

    导入期那个检查会直接抛（所以本模块能 import 就说明它过了）；这条用例存在的
    意义是：**变异装置能打红它** —— 把 `DENY_MARK` 改一个字符，这里立刻红，
    而导入期那个检查在 pytest 里表现为**整个文件 collection error**
    （也算红，但看不出是哪一条断了）。
    """
    assert _MSG_REPLAY_DENIED.startswith(ev.DENY_MARK), (
        "拒绝文案的前缀与 DENY_MARK 漂了 —— `agent_eval_items.denied_tools` "
        "会静默全空，而空列表的语义是「没有工具需要人工确认」")


def test_parse_denied_tools_只认前缀不认失败(tmp_path):
    """`ok=False` 的**正常失败**（超时 / 工具报错 / 入参闸门）⛔ 不许混进来。"""
    trace = [
        {"tool": "crawl_run", "ok": False, "summary": ev.DENY_MARK + " 需要人工确认"},
        {"tool": "kb_search", "ok": False, "summary": "工具 kb_search 执行超时"},   # 不是拒绝
        {"tool": "crawl_run", "ok": False, "summary": ev.DENY_MARK + " 重复出现"},  # 去重
        {"tool": "sql_query", "ok": True, "summary": "查到 3 行"},
    ]
    assert ev.parse_denied_tools(trace) == ["crawl_run"], (
        "把「被回放判拒」与「调用失败」混成一张表了 —— 后者会让回放的失败率凭空变高")


def test_parse_denied_tools_空与坏形状都不抛():
    assert ev.parse_denied_tools(None) == []
    assert ev.parse_denied_tools([]) == []
    assert ev.parse_denied_tools(["不是 dict", None, 42]) == []


# ═══════════════════════════════════════════════════════════
# 2. 用量合计：口径与 rounds **不同**（含答案轮 / cached 三态 / 算不出就不加）
# ═══════════════════════════════════════════════════════════

def _fresh():
    return {"in": 0, "out": 0, "cached": None, "cost": 0.0, "cur": ""}


def test_accrue_counts_every_round_including_the_answer_round():
    t = _fresh()
    _accrue_usage(t, {"in": 100, "out": 10, "cached": 0, "cost": 0.5, "cur": "CNY"})
    _accrue_usage(t, {"in": 7, "out": 3, "cost": 0.25, "cur": "CNY"})   # 答案轮：cached 缺
    assert (t["in"], t["out"]) == (107, 13)
    assert t["cached"] == 0, (
        "答案轮没有 `cached` 键 ≠ 它命中 0 次 —— 按 0 加进来就把「没这个数」算成了「没命中」")
    assert t["cost"] == 0.75 and t["cur"] == "CNY"


def test_accrue_keeps_cached_unknown_when_no_round_ever_reported_it():
    """🔴 三态：整轮都没拿到 ⇒ 合计必须是 `None`，⛔ 不许 `or 0`。"""
    t = _fresh()
    _accrue_usage(t, {"in": 5, "out": 1, "cost": 0.1, "cur": "CNY"})
    assert t["cached"] is None, "把「不知道有没有命中缓存」画成了「一次都没命中」"


def test_accrue_skips_the_cost_of_rounds_that_could_not_be_priced():
    """算不出金额的轮（未启用模型 / 包月 / 匹配不到唯一模型）**不给 `cost` 键**。

    🔴 那**不等于 0 元** ⇒ 合计必须**少算**而不是**补零**，且 `cur` 保持空串
    （"一分钱都没算出来过"），⛔ 别让它被一个后来的币种"修好"。
    """
    t = _fresh()
    _accrue_usage(t, {"in": 5, "out": 1})              # 算不出钱
    assert t["cost"] == 0.0 and t["cur"] == "", (
        "算不出金额的轮被当成了 0 元 —— 那会把「不知道」画成「免费」")
    assert t["in"] == 5, "用量还是要算的：算不出钱 ≠ 不知道用了多少 token"


def test_accrue_keeps_the_first_currency():
    t = _fresh()
    _accrue_usage(t, {"cost": 0.1, "cur": "CNY"})
    _accrue_usage(t, {"cost": 0.2, "cur": "USD"})
    assert t["cur"] == "CNY" and t["cost"] == pytest.approx(0.3), (
        "币种被后一轮覆盖了 —— 合计的币种会取决于哪一轮最后跑完")


def test_accrue_does_not_write_cost_when_nothing_could_be_priced():
    t = _fresh()
    _accrue_usage(t, {"in": 1})
    _accrue_usage(t, {"in": 2})
    assert t["cur"] == "", "一次都没算出来过，`cur` 就该是空串"


# ═══════════════════════════════════════════════════════════
# 3. 回放执行器的形状契约
# ═══════════════════════════════════════════════════════════

def test_build_ctx_reads_the_snapshot_not_the_live_settings():
    """🔴 两组对比必须跑在**同一份**脱敏口径上（设计稿 §4.3）。

    读"此刻"的设置 = 给历史回放**编造**归因 —— 与 `agent_turns.scenario_ids`
    那条是同一族错误。
    """
    ctx = ev.build_ctx({"ctx": {"enable_masking": True, "max_rows": 500,
                                "as_of": "2026-01-01"}},
                       tenant_id="t1", username="u1", role="admin")
    assert (ctx.tenant_id, ctx.username, ctx.role) == ("t1", "u1", "admin")
    assert ctx.enable_masking is True and ctx.max_rows == 500 and ctx.as_of == "2026-01-01"


def test_build_ctx_tolerates_a_missing_or_malformed_block():
    """⛔ 缺 `ctx` 块不是崩溃 —— 但要按**最保守**的一档起（不脱敏 / 不限行）。"""
    for snap in ({}, {"ctx": None}, {"ctx": "不是 dict"}, {"ctx": []}):
        ctx = ev.build_ctx(snap, tenant_id="t1", username="u", role="viewer")
        assert ctx.enable_masking is False and ctx.max_rows is None


def test_max_cases_matches_the_design_doc():
    """`MAX_CASES` 是**算出来的**（20 条 × 2 组 × 16.4s），⛔ 不是随手写的数。"""
    assert ev.MAX_CASES == 20
    assert ev.MAX_REPEAT == 1, "v1 拍的是 R=1（列照留，见 AgentEvalRun.repeat）"


def test_replay_statuses_are_not_the_task_states():
    """⛔ 回放四态与 `agent_tasks` 六态**不是一套**：回放没有暂停/恢复/挂起。"""
    assert {ev.STATUS_RUNNING, ev.STATUS_DONE, ev.STATUS_CANCELLED, ev.STATUS_FAILED} == {
        "running", "done", "cancelled", "failed"}
    from octoever.agent import task_store
    six = {getattr(task_store, n) for n in dir(task_store) if n.startswith("STATUS_")}
    assert "waiting_human" in six and "waiting_human" not in {
        ev.STATUS_RUNNING, ev.STATUS_DONE, ev.STATUS_CANCELLED, ev.STATUS_FAILED}


def test_needs_approval_tools_exist_in_the_registry():
    """🔴 **这条用例是"上面那套闸门有没有用武之地"的前提**。

    如果全仓**一个** `needs_approval=True` 的工具都没有，那 `deny_approval` 的
    全部用例都会因为"没有可拒的东西"而**恒绿** —— 而它拦的东西（回放真的执行
    高危工具）照样可能回来。⛔ 别删这条。
    """
    from octoever.agent.tools import build_tools

    specs = build_tools("t-none", None)
    flagged = [s.name for s in specs if getattr(s, "needs_approval", False)]
    assert flagged, (
        "全仓没有 needs_approval 的工具 —— 那 `deny_approval` 的用例全是空用例，"
        "而回放真去执行高危工具这件事没有任何东西拦着")

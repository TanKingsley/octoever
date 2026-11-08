"""结果集运算（`dataset_join` / `dataset_filter` / `dataset_aggregate`）。

设计稿：`docs/agent-compute-sandbox-design.md` §3（阶段 1，零沙箱）。

本文件守四件事：

1. **没有代码执行面** —— `op` / `fn` 都是白名单，⛔ 不收 SQL、⛔ 不收表达式；
   未知比较符必须被**显式拒绝**（而不是落进数值分支当 `<=` 用）。
2. **空表 ≠ 缺数据** —— 0 行是合法结果，必须如实说「0 行」，并照常登记新编号。
3. **登记簿语义不另造** —— 沿用 `_register_result` 的「10 条上限、满了丢最旧、
   编号不回收」；引用已让位的编号得到可读错误。
4. **装配闸门** —— 三个都是 `readonly=True`（否则 `space_toggleable` 会静默丢弃，
   页面上没有任何红灯）。
"""

from __future__ import annotations

import re

from octoever.agent.registry import ToolCtx
from octoever.agent.tools import (
    DATASET_AGGREGATE,
    DATASET_FILTER,
    DATASET_JOIN,
    MAX_REGISTERED_RESULTS,
    MAX_RESULT_ROWS,
    TOOL_REGISTRY,
    _dataset_aggregate,
    _dataset_filter,
    _dataset_join,
    space_toggleable,
)


def _ctx(*entries) -> ToolCtx:
    ctx = ToolCtx(tenant_id="t_ds", username="alice")
    ctx.query_results.extend(entries)
    return ctx


def _entry(qid: str, columns, rows, source: str = "sql") -> dict:
    return {
        "qid": qid, "source": source, "question": "", "metric": "",
        "columns": list(columns), "rows": [list(r) for r in rows], "sql": "",
        "row_count": len(rows), "truncated": False,
        "rls_applied": False, "masked_columns": [],
    }


def _qid_of(text: str) -> str:
    m = re.search(r"结果编号 \*\*(q\d+)\*\*", text)
    assert m, f"结果里没有结果编号：{text}"
    return m.group(1)


#: 两份互相关联的结果：`q1` 案件（一对多）→ `q2` 资金。
_Q1 = _entry("q1", ["id", "案件编号", "金额"],
             [[1, "A10", 100], [2, "A20", 200]])
_Q2 = _entry("q2", ["案件编号", "资金"],
             [["A10", 50], ["A10", 60], ["A99", 70]])


# ═══════════════════════════════════════════════════════════
# 0. 装配闸门
# ═══════════════════════════════════════════════════════════

def test_three_tools_are_readonly_and_toggleable():
    """🔴 `readonly=True` 是硬要求：否则 `build_tools` 静默丢弃、界面无红灯。

    变异：把任一 `readonly=True` 改成 `False`（且不给两把写钥匙）⇒ 本用例红。
    """
    for spec in (DATASET_JOIN, DATASET_FILTER, DATASET_AGGREGATE):
        assert spec.readonly is True, f"{spec.name} 必须只读"
        assert space_toggleable(spec) is True, f"{spec.name} 会被装配闸门静默丢弃"
        assert TOOL_REGISTRY[spec.name] is spec


# ═══════════════════════════════════════════════════════════
# 1. dataset_join
# ═══════════════════════════════════════════════════════════

async def test_join_inner_supports_one_to_many():
    ctx = _ctx(_Q1, _Q2)
    out = await _dataset_join(
        {"left": "q1", "right": "q2", "on": ["案件编号"]}, ctx)

    assert "dataset_join（inner）" in out
    assert "列：案件编号, id, 金额, 资金" in out
    assert "A10 | 1 | 100 | 50" in out
    assert "A10 | 1 | 100 | 60" in out
    assert "A20" not in out, "inner join 不应保留未匹配行"
    assert "2 行" in out

    reg = ctx.query_results[-1]
    assert reg["source"] == "dataset" and reg["columns"] == ["案件编号", "id", "金额", "资金"]


async def test_join_left_keeps_unmatched_rows_with_empty_right():
    ctx = _ctx(_Q1, _Q2)
    out = await _dataset_join(
        {"left": "q1", "right": "q2", "on": ["案件编号"], "how": "left"}, ctx)

    assert "dataset_join（left）" in out
    assert "左边 2 行，其中 1 行匹配上" in out
    assert "A20 | 2 | 200 | " in out
    reg = ctx.query_results[-1]
    # 未匹配行右侧列为 None（不是 0、不是空串）
    assert reg["rows"][-1][-1] is None


async def test_join_missing_qid_is_a_readable_error_not_an_exception():
    ctx = _ctx(_Q1)
    out = await _dataset_join({"left": "q1", "right": "q9", "on": ["案件编号"]}, ctx)

    assert out.startswith("错误：")
    assert "q9" in out
    assert len(ctx.query_results) == 1, "失败不得登记新结果"


async def test_join_missing_column_lists_available_columns():
    ctx = _ctx(_Q1, _Q2)
    out = await _dataset_join({"left": "q1", "right": "q2", "on": ["案号"]}, ctx)

    assert "错误：" in out and "案号" in out
    assert "id, 案件编号, 金额" in out, "错误里要给出可用的列名"


async def test_join_rejects_unknown_how():
    ctx = _ctx(_Q1, _Q2)
    out = await _dataset_join(
        {"left": "q1", "right": "q2", "on": ["案件编号"], "how": "outer"}, ctx)
    assert out.startswith("错误：") and "inner" in out and "left" in out


async def test_join_no_matching_keys_says_why():
    ctx = _ctx(_Q1, _entry("q3", ["案件编号", "x"], [["B10", 1]]))
    out = await _dataset_join({"left": "q1", "right": "q3", "on": ["案件编号"]}, ctx)
    assert "没有一行的关联列能对上" in out


# ═══════════════════════════════════════════════════════════
# 2. dataset_filter
# ═══════════════════════════════════════════════════════════

async def test_filter_every_whitelisted_op():
    ctx = _ctx(_Q1)
    cases = [
        ({"col": "金额", "op": "=", "value": 100}, 1),
        ({"col": "金额", "op": "!=", "value": 100}, 1),
        ({"col": "金额", "op": ">", "value": 100}, 1),
        ({"col": "金额", "op": ">=", "value": 100}, 2),
        ({"col": "金额", "op": "<", "value": 200}, 1),
        ({"col": "金额", "op": "<=", "value": 100}, 1),
        ({"col": "案件编号", "op": "in", "value": ["A10", "B99"]}, 1),
        ({"col": "案件编号", "op": "contains", "value": "A2"}, 1),
    ]
    for cond, expect in cases:
        ctx = _ctx(_Q1)
        out = await _dataset_filter({"source": "q1", "where": [cond]}, ctx)
        assert f"dataset_filter · {expect} 行" in out, (cond, out)


async def test_filter_conditions_are_anded():
    ctx = _ctx(_Q1)
    out = await _dataset_filter({"source": "q1", "where": [
        {"col": "金额", "op": ">=", "value": 100},
        {"col": "案件编号", "op": "contains", "value": "A1"},
    ]}, ctx)
    assert "dataset_filter · 1 行" in out
    assert "A10" in out and "A20" not in out


async def test_filter_rejects_unknown_op():
    """🔴 白名单之外必须**显式拒绝**，⛔ 不能落进数值分支。

    变异：`if op not in _DATASET_OPS:` 改成 `if False:` ⇒ `"eval"` 会按 `<=`
    求值并**静默成功** ⇒ 本用例红。
    """
    ctx = _ctx(_Q1)
    out = await _dataset_filter(
        {"source": "q1", "where": [{"col": "金额", "op": "eval", "value": 1}]}, ctx)

    assert out.startswith("错误：")
    assert "eval" in out and "不支持比较符" in out
    assert len(ctx.query_results) == 1, "拒绝时不得登记任何结果"


async def test_filter_skips_rows_that_are_not_numeric_and_says_so():
    ctx = _ctx(_entry("q5", ["名称", "值"], [["甲", "n/a"], ["乙", 5]]))
    out = await _dataset_filter(
        {"source": "q5", "where": [{"col": "值", "op": ">", "value": 1}]}, ctx)

    assert "1 行的该列不是数字" in out
    assert "dataset_filter · 1 行" in out
    assert "乙" in out


async def test_filter_missing_column_lists_available_columns():
    ctx = _ctx(_Q1)
    out = await _dataset_filter(
        {"source": "q1", "where": [{"col": "不存在", "op": "=", "value": 1}]}, ctx)
    assert "不存在" in out and "id, 案件编号, 金额" in out


async def test_filter_empty_where_is_rejected():
    ctx = _ctx(_Q1)
    out = await _dataset_filter({"source": "q1", "where": []}, ctx)
    assert out.startswith("错误：") and "where 不能为空" in out


# ═══════════════════════════════════════════════════════════
# 3. dataset_aggregate
# ═══════════════════════════════════════════════════════════

async def test_aggregate_group_by_sum_avg_count():
    ctx = _ctx(_entry("q3", ["地区", "金额"],
                      [["杭州", 100], ["杭州", 300], ["宁波", 200]]))
    out = await _dataset_aggregate({"source": "q3", "group_by": ["地区"], "aggs": [
        {"col": "金额", "fn": "sum"},
        {"col": "金额", "fn": "avg"},
        {"col": "*", "fn": "count"},
    ]}, ctx)

    assert "列：地区, sum_金额, avg_金额, count_rows" in out
    assert "杭州 | 400 | 200 | 2" in out
    assert "宁波 | 200 | 200 | 1" in out


async def test_aggregate_without_group_by_is_one_row():
    ctx = _ctx(_entry("q3", ["金额"], [[100], [300]]))
    out = await _dataset_aggregate(
        {"source": "q3", "aggs": [{"col": "金额", "fn": "sum"}]}, ctx)
    assert "未分组" in out and "sum_金额" in out and "400" in out


async def test_aggregate_min_max_fall_back_to_text_for_dates():
    ctx = _ctx(_entry("q4", ["日期"], [["2026-03-01"], ["2026-01-05"]]))
    out = await _dataset_aggregate({"source": "q4", "aggs": [
        {"col": "日期", "fn": "min"}, {"col": "日期", "fn": "max"}]}, ctx)
    assert "2026-01-05" in out and "2026-03-01" in out


async def test_aggregate_rejects_unknown_fn_and_column():
    ctx = _ctx(_Q1)
    out = await _dataset_aggregate(
        {"source": "q1", "aggs": [{"col": "金额", "fn": "median"}]}, ctx)
    assert out.startswith("错误：") and "median" in out

    out = await _dataset_aggregate(
        {"source": "q1", "aggs": [{"col": "不存在", "fn": "sum"}]}, ctx)
    assert "不存在" in out and "id, 案件编号, 金额" in out


# ═══════════════════════════════════════════════════════════
# 4. 空表 ≠ 缺数据
# ═══════════════════════════════════════════════════════════

async def test_zero_rows_is_a_real_result_not_missing_data():
    """🔴 0 行必须如实说「0 行」，并**照常登记**新编号。

    变异：`_dataset_entry` 里把 `return e` 改成 `return e if e.get("rows") else None`
    ⇒ 空表被回一句「没有结果编号」 ⇒ 模型会把"确实没数据"当"编号写错了"，
    然后烧轮次去重试 ⇒ 本用例红。
    """
    empty = _entry("q7", ["金额"], [])
    ctx = _ctx(empty)

    out = await _dataset_filter(
        {"source": "q7", "where": [{"col": "金额", "op": ">", "value": 1}]}, ctx)
    assert "dataset_filter · 0 行" in out
    assert "真实结果，不是缺数据" in out
    assert "没有结果编号" not in out
    assert len(ctx.query_results) == 2, "0 行也是合法结果，要登记"

    out = await _dataset_aggregate(
        {"source": "q7", "aggs": [{"col": "金额", "fn": "sum"}]}, ctx)
    assert "dataset_aggregate · 0 行" in out

    out = await _dataset_join(
        {"left": "q7", "right": "q7", "on": ["金额"]}, ctx)
    assert "dataset_join（inner） · 0 行" in out


# ═══════════════════════════════════════════════════════════
# 5. 登记簿语义（10 条 · 丢最旧 · 编号不回收）
# ═══════════════════════════════════════════════════════════

async def test_registry_full_drops_oldest_and_refuses_stale_qid():
    """派生结果共用同一个 10 条登记簿，满了丢最旧（既有语义，⛔ 不另造）。

    变异：`if len(reg) >= MAX_REGISTERED_RESULTS:` 改成 `if False:` ⇒ 第 11 条
    追加进来、`q1` 仍在 ⇒ 本用例红。
    """
    ctx = _ctx(*[_entry(f"q{i}", ["金额"], [[i]]) for i in range(1, 11)])
    assert len(ctx.query_results) == MAX_REGISTERED_RESULTS

    out = await _dataset_filter(
        {"source": "q10", "where": [{"col": "金额", "op": ">=", "value": 0}]}, ctx)
    qid = _qid_of(out)
    assert qid == "q11", "编号必须是「已用最大值 + 1」，⛔ 不能回收 q1"
    assert len(ctx.query_results) == MAX_REGISTERED_RESULTS
    assert [e["qid"] for e in ctx.query_results][:2] == ["q2", "q3"], "应丢掉最旧的 q1"

    out = await _dataset_filter(
        {"source": "q1", "where": [{"col": "金额", "op": "=", "value": 1}]}, ctx)
    assert out.startswith("错误：") and "q1" in out


async def test_derived_result_is_chainable_and_capped_at_200_rows():
    ctx = _ctx(_entry("q1", ["金额"], [[i] for i in range(300)]))
    out = await _dataset_filter(
        {"source": "q1", "where": [{"col": "金额", "op": ">=", "value": 0}]}, ctx)
    qid = _qid_of(out)
    reg = ctx.query_results[-1]
    assert reg["qid"] == qid and reg["source"] == "dataset"
    assert len(reg["rows"]) == MAX_RESULT_ROWS
    assert reg["truncated"] is True
    assert reg["row_count"] == 300, "真实行数要如实记"

    out = await _dataset_aggregate(
        {"source": qid, "aggs": [{"col": "*", "fn": "count"}]}, ctx)
    assert "count_rows" in out and "200" in out, "派生结果必须能继续作为输入"


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
MUTATIONS = [
    ("DS-1 去掉比较符白名单（未知 op 落进数值分支）", "src/octoever/agent/tools.py",
     '            if op not in _DATASET_OPS:\n',
     '            if False:\n',
     "tests/test_agent_datasets.py::test_filter_rejects_unknown_op"),

    ("DS-2 去掉登记簿 10 条上限", "src/octoever/agent/tools.py",
     "    if len(reg) >= MAX_REGISTERED_RESULTS:\n"
     '        del reg[0]  # 丢最老的：报告引用的是"刚才这些"，太久远的先让位\n',
     "    if False:\n"
     "        del reg[0]\n",
     "tests/test_agent_datasets.py::test_registry_full_drops_oldest_and_refuses_stale_qid"),

    ("DS-3 空表当缺数据（0 行 ≠ 编号写错）", "src/octoever/agent/tools.py",
     '        if str(e.get("qid") or "") == q:\n'
     "            return e\n",
     '        if str(e.get("qid") or "") == q:\n'
     '            return e if e.get("rows") else None\n',
     "tests/test_agent_datasets.py::test_zero_rows_is_a_real_result_not_missing_data"),
]

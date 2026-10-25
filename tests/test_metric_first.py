"""A2 指标优先 —— 命中单个指标且只要它的聚合时，SQL 由口径决定（不调用模型）。

两条断言线：

1. **判定**（`plan_metric_query`）：七类"不该走"的形状必须**都回落**，
   且每类都带回**具体原因**（⛔ 不许统一成"没命中"——那会让"为什么没用上指标"
   在评估报告里永远查不出来）。
2. **接线**（真跑一遍 `run_pipeline`）：命中时 `metric_first=True`、SQL 逐字等于
   执行器口径、且结果里带 `metric_hit`。只有判定没有接线 = 判据写了装置没接上。
"""

from __future__ import annotations

import asyncio

import pytest

from octoever.db.connector import TableInfo
from octoever.semantic.metric_first import plan_metric_query
from octoever.semantic.store import Metric

# 复用 `test_pipeline_record_flag` 的打桩环境（真 sqlite + 假引擎）：
# pytest 按**本模块命名空间里的名字**收集 fixture，import 进来即可用。
from tests.test_pipeline_record_flag import env  # noqa: F401


def _orders() -> list[TableInfo]:
    return [TableInfo("orders", [{"name": "amount"}, {"name": "status"}], [])]


def _metric(**kw) -> Metric:
    base = dict(id="m_orders", name="成交额", expr="amount", default_table="orders")
    base.update(kw)
    return Metric(**base)


# ═══════════════════════════════════════════════════════════
# 1. 不该走的形状 —— 每一个都必须回落，并给出原因
# ═══════════════════════════════════════════════════════════

def test_no_metric_matched_does_not_fire():
    plan = plan_metric_query("今天天气怎么样", [], _orders())
    assert not plan.used
    assert "未命中" in plan.reason


def test_multiple_metrics_do_not_pick_for_the_model():
    plan = plan_metric_query("成交额多少", [_metric(), _metric(id="m2", name="退款额")], _orders())
    assert not plan.used
    # 🔴 替模型选一个 = 静默算成另一个口径。宁可回落三路候选。
    assert "不替模型选" in plan.reason


def test_time_expression_without_declared_column_falls_back():
    """带时间但**没声明时间列** ⇒ 回落。猜一个「看起来像日期」的列 = 静默算错。"""
    plan = plan_metric_query("上个月成交额是多少", [_metric()], _orders(),
                             has_time=True, time_range=("2026-09-01", "2026-09-30"))
    assert not plan.used
    assert "未声明时间列" in plan.reason


def test_time_expression_without_parsed_range_falls_back():
    """声明了时间列，但区间解析不出（同比/上半年/模糊说法）⇒ 回落，⛔ 不猜区间。"""
    plan = plan_metric_query("上半年成交额", [_metric(time_column="created_at")],
                             _orders(), has_time=True, time_range=None)
    assert not plan.used
    assert "解析不出确定区间" in plan.reason



@pytest.mark.parametrize("question,why", [
    ("按渠道统计成交额", "可分组列"),      # 有分组意图，但没有声明过可分组列
    ("各渠道成交额", "可分组列"),
    ("成交额排名", "表达不了"),            # 排序：执行器没有 ORDER BY
    ("成交额占比", "表达不了"),            # 占比要二次计算
])
def test_dimension_intent_falls_back(question, why):
    plan = plan_metric_query(question, [_metric()], _orders())
    assert not plan.used
    assert why in plan.reason


def test_rank_expression_falls_back():
    plan = plan_metric_query("成交额前 5", [_metric()], _orders())
    assert not plan.used
    assert "前 5" in plan.reason


def test_missing_default_table_falls_back_with_reason():
    plan = plan_metric_query("成交额是多少", [_metric(default_table="")], _orders())
    assert not plan.used
    assert "默认表" in plan.reason


def test_unknown_identifier_falls_back_with_reason():
    """口径表达式引用了表外的列 ⇒ 执行器的白名单会 400，这里必须**原样带回来**。"""
    plan = plan_metric_query("成交额是多少", [_metric(expr="missing_col")], _orders())
    assert not plan.used
    assert "missing_col" in plan.reason


# ═══════════════════════════════════════════════════════════
# 2. 能走的形状 —— SQL 必须**逐字**等于执行器口径
# ═══════════════════════════════════════════════════════════

def test_pure_aggregate_uses_canonical_sql():
    plan = plan_metric_query("成交额是多少", [_metric()], _orders())
    assert plan.used
    # 🔴 逐字：形状由 `build_metric_sql` 决定，本模块不自拼 SELECT。
    # 同一问题问三次都是这一条 —— 这正是 A2 的否决判据。
    assert plan.sql == "SELECT amount AS metric_value FROM orders LIMIT 1000"
    assert plan.metric_id == "m_orders" and plan.metric_name == "成交额"
    assert "成交额" in plan.reason


def test_default_filter_is_kept():
    plan = plan_metric_query("成交额是多少", [_metric(default_filter="status = 'paid'")], _orders())
    assert plan.used
    assert "WHERE (status = 'paid')" in plan.sql


def test_limit_is_forwarded():
    plan = plan_metric_query("成交额是多少", [_metric()], _orders(), limit=5)
    assert plan.sql.endswith("LIMIT 5")


# ═══════════════════════════════════════════════════════════
# 2b. A3：声明了时间列/可分组列之后，这两类问法才**能**走口径
#     （🔴 列名逐字匹配：中文列名是常态，英文列名问句里不会出现 ⇒ 回落）
# ═══════════════════════════════════════════════════════════

def _acc() -> list[TableInfo]:
    return [TableInfo("accidents",
                      [{"name": "发生时间"}, {"name": "辖区"}, {"name": "起数"}], [])]


def _acc_metric(**kw) -> Metric:
    base = dict(id="m_acc", name="事故起数", expr="起数", default_table="accidents",
                time_column="发生时间", group_columns=["辖区", "事故形态"])
    base.update(kw)
    return Metric(**base)


def test_declared_time_column_produces_between():
    plan = plan_metric_query("上个月事故起数", [_acc_metric()], _acc(),
                             has_time=True, time_range=("2026-09-01", "2026-09-30"))
    assert plan.used
    assert plan.sql == (
        "SELECT 起数 AS metric_value FROM accidents "
        "WHERE 发生时间 BETWEEN '2026-09-01' AND '2026-09-30' LIMIT 1000")
    assert plan.time_range == ("2026-09-01", "2026-09-30")


def test_declared_group_column_produces_group_by():
    plan = plan_metric_query("各辖区事故起数", [_acc_metric()], _acc())
    assert plan.used
    assert plan.sql == (
        "SELECT 辖区, 起数 AS metric_value FROM accidents GROUP BY 辖区 LIMIT 1000")
    assert plan.dimensions == ("辖区",)


def test_time_and_group_together():
    plan = plan_metric_query("上个月各辖区事故起数", [_acc_metric()], _acc(),
                             has_time=True, time_range=("2026-09-01", "2026-09-30"))
    assert plan.used
    assert plan.sql == (
        "SELECT 辖区, 起数 AS metric_value FROM accidents "
        "WHERE 发生时间 BETWEEN '2026-09-01' AND '2026-09-30' "
        "GROUP BY 辖区 LIMIT 1000")


def test_group_intent_without_a_declared_column_falls_back():
    """「各路段」：路段没声明过 ⇒ ⛔ 不猜它对应哪一列。"""
    plan = plan_metric_query("各路段事故起数", [_acc_metric()], _acc())
    assert not plan.used
    assert "可分组列" in plan.reason


def test_incidental_column_name_does_not_trigger_grouping():
    """列名出现在问句里但没有分组意图 ⇒ 回落。

    🔴 这条防的是「城区事故起数」：城区是**取值**，同名列真存在时模糊匹配会
    把它当成分组条件，结果把一次过滤算成一次分组。
    """
    plan = plan_metric_query("辖区事故起数", [_acc_metric()], _acc())
    assert not plan.used
    assert "分组意图" in plan.reason


def test_hidden_column_is_stopped_by_the_cropped_tables():
    """列级权限裁掉的列 ⇒ 执行器白名单里没有它 ⇒ 回落（不需要本模块自己判 ACL）。"""
    cropped = [TableInfo("accidents", [{"name": "发生时间"}, {"name": "起数"}], [])]
    plan = plan_metric_query("各辖区事故起数", [_acc_metric()], cropped)
    assert not plan.used
    assert "辖区" in plan.reason


def test_from_dict_keeps_group_columns_a_list():
    """🔴 缺键必须是 `[]`，⛔ 不能是 `""` —— 空串会被逐个字符遍历成维度名。"""
    m = Metric.from_dict({"id": "m1", "name": "事故起数"})
    assert m.group_columns == []
    assert m.time_column == ""
    m2 = Metric.from_dict({"id": "m2", "name": "x", "group_columns": ["辖区"]})
    assert m2.group_columns == ["辖区"]


# ═══════════════════════════════════════════════════════════
# 3. 接线（真跑 run_pipeline）
# ═══════════════════════════════════════════════════════════

def _patch_resolver(monkeypatch, metrics):
    """让 Step 0 的语义解析命中给定指标（其余字段保持空）。"""
    import octoever.semantic.resolver as R

    class _FakeResolver:
        def __init__(self, *_a, **_k):
            pass

        def resolve(self, _question):
            return R.ResolveResult(matched_metrics=list(metrics))

    monkeypatch.setattr(R, "SemanticResolver", _FakeResolver)


def test_pipeline_skips_the_model_when_a_metric_is_hit(env, monkeypatch):
    """命中指标 ⇒ `metric_first=True`，SQL 就是口径那一条，且模型一次没被调用。"""
    _patch_resolver(monkeypatch, [Metric(id="m_users", name="用户数", expr="id",
                                         default_table="users")])
    out = asyncio.run(env.run(True, question="用户数是多少"))
    assert out["metric_first"] is True
    assert out["metric_hit"] == ["用户数"]
    assert out["sql"].strip() == "SELECT id AS metric_value FROM users LIMIT 1000"
    # 模型没参与 ⇒ 结果里不该有模型生成痕迹
    assert out["metric_first_reason"].startswith("按口径直接生成")


def test_pipeline_falls_back_to_free_sql_when_the_question_needs_dimensions(env, monkeypatch):
    """同一指标，但问法要分组 ⇒ 必须回落三路候选（对照组：否则"永远走指标"也能全绿）。"""
    _patch_resolver(monkeypatch, [Metric(id="m_users", name="用户数", expr="id",
                                         default_table="users")])
    out = asyncio.run(env.run(True, question="按名称分组统计用户数"))
    assert out["metric_first"] is False
    assert out["metric_hit"] == ["用户数"]  # 命中 ≠ 采用，两个数分开报
    assert "可分组列" in out["metric_first_reason"]


def test_pipeline_wires_the_structured_time_range(env, monkeypatch):
    """接线：Step 4.6 必须真的调 `parse_range` 并把**区间**送到判定函数里。

    🔴 只断言"回落原因"是测不出来的：指标没声明时间列时，「没解析出区间」
    与「解析出了但没声明列」两条路径的结论都是回落、原因也相同 —— 断掉
    `_time_range` 这条线**照样全绿**。所以这里用 spy 直接看传参。
    """
    import octoever.semantic.metric_first as MF

    _patch_resolver(monkeypatch, [Metric(id="m_users", name="用户数", expr="id",
                                         default_table="users")])
    monkeypatch.setattr("octoever.utils.time_resolver.parse_range",
                        lambda _q, today=None: ("2026-09-01", "2026-09-30"))
    seen: dict = {}
    real = MF.plan_metric_query

    def _spy(question, metrics, tables, **kw):
        seen["time_range"] = kw.get("time_range")
        return real(question, metrics, tables, **kw)

    monkeypatch.setattr(MF, "plan_metric_query", _spy)
    out = asyncio.run(env.run(True, question="上个月用户数是多少"))
    assert seen.get("time_range") == ("2026-09-01", "2026-09-30")
    assert out["metric_first"] is False
    assert "未声明时间列" in out["metric_first_reason"]


# ═══════════════════════════════════════════════════════════
# 变异装置（每条都必须实测红后逐字节还原）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("A2-1 去掉时间表达闸门", "src/octoever/semantic/metric_first.py",
     "    if has_time:\n", "    if False:\n",
     "tests/test_metric_first.py::test_time_expression_without_declared_column_falls_back"),

    ("A2-2 去掉「只有分组意图但没命中声明列」闸门",
     "src/octoever/semantic/metric_first.py",
     "    if group_hit and not dims:\n", "    if False:\n",
     "tests/test_metric_first.py::test_group_intent_without_a_declared_column_falls_back"),

    ("A2-3 接线断开（指标优先永远不生效）", "src/octoever/api/pipeline.py",
     "        if metric_first_sql:\n", "        if False and metric_first_sql:\n",
     "tests/test_metric_first.py::test_pipeline_skips_the_model_when_a_metric_is_hit"),

    ("A3-1 时间区间没传给执行器", "src/octoever/semantic/metric_first.py",
     "                time_range=(TimeRange(field=time_col, start=tr[0], end=tr[1])\n"
     "                            if tr else None),\n", "                time_range=None,\n",
     "tests/test_metric_first.py::test_declared_time_column_produces_between"),

    ("A3-2 分组列没传给执行器", "src/octoever/semantic/metric_first.py",
     "                dimensions=dims,\n", "                dimensions=[],\n",
     "tests/test_metric_first.py::test_declared_group_column_produces_group_by"),

    ("A3-3 管线没调结构化时间解析", "src/octoever/api/pipeline.py",
     "    _time_range = parse_time_range(effective_question) if _has_time else None\n",
     "    _time_range = None\n",
     "tests/test_metric_first.py::test_pipeline_wires_the_structured_time_range"),

    ("A3-4 from_dict 漏掉列表字段（缺键变空串，逐字符遍历）",
     "src/octoever/semantic/store.py",
     'else ([] if k in ("visible_roles", "group_columns") else ""))',
     'else ([] if k in ("visible_roles",) else ""))',
     "tests/test_metric_first.py::test_from_dict_keeps_group_columns_a_list"),
]

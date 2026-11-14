"""本体上下文（OntologyContext）——「一次计算，两份输出」的接缝。

本文件钉住三条：

1. 🔴 **文本由结构化对象渲染**：`prompt_snippet == render_prompt(context)`，
   ⛔ 不许两处各算一遍（否则程序逻辑与模型看到的会静默漂移）。
2. 🔴 **空对象 ⇒ 空文本**：没有命中时提示词逐字节不变（前缀缓存纪律）。
3. 🔴 **结构化对象可以给程序/日志用**，但只能含 id/名字/连接关系——
   ⛔ 不含 `definition` / `expr` / `sql_fragment`（这对象会进日志与运营屏，无列级扫描）。
"""
from __future__ import annotations

import json

import pytest

from octoever.semantic import store as S
from octoever.semantic.ontology import OntologyContext, render_prompt
from octoever.semantic.resolver import ResolveResult, SemanticResolver


@pytest.fixture
def store(monkeypatch):
    st = S.get_semantic_store("default")
    st.terms, st.metrics, st.relations, st.exclusions = [], [], [], []
    st.term_folders, st.metric_folders = [], []
    st._loaded = True
    # resolve() 会写 data/ 下的命中统计；单测不碰文件系统。
    monkeypatch.setattr(SemanticResolver, "_record_hits", lambda self, result: None)
    yield st
    st.terms, st.metrics, st.relations, st.exclusions = [], [], [], []


def _resolver(store):
    return SemanticResolver(store=store, tenant_id="default", role="admin")


def test_empty_context_renders_empty():
    assert render_prompt(OntologyContext()) == ""


def test_resolve_prompt_equals_render_of_returned_context(store):
    """文本必须是本次返回对象的渲染结果，不是另一条计算路径。"""
    store.add_term("流入", definition="资金流入")
    store.add_metric("总流入", expr="SUM(t_in.amount)", default_table="t_in")

    r = _resolver(store).resolve("帮我看看流入和总流入")

    assert r.context is not None
    assert r.context.terms == r.matched_terms
    assert r.context.metrics == r.matched_metrics
    assert r.prompt_snippet == render_prompt(r.context)
    assert "资金流入" in r.prompt_snippet


def test_context_carries_hierarchy_and_conflicts(store):
    parent = store.add_term("资金流向", definition="资金流动的大类")
    child = store.add_term("流入", definition="资金流入", parent_id=parent.id)
    other = store.add_term("流出", definition="资金流出")
    store.add_exclusion(child.id, other.id, reason="口径不同")

    r = _resolver(store).resolve("流入和流出分别多少")

    assert r.context.hierarchy.get(child.id), "父链没进结构化对象"
    assert "上级：**资金流向**" in r.prompt_snippet
    assert r.context.conflicts == r.conflicts
    assert r.context.conflicts, "互斥对没进结构化对象"
    assert "互斥约束" in r.prompt_snippet


def test_context_to_dict_has_no_sensitive_text(store):
    store.add_term("流入", definition="资金流入", sql_fragment="SELECT amount FROM t_in")
    store.add_metric("总流入", expr="SUM(t_in.amount)", default_table="t_in")

    r = _resolver(store).resolve("流入和总流入")
    d = r.context.to_dict()
    blob = json.dumps(d, ensure_ascii=False)

    assert set(d) == {"terms", "metrics", "relations", "conflicts", "hierarchy",
                      "join_paths", "table_hints"}
    assert set(d["terms"][0]) == {"id", "name", "pack_id"}
    assert set(d["metrics"][0]) == {"id", "name", "pack_id"}
    assert d["table_hints"] == ["t_in"]
    assert "资金流入" not in blob and "SUM(" not in blob and "SELECT" not in blob


def test_join_paths_only_relations_touching_matched_tables(store):
    """只保留沾本次命中表的一跳关联；文本这步仍是全量（切换要灰度）。"""
    store.add_metric("订单数", expr="COUNT(*)", default_table="orders")
    keep = store.add_relation("orders.user_id", "users.id", join_type="LEFT JOIN")
    store.add_relation("a.x", "b.y")

    r = _resolver(store).resolve("订单数")

    assert r.context.table_hints == ["orders"]
    assert [x.id for x in r.context.join_paths] == [keep.id]
    assert r.context.to_dict()["join_paths"][0]["from_col"] == "orders.user_id"
    # 提示词文本没有变：仍是全量 relations
    assert len(r.context.relations) == 2
    assert "`a.x`" in r.prompt_snippet


def test_no_table_hints_means_no_join_paths(store):
    """没有表提示 ⇒ 空，⛔ 不退回「全量关系」（那正是本体没参与检索的旧形态）。"""
    store.add_term("流入", definition="资金流入")
    store.add_relation("orders.user_id", "users.id")

    r = _resolver(store).resolve("流入")

    assert r.context.table_hints == []
    assert r.context.join_paths == []
    assert len(r.context.relations) == 1


def test_term_sql_fragment_contributes_table_hints(store):
    store.add_term("有效订单", definition="已支付订单",
                   sql_fragment="SELECT * FROM db.orders WHERE status = 'paid'")
    keep = store.add_relation("orders.user_id", "users.id")
    store.add_relation("x.a", "y.b")

    r = _resolver(store).resolve("有效订单")

    assert r.context.table_hints == ["orders"]
    assert [x.id for x in r.context.join_paths] == [keep.id]


def test_join_paths_only_prompt_uses_the_subgraph(store):
    """开关打开时，提示词只列本次相关的一跳关联；关闭时仍是全量（逐字节不变）。"""
    store.add_metric("订单数", expr="COUNT(*)", default_table="orders")
    store.add_relation("orders.user_id", "users.id")
    store.add_relation("a.x", "b.y")

    r = _resolver(store).resolve("订单数")
    on = render_prompt(r.context, join_paths_only=True)
    off = render_prompt(r.context)

    assert "本次相关的表关联关系" in on
    assert "`orders.user_id`" in on and "`a.x`" not in on
    assert "已知表关联关系" in off and "`a.x`" in off


def test_legacy_result_without_context_still_renders(store):
    """外部直接构造的 ResolveResult（老用例）没有 context，_build_prompt 必须补建。"""
    m = store.add_metric("总流入", expr="SUM(t_in.amount)")
    r = ResolveResult(matched_metrics=[m])

    out = _resolver(store)._build_prompt(r)

    assert out == render_prompt(_resolver(store)._to_context(r))
    assert "总流入" in out


def test_empty_resolve_keeps_prompt_byte_identical(store):
    r = _resolver(store).resolve("今天天气怎么样")

    assert r.context.is_empty()
    assert r.prompt_snippet == ""


def test_hint_cap_env_shrinks_the_intervention(store, monkeypatch):
    """实验闸门（A/B 用）：设了上限才截断，且按**相关性**截断。

    🔴 未设环境变量 ⇒ 逐字节等于历史行为（字母序全集）：闸门不能悄悄改默认，
    否则「基线」也变了，两批就不可比。
    🔴 截断必须按相关性（被越多命中项指向的表在前）——按字母序截断留下哪张表
    纯属偶然，实验就失去判别力（本用例的数据刻意让两种排序给出**不同**答案）。
    """
    store.add_metric("订单数", expr="COUNT(*)", default_table="orders")
    store.add_metric("用户数", expr="COUNT(*)", default_table="users")
    store.add_metric("活跃用户数", expr="COUNT(*)", default_table="users")
    store.add_relation("orders.user_id", "users.id")
    store.add_relation("orders.a", "b.c")
    store.add_relation("users.x", "y.z")
    q = "订单数、用户数、活跃用户数"

    base = _resolver(store).resolve(q).context
    assert base.table_hints == ["orders", "users"]   # 字母序 = 历史行为
    assert len(base.join_paths) == 3

    monkeypatch.setenv("OCTOEVER_ONTOLOGY_MAX_HINT_TABLES", "1")
    monkeypatch.setenv("OCTOEVER_ONTOLOGY_MAX_JOIN_PATHS", "1")
    capped = _resolver(store).resolve(q).context
    # 2 个指标指向 users、1 个指向 orders ⇒ 相关性第一是 users（字母序第一是 orders）
    assert capped.table_hints == ["users"]
    # 只剩沾 users 的两条一跳关联，再截到 1 条
    assert len(capped.join_paths) == 1


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_ontology_context.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ('O1 文本另走一条计算路径（脱离本次 context）⇒ 程序逻辑与模型看到的东西静默漂移',
     "src/octoever/semantic/resolver.py",
     "        result.prompt_snippet = render_prompt(result.context)",
     "        result.prompt_snippet = render_prompt(OntologyContext())",
     "tests/test_ontology_context.py::test_resolve_prompt_equals_render_of_returned_context"),

    ('O2 互斥不进结构化对象 ⇒ 程序侧永远看不到本次冲突（只剩文本里那一行）',
     "src/octoever/semantic/resolver.py",
     "            conflicts=list(result.conflicts),",
     "            conflicts=[],",
     "tests/test_ontology_context.py::test_context_carries_hierarchy_and_conflicts"),

    ('O3 空对象也渲染出正文 ⇒ 没命中时提示词多出一段（前缀缓存全赔）',
     "src/octoever/semantic/ontology.py",
     "    if ctx.is_empty():\n        return \"\"",
     "    if ctx.is_empty():\n        pass",
     "tests/test_ontology_context.py::test_empty_context_renders_empty"),

    ('J1 join_paths 退回全量关联 ⇒ 程序侧以为所有关系都与本次问题有关',
     "src/octoever/semantic/resolver.py",
     "            join_paths=join_paths,",
     "            join_paths=list(result.matched_relations),",
     "tests/test_ontology_context.py::test_join_paths_only_relations_touching_matched_tables"),

    ('J2 指标默认表不进 table_hints ⇒ 明明指着 orders 也选不出关联',
     "src/octoever/semantic/ontology.py",
     "        t = _bare_table(getattr(m, \"default_table\", \"\") or \"\")\n"
     "        if t:\n"
     "            out.add(t)",
     "        t = _bare_table(getattr(m, \"default_table\", \"\") or \"\")\n"
     "        if False:\n"
     "            out.add(t)",
     "tests/test_ontology_context.py::test_join_paths_only_relations_touching_matched_tables"),

    ('J3 to_dict 丢掉 join_paths ⇒ 日志/运营侧看不到本次连表路径',
     "src/octoever/semantic/ontology.py",
     "                for r in self.join_paths",
     "                for r in []",
     "tests/test_ontology_context.py::test_join_paths_only_relations_touching_matched_tables"),

    ('J4 开启本体增强却仍渲染全量关系 ⇒ 开关等于没开（用户以为启用了）',
     "src/octoever/semantic/ontology.py",
     "    _relations = ctx.join_paths if join_paths_only else ctx.relations",
     "    _relations = ctx.relations",
     "tests/test_ontology_context.py::test_join_paths_only_prompt_uses_the_subgraph"),

    ('K1 实验闸门失效（设了上限也不截断）⇒ A/B 的「收窄臂」其实没变，两批同构',
     "src/octoever/semantic/resolver.py",
     "        if _limit and len(table_hints) > _limit:",
     "        if False and len(table_hints) > _limit:",
     "tests/test_ontology_context.py::test_hint_cap_env_shrinks_the_intervention"),

    ('K2 截断按字母序而不是相关性 ⇒ 留下哪张表纯属偶然（实验失去判别力）',
     "src/octoever/semantic/resolver.py",
     "            table_hints = rank_hint_tables(result.matched_terms, result.matched_metrics)[:_limit]",
     "            table_hints = table_hints[:_limit]",
     "tests/test_ontology_context.py::test_hint_cap_env_shrinks_the_intervention"),
]

"""RLS 注入器单测 —— 设计稿 `docs/archive/rls-design.md` §5.3 的 12 种形状 + §9.1 的补充。

注入器是纯函数（不读文件、不查库），所以这里零 fixture。
判据落在**重新解析后**的 AST 上，而不是拼字符串 —— 输出被 sqlglot 规范化过，
逐字匹配会把「格式化变了」误判成「注入没发生」。
"""

from __future__ import annotations

import pytest
import sqlglot
from sqlglot import exp

from octoever.validator.rls_injector import (
    RlsPredicate,
    get_table_refs,
    inject_rls,
    parse_for_rls,
)


def P(table: str, column: str = "region_code", op: str = "in",
      values: tuple[str, ...] = ("330100",), **kw) -> RlsPredicate:
    return RlsPredicate(table=table, column=column, op=op, values=values, **kw)


def _selects(sql: str) -> list[exp.Select]:
    tree = sqlglot.parse_one(sql)
    return [n for n in tree.walk() if isinstance(n, exp.Select)]


def _where_text(select: exp.Select) -> str:
    where = select.args.get("where")
    return where.this.sql() if where is not None else ""


def _inject(sql: str, *preds: RlsPredicate, **kw):
    res = inject_rls(sql, list(preds), **kw)
    assert res.ok, res.error
    # 注入后的 SQL 必须仍能被解析 —— 否则等于把一条坏 SQL 送去执行
    sqlglot.parse_one(res.sql, read=kw.get("dialect"))
    return res


# ------------------------------------------------------------ 12 种形状


def test_shape_1_top_level_where():
    res = _inject("SELECT * FROM t", P("t"))
    assert "region_code" in _where_text(_selects(res.sql)[0])
    assert res.predicates_applied == 1


def test_shape_2_alias_qualified_and_stacked_with_existing_where():
    res = _inject("SELECT a.x FROM t a WHERE a.y = 1", P("t"))
    where = _where_text(_selects(res.sql)[0])
    assert "a.region_code" in where
    assert "a.y = 1" in where          # 既有条件仍在，且是 AND 关系


def test_shape_3_join_two_tables_each_in_its_own_scope():
    res = _inject("SELECT * FROM t a JOIN u b ON a.id = b.tid", P("t"), P("u"))
    assert res.predicates_applied == 2
    where = _where_text(_selects(res.sql)[0])
    assert "a.region_code" in where and "b.region_code" in where


def test_shape_4_subquery_filtered_inside_not_outside():
    res = _inject("SELECT * FROM (SELECT * FROM t) x", P("t"))
    outer, inner = _selects(res.sql)
    assert "region_code" not in _where_text(outer)
    assert "region_code" in _where_text(inner)


def test_shape_5_where_in_subquery():
    res = _inject("SELECT * FROM t WHERE id IN (SELECT id FROM u)", P("t"), P("u"))
    assert res.predicates_applied == 2
    for sel in _selects(res.sql):
        assert "region_code" in _where_text(sel)


def test_shape_6_union_each_branch_filtered():
    res = _inject("SELECT * FROM t1 UNION ALL SELECT * FROM t2", P("t1"), P("t2"))
    assert res.predicates_applied == 2
    for sel in _selects(res.sql):
        assert "region_code" in _where_text(sel)


def test_shape_7_cte_definition_filtered_reference_skipped():
    res = _inject("WITH c AS (SELECT * FROM t) SELECT * FROM c", P("t"))
    assert res.predicates_applied == 1
    outer, inner = _selects(res.sql)
    assert "region_code" not in _where_text(outer)     # 外层 c 不是真表
    assert "region_code" in _where_text(inner)


def test_shape_8_db_qualified_match():
    res = _inject("SELECT * FROM db1.t", P("t", db="db1"))
    assert "region_code" in _where_text(_selects(res.sql)[0])
    # 库名不符 ⇒ 不注入（跨库同名表不能被串规则）
    res2 = inject_rls("SELECT * FROM db2.t", [P("t", db="db1")])
    assert res2.ok and res2.predicates_applied == 0


def test_shape_9_self_join_two_aliases():
    res = _inject("SELECT * FROM t a JOIN t b ON a.id = b.pid", P("t"))
    where = _where_text(_selects(res.sql)[0])
    assert "a.region_code" in where and "b.region_code" in where


def test_shape_10_no_table_no_change():
    for sql in ("SELECT 1", "SELECT * FROM (VALUES (1)) v(x)"):
        assert inject_rls(sql, []).sql == sql
        # 有规则但没命中任何表：不注入。输出可能被规范化（空白/AS），
        # 所以比 AST 而不是逐字比字符串。
        res = inject_rls(sql, [P("t")])
        assert res.ok and res.predicates_applied == 0
        assert sqlglot.parse_one(res.sql).sql() == sqlglot.parse_one(sql).sql()


def test_shape_11_unparseable_with_rules_rejected():
    res = inject_rls("SELECT * FROM ((( t", [P("t")])
    assert not res.ok
    assert res.error.startswith("RLS_PARSE_FAILED")


def test_shape_12_quote_in_value_round_trips():
    res = _inject("SELECT * FROM t", P("t", column="owner", op="=", values=("O'Brien",)))
    tree = sqlglot.parse_one(res.sql)
    literal = [n for n in tree.find_all(exp.Literal) if n.is_string]
    assert any(n.this == "O'Brien" for n in literal)


# ------------------------------------------------------------ 补充


def test_same_table_two_rules_are_anded():
    res = _inject("SELECT * FROM t",
                  P("t", column="region_code"), P("t", column="dept", op="=", values=("d1",)))
    where = _where_text(_selects(res.sql)[0])
    assert "region_code" in where and "dept" in where


def test_force_false_is_a_false_expression():
    res = _inject("SELECT * FROM t", P("t", force_false=True))
    tree = sqlglot.parse_one(res.sql)
    where = tree.args["where"].this
    # 恒假谓词必须是**布尔假节点**，⛔ 不是拼出来的 "0=1" 字符串
    assert isinstance(where, exp.Boolean) and where.this is False


def test_like_is_prefix_match():
    res = _inject("SELECT * FROM t", P("t", column="name", op="like", values=("张",)))
    where = _where_text(_selects(res.sql)[0])
    assert "LIKE" in where.upper() and "张%" in where


def test_in_single_value_degrades_to_equality():
    res = _inject("SELECT * FROM t", P("t", op="in", values=("330100",)))
    where = _where_text(_selects(res.sql)[0])
    assert "IN (" not in where.upper()


def test_dml_rejected():
    for sql in ("UPDATE t SET x = 1", "DELETE FROM t", "INSERT INTO t (a) VALUES (1)"):
        res = inject_rls(sql, [P("t")])
        assert not res.ok, sql


def test_coverage_scan_rejects_table_that_escaped_injection(monkeypatch):
    """覆盖率是**最后一道保险**：注入那一遍漏了表，这一遍必须整单拒绝。

    用 monkeypatch 制造「注入没覆盖」：把匹配辅助函数打成恒空，
    覆盖率那一遍走的是独立的 `find_all(exp.Table)` 全局扫描 ⇒ 仍能看见受保护表。
    """
    from octoever.validator import rls_injector as mod

    monkeypatch.setattr(mod, "_collect_matches", lambda *a, **k: [])
    res = mod.inject_rls("SELECT * FROM t", [P("t")])
    assert not res.ok
    assert res.error.startswith("RLS_COVERAGE")


# ------------------------------------------------------------ 表引用解析


def test_get_table_refs_dedup_and_cte():
    refs = get_table_refs("WITH c AS (SELECT * FROM t) SELECT * FROM c JOIN t x ON 1=1")
    assert sorted(refs) == [("", "t")]


def test_get_table_refs_db_prefix():
    assert get_table_refs("SELECT * FROM db1.t JOIN db2.u ON 1=1") == [("db1", "t"), ("db2", "u")]


def test_get_table_refs_parse_failure_returns_empty():
    assert get_table_refs("SELECT FROM ((") == []


def test_parse_for_rls_distinguishes_failure_from_no_table():
    tree, err = parse_for_rls("SELECT 1")
    assert tree is not None and err == ""
    tree2, err2 = parse_for_rls("NOT SQL AT ALL (((")
    assert tree2 is None and err2


@pytest.mark.parametrize("dialect", ["mysql", "postgres", "sqlite"])
def test_dialect_round_trip(dialect):
    res = _inject("SELECT * FROM t", P("t"), dialect=dialect)
    assert "region_code" in res.sql

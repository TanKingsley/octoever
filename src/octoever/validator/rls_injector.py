"""行级权限（RLS）SQL 注入器 —— 纯函数，不读文件、不查库。

设计稿：`docs/archive/rls-design.md` §5。核心约束（每条都对应一个已知坑）：

1. 注入到**表所在的那个 Select 的 WHERE**，不是根查询：`FROM (SELECT * FROM t) x`
   过滤内层；UNION 的每个分支是独立 Select，各自过滤。
2. 谓词列必须**带别名**：自连接 `FROM t a JOIN t b` 时 a/b 各自拿到自己的谓词。
3. CTE 名不是真表：`WITH c AS (...) SELECT * FROM c` 里 `c` 跳过，定义体里的真表已被过滤。
4. 值一律走 `exp.Literal.string()`，⛔ 任何字符串拼接。
5. 🔴 **覆盖率校验**：注入后再扫一遍，凡「命中规则的表的直接引用」不在 applied 集合里
   ⇒ `ok=False` 整单拒绝。这是 fail-closed 的最后一道保险。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import sqlglot
from sqlglot import exp

logger = logging.getLogger(__name__)

__all__ = [
    "InjectResult",
    "RlsPredicate",
    "get_table_refs",
    "inject_rls",
    "parse_for_rls",
]

# 允许的顶层语句：只做查询。DML/DDL 不走行级权限（写操作的风险面是「改错」，已有审批与审计）。
_QUERY_TYPES = (exp.Select, exp.SetOperation)


@dataclass(frozen=True)
class RlsPredicate:
    table: str
    column: str
    op: str                                 # "=" | "in" | "like"
    values: tuple[str, ...]
    force_false: bool = False               # on_missing="empty"
    rule_id: str = ""
    # 🆕 相对设计稿 §5.1 的**追加**字段（默认空串 = 不限定库）。
    # 为什么必须有：规则可带 `db`，而 SQL 里可能同时出现 `db1.t` 与 `db2.t`。
    # 只按表名匹配会把 db1 的辖区条件注入到 db2 的同名表上 —— 那是「拦错」，
    # 在别名/同名列场景下还可能**多给**数据。解析层按 ref 生成谓词，这里按 (db, name) 命中。
    db: str = ""


@dataclass
class InjectResult:
    ok: bool
    sql: str
    predicates_applied: int = 0
    error: str = ""


# ---------------------------------------------------------------- 解析


def parse_for_rls(sql: str, dialect: str | None = None):
    """`(tree, error)`。解析失败时 tree 为 None。

    调用方**必须**用返回值区分「SQL 里没有表」与「压根解析不了」——
    `get_table_refs` 两种都返回 `[]`。
    """
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except Exception as e:  # noqa: BLE001 —— sqlglot 的异常类型不稳定（ParseError/TokenError/
        # UnsupportedError/RecursionError 之外还有方言层自定义异常）。安全边界上，
        # 「没料到的那种异常」必须变成「解析失败 ⇒ 拒绝」，⛔ 不能让它冒泡成 500。
        return None, f"{type(e).__name__}: {e}"
    if tree is None:
        return None, "empty parse result"
    return tree, ""


def _cte_names(tree: exp.Expression) -> set[str]:
    """整棵树所有 WITH 定义的别名，小写。保守地全局生效（见设计稿 §5.2 第 3 条）。"""
    return {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE) if cte.alias_or_name}


def _direct_tables(select: exp.Select) -> list[exp.Expression]:
    """该 Select **直接** FROM/JOIN 的表项（子查询/函数原样返回，由调用方判断类型）。"""
    out: list[exp.Expression] = []
    from_ = select.args.get("from")
    if isinstance(from_, exp.From):
        # ⚠️ sqlglot 25 的 `From` 把**第一张表**放在 `this`（`expressions` 只装逗号追加项）。
        # 只读 `expressions` ⇒ 主表永远拿不到，注入静默失效 —— 且覆盖率校验也一起瞎。
        if from_.this is not None:
            out.append(from_.this)
        out.extend(from_.expressions or [])
    for join in select.args.get("joins") or []:
        this = join.this if isinstance(join, exp.Join) else None
        if this is not None:
            out.append(this)
    return out


def get_table_refs(sql: str, dialect: str | None = None) -> list[tuple[str, str]]:
    """`[(db, name)]`，db 为空串表示裸名。解析失败返回 `[]`。

    CTE 引用不算表（与注入器的跳过规则一致），重复引用去重。
    """
    tree, err = parse_for_rls(sql, dialect)
    if tree is None:
        logger.debug(f"get_table_refs 解析失败: {err}")
        return []
    ctes = _cte_names(tree)
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str]] = []
    for table in tree.find_all(exp.Table):
        if table.name.lower() in ctes:
            continue
        ref = (table.db or "", table.name)
        key = (ref[0].lower(), ref[1].lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(ref)
    return out


# ---------------------------------------------------------------- 注入


def _column(p: RlsPredicate, alias: str) -> exp.Column:
    return exp.column(p.column, table=alias or p.table)


def _predicate_expr(p: RlsPredicate, alias: str) -> exp.Expression:
    if p.force_false:
        return exp.false()
    col = _column(p, alias)
    values = [v for v in p.values]
    if p.op == "like":
        # v1 只做前缀匹配，不透传用户值里的通配符语义（'%' 会被当作字面量拼在后面）
        target = f"{values[0] if values else ''}%"
        return exp.Like(this=col, expression=exp.Literal.string(target))
    if p.op == "=" and len(values) == 1:
        return exp.EQ(this=col, expression=exp.Literal.string(values[0]))
    # "=" 给多值 / "in"：单值退化成等值，更可读
    if len(values) == 1:
        return exp.EQ(this=col, expression=exp.Literal.string(values[0]))
    return exp.In(this=col, expressions=[exp.Literal.string(v) for v in values])


def _db_matches(p: RlsPredicate, table: exp.Table) -> bool:
    if not p.db:
        return True
    return (table.db or "").lower() == p.db.lower()


def _collect_matches(select: exp.Select, by_table: dict[str, list[RlsPredicate]],
                     ctes: set[str]) -> list[tuple[exp.Table, list[RlsPredicate]]]:
    """一个 Select 的直接表里，命中谓词的那些（CTE 引用与子查询/none 表达式已排除）。"""
    out: list[tuple[exp.Table, list[RlsPredicate]]] = []
    for src in _direct_tables(select):
        if not isinstance(src, exp.Table):
            continue        # 子查询 / 函数 / UNNEST —— 递归会走到里面的 Select
        if src.name.lower() in ctes:
            continue        # CTE 引用不是真表
        matched = [p for p in by_table.get(src.name.lower(), []) if _db_matches(p, src)]
        if matched:
            out.append((src, matched))
    return out


def inject_rls(sql: str, predicates: list[RlsPredicate],
               dialect: str | None = None,
               cte_names: set[str] | None = None) -> InjectResult:
    """把谓词注入到每张受保护表所在的 Select。失败一律 `ok=False`。"""
    if not predicates:
        # 没有规则 ⇒ 连解析都跳过：零成本、零风险，也保证「未配置」不被误伤
        return InjectResult(ok=True, sql=sql, predicates_applied=0)

    tree, err = parse_for_rls(sql, dialect)
    if tree is None:
        return InjectResult(ok=False, sql=sql, error=f"RLS_PARSE_FAILED: {err}")
    if not isinstance(tree, _QUERY_TYPES):
        return InjectResult(ok=False, sql=sql,
                            error=f"RLS_PARSE_FAILED: 仅支持 SELECT / UNION，实际 {type(tree).__name__}")

    ctes = _cte_names(tree)
    if cte_names:
        ctes |= {c.lower() for c in cte_names}

    by_table: dict[str, list[RlsPredicate]] = {}
    for p in predicates:
        by_table.setdefault(p.table.lower(), []).append(p)

    applied: set[int] = set()
    count = 0
    for node in tree.walk():
        if not isinstance(node, exp.Select):
            continue
        matches = _collect_matches(node, by_table, ctes)
        if not matches:
            continue
        cond: exp.Expression | None = None
        for table, preds in matches:
            alias = table.alias_or_name
            for p in preds:
                expr = _predicate_expr(p, alias)
                cond = expr if cond is None else exp.and_(cond, expr)
            count += len(preds)
        # 🔴 `copy=False` 必写：sqlglot 25 的 builder 默认**返回副本、原树不动**，
        # 漏掉它 ⇒ 全绿却一条谓词都没进去（`predicates_applied` 还会照常计数）。
        node.where(cond, append=True, copy=False)
        # 只有确认 WHERE 真的落在树上了才记「已覆盖」——
        # 否则上面那种静默 no-op 会让覆盖率校验一起瞎。
        if node.args.get("where") is not None:
            for table, _preds in matches:
                applied.add(id(table))

    # 🔴 覆盖率校验：**独立地**把全树的表重扫一遍（不是复用上面那份匹配结果），
    # 任何「命中规则却没被注入」的表 ⇒ 整单拒绝。它的价值在于兜住
    # 「表出现在我们没识别的位置」（例如某种方言把表挂到非 From/Join 的节点上）——
    # 这类形状下不报错就意味着**静默不过滤**，比报错危险得多。
    missed: list[str] = []
    for table in tree.find_all(exp.Table):
        if table.name.lower() in ctes:
            continue
        if not [p for p in by_table.get(table.name.lower(), []) if _db_matches(p, table)]:
            continue
        if id(table) not in applied:
            missed.append(table.name)
    if missed:
        return InjectResult(ok=False, sql=sql, predicates_applied=count,
                            error="RLS_COVERAGE: 未覆盖的表 " + ", ".join(sorted(set(missed))))

    return InjectResult(ok=True, sql=tree.sql(dialect=dialect, pretty=False),
                        predicates_applied=count)

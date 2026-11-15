"""逐闸编排：一步 SQL 从「模型写的」变成「可以执行 / 被拒 / 空 / 截断」。

## 🔴 本模块只做编排，⛔ 不复制校验逻辑

每道闸都调**已存在**的函数（NL2SQL 链路跑了很久的那一套）。复制一份的代价不是
多写几行，而是两边口径会慢慢分叉，而且分叉时不报错。

| # | 闸 | 复用 |
|---|---|---|
| 0 | 形状 + 参数落地 | `step.parse_step` / `step.bind_sql` |
| 1 | 单语句 + 只读 | `SQLExecutor.validate(sql, allow_dml=False)` |
| 2 | 表 / 列 / 聚合 | `SQLValidator.validate_tables / validate_columns / validate_aggregates` |
| 3 | 行级权限 | `utils.rls_policy.apply_rls` |
| 4 | 熔断 | `api.nl2sql_breaker.allow / mark_*` |
| 5 | 执行 + 成本闸 | `SQLExecutor.execute(..., guard_sql=注入前原文)` |
| 6 | 出口裁列 | `utils.column_acl.hidden_columns_any_table / trim_columns` |

## 两道容易写错的顺序

- 🔴 **`guard_sql` 必须是 RLS 注入前的那份**（与 `pipeline.py:1462` 同写法）。
  传注入后的 ⇒ 成本闸的「有没有过滤」恒为真 ⇒ **一次都不会生效，而且全绿**。
- 🔴 **列名「不存在」是有意为之**：被列级权限藏起来的列，在闸 2 里回报的是
  `unknown_column`（与 NL2SQL 同口径），⛔ 不能回「这一列被隐藏了」——那等于确认它存在。
  只有出口裁列（闸 6）才用 `acl_column`，且**不回列名**。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from .step import Step, StepError, bind_sql, required_output_cols

logger = logging.getLogger(__name__)

__all__ = [
    "STATES",
    "GateContext",
    "SchemaSnapshot",
    "StepOutcome",
    "run_step",
    "sqlglot_dialect",
]

#: 七档状态里本模块会产生六档（`queued` / `running` 由 runner 管）。
STATES = ("ok", "empty", "failed", "denied", "truncated")

_DIALECT_MAP = {
    "mysql": "mysql", "postgresql": "postgres", "postgres": "postgres",
    "sqlite": "sqlite", "oracle": "oracle", "mssql": "tsql", "tsql": "tsql",
    "clickhouse": "clickhouse", "sql": None, "": None,
}


def sqlglot_dialect(dialect: str | None) -> str | None:
    return _DIALECT_MAP.get((dialect or "").lower())


# ---------------------------------------------------------------- schema


@dataclass
class SchemaSnapshot:
    """本次请求可用的 schema 白名单（**已经过列级权限裁剪**）。

    🔴 白名单必须来自裁过的 `TableInfo`：把隐藏列留在白名单里，模型猜中列名就能
    通过字段校验并执行成功（出口虽裁值，却已确认「这一列存在」）。
    """

    table_names: set[str] = field(default_factory=set)
    columns: dict[str, set[str]] = field(default_factory=dict)
    unknown_tables: list[str] = field(default_factory=list)
    column_roles: dict[str, dict[str, str]] = field(default_factory=dict)
    #: 只有真降级时才非空；正常路径不出现
    degraded: dict | None = None

    @classmethod
    def from_tables(cls, tables: list[Any], *, tenant_id: str, role: str,
                    datasource_id: str = "", db_name: str = "",
                    role_overrides: dict | None = None,
                    unknown_tables: list[str] | None = None) -> SchemaSnapshot:
        """从 `connector.get_all_tables_info()` 的结果建白名单。

        单表读取失败不该让整段跳过：`unknown_tables` 交给 `validate_*` 放宽
        （O-6「未知 ≠ 不存在」）。**整段**读取失败由调用方传空列表并设 `degraded`。
        """
        from ..utils.column_acl import filter_table_info
        from ..validator.column_roles import build_role_map

        snap = cls(unknown_tables=list(unknown_tables or []))
        kept: list[Any] = []
        try:
            for t in tables or []:
                visible, _ = filter_table_info(
                    t, tenant_id=tenant_id, role=role,
                    datasource_id=datasource_id,
                    db_name=(getattr(t, "db_name", "") or db_name))
                if visible is None:
                    continue
                kept.append(visible)
                snap.table_names.add(visible.qualified_name)
                snap.columns.setdefault(visible.qualified_name.lower(), set()).update(
                    str(c.get("name") or "").lower() for c in visible.columns)
        except Exception as e:  # noqa: BLE001 —— 与 pipeline 同口径：整段降级
            # 🔴 边裁边加的循环中途抛异常会留下**半份**白名单 ⇒ 后半个库的真表全被判
            # 「不存在」。宁可整段跳过（本来就判不了）。
            snap.table_names = set()
            snap.columns = {}
            snap.column_roles = {}
            snap.degraded = {"reason": "schema_unavailable", "tables": [], "error": str(e)[:200]}
            return snap
        try:
            snap.column_roles = build_role_map(kept, role_overrides)
        except Exception:  # noqa: BLE001 —— 角色表建不出来 ⇒ 聚合闸门关闭（宁漏不误）
            snap.column_roles = {}
        if snap.unknown_tables:
            snap.degraded = {"reason": "partial_introspection",
                             "tables": list(snap.unknown_tables)}
        return snap


@dataclass
class GateContext:
    """一次请求的上下文。`validator` / `executor` 可注入，方便单测。"""

    tenant_id: str = "default"
    username: str = ""
    role: str = ""
    datasource_id: str = ""
    db_name: str = ""
    dialect: str | None = None
    schema: SchemaSnapshot = field(default_factory=SchemaSnapshot)
    validator: Any = None
    executor: Any = None
    max_rows: int = 500
    audit_enabled: bool = True
    breaker_enabled: bool = True
    audit_ip: str = ""

    def _validator(self):
        if self.validator is None:
            from ..api.deps import get_validator
            self.validator = get_validator(dialect=self.dialect)
        return self.validator


@dataclass
class StepOutcome:
    """一步的结局。`state` 六档互斥；被拒也**照样**带 SQL（执行图要能点开看）。"""

    step_id: int
    purpose: str
    sql: str
    state: str = "ok"
    gate: str | None = None
    code: str | None = None
    message: str = ""
    hints: list[str] = field(default_factory=list)
    sql_bound: str = ""
    exec_sql: str = ""
    columns: list[str] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    trimmed_columns: list[str] = field(default_factory=list)
    rls: dict = field(default_factory=dict)
    cost_guard: dict = field(default_factory=dict)
    degraded: dict | None = None

    def deny(self, gate: str, code: str, message: str, hints: list[str] | None = None) -> StepOutcome:
        self.state = "denied"
        self.gate = gate
        self.code = code
        self.message = message
        self.hints = list(hints or [])
        return self

    def to_dict(self) -> dict:
        """给 SSE / 响应。🔴 **不含 `exec_sql`**（里面有 RLS 注入的谓词值），
        也**不含** `trimmed_columns` 的列名（列名本身就会泄露被保护的字段）。"""
        return {
            "step_id": self.step_id,
            "purpose": self.purpose,
            "sql": self.sql,
            "sql_bound": self.sql_bound,
            "state": self.state,
            "gate": self.gate,
            "code": self.code,
            "message": self.message,
            "hints": list(self.hints),
            "columns": list(self.columns),
            "row_count": self.row_count,
            "truncated": self.truncated,
            "trimmed_count": len(self.trimmed_columns),
            "rls": dict(self.rls),
            "cost_guard": dict(self.cost_guard),
            "degraded": self.degraded,
        }

    def audit_detail(self) -> str:
        """审计用（含被裁列名与执行版 SQL 的摘要）。"""
        import json
        return json.dumps({
            "step_id": self.step_id, "state": self.state, "gate": self.gate,
            "code": self.code, "sql": self.sql, "exec_sql": self.exec_sql,
            "row_count": self.row_count, "trimmed": self.trimmed_columns,
            "rls": self.rls, "cost_guard": self.cost_guard,
        }, ensure_ascii=False)[:4000]


# ---------------------------------------------------------------- 单语句


def _single_statement(sql: str, dialect: str | None) -> None:
    """只允许一条语句（`Semicolon` 节点不算语句）。"""
    import sqlglot
    from sqlglot import exp

    try:
        parsed = sqlglot.parse(sql, read=sqlglot_dialect(dialect),
                              error_level=sqlglot.ErrorLevel.RAISE)
    except Exception as e:
        raise StepError("bad_sql", f"SQL 解析失败：{str(e)[:200]}") from e
    stmts = [s for s in parsed if s is not None and not isinstance(s, exp.Semicolon)]
    if len(stmts) != 1:
        raise StepError("not_select", f"一次只允许一条语句（收到 {len(stmts)} 条）")


def _audit(ctx: GateContext, outcome: StepOutcome) -> None:
    if not ctx.audit_enabled:
        return
    try:
        from ..utils.audit_log import audit
        audit(ctx.username or "anonymous", "entity_graph.step", outcome.audit_detail(),
              ctx.audit_ip or "")
    except Exception as e:  # noqa: BLE001 —— 审计失败不该把一次查询变成错误
        logger.debug("实体图谱审计写入失败（不阻断查询）: %s", e)


# ---------------------------------------------------------------- 主流程


def run_step(step: Step, ctx: GateContext, *, step_id: int) -> StepOutcome:
    """跑完所有闸，返回一步的结局（含 `rows`，供 `graph.merge_step`）。"""
    out = StepOutcome(step_id=step_id, purpose=step.purpose, sql=step.sql)
    out.degraded = ctx.schema.degraded

    try:
        return _run(step, ctx, out)
    finally:
        _audit(ctx, out)


def _run(step: Step, ctx: GateContext, out: StepOutcome) -> StepOutcome:
    # ---- 闸 0：参数落地 ----
    try:
        bound = bind_sql(step.sql, step.params, sqlglot_dialect(ctx.dialect))
    except StepError as e:
        return out.deny("bind", e.code, e.message, e.hints)
    out.sql_bound = bound

    # ---- 闸 1：单语句 + 只读 ----
    try:
        _single_statement(bound, ctx.dialect)
    except StepError as e:
        return out.deny("readonly", e.code, e.message, e.hints)
    executor = ctx.executor
    if executor is None:
        return out.deny("executor", "no_executor", "执行器未配置")
    valid, err = executor.validate(bound, allow_dml=False)
    if not valid:
        return out.deny("readonly", "not_select", err or "只允许只读查询")

    validator = ctx._validator()

    # ---- 闸 2：表 / 列 / 聚合（白名单为 ACL 裁过的 schema）----
    # 🔴 白名单为空 = 本次判不了（降级）⇒ 一律跳过，⛔ 不能拿空集当「所有表都不存在」。
    try:
        if ctx.schema.table_names:
            missing = validator.validate_tables(
                bound, ctx.schema.table_names,
                unknown_tables=ctx.schema.unknown_tables or None)
            if missing:
                return out.deny("schema", "unknown_table",
                                f"表不在本次可查范围内：{'、'.join(missing)}",
                                ["只能用 schema 里出现的表；跨库请写 db.table"])
        if ctx.schema.columns:
            bad_cols = validator.validate_columns(
                bound, ctx.schema.columns,
                unknown_tables=ctx.schema.unknown_tables or None)
            if bad_cols:
                # 🔴 被列级权限藏起来的列也走这里，回报「不存在」是**有意**的
                return out.deny("schema", "unknown_column",
                                "；".join(bad_cols)[:600])
        if ctx.schema.column_roles:
            bad_agg = validator.validate_aggregates(bound, ctx.schema.column_roles)
            if bad_agg:
                return out.deny("schema", "bad_aggregate", "；".join(bad_agg)[:600])
    except Exception as e:  # noqa: BLE001 —— 校验器自身异常 ⇒ 当作降级放行
        out.degraded = {"reason": "validator_error", "error": str(e)[:200]}

    # ---- 闸 3：行级权限（必须在执行前；blocked ⇒ 不执行）----
    exec_sql = bound
    try:
        from ..utils.rls_policy import apply_rls
        r = apply_rls(
            sql=bound, tenant_id=ctx.tenant_id, username=ctx.username, role=ctx.role,
            datasource_id=ctx.datasource_id or "", db_name=ctx.db_name or "",
            dialect=sqlglot_dialect(ctx.dialect),
            audit_ip=ctx.audit_ip or "", audit_enabled=ctx.audit_enabled,
        )
    except Exception as e:  # noqa: BLE001
        # RLS 接缝自己炸了 ⇒ 不能放行（那等于无保护执行）
        return out.deny("rls", "rls_error", f"行级权限校验失败：{str(e)[:200]}")
    out.rls = {
        "applied": int(bool(r.applied)),
        "bypassed": bool(getattr(r, "bypassed", False)),
        "rule_ids": list(getattr(r, "rule_ids", []) or []),
        "code": getattr(r, "code", "") or "",
    }
    if r.blocked:
        return out.deny("rls", getattr(r, "code", "") or "rls_blocked", str(r.blocked))
    if r.applied:
        exec_sql = r.sql
    out.exec_sql = exec_sql

    # ---- 闸 4：熔断（紧贴执行；允许即消耗一次试探许可 ⇒ 下面必然回报结果）----
    key = f"{ctx.tenant_id}|{ctx.datasource_id}"
    if ctx.breaker_enabled:
        from ..api import nl2sql_breaker as breaker
        if not breaker.allow("execution", key):
            wait = breaker.retry_after("execution", key)
            return out.deny("breaker", "breaker_open",
                            breaker.open_message("execution", wait))
    else:
        breaker = None

    # ---- 闸 5：执行 + 成本闸 ----
    # 🔴 `guard_sql` = **RLS 注入前**的原文；`sql` = 实际执行的那份。两份不能合并。
    res = executor.execute(
        exec_sql, allow_dml=False, max_rows=ctx.max_rows,
        tenant_id=ctx.tenant_id, guard_sql=bound,
    )
    if breaker is not None:
        if getattr(res, "success", False):
            breaker.mark_success("execution", key)
        elif not getattr(res, "cost_guard", None):
            # 🔴 成本防护拦截不是「数据库坏了」⇒ ⛔ 不计熔断失败
            breaker.mark_failure("execution", key)

    out.cost_guard = dict(getattr(res, "cost_guard", {}) or {})
    if not getattr(res, "success", False):
        if out.cost_guard:
            return out.deny("cost", out.cost_guard.get("code", "cost_blocked"),
                            out.cost_guard.get("reason") or "查询成本过高，已被拦截")
        return _fail(out, getattr(res, "error", "") or "执行失败")

    # ---- 闸 6：出口裁列 ----
    columns = list(getattr(res, "columns", []) or [])
    rows_raw = list(getattr(res, "rows", []) or [])
    hidden: set[str] = set()
    try:
        from ..utils.column_acl import hidden_columns_any_table, trim_columns
        hidden = hidden_columns_any_table(
            ctx.tenant_id, role=ctx.role,
            datasource_id=ctx.datasource_id or "", db_name=ctx.db_name or "")
        kept, keep_idx = trim_columns(columns, hidden)
    except Exception:  # noqa: BLE001 —— 裁列失败 ⇒ 不能把原样结果放出去
        return out.deny("output", "acl_error", "结果列权限校验失败")
    keep_set = set(keep_idx)
    out.trimmed_columns = [columns[i] for i in range(len(columns)) if i not in keep_set]
    out.columns = kept
    out.rows = [
        {kept[j]: row[i] for j, i in enumerate(keep_idx)}
        for row in rows_raw
    ]
    out.row_count = len(out.rows)
    out.truncated = bool(getattr(res, "truncated", False))

    # ---- 映射列必须真的存在（⛔ 缺了就补节点 = 程序替模型编关系）----
    need = required_output_cols(step)
    have = {c.lower() for c in kept}
    missing_cols = sorted(need - have)
    if missing_cols:
        if all(c in hidden for c in missing_cols):
            # 不报列名：确认「这一列存在且被藏」本身就是泄露
            return out.deny("output", "acl_column",
                            "映射引用了当前角色不可见的列，无法出图",
                            ["改用可见列作为 id_col/attrs"])
        return out.deny("output", "missing_output_col",
                        f"结果里没有这些映射列：{'、'.join(missing_cols)}",
                        ["检查 AS 别名是否与 produces 里写的一致"])

    # ---- 状态 ----
    if out.truncated:
        out.state = "truncated"
    elif out.row_count == 0:
        out.state = "empty"
    else:
        out.state = "ok"
    return out


def _fail(out: StepOutcome, message: str) -> StepOutcome:
    out.state = "failed"
    out.gate = "execute"
    out.code = "exec_error"
    out.message = message[:600]
    return out

"""本体上下文 —— 语义解析的**结构化输出**，提示词文本由它渲染。

一次计算，两份输出（本模块是那道接缝）：

① `OntologyContext`：给程序做逻辑（pipeline 选表/连表/校验、审计、运营视图）；
② `render_prompt(ctx)`：给大模型的提示词文本。

🔴 **文本必须由 ① 渲染**，⛔ 不许另算一遍 —— 两处各算一次，程序逻辑和模型看到的东西
会漂移，而且是静默漂移（改了一边、另一边「看起来也对」）。判据见
`tests/test_ontology_context.py::test_prompt_equals_render_of_returned_context`。

🔴 **空对象 ⇒ 空文本**：没有任何命中时 `prompt_snippet == ""`，提示词逐字节不变
（前缀缓存的纪律，见 [[prompt-cache-prefix-order]]）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .store import Metric, Relation, Term

#: 术语 SQL 片段里的真实表名（`FROM t` / `JOIN db.t`）。刻意**不**按 `alias.列`
#: 猜表 —— 别名不是表名，猜错会悄悄带进无关的关联关系。
_TABLE_REF_RE = re.compile(
    r"\b(?:from|join)\s+([A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*)*)", re.IGNORECASE)


def _bare_table(name: str) -> str:
    """`db.schema.orders` / `` `orders` `` ⇒ `orders`（小写）。"""
    return (name or "").strip().strip("`\"[]").rsplit(".", 1)[-1].strip("`\"[]").lower()


def _table_of_col(col: str) -> str:
    """`orders.user_id` / `db.orders.user_id` ⇒ `orders`；没有表限定 ⇒ 空串。"""
    parts = [p for p in (col or "").replace("`", "").replace('"', "").split(".") if p]
    return parts[-2].lower() if len(parts) >= 2 else ""


def _table_weights(terms: list[Term], metrics: list[Metric]) -> dict[str, int]:
    """表 -> 有多少个**命中项**指向它（指标默认表 + 术语片段里的 FROM/JOIN 表各算一次）。"""
    out: dict[str, int] = {}
    for m in metrics or []:
        t = _bare_table(getattr(m, "default_table", "") or "")
        if t:
            out[t] = out.get(t, 0) + 1
    for term in terms or []:
        for ref in _TABLE_REF_RE.findall(getattr(term, "sql_fragment", "") or ""):
            t = _bare_table(ref)
            if t:
                out[t] = out.get(t, 0) + 1
    return out


def tables_for(terms: list[Term], metrics: list[Metric]) -> list[str]:
    """本次命中**明确指向**的表（指标默认表 + 术语片段里的 FROM/JOIN 表）。"""
    return sorted(_table_weights(terms, metrics))


def rank_hint_tables(terms: list[Term], metrics: list[Metric]) -> list[str]:
    """表提示的**相关性排序**（被越多命中项指向越靠前，同分按名字稳定排序）。

    ⚠️ 只在实验闸门（`OCTOEVER_ONTOLOGY_MAX_HINT_TABLES` > 0）截断时使用：
    默认路径仍是 `tables_for()` 的字母序 —— 顺序变了提示词块就变，会打掉前缀缓存。
    截断必须按相关性而非字母序，否则留下哪几张表纯属偶然（实验就失去判别力）。
    """
    w = _table_weights(terms, metrics)
    return sorted(w, key=lambda t: (-w[t], t))


def select_join_paths(relations: list[Relation], tables: list[str]) -> list[Relation]:
    """只保留**有一端落在本次命中表**的关联关系（一跳；不做多跳展开）。

    🔴 没有表提示 ⇒ 空列表（⛔ 不要退回「全量关系」——那正是「本体没参与检索」的旧形态）。
    ⚠️ 本函数只产出结构化数据；提示词文本这一步仍用 `relations`，切换要灰度。
    """
    wanted = set(tables or [])
    if not wanted:
        return []
    out: list[Relation] = []
    seen: set[str] = set()
    for r in relations or []:
        if not (_table_of_col(r.from_col) in wanted or _table_of_col(r.to_col) in wanted):
            continue
        key = r.id or f"{r.from_col}->{r.to_col}"
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


@dataclass
class OntologyContext:
    """本次问题命中的语义子图 + 约束。

    字段刻意保持「已过权限」：进这里的东西必须是当前角色看得见的
    （术语/指标在 resolver 里已过指标级与列级 ACL，关系也过了列级扫描）。
    """

    terms: list[Term] = field(default_factory=list)
    metrics: list[Metric] = field(default_factory=list)
    relations: list[Relation] = field(default_factory=list)
    #: 本次**同时命中两端**的互斥对：`[{"a","b","reason"}]`（只提示、不拒答）。
    conflicts: list[dict] = field(default_factory=list)
    #: 术语 id -> 父链渲染片段（由近及远，最多 3 层）。没上级的术语**不建键**。
    hierarchy: dict[str, list[str]] = field(default_factory=dict)
    #: 本次命中表之间的关联（一跳）。给程序侧做连表提示 / SQL 校验；
    #: ⚠️ 提示词文本这一步仍用 `relations`（切换要灰度）。
    join_paths: list[Relation] = field(default_factory=list)
    #: 本次命中明确指向的表（小写裸表名）。观测/调试用，也决定 `join_paths` 的选取。
    table_hints: list[str] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not self.terms and not self.metrics

    def to_dict(self) -> dict:
        """稳定形状，供日志 / 审计 / 运营视图消费。

        🔴 只给 id / 名字 / 来源与连接关系——⛔ 不含 `definition` / `expr` /
        `sql_fragment`：这个对象会进日志和运营屏，**没有列级权限扫描**，
        与 `GET /semantic/graph` 只下发画图字段是同一个口径。
        """
        return {
            "terms": [
                {"id": t.id, "name": t.name, "pack_id": t.pack_id or ""}
                for t in self.terms
            ],
            "metrics": [
                {"id": m.id, "name": m.name, "pack_id": getattr(m, "pack_id", "") or ""}
                for m in self.metrics
            ],
            "relations": [
                {"from_col": r.from_col, "to_col": r.to_col,
                 "join_type": r.join_type or ""}
                for r in self.relations
            ],
            "conflicts": [
                {"a": c.get("a", ""), "b": c.get("b", ""),
                 "reason": c.get("reason", "")}
                for c in self.conflicts
            ],
            "hierarchy": {k: list(v) for k, v in self.hierarchy.items()},
            "join_paths": [
                {"from_col": r.from_col, "to_col": r.to_col,
                 "join_type": r.join_type or ""}
                for r in self.join_paths
            ],
            "table_hints": list(self.table_hints),
        }


def render_prompt(ctx: OntologyContext, *, join_paths_only: bool = False) -> str:
    """把本体上下文渲染成可注入 LLM 提示词的文本。

    `join_paths_only=True` 是**本体增强（实验）**模式：关联列表只给「本次命中表」
    的一跳子图，而不是全量关系。关闭模式（默认）逐字保持历史输出——
    `test_semantic_metric_standard.py` 与 `test_semantic_exclusions.py`
    都逐字节钉着这段文本的形状。
    """
    if ctx.is_empty():
        return ""

    lines = ["## 语义上下文（已匹配的业务定义，优先使用）", ""]

    if ctx.terms:
        lines.append("### 匹配的业务术语")
        for term in ctx.terms:
            lines.append(f"- **{term.name}**：{term.definition or term.sql_fragment[:80]}")
            if term.sql_fragment:
                lines.append(f"  SQL 片段: `{term.sql_fragment}`")
            # 层级：命中子术语时把父链带上；⛔ 没设上级 ⇒ 一个字都不多。
            chain = ctx.hierarchy.get(term.id) or []
            if chain:
                lines.append("  上级：" + " / ".join(chain))
        lines.append("")

    if ctx.metrics:
        lines.append("### 匹配的业务指标")
        for metric in ctx.metrics:
            lines.append(f"- **{metric.name}**：表达式 `{metric.expr}`")
            if metric.default_table:
                lines.append(f"  默认表: `{metric.default_table}`")
            if metric.default_filter:
                lines.append(f"  默认过滤: `{metric.default_filter}`")
            # A3：声明过才写这两行 —— 没声明的指标提示词逐字节不变。
            if getattr(metric, "time_column", ""):
                lines.append(f"  时间列: `{metric.time_column}`")
            if getattr(metric, "group_columns", None):
                lines.append(f"  可分组列: `{'`, `'.join(metric.group_columns)}`")
        lines.append("")

    _relations = ctx.join_paths if join_paths_only else ctx.relations
    if _relations:
        lines.append("### 本次相关的表关联关系" if join_paths_only else "### 已知表关联关系")
        for rel in _relations:
            lines.append(f"- `{rel.from_col}` → `{rel.to_col}` ({rel.join_type})")
        lines.append("")

    # 互斥约束：**没有就算**（空 ⇒ 提示词逐字节不变，不需要开关）
    if ctx.conflicts:
        lines.append("### ⚠️ 互斥约束（同一对象不能同时属于两者）")
        for c in ctx.conflicts:
            line = f"- **{c['a']}** × **{c['b']}**"
            if c.get("reason"):
                line += f"：{c['reason']}"
            lines.append(line)
        lines.append("")

    lines.append("**注意**：如果上述定义中的列名不存在于 Schema，请忽略该条定义。")
    return "\n".join(lines)

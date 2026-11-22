"""节点标签（E5）：按**领域包自带的规则**给结果图里的节点打「涉诈/风险」标。

## 为什么不复用语义层指标

语义层的指标是**全局聚合**（「本月被骗金额」这种），而标签要回答的是
「**这个号码/这个账户**算不算高频、算不算夜间活跃」——是**逐节点**判定。
⇒ 规则只能跟着领域包走，⛔ 不是把 `Metric` 拼出来复用。

## 三条红线

1. **只读**：规则 SQL 走 `gates.run_step` 那套闸（单语句 + 只读 + ACL 后 schema +
   成本闸 + RLS + 出口裁列），⛔ 不是自己 `executor.execute`。
2. **确定性**：给定图 + 库，标签一定一样；⛔ 不调模型、不猜。
3. **三态**：`evaluated=false`（没跑，如无执行器/被闸门拒）≠「跑了但 0 条」。
   界面必须能区分（否则「没查」会被读成「干净」）。

## 规则从哪来

`DomainPack.label_rules`（平台代码里声明，租户只能整体开关，⛔ 不能改阈值）。
规则只认**本次图里出现的节点值**（`IN (...)` 分批），不做全表扫描。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

__all__ = [
    "LabelRule",
    "NIGHT_EXPR",
    "definitions",
    "evaluate",
    "night_expr",
    "node_value",
    "not_evaluated",
    "render_sql",
]

#: 一条规则一次最多查多少个节点值（分批），以及最多几批。
#: 🔴 超出**不静默截断**：记进 `skipped`，界面显示「本次只判了前 N 个」。
CHUNK = 200
MAX_CHUNKS = 8

#: 夜间口径（22:00–05:59）。方言不同 ⇒ 表达式不同；认不出的方言回落 MySQL 写法，
#: 由闸门层的 SQL 校验兜底（不是靠这里猜）。
#: 🔴 列名是占位：公安流水叫 `transfer_time`、金融交易叫 `txn_at` —— 写死一个列名的
#: 后果是另一领域的规则**每次都被闸门拒**（或者更糟：列存在但语义不同，标签全错）。
NIGHT_EXPR = {
    "mysql": "HOUR({col}) >= 22 OR HOUR({col}) < 6",
    "postgres": "EXTRACT(HOUR FROM {col}) >= 22 OR EXTRACT(HOUR FROM {col}) < 6",
    "sqlite": ("CAST(strftime('%H', {col}) AS INTEGER) >= 22"
               " OR CAST(strftime('%H', {col}) AS INTEGER) < 6"),
}


def night_expr(dialect: str, col: str = "transfer_time") -> str:
    d = str(dialect or "").strip().lower()
    return NIGHT_EXPR.get(d, NIGHT_EXPR["mysql"]).format(col=col or "transfer_time")


@dataclass(frozen=True)
class LabelRule:
    """一条逐节点判定规则。

    `sql` 里必须含 `{nodes}`（由代码渲染成**引号转义后的** IN 列表），可选 `{night}`。
    结果列固定叫 `node_value` / `metric_value`（后者是数值，拿来和 `threshold` 比）。
    """

    key: str
    label: str
    node_type: str
    threshold: float
    unit: str
    sql: str
    note: str = ""
    #: `{night}` 里用的时间列（各领域自己的流水表名不同）。
    time_col: str = "transfer_time"


def node_value(node_id: str) -> str:
    """`account:6220…` → `6220…`；没有前缀就原样返回。"""
    return node_id.split(":", 1)[1] if ":" in node_id else node_id


def _quote(value: str, dialect: str) -> str:
    """字面量渲染走 sqlglot（⛔ 不做字符串拼接式转义）。"""
    import sqlglot
    from sqlglot import exp

    try:
        return exp.Literal.string(str(value)).sql(dialect=dialect or None)
    except Exception:  # noqa: BLE001 —— 渲染失败就退回双写单引号（MySQL 标准）
        logger.warning("研判图谱标签：字面量渲染失败，回落双写转义：%r", value)
        return "'" + str(value).replace("'", "''") + "'"


def render_sql(rule: LabelRule, values: list[str], *, dialect: str = "") -> str:
    """把规则 SQL 渲染成可执行的一条（`{nodes}` → 字面量 IN 列表）。"""
    d = str(dialect or "").strip().lower() or "mysql"
    night = night_expr(d, rule.time_col)
    in_list = ", ".join(_quote(v, d) for v in values)
    return rule.sql.format(nodes=in_list, night=night)


def not_evaluated(reason: str) -> dict:
    """没判（开关关 / 没规则 / 没执行器）时的空结果。

    🔴 与「判了但 0 命中」形状相同、语义相反 ⇒ 界面必须读 `evaluated` 分档。
    """
    return {"defs": [], "hits": [], "evaluated": False,
            "skipped": [{"key": "", "reason": reason}]}


def definitions(rules: tuple[LabelRule, ...]) -> list[dict]:
    """给界面/说明用的口径定义（⛔ 不下发 SQL：规则属于平台）。"""
    return [{"key": r.key, "label": r.label, "node_type": r.node_type,
             "threshold": r.threshold, "unit": r.unit, "note": r.note}
            for r in rules]


def _ok(state: str) -> bool:
    return state in ("ok", "empty", "truncated")


def evaluate(rules: tuple[LabelRule, ...], nodes: list[dict], *,
             gate_ctx: Any) -> dict:
    """给 `nodes` 打分。返回 `{"defs", "hits", "evaluated", "skipped"}`。

    - `hits`：`[{node_id, key, label, value, threshold, unit, rule}]`，按值降序；
    - `evaluated=false` + `skipped` 非空 ⇒ 没真正判（无执行器 / 闸门拒 / 无规则）；
    - 只有 `value >= threshold` 才记命中（单档，⛔ 不分高/中/低）。
    """
    out: dict = {"defs": definitions(rules), "hits": [], "evaluated": False,
                 "skipped": []}
    if not rules:
        out["skipped"].append({"key": "", "reason": "本领域包没有标签规则"})
        return out
    executor = getattr(gate_ctx, "executor", None) if gate_ctx is not None else None
    if executor is None:
        out["skipped"].append({"key": "", "reason": "执行器未配置，本次未判标签"})
        return out

    values_by_type: dict[str, list[str]] = {}
    for n in nodes:
        ntype = str(n.get("type") or "")
        values_by_type.setdefault(ntype, []).append(node_value(str(n.get("id") or "")))

    from .gates import run_step
    from .step import Step

    dialect = str(getattr(gate_ctx, "dialect", "") or "")
    ran = False
    seen: set[tuple[str, str]] = set()
    for idx, rule in enumerate(rules):
        values = sorted({v for v in values_by_type.get(rule.node_type, []) if v})
        if not values:
            continue
        chunks = [values[i:i + CHUNK] for i in range(0, len(values), CHUNK)]
        if len(chunks) > MAX_CHUNKS:
            out["skipped"].append({
                "key": rule.key,
                "reason": f"{rule.label}：本次图里有 {len(values)} 个节点，"
                          f"只判了前 {CHUNK * MAX_CHUNKS} 个",
            })
            chunks = chunks[:MAX_CHUNKS]
        for ci, chunk in enumerate(chunks):
            sql = render_sql(rule, chunk, dialect=dialect)
            outcome = run_step(
                Step(purpose=f"标签·{rule.label}", sql=sql, params={}),
                gate_ctx, step_id=-1 - idx)
            if not _ok(outcome.state):
                out["skipped"].append({
                    "key": rule.key,
                    "reason": f"{rule.label}：{outcome.message or outcome.state}",
                    "code": outcome.code or outcome.state,
                })
                break
            ran = True
            for row in outcome.rows:
                key = str(row.get("node_value") or "")
                try:
                    value = float(row.get("metric_value"))
                except (TypeError, ValueError):
                    continue
                if not key or value < float(rule.threshold):
                    continue
                hit_key = (f"{rule.node_type}:{key}", rule.key)
                if hit_key in seen:
                    continue
                seen.add(hit_key)
                out["hits"].append({
                    "node_id": hit_key[0], "key": rule.key, "label": rule.label,
                    "value": value, "threshold": float(rule.threshold),
                    "unit": rule.unit, "rule": rule.note,
                    "chunk": ci,
                })
    out["evaluated"] = ran
    out["hits"].sort(key=lambda h: (h["node_id"], h["key"]))
    return out

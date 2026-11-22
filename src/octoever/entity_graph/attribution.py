"""研判失败的**单主因归因**（E4）：五档 + `unknown` 兜底。

## 为什么必须"单一主因"

归因是给排期用的：哪一档占得多，下一批就修哪一档。若一条失败同时记进两个桶
（"表名错" + "执行失败"），分布会变成每档都占一点，失去优化指向。所以每条失败
**只归一个**档，判定顺序写死在本模块。

## 五档（与路线图 §5.3 一致）

- `schema_mapping` 表/列映射错：写错表名、列名、聚合不合法；
- `exec_error` SQL 语法 / 参数绑定 / 执行失败：占位符与 `params` 不齐、非只读、库报错；
- `produce_shape` `produces` 形状错：端点类型 / `kind` / 属性 / 指向不存在的节点；
- `budget` 预算耗尽：步数 / 跳数 / 时间（含被平台夹断的 `nodes` 上限）；
- `drift` 模型偏航：没按输出契约作答（非法 JSON、"finished" 结构错）。
- `unknown` **不是第六档业务原因**，是"有失败但现有信号归不了因"的兜底
  （政策拦截 RLS/成本/熔断、schema 降级、执行器未配置…）。⛔ 别把它并进任何一档。

## 三条静默失效面（都要靠用例钉住）

1. **成功步被归因** ⇒ 空结果不是失败，把它算进任何桶都会让分布凭空变大；
2. **降级态仍判「表不存在」** ⇒ schema 没读全时，"unknown column" 不可信，
   必须落 `unknown`（与 O-6 同一条纪律）；
3. **政策拦截被算成"模型写错"** ⇒ 成本闸/熔断/RLS 拒绝不是 SQL 的问题，
   修提示词修不掉它，归进 `exec_error` 会让优化方向跑偏。
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "CAUSES",
    "CAUSE_BUDGET",
    "CAUSE_DRIFT",
    "CAUSE_EXEC",
    "CAUSE_SCHEMA",
    "CAUSE_SHAPE",
    "CAUSE_UNKNOWN",
    "LABELS",
    "attach",
    "classify_step",
    "summarize",
]

CAUSE_SCHEMA = "schema_mapping"
CAUSE_EXEC = "exec_error"
CAUSE_SHAPE = "produce_shape"
CAUSE_BUDGET = "budget"
CAUSE_DRIFT = "drift"
CAUSE_UNKNOWN = "unknown"

#: **固定顺序**：同时用于计数表的排序与"并列时的主因取舍"（⛔ 用 dict 顺序会随写法漂）。
CAUSES = (CAUSE_SCHEMA, CAUSE_EXEC, CAUSE_SHAPE, CAUSE_BUDGET, CAUSE_DRIFT, CAUSE_UNKNOWN)

LABELS = {
    CAUSE_SCHEMA: "表/列映射错",
    CAUSE_EXEC: "SQL 执行失败",
    CAUSE_SHAPE: "produces 形状错",
    CAUSE_BUDGET: "预算耗尽",
    CAUSE_DRIFT: "模型偏航",
    CAUSE_UNKNOWN: "归不了因",
}

#: 执行期闸门 → 归因。`shape` 另按 code 细分（见 `_BY_SHAPE_CODE`）。
_BY_GATE = {
    "schema": CAUSE_SCHEMA,
    "bind": CAUSE_EXEC,
    "readonly": CAUSE_EXEC,
    "executor": CAUSE_EXEC,
    "depth": CAUSE_BUDGET,
    "budget": CAUSE_BUDGET,
    # ⛔ rls / cost / breaker / output 不在这里：政策拦截与权限裁剪不是 SQL 的问题
}

#: `gate="shape"`（`StepError`）的 code → 归因。判定只看 code，不看 message 文案
#: （文案会被人改，改了归因就静默漂）。改 `step.py` 的 code 集合要同改这里与用例。
_BY_SHAPE_CODE = {
    "bad_produces": CAUSE_SHAPE,
    "bad_endpoint": CAUSE_SHAPE,
    "bad_kind": CAUSE_SHAPE,
    "bad_attrs": CAUSE_SHAPE,
    "unknown_node": CAUSE_SHAPE,
    "bad_sql": CAUSE_EXEC,
    "bad_params": CAUSE_EXEC,
    "not_select": CAUSE_EXEC,
    "bad_shape": CAUSE_DRIFT,
    "bad_json": CAUSE_DRIFT,
    "bad_finish": CAUSE_DRIFT,
}

#: `gate="output"` 里"模型声明的列不在结果里"是 produces 写错；ACL 裁剪不是。
_BY_OUTPUT_CODE = {
    "missing_output_col": CAUSE_SHAPE,
}

#: 终止原因 → 档（仅当没有任何失败步时用于 run 级归因）。
_BY_REASON = {"depth": CAUSE_BUDGET, "steps": CAUSE_BUDGET,
              "time": CAUSE_BUDGET, "nodes": CAUSE_BUDGET}

_FAILED_STATES = ("denied", "failed")


def classify_step(step: dict, *, schema_degraded: bool = False) -> tuple[str, str]:
    """一步 → `(cause, detail)`。`cause == ""` = 无需归因（成功/空结果/截断）。

    🔴 先判状态再判闸门：`ok` / `empty` / `truncated` 一律不归因 —— 空结果是
    「查了没有」，不是失败。⛔ 别因为 `row_count == 0` 就落任何桶。
    """
    state = str(step.get("state") or "")
    if state not in _FAILED_STATES:
        return "", ""
    gate = str(step.get("gate") or "").lower()
    code = str(step.get("code") or "")
    message = str(step.get("message") or "")

    if gate == "shape":
        cause = _BY_SHAPE_CODE.get(code, CAUSE_UNKNOWN)
    elif gate == "output":
        cause = _BY_OUTPUT_CODE.get(code, CAUSE_UNKNOWN)
    else:
        cause = _BY_GATE.get(gate, CAUSE_UNKNOWN)
    # `no_executor` = 平台没配执行器，不是 SQL 的问题（同一条"政策/平台不算模型错"）。
    if gate == "executor" and code == "no_executor":
        cause = CAUSE_UNKNOWN

    # 🔴 降级态：schema 没读全，"表/列不存在"是**不可核实**的判定 ⇒ 一律 unknown。
    #    与 O-6「未知 ≠ 不存在」同一条纪律；⛔ 别把降级期的 schema_mapping 当真。
    if cause == CAUSE_SCHEMA and schema_degraded:
        return CAUSE_UNKNOWN, ("schema 降级（表结构未完整读取）⇒ 表/列判定不可信；"
                               + message[:200])
    detail = message[:200]
    if cause == CAUSE_UNKNOWN and not detail:
        detail = f"闸门 {gate or '?'} / 代码 {code or '?'} 无对应归因"
    return cause, detail


def attach(steps: list[dict], *, schema_degraded: bool = False) -> list[dict]:
    """给每一步**追加** `cause` / `cause_detail`，返回**副本列表**（不改入参）。

    `cause == ""` 表示这一步不需要归因；界面按"有值才显示徽标"处理。
    """
    out: list[dict] = []
    for step in steps or []:
        item = dict(step)
        item["cause"], item["cause_detail"] = classify_step(
            step, schema_degraded=schema_degraded)
        out.append(item)
    return out


def summarize(steps: list[dict], *, reason: str = "", message: str = "",
              schema_degraded: bool = False) -> dict[str, Any]:
    """整轮归因：`{primary, counts, total, items}`。

    - `primary`：条数最多的档；**并列按 `CAUSES` 顺序**取第一个（结果可复现）；
    - 没有任何失败步时看终止原因：预算类 ⇒ `budget`；`model_error` ⇒ `unknown`；
      `complete` ⇒ `""`（这轮不是失败）；
    - `items`：逐条 `{step_id, cause, detail}`，供评估与界面定位到步。
    """
    items: list[dict] = []
    counts: dict[str, int] = {}
    for step in steps or []:
        cause, detail = classify_step(step, schema_degraded=schema_degraded)
        if not cause:
            continue
        counts[cause] = counts.get(cause, 0) + 1
        items.append({"step_id": step.get("step_id"), "cause": cause, "detail": detail})

    if not counts:
        run_cause = _BY_REASON.get(str(reason or ""))
        if run_cause is None and str(reason or "") == "model_error":
            run_cause = CAUSE_UNKNOWN
        if run_cause:
            counts[run_cause] = 1
            items.append({"step_id": None, "cause": run_cause,
                          "detail": (message or "终止原因：" + str(reason))[:200]})

    primary = ""
    best = 0
    for cause in CAUSES:                      # 固定顺序 ⇒ 并列时结果确定
        n = counts.get(cause, 0)
        if n > best:
            primary, best = cause, n
    return {
        "primary": primary,
        "counts": {c: counts[c] for c in CAUSES if counts.get(c)},
        "total": sum(counts.values()),
        "items": items,
    }

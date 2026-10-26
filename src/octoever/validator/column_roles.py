"""列的角色：**度量 / 维度 / 时间 / 标识**（账本 O-9）。

## 为什么需要它

校验器过去只判「列存不存在」。`SUM(case_id)`、`AVG(delete_mark)` 这类写法**列是真的**，
所以一路放行，SQL 也跑得通，返回一个看起来像结果的数字 —— 比幻觉列名更危险，
因为幻觉会报错、会被修复，语义错的聚合**不会**。

## 角色从哪来（两层，人工在第二层）

1. **自动推断（零人工，覆盖大多数）**——`TableInfo.columns` 本来就带
   `{name, type, nullable, primary_key, comment}`，`TableInfo.foreign_keys` 也在：

   | 判据 | 角色 |
   |---|---|
   | 主键列 | `key` |
   | 外键列 | `key` |
   | 数值类型（int / decimal / float …） | `measure` |
   | 日期时间类型 | `time` |
   | 其余（字符 / JSON / 枚举 …） | `dimension` |

2. **人工覆盖**——字段标注里的 `role`（见 `utils/column_annotations.py`）。
   自动层看不出「长得像数值、其实是编号或标记」的列：`delete_mark`(0/1)、
   `status`(1/2/3)、视图里没标主键的 `case_id`。这类只能人标。

⚠️ 自动推断**不碰提示词**（零缓存影响）；只有人工标过的列才会在提示词里多一句。

## 调用方须知

`build_role_map()` 只收录**本次真正内省到**的表。内省失败的表不在 map 里 ⇒
校验器查不到角色 ⇒ 一律放行（与 O-6 同一套「未知 ≠ 存在」的口径，宁漏不误）。
"""

from __future__ import annotations

from typing import Any

#: 可以安全参与 SUM / AVG 的类型（只看基名，括号里的精度忽略）。
NUMERIC_TYPES = frozenset({
    "int", "integer", "tinyint", "smallint", "mediumint", "bigint",
    "decimal", "numeric", "number", "float", "double", "real", "bit",
    "money", "smallmoney", "serial", "bigserial", "binary_float", "binary_double",
})

#: 日期时间类型（求和永远没意义，但 MAX/MIN 有意义 ⇒ 只拦 SUM/AVG 那一类）。
TEMPORAL_TYPES = frozenset({
    "date", "datetime", "timestamp", "timestamptz", "time", "timetz",
    "year", "interval",
})

#: 这些聚合必须作用在「度量」上。⚠️ MAX / MIN / COUNT 不在其中 —— 它们对任何类型都有意义。
AGGREGATES_REQUIRING_MEASURE = frozenset({
    "sum", "avg", "mean", "stddev", "stddev_pop", "stddev_samp",
    "variance", "var_pop", "var_samp", "median",
})

ROLE_LABELS = {
    "measure": "度量列",
    "dimension": "维度列",
    "time": "时间列",
    "key": "标识列（主键 / 外键）",
}


def _type_base(value: Any) -> str:
    """`VARCHAR(64)` → `varchar`；`int(11) unsigned` → `int`。"""
    s = str(value or "").strip().lower()
    for sep in ("(", " "):
        idx = s.find(sep)
        if idx > 0:
            s = s[:idx]
    return s


def classify(column: dict, is_fk: bool = False) -> str:
    """单列自动推断。⛔ 人工覆盖**不**在这一层做（见 `build_role_map`）。"""
    if column.get("primary_key") or is_fk:
        return "key"
    base = _type_base(column.get("type"))
    if base in TEMPORAL_TYPES:
        return "time"
    if base in NUMERIC_TYPES:
        return "measure"
    return "dimension"


def build_role_map(tables_info, overrides: dict | None = None) -> dict[str, dict[str, str]]:
    """`{表名(小写): {列名(小写): 角色}}`。

    - 表名同时登记 `qualified_name` 与裸名（单库两者相同；跨库 SQL 用 `db.table`）。
    - `overrides` = 标注全量（`{table: {column: {role, …}}}`）；**只认四种角色值**，
      其余当没标（拼错的值不该改变判断）。
    """
    roles: dict[str, dict[str, str]] = {}
    overrides = overrides or {}
    for t in tables_info or ():
        fk_cols = {str(fk.get("column") or "").strip().lower()
                   for fk in (getattr(t, "foreign_keys", None) or [])}
        col_roles: dict[str, str] = {}
        for c in (getattr(t, "columns", None) or []):
            name = str(c.get("name") or "").strip()
            if not name:
                continue
            col_roles[name.lower()] = classify(c, is_fk=name.lower() in fk_cols)
        for key in {t.qualified_name.lower(), t.name.lower()}:
            roles.setdefault(key, {}).update(col_roles)

    apply_overrides(roles, overrides)
    return roles


def apply_overrides(roles: dict, overrides: dict | None = None) -> None:
    """把标注里的 `role` 盖到自动推断结果上（原地改 `roles`）。

    🔴 **只覆盖已存在的表/列** —— 表不在本次内省结果里就跳过（未知表不参与判断），
    列不在表里也跳过。理由是列级 ACL：`pipeline` 传给这里的必须已经按角色裁过，
    这里再「补」一列等于把被裁掉的列名带回来。
    """
    for table, cols in (overrides or {}).items():
        if not isinstance(cols, dict):
            continue
        target = roles.get(str(table).strip().lower())
        if target is None:
            continue
        for column, rec in cols.items():
            if not isinstance(rec, dict):
                continue
            role = str(rec.get("role") or "").strip().lower()
            key = str(column).strip().lower()
            if role in ROLE_LABELS and key in target:
                target[key] = role

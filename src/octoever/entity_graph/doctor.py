"""启动体检（B3）：领域包假设的表/码表接线，在当前数据源里还在不在。

## 三条口径

1. 🔴 **只报缺、不阻断**：研判图谱不依赖固定表（模型自由写 SQL），体检缺失只说明
   「这套口径假定的表没看到」。所以状态是 `ok / partial / unknown`，
   ⛔ 不是「拒绝启动」——拒绝启动会把「换了一个库」变成「功能坏了」。
2. 🔴 **未知 ≠ 缺失**：schema 整体降级（`degraded`）或单表读取失败
   （`unknown_tables`）时，对应项记为未知，⛔ 不写进 `missing`。
   否则一次元库抖动会让体检页红一片，而真正的问题被淹没。
3. 🔴 **只认 ACL 后的白名单**：体检读的就是本次请求那份 `SchemaSnapshot`。
   被列级权限藏起来的列会表现为「缺」——这是正确行为（该用户确实看不到），
   但要在 `action` 里说清「可能是权限裁剪，不是库缺列」。

⛔ 这里不连库、不写 SQL：输入是已经取好的 schema 快照，和研判本身同一份。
"""

from __future__ import annotations

from typing import Any

from .domain_pack import DomainPack, get_pack

__all__ = ["check"]


def _lower_set(names) -> set[str]:
    return {str(n or "").strip().lower() for n in names or () if str(n or "").strip()}


def _table_seen(name: str, seen: set[str]) -> bool:
    """表名比对：大小写不敏感，且允许快照里带库名前缀（`db.table`）。

    ⛔ 不做模糊匹配（`case_*` 命中 `case_info`）——那会把「缺表」报成「有表」，
    而体检的全部价值就是发现缺失。
    """
    n = str(name or "").strip().lower()
    if not n:
        return False
    if n in seen:
        return True
    return any(t.rsplit(".", 1)[-1] == n for t in seen)


def _column_seen(table: str, column: str, schema: Any) -> bool:
    """列是否在快照里。`schema.columns` 以 `qualified_name.lower()` 为键。"""
    col = str(column or "").strip().lower()
    if not col:
        return False
    for key, cols in (getattr(schema, "columns", None) or {}).items():
        if key.rsplit(".", 1)[-1] != str(table or "").strip().lower():
            continue
        if col in {str(c or "").strip().lower() for c in cols}:
            return True
    return False


def _item(kind: str, table: str, column: str, action: str) -> dict:
    return {"kind": kind, "table": table, "column": column, "action": action}


def check(schema: Any, pack: DomainPack | None = None) -> dict:
    """按 `schema` 体检 `pack`，返回给人看/给前端渲染的报告。

    `schema` 是 `gates.SchemaSnapshot`（已裁列级权限）。`pack` 缺省用默认包 ——
    调用方应当传 `resolve_pack(tenant_id)`，否则体检的会是「平台默认」而不是
    「这个空间实际在用的那套口径」。
    """
    p = pack or get_pack(None)
    report: dict[str, Any] = {
        "pack": {"pack_id": p.pack_id, "label": p.label, "version": p.version,
                 "nodes": len(p.nodes), "edges": len(p.edges)},
        "status": "ok",
        "missing": [],
        "checked": {"tables": 0, "columns": 0},
        "degraded": None,
    }
    degraded = getattr(schema, "degraded", None)
    if degraded:
        # 整体降级 ⇒ 什么都判不了。⛔ 不能把「判不了」写成「缺」。
        report["status"] = "unknown"
        report["degraded"] = degraded
        return report

    seen = _lower_set(getattr(schema, "table_names", None))
    unknown = _lower_set(getattr(schema, "unknown_tables", None))
    missing: list[dict] = []

    for table in p.primary_tables:
        report["checked"]["tables"] += 1
        if _table_seen(table, seen) or _table_seen(table, unknown):
            continue
        missing.append(_item(
            "table", table, "",
            f"当前数据源没有 `{table}`：确认选对了数据源；若用的是自己的库，"
            f"可忽略（研判按实际表结构走），或在空间配置里换一个领域包"))

    for table, column, dict_table, dict_column in p.dict_bindings:
        report["checked"]["columns"] += 1
        if not _table_seen(table, seen) or not _table_seen(dict_table, seen):
            # 表本身已经报过/未知 —— 再报列只会让同一件事出现三遍。
            continue
        if not _column_seen(table, column, schema):
            missing.append(_item(
                "column", table, column,
                f"`{table}.{column}` 不在可见列里：若被列级权限裁剪，请给该角色放行；"
                f"否则类型口径（`{dict_table}.{dict_column}`）聚不出来"))
        elif not _column_seen(dict_table, dict_column, schema):
            # ⚠️ 文案里⛔ 写死某个领域的说法（"案件类型"之类）：这条提示对每个领域
            # 都要成立（E1b 加金融时，原句会让管理员去找一个不存在的东西）。
            missing.append(_item(
                "column", dict_table, dict_column,
                f"`{dict_table}.{dict_column}` 不在可见列里：若被列级权限裁剪，请给该角色放行；"
                f"否则 `{table}.{column}` 只能看到裸码，按码表分类的题聚不出可读口径"))

    report["missing"] = missing
    report["status"] = "partial" if missing else "ok"
    return report

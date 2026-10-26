"""悬挂引用：配置指向了**已经不存在的表 / 字段**（账本 O-10#3）。

## 为什么需要

语义层的术语 / 指标 / 关联、以及字段标注，都是**手写进去的名字**。表被删了、列改名了，
这些配置不会跟着变 —— 它们照旧拼进提示词，让模型去用一个不存在的列，或者把一句正确的
业务口径绑到一张早就没了的表上。SQL 生成时才会报错，而那时已经花了 token、也看不出根因。

## 判据只认「确定」的两个形状（宁漏不误）

1. **明确的表名**：指标 `default_table`、关联 `from_col/to_col`、标注的键 —— 这些位置
   写的就是表名，不在当前表结构里 ⇒ 悬挂。
2. **`表.列` 对**：`orders.status` 这种两段式。只有当**前半段是已知表**时才判
   （后半段不是它的列 ⇒ 悬挂）。前半段不是已知表的一律跳过：它可能是 `库.表`、
   表别名、或者字符串里的巧合 —— 判了就是误报。

⛔ **不判**：裸列名（`status = 'paid'` 里的 `status`）—— 与 SQL 关键字 / 字符串值分不开。

## 扫描范围必须说出来

扫描靠**连接器缓存内省**，可能扫不全（某个数据源连不上、实例级数据源没选库）。
「扫了 0 张表」和「扫了 200 张表、一处悬挂都没有」在界面上**长得一样**，
所以接口必须同时回 `scan.failures`，界面必须显示「有 N 个数据源没扫到」。
空结果 ≠ 安全 —— 这是本仓反复踩的那条线。
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

#: `表.列` 两段式（允许反引号 / 引号包裹、允许点号两侧空格）。收汉字。
_PAIR_RE = re.compile(
    r"[`\"\[]?([A-Za-z_一-鿿][\w$一-鿿]*)[`\"\]]?\s*\.\s*"
    r"[`\"\[]?([A-Za-z_一-鿿][\w$一-鿿]*)[`\"\]]?"
)


def _clean(name: str) -> str:
    return str(name or "").strip().strip("`\"[]").lower()


def _bare(name: str) -> str:
    """`db.orders` → `orders`；`orders` → `orders`。"""
    return _clean(name).rsplit(".", 1)[-1]


def _db_names(item: dict) -> list[str]:
    """一个数据源要内省哪些库。顺序：自身库名 → 多库选择 → 表范围里出现过的库。"""
    out: list[str] = []

    def push(value):
        v = str(value or "").strip()
        if v and v not in out:
            out.append(v)

    push(item.get("db_name"))
    for n in item.get("db_selection") or ():
        push(n)
    for n in (item.get("table_scope") or {}).keys():
        push(n)
    return out


def collect_schema(tenant_id: str) -> tuple[dict[str, set[str]], list[dict]]:
    """当前表结构 `{表名小写: {列名小写}}` + 扫不到的数据源 `[{datasource, reason}]`。

    走连接器缓存（`use_cache=True`）：这是体检用的旁路，⛔ 不该为了它把库再内省一遍。
    多个库里有同名表时**并集**处理（⚠️ 宁漏不误：并集只会让悬挂判定更保守）。
    """
    from ..api.deps import get_connector
    from ..utils.datasource_store import get_datasource_store

    schema: dict[str, set[str]] = {}
    failures: list[dict] = []
    try:
        items = get_datasource_store().list(tenant_id)
    except Exception as e:  # noqa: BLE001 读不到数据源清单 = 整段扫不了，必须报出来
        logger.warning(f"悬挂检测：读取数据源清单失败: {e}")
        return {}, [{"datasource": "(数据源清单)", "reason": f"读取失败：{str(e)[:120]}"}]

    for item in items:
        label = item.get("name") or item.get("id") or "?"
        dbs = _db_names(item)
        if not dbs:
            # 实例级数据源没选库 ⇒ 这张表的引用**完全没扫**，不能说成"没问题"
            failures.append({"datasource": label, "reason": "未指定库，未扫描"})
            continue
        for db in dbs:
            try:
                conn = get_connector(tenant_id, item.get("id"), db)
                tables = conn.get_all_tables_info(use_cache=True)
            except Exception as e:  # noqa: BLE001 单个库失败不拖垮整份体检
                logger.warning(f"悬挂检测：内省失败 ds={item.get('id')} db={db}: {e}")
                failures.append({"datasource": f"{label}/{db}", "reason": str(e)[:120]})
                continue
            for t in tables or ():
                key = _clean(getattr(t, "name", ""))
                if not key:
                    continue
                schema.setdefault(key, set()).update(
                    _clean(c.get("name")) for c in (getattr(t, "columns", None) or ())
                    if _clean(c.get("name"))
                )
    return schema, failures


def _pairs(text: str) -> list[tuple[str, str]]:
    return [(_clean(a), _clean(b)) for a, b in _PAIR_RE.findall(str(text or ""))]


def _check_pair(schema: dict[str, set[str]], table: str, column: str) -> tuple[str, str] | None:
    """`表.列` 对 → (`code`, `message`) 或 None（判不了 / 没问题）。"""
    if table not in schema:
        return None  # 前半段不是已知表 ⇒ 可能是库名 / 别名 / 巧合，不判
    if column in schema[table]:
        return None
    return ("dangling_column", f"字段 {table}.{column} 在当前表结构里不存在")


def check_metric_refs(name: str, default_table: str, expr: str,
                      schema: dict[str, set[str]], *, item_id: str = "") -> list[dict]:
    """一条指标（字段形态）的悬挂引用。

    🔴 体检与**导入预览**共用这一个函数 —— 两处各写一份必然分叉（预览说没问题、
    落地之后体检报三条，用户没法理解）。
    """
    items: list[dict] = []
    if not schema:
        return items
    table = _bare(default_table)
    if table and table not in schema:
        items.append({"id": item_id, "name": name, "code": "dangling_table", "level": "warn",
                      "message": f"默认表 {table} 在当前表结构里不存在"})
    for t, c in _pairs(expr or ""):
        hit = _check_pair(schema, t, c)
        if hit:
            items.append({"id": item_id, "name": name, "code": hit[0], "level": "warn",
                          "message": f"表达式：{hit[1]}"})
    return items


def check_term_refs(name: str, sql_fragment: str,
                    schema: dict[str, set[str]], *, item_id: str = "") -> list[dict]:
    """一条术语（字段形态）的悬挂引用（只认 `表.列` 两段式，见模块 docstring）。"""
    items: list[dict] = []
    if not schema:
        return items
    for t, c in _pairs(sql_fragment or ""):
        hit = _check_pair(schema, t, c)
        if hit:
            items.append({"id": item_id, "name": name, "code": hit[0], "level": "warn",
                          "message": f"SQL 片段：{hit[1]}"})
    return items


def check_semantic(store, schema: dict[str, set[str]]) -> list[dict]:
    """术语 / 指标 / 关联的悬挂引用。`store` 需已 `ensure_loaded()`，`schema` 由调用方扫。"""
    items: list[dict] = []
    if not schema:
        return items

    for metric in getattr(store, "metrics", None) or ():
        items.extend(check_metric_refs(metric.name, metric.default_table,
                                       getattr(metric, "expr", "") or "", schema,
                                       item_id=metric.id))

    for term in getattr(store, "terms", None) or ():
        items.extend(check_term_refs(term.name, getattr(term, "sql_fragment", "") or "", schema,
                                     item_id=term.id))

    for rel in getattr(store, "relations", None) or ():
        label = f"{getattr(rel, 'from_table', '') or getattr(rel, 'from_col', '')}"
        for side, raw in (("from_col", getattr(rel, "from_col", "")),
                          ("to_col", getattr(rel, "to_col", ""))):
            text = str(raw or "").strip()
            if "." not in text:
                continue
            table, column = text.rsplit(".", 1)
            table, column = _clean(table), _clean(column)
            if table not in schema:
                items.append({"id": getattr(rel, "id", ""), "name": label or table,
                              "code": "dangling_table", "level": "warn",
                              "message": f"关联的 {side}={text}：表 {table} 不存在"})
            elif column not in schema[table]:
                items.append({"id": getattr(rel, "id", ""), "name": label or table,
                              "code": "dangling_column", "level": "warn",
                              "message": f"关联的 {side}={text}：字段不存在"})
    return items


def check_annotations(config: dict, schema: dict[str, set[str]]) -> list[dict]:
    """字段标注指向已删表 / 已删列。

    ⚠️ 这些标注**仍然会进提示词** —— 不报出来，模型就一直被喂一个不存在的字段的业务描述。
    """
    items: list[dict] = []
    if not schema:
        return items
    for table in sorted(config or {}):
        cols = config[table]
        key = _bare(table)
        if key not in schema:
            items.append({"table": table, "column": "", "code": "dangling_table",
                          "level": "warn",
                          "message": f"这张表在当前表结构里不存在；它的标注仍会进提示词"})
            continue
        if not isinstance(cols, dict):
            continue
        for column in sorted(cols):
            if _clean(column) not in schema[key]:
                items.append({"table": table, "column": column, "code": "dangling_column",
                              "level": "warn",
                              "message": "这个字段在当前表结构里不存在；标注仍会进提示词"})
    return items

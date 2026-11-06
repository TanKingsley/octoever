"""语义层 Excel 导入的「解析 → 校验 → 报告」（账本 O-7 的前两段）。

## 为什么要单独一层

导入是**批量**动作：一次几十行，写进库之后才发现「第 7 行和第 19 行别名叫同一个词」，
用户只能人肉回滚。所以要能在**不写库**的前提下先看到结果 —— 也就是 dry-run。

🔴 **预览与真导入必须是同一份函数**（`plan_import`）。分成两套「预览时这么算、导入时那么算」
的实现必然分叉，那正是本仓踩过的「判据写了 ≠ 装置接上了」的同类坑。

## 口径

- **新增** = 名字在本空间里还没有（与 `store.add_term/add_metric` 的判重键**逐字一致**：
  精确比较，不忽略大小写、不去空白 —— 这里松一格，预览说「会新增」而落地被静默跳过）；
- **跳过（同名）** = 库里已经有这条。⛔ 导入**不覆盖**已存在的条目（覆盖会静默改掉人工
  调好的口径）；想改请走编辑界面；
- **冲突** = 别名/名字撞了**别的**条目（库里已有的，或**同一份文件里前面的行**）。
  冲突行**不落库**，逐行报出来；
- **悬挂** = 引用了当前表结构里不存在的表/列（`semantic/dangling.py` 同一份判据）。
  ⚠️ 悬挂**只报警不拦**：表可能在别的数据源、这个空间的连接也可能暂时不通 ——
  拦下来会把一次正常导入整批卡住（宁漏不误）；
- **扫不到表结构** ⇒ `scan.tables == 0`，此时**一条悬挂都不报**，但报告里必须带上
  `scan.failures`（0 张表 ≠ 没问题）。
"""

from __future__ import annotations

from ..semantic.conflicts import find_conflicts, surface_forms
from ..semantic.dangling import check_metric_refs, check_term_refs

#: 表头 → 字段。⛔ 不按列位硬读：导出文件被插过一列就整批错位（旧实现按 `row[9]`）。
TERM_COLS = {"名称": "name", "别名": "aliases", "定义": "definition",
             "SQL片段": "sql_fragment", "分组": "category", "标签": "tags"}
METRIC_COLS = {"名称": "name", "别名": "aliases", "表达式": "expr", "默认表": "default_table",
               "默认过滤": "default_filter", "格式": "format", "目标值": "target",
               "分组": "category", "定义": "definition", "发布": "published",
               "可见角色": "visible_roles",
               # SQL 型指标（表头与导出逐字一致，⛔ 改一处必须改 `routes_semantic` 的导出表头）
               "口径类型": "source_kind", "SQL": "sql_text"}


def _cell(row: tuple, cols: dict[str, int], key: str) -> str:
    idx = cols.get(key)
    if idx is None or idx >= len(row):
        return ""
    value = row[idx]
    return "" if value is None else str(value).strip()


def parse_workbook(wb) -> dict:
    """Excel → `{"terms": [...], "metrics": [...], "errors": [...]}`（纯函数，⛔ 不碰 store）。

    ⚠️ 表里没有「名称」列 ⇒ 整张表记一条 `errors`（列位全错时逐行报 40 条同样的错没意义）。
    """
    out: dict = {"terms": [], "metrics": [], "errors": []}
    for sheet, kind, known in (("术语", "terms", TERM_COLS), ("指标", "metrics", METRIC_COLS)):
        if sheet not in wb.sheetnames:
            continue
        ws = wb[sheet]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue
        header = [str(c).strip() if c is not None else "" for c in rows[0]]
        cols = {key: header.index(title) for title, key in known.items() if title in header}
        if "name" not in cols:
            out["errors"].append({"sheet": sheet, "row": 1, "code": "no_name_column",
                                  "message": f"「{sheet}」表头里没有「名称」列，这张表没有导入"})
            continue
        for offset, row in enumerate(rows[1:], start=2):
            name = _cell(row, cols, "name")
            if not name:
                continue
            item = {"kind": kind, "sheet": sheet, "row": offset,
                    **{key: _cell(row, cols, key) for key in known.values()}}
            # ⚠️ 缺列与「列在但填了空」不同：旧文件没有这两列 ⇒ 发布默认是、角色全员可见。
            item["published"] = (item["published"].lower() in ("是", "true", "1")
                                 if "published" in cols else True)
            item["visible_roles"] = ([r.strip() for r in item.get("visible_roles", "").split(",")
                                      if r.strip()] if "visible_roles" in cols else [])
            out[kind].append(item)
    return out


def plan_import(store, parsed: dict, schema: dict[str, set[str]],
                failures: list[dict] | None = None) -> tuple[dict, list[dict]]:
    """算出每一行会发生什么。**⛔ 不写库**。

    返回 `(report, decisions)`：
    - `report` 给接口/界面看（`add / skip / conflicts / dangling / scan`）；
    - `decisions` 给真导入用（只含 `action == "add"` 的载荷，顺序与文件一致）。
    """
    add = {"terms": 0, "metrics": 0}
    skip = {"terms": 0, "metrics": 0}
    conflicts: list[dict] = []
    dangling: list[dict] = []
    decisions: list[dict] = []
    errors: list[dict] = list(parsed.get("errors") or [])

    # 同一份文件内互相撞：前面已接受的行占住的词。⛔ 只按 store 查会漏掉「文件内部撞」
    claimed: dict[str, dict] = {}

    for kind, rows in (("terms", parsed.get("terms") or ()),
                       ("metrics", parsed.get("metrics") or ())):
        existing = {getattr(o, "name", "") for o in (getattr(store, kind, None) or ())}
        for item in rows:
            name = item["name"]
            if name in existing:
                skip[kind] += 1
                continue
            mine = surface_forms(name, item.get("aliases", ""))
            hits = [f"「{c['form']}」已经被{'术语' if c['kind'] == 'term' else '指标'}"
                    f"「{c['name']}」占用" for c in find_conflicts(store, name, item.get("aliases", ""))]
            for form in mine:
                other = claimed.get(form.lower())
                if other:
                    hits.append(f"「{form}」与文件第 {other['row']} 行的"
                                f"「{other['name']}」重复")
            if hits:
                conflicts.append({"sheet": item["sheet"], "row": item["row"], "name": name,
                                  "code": "alias_conflict",
                                  "message": "；".join(hits) + "。同一个词只能指向一个口径。"})
                continue
            for form in mine:
                claimed.setdefault(form.lower(), {"row": item["row"], "name": name})
            add[kind] += 1
            refs = (check_term_refs(name, item.get("sql_fragment", ""), schema)
                    if kind == "terms" else
                    check_metric_refs(name, item.get("default_table", ""),
                                      item.get("expr", ""), schema))
            dangling.extend({**d, "sheet": item["sheet"], "row": item["row"]} for d in refs)
            decisions.append(item)

    report = {
        "add": add, "skip": skip,
        "conflicts": conflicts, "dangling": dangling, "errors": errors,
        "scan": {"tables": len(schema), "failures": list(failures or [])},
    }
    return report, decisions

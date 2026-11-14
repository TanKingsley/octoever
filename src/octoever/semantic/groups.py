"""表 → 业务分组（给「表关系图谱」着色/图例用，语义层驱动）。

为什么要这一份：图谱上的分组**不能手写表名正则** —— 那样只有演示库好看，换个行业的库
全部落进「其他」。这里改成从**已有语义配置**反推：装了什么行业包（或人工配了语义），
图谱就出什么分组，⛔ 不新增一份「分组」配置让用户再维护一遍。

来源与优先级（同一张表被多个分类引用时**票数最多者胜**，并列取字典序 —— 确定性）：
1. 指标：`default_table`（`source_kind=table`）+ `sql_text` 里解析出的表（`source_kind=sql`）
2. 术语：`sql_fragment` 里 `表.列` 形式的表引用

⚠️ 本函数只回答「语义配置里提到过的表」，没提到的表**不出现在结果里** ——
前端自行回落到表名前缀（`case_*`）。⛔ 不要在这里塞一个「其他」冒充分组。
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

import sqlglot
from sqlglot import exp

# `表.列`（术语片段、过滤条件里最常见的写法）；不要求整段是合法 SQL。
_TABLE_COL = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\b")


def _base(name: str) -> str:
    """去库前缀/反引号，统一小写 —— 与前端 `baseName()` 同口径。

    ⚠️ 必须先按 `.` 切再剥引号：`` `db`.`Case_Info` `` 的首尾反引号是**各自**的，
    先 strip 只剥掉首尾两个字符，切完只剩 `Case_Info` 外面那对还在。
    """
    last = (name or "").strip().split(".")[-1]
    return last.strip().strip("`\"[]").lower()


def _tables_in_sql(sql: str) -> set[str]:
    """整条 SELECT 里的表（含 JOIN/子查询/CTE）。解析失败 ⇒ 空集，⛔ 不猜。"""
    try:
        tree = sqlglot.parse_one(sql, read="mysql")
    except Exception:  # noqa: BLE001 —— 口径是半结构化文本，解析不了就跳过
        return set()
    return {_base(t.name) for t in tree.find_all(exp.Table) if t.name}


def table_categories(terms, metrics) -> dict[str, str]:
    """返回 `{表名(小写、裸名): 分类名}`。空分类的行直接跳过（缺键 ≠ 其他）。"""
    votes: dict[str, Counter] = defaultdict(Counter)

    for m in metrics:
        cat = (getattr(m, "category", "") or "").strip()
        if not cat:
            continue
        tables: set[str] = set()
        default_table = (getattr(m, "default_table", "") or "").strip()
        if default_table:
            tables.add(_base(default_table))
        sql_text = getattr(m, "sql_text", "") or ""
        if sql_text:
            tables |= _tables_in_sql(sql_text)
        for table in tables:
            votes[table][cat] += 1

    for t in terms:
        cat = (getattr(t, "category", "") or "").strip()
        if not cat:
            continue
        fragment = getattr(t, "sql_fragment", "") or ""
        for table in {_base(m.group(1)) for m in _TABLE_COL.finditer(fragment)}:
            votes[table][cat] += 1

    return {
        table: sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        for table, counter in votes.items()
    }

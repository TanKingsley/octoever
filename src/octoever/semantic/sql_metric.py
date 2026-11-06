"""SQL 型指标（`Metric.source_kind == "sql"`）的校验与渲染 —— **纯函数，不查库、不解析 HTTP**。

## 为什么不能沿用表型指标的校验

表型指标的 `expr` 是一个**表达式**，`build_metric_sql` 把标识符逐个对照单表列白名单
（`_check_expr_identifiers`）就能收口。SQL 型指标是一整条语句：JOIN / 子查询 / CTE 都在
里面，那套"单表列白名单"根本不成立（见 `routes_metrics.py:196` 的报错文案）。

所以这里换成 **AST 判据**，四条，缺一条就等于开了一个绕过行级权限/成本闸的后门：

1. **只读**：根节点必须是查询（`Select` / `Union` / `Intersect` / `Except`），
   且全树不得出现任何 DML/DDL 节点。
2. **表都在目录里**：语句引用的每张表都必须能在数据源的表清单里找到（大小写不敏感）。
   ⚠️ **CTE 名不算表** —— `WITH t AS (...)` 里的 `t` 在 AST 里也是一个 `exp.Table`，
   不减掉它，合法语句会被判成"表不存在"（RLS 注入器踩过同一个坑）。
3. **不碰系统库**：`information_schema` / `mysql` / `performance_schema` / `sys` / `pg_catalog`。
4. **没有语句分隔符与注释**：`;` / `--` / `/*` / `#` 一律拒（注释是最省事的注入入口）。

## 时间窗口 = 占位符，不是"自动加 WHERE"

定期报告的每一期要取**不同的**时间区间。表型指标由执行器拼 `BETWEEN`；SQL 型指标
改不动用户的语句，所以约定两个占位符：

    WHERE created_at >= {{start}} AND created_at < {{end}}

🔴 **不带占位符的 SQL 型指标 ≠ "每期都一样"**：那样月度报告会连着十二个月发同一批数字，
而且**不报错**。所以渲染时反过来判 —— 调用方给了时间窗口、语句里却没有占位符 ⇒ **400**。
宁可当场拒绝，也不静默忽略。
"""

from __future__ import annotations

import re
from datetime import date, datetime

#: 时间占位符。**封闭集合**：多一个就是多一条替换路径，替换路径就是注入面。
TOKENS = ("{{start}}", "{{end}}")

#: sqlglot 的方言名 ≠ 本仓内部方言名（`postgresql` / `mariadb` / `mssql`）。
#: 🔴 与 `utils/query_cost_guard.py::_SQLGLOT_DIALECT` **同一份口径** —— 那边漏翻译过一次
#: （PG 上 `is_filtered` 恒真、成本闸从没生效，全绿），这里不再抄第二张表。
from ..utils.query_cost_guard import _SQLGLOT_DIALECT  # noqa: E402

#: 系统库：任何一条都不许出现在指标 SQL 里。
_SYSTEM_SCHEMAS = frozenset({
    "information_schema", "mysql", "performance_schema", "sys", "pg_catalog",
})

#: 注释与分隔符（先剥掉字符串字面量再判，见 `_strip_literals`）。
_FORBIDDEN_RE = re.compile(r"(;|--|/\*|#)")

#: 字符串字面量（含方言里的双引号标识符由 AST 管，这里只处理单引号）。
_LITERAL_RE = re.compile(r"'(?:[^']|'')*'")

#: 危险函数：读服务器文件 / 拖住连接 / 拿锁。只读不代表无害 ——
#: `SELECT LOAD_FILE('/etc/passwd')` 也是一条"合法的 SELECT"。
_BANNED_FUNCS = frozenset({
    "load_file", "sleep", "benchmark", "get_lock", "release_lock",
    "pg_sleep", "pg_read_file", "pg_ls_dir", "dblink", "lo_import", "lo_export",
})

#: 占位符在"保存时校验"用的假值。形状必须与真值一致（都是 `'YYYY-MM-DD'`）。
_PLACEHOLDER_PROBE = "'2000-01-01'"


class SqlMetricError(ValueError):
    """校验失败。`str(e)` 就是给用户看的那句话。"""


def _strip_literals(sql: str) -> str:
    return _LITERAL_RE.sub("''", sql)


def _dialect(name: str) -> str:
    key = (name or "").strip().lower()
    return _SQLGLOT_DIALECT.get(key, key or "mysql")


def _date_literal(raw: str, what: str) -> str:
    """与 `routes_metrics._date_literal` 同口径（那边不收非 ISO，这里也不收）。"""
    text = (raw or "").strip()
    for parser in (date.fromisoformat, datetime.fromisoformat):
        try:
            parsed = parser(text.replace("Z", "+00:00"))
            return "'" + (parsed.date() if isinstance(parsed, datetime) else parsed).isoformat() + "'"
        except ValueError:
            continue
    raise SqlMetricError(f"{what} 必须是 YYYY-MM-DD 或 ISO 时间: {raw!r}")


def _scan_comments(sql: str, *, hash_comment: bool) -> str:
    """**词法级**剥注释：字符串字面量、反引号/双引号标识符里的内容一个字节都不动。

    为什么不用正则（2026-10-30，用户：「每一条都要人工删注释太烦」）：
    `WHERE note = 'a--b'` 里的 `--` 不是注释，`WHERE tag = '#1'` 里的 `#` 也不是；
    而 `_strip_literals` 那种"先整段替换字符串再判"只在**判**的时候安全，用来**改**就会
    把字面量里的东西一起吃掉。所以这里走一遍状态机。

    🔴 `/*! ... */` 是 MySQL 的**可执行**注释（版本门控代码），剥掉等于改语义 ⇒ 直接拒，
    ⛔ 不能跟普通注释一样当空白扔掉。
    """
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":                                  # 单引号字符串（'' 是转义）
            j = i + 1
            while j < n:
                if sql[j] == "'":
                    if j + 1 < n and sql[j + 1] == "'":
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            out.append(sql[i:j])
            i = j
        elif ch in ('"', "`"):                         # 标识符：原样保留
            j = sql.find(ch, i + 1)
            j = n if j < 0 else j + 1
            out.append(sql[i:j])
            i = j
        elif sql.startswith("--", i) or (ch == "#" and hash_comment):
            j = sql.find("\n", i)
            i = n if j < 0 else j
            out.append(" ")
        elif sql.startswith("/*", i):
            if sql.startswith("/*!", i):
                raise SqlMetricError("SQL 里不能有 MySQL 可执行注释（/*! … */）")
            j = sql.find("*/", i + 2)
            if j < 0:
                raise SqlMetricError("块注释没有闭合（/* 少了 */）")
            i = j + 2
            out.append(" ")
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def normalize(sql: str, *, dialect: str = "mysql") -> str:
    """去空白、拒空、**剥注释**、剥掉结尾分号（内部分号仍然非法，见 `validate`）。

    注释在这里当场剥掉（2026-10-30）：NL2SQL 生成的 SQL 常带 `-- 说明` / `/* 口径 */`，
    让每条都去手工删一遍没人受得了。剥完的这份就是**存进去、执行、界面显示**的同一份。
    """
    text = (sql or "").strip()
    if not text:
        raise SqlMetricError("SQL 不能为空")
    low = (dialect or "").strip().lower()
    # `#` 只在 MySQL 系里是注释；PG 里它是普通字符（那里保留下来交给下面那条闸门判）
    text = _scan_comments(text, hash_comment=low in ("", "mysql", "mariadb")).strip()
    while text.endswith(";"):
        text = text[:-1].rstrip()
    if not text:
        raise SqlMetricError("SQL 不能只有分号")
    return text


def _load_sqlglot():
    try:
        import sqlglot
        from sqlglot import exp
    except Exception as e:  # pragma: no cover - 依赖缺失属于部署问题
        raise SqlMetricError(f"SQL 解析组件不可用（{type(e).__name__}），暂时不能保存 SQL 型指标") from e
    return sqlglot, exp


def validate(sql: str, tables=None, *, dialect: str = "mysql") -> str:
    """校验一条 SQL 能不能存成指标。返回规范化后的 SQL；不合法抛 `SqlMetricError`。

    `tables` 是数据源的表清单（`TableInfo` 序列，需有 `.name` / `.qualified_name`）。
    三种取值要分清：

    * `None` ⇒ **不判表是否存在**（保存时用：指标不绑数据源，保存那一刻没有目录可查）；
    * 空序列 ⇒ **一律拒绝**（给了目录却一张表都没有 = 数据源连不上，这时候放行等于没验）；
    * 非空 ⇒ 逐张表对照，不在目录里就拒。
    """
    text = normalize(sql, dialect=dialect)
    # 注释已经在 `normalize` 里剥干净了（词法级），这里剩下的分号/记号都是"真"的：
    # 内部分号 = 多条语句；非 MySQL 方言里剩下的 `#` = 不认识的记号。
    bare = _strip_literals(text)
    if ";" in bare:
        raise SqlMetricError("只能保存一条查询语句（SQL 里不能有分号）")
    if _FORBIDDEN_RE.search(bare):
        raise SqlMetricError("SQL 里不能有注释（--、/*、#）")

    sqlglot, exp = _load_sqlglot()
    probe = text
    for token in TOKENS:
        probe = probe.replace(token, _PLACEHOLDER_PROBE)
    try:
        parsed = sqlglot.parse(probe, read=_dialect(dialect))
    except Exception as e:  # noqa: BLE001 - sqlglot 的异常类型跨版本不稳定
        raise SqlMetricError(f"SQL 解析失败：{e}") from e

    parsed = [p for p in parsed if p is not None]
    if len(parsed) != 1:
        raise SqlMetricError("只能是一条查询语句")
    root = parsed[0]

    if not isinstance(root, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        raise SqlMetricError("只能保存查询语句（SELECT），不能是写操作或其他语句")

    # 全树只读：根是 SELECT 不代表里面没有 `INSERT ... RETURNING` 之类的怪东西。
    banned = tuple(getattr(exp, name) for name in (
        "Insert", "Update", "Delete", "Create", "Drop", "Alter", "Merge",
        "TruncateTable", "Command", "Transaction",
    ) if hasattr(exp, name))
    for node in root.walk():
        if isinstance(node, banned):
            raise SqlMetricError(f"SQL 里含写操作或其他非查询语句：{type(node).__name__}")

    # CTE 别名不是表（`WITH x AS (...)` 里的 x 在 AST 里也是 Table）。
    cte_names = {str(c.alias_or_name).lower() for c in root.find_all(exp.CTE)}
    cte_names.discard("")

    known: set[str] | None = None
    if tables is not None:
        known = set()
        for t in tables:
            name = (getattr(t, "name", "") or "").strip().lower()
            qual = (getattr(t, "qualified_name", "") or "").strip().lower()
            if name:
                known.add(name)
            if qual:
                known.add(qual)
        if not known:
            raise SqlMetricError("取不到数据源的表清单，无法校验这张 SQL（先确认数据源可连）")

    for node in root.find_all(exp.Func):
        # ⚠️ 两个名字都要看：`SLEEP(10)` 常被解析成 `exp.Anonymous`，它的 `sql_name()`
        # 恒为 "ANONYMOUS"，真名在 `.name` 里。只取 `sql_name()` ⇒ 黑名单**永不命中**。
        names = set()
        try:
            names.add(str(node.sql_name() or "").lower())
            names.add(str(getattr(node, "name", "") or "").lower())
        except Exception:  # noqa: BLE001 - 取不到名字就不判，别因解析细节放行或误杀
            continue
        hit = names & _BANNED_FUNCS
        if hit:
            raise SqlMetricError(f"SQL 里不能调用该函数：{sorted(hit)[0]}")

    unknown: list[str] = []
    real_tables = 0
    for node in root.find_all(exp.Table):
        name = (node.name or "").strip()
        low = name.lower()
        if not low or low in cte_names:
            continue
        real_tables += 1
        schema = (node.db or "").strip().lower()
        if schema in _SYSTEM_SCHEMAS:
            raise SqlMetricError(f"不能查系统库：{schema}.{name}")
        if known is None:                      # 保存时：只判形状，不判表是否存在
            continue
        qual = f"{schema}.{low}" if schema else ""
        if low in known or (qual and qual in known):
            continue
        unknown.append(name)
    if unknown:
        shown = "、".join(dict.fromkeys(unknown))
        raise SqlMetricError(f"这些表不在当前数据源里：{shown}（SQL 型指标只认已同步的表）")
    if real_tables == 0:
        # `SELECT @@version` / `SELECT user()` 也是"合法的 SELECT"，但它不是指标。
        raise SqlMetricError("SQL 至少要引用一张数据源里的表")

    return text


def has_period_tokens(sql: str) -> bool:
    """语句里是否声明了时间窗口占位符。"""
    text = sql or ""
    return any(token in text for token in TOKENS)


def _unwrap_date(exp, node):
    """剥掉 `CAST(... AS DATE)` / 括号，取回真正的字面量节点（取不到返回 None）。"""
    for _ in range(4):
        if isinstance(node, (exp.Cast, exp.TryCast, exp.Paren)):
            node = node.this
        else:
            break
    if isinstance(node, exp.Literal) and node.is_string:
        return node
    return None


def _iso_date(node, exp) -> tuple[str, str]:
    """返回 `(归一化日期, 原文片段)`；不是日期字面量返回 `("", "")`。

    原文片段用于**文本替换**：`'2026-09-01 00:00:00'` 归一成 `2026-09-01`，
    但改的时候要按它原本写的样子替换，否则替换不中、又不报错。
    """
    lit = _unwrap_date(exp, node)
    if lit is None:
        return "", ""
    raw = str(lit.this or "").strip()
    try:
        iso = date.fromisoformat(raw[:10]).isoformat()
    except ValueError:
        return "", ""
    if iso not in raw[:10]:
        return "", ""
    return iso, lit.sql()


def suggest_tokens(sql: str, *, dialect: str = "mysql") -> dict:
    """问答里那条 SQL 想升级成指标时，先看它**能不能按期跑**。

    背景：NL2SQL 生成的 SQL 通常把时间范围写死成字面量
    （`BETWEEN '2026-09-01' AND '2026-09-30'`）。原样存成指标不会报错，但**每期发同一批数字** ——
    这正是 `render()` 要 400 挡住的那个形状。这里只**给建议**，改不改由用户看着改。

    返回值（纯展示用，调用方不必再推断）：

    * `windows`：认出来的时间范围 `[{start, end, expr}]`（`expr` 是被比较的列/表达式原文）；
    * `rewritten`：**把范围换成占位符**之后的整条 SQL；`""` = 没有建议（已带占位符 / 认不出 / 不敢改）；
    * `limit`：语句自带的 `LIMIT`（`0` = 没有）；
    * `notes`：给人看的一句话说明，**认不出必须说原因**（⛔ 不能静默返回空）。

    🔴 **认不准就不改**：日期字面量在别处也出现过时（`CASE WHEN d = '2026-09-01'`），
    按位置替换会改错地方 —— 那种情况只报 `windows`、`rewritten` 留空并说明原因。
    改错的代价是把业务条件悄悄删掉，比不改贵得多。
    """
    text = normalize(sql, dialect=dialect)
    out: dict = {"sql": text, "windows": [], "rewritten": "", "limit": 0, "notes": []}
    if has_period_tokens(text):
        out["notes"].append("这条 SQL 已经有 {{start}} / {{end}}，不需要改写")
        return out

    sqlglot, exp = _load_sqlglot()
    try:
        root = sqlglot.parse_one(text, read=_dialect(dialect))
    except Exception:  # noqa: BLE001 - 解析失败只影响"建议"，⛔ 别把它变成保存的阻断
        out["notes"].append("这条 SQL 暂时解析不了，先修好语法再存成指标")
        return out
    if root is None:
        out["notes"].append("这条 SQL 暂时解析不了，先修好语法再存成指标")
        return out

    limit_node = root.args.get("limit")
    if limit_node is not None:
        try:
            out["limit"] = int(limit_node.expression.this)
        except Exception:  # noqa: BLE001 - 表达式形式的 LIMIT 不当成固定上限
            out["limit"] = 0

    spans: list[tuple[str, str, str]] = []      # [(日期, 原文片段, 占位符)] —— 按认定顺序

    def _add_window(raw_expr, lo, hi):
        spans.append((lo[0], lo[1], "{{start}}"))
        spans.append((hi[0], hi[1], "{{end}}"))
        out["windows"].append({"start": lo[0], "end": hi[0], "expr": raw_expr})

    for node in root.find_all(exp.Between):
        lo = _iso_date(node.args.get("low"), exp)
        hi = _iso_date(node.args.get("high"), exp)
        if lo[0] and hi[0]:
            _add_window(node.this.sql(), lo, hi)

    for node in root.find_all(exp.And):
        matched = False
        for a, b in ((node.this, node.expression), (node.expression, node.this)):
            if matched or not isinstance(a, (exp.GTE, exp.GT)):
                continue
            if not isinstance(b, (exp.LT, exp.LTE)):
                continue
            if a.this.sql() != b.this.sql():    # 两端比的必须是同一列
                continue
            lo = _iso_date(a.expression, exp)
            hi = _iso_date(b.expression, exp)
            if lo[0] and hi[0]:
                _add_window(a.this.sql(), lo, hi)
                matched = True

    if not spans:
        out["notes"].append("没找到写死的时间范围；如果这条口径本来就该覆盖全部时间，保持原样即可")
        return out

    # ⚠️ 替换前先确认每个日期片段在原文里**只出现一次**：同一日期出现在别处（`CASE WHEN`、
    # 两张表各自比同一个日期）时，按第一次出现替换就会改错那一个，且**不会报错**。
    for iso, raw, _ in spans:
        if text.count(raw) != 1:
            out["notes"].append(
                f"日期 {iso} 在 SQL 里出现不止一次，自动改写可能改错位置，请手工换成 {{start}} / {{end}}")
            return out

    rewritten = text
    for _, raw, token in spans:
        rewritten = rewritten.replace(raw, token, 1)
    out["rewritten"] = rewritten
    out["notes"].append(
        f"把 {len(out['windows'])} 段时间范围换成占位符后，这份口径每期都会按报告的时间窗取数")
    return out


def render(sql: str, *, start: str = "", end: str = "", limit: int = 0,
           dialect: str = "mysql") -> str:
    """把占位符换成日期字面量，必要时补上 `LIMIT`。

    🔴 **窗口与占位符必须一起出现**：给了 `start/end` 却没有占位符 ⇒ 抛错
    （静默忽略 = 每期发同一批数字且不报错）；有占位符却没给窗口 ⇒ 也抛错
    （把 `{{start}}` 原样发给数据库只会得到一句莫名其妙的语法错误）。
    """
    text = normalize(sql, dialect=dialect)
    has = has_period_tokens(text)
    if bool(start and end) and not has:
        raise SqlMetricError("这个口径没有时间占位符，不能套用时间窗口（否则每期都会发同一批数字）")
    if has and not (start and end):
        raise SqlMetricError("这个口径要求时间窗口（含 {{start}} / {{end}}），调用方没有给")
    if has:
        text = text.replace("{{start}}", _date_literal(start, "开始日期"))
        text = text.replace("{{end}}", _date_literal(end, "结束日期"))

    if limit and limit > 0:
        sqlglot, exp = _load_sqlglot()
        try:
            root = sqlglot.parse_one(text, read=_dialect(dialect))
        except Exception:  # noqa: BLE001 - 渲染完再解析失败就不补 LIMIT（让数据库自己报）
            return text
        # 用户自己写了 LIMIT 就以他的为准 —— 再包一层 `SELECT * FROM (...)` 会改变
        # ORDER BY 的语义，也让成本闸的 EXPLAIN 多一层。
        if root is not None and root.args.get("limit") is None:
            text = f"{text.rstrip()}\nLIMIT {int(limit)}"
    return text

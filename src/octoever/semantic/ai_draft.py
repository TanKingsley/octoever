"""语义层的「AI 生成口径」：把 **真实 schema** 喂给模型，产出**可校验**的指标/术语草稿。

和已有的两条 AI 链路的分工（别混）：

| 入口 | 看得到 schema | 产出 | 校验 |
|---|---|---|---|
| `POST /semantic/suggest/{term,metric}` | ❌ 只有分组名 + 已有条目的名字 | 5 条「名称/别名/一句话」 | 无 |
| `POST /polish-text` | ❌ | 把一段已有文字改写 | 无 |
| **本模块（`/semantic/ai-draft`）** | ✅ 表/列/类型/注释 | 结构化草稿（可含 `expr` 或 `sql_text`） | ✅ 见下 |

🔴 为什么必须有校验：模型给的 SQL **不是**它跑过的 SQL。这里落四条确定性判据，
任何一条不过 ⇒ 整份草稿**拒收**（返回 400 文案），⛔ 不「先存下来再说」：

1. 表型：`default_table` 必须在本数据源（已套业务表白名单 + 列级权限）的表清单里；
2. 表型：`expr` 用 sqlglot 解析成 `SELECT <expr>`，其中每个 `exp.Column` 必须属于该表；
3. SQL 型：整段过 `semantic/sql_metric.validate()`（只读/无注释/无系统库/表在目录里）；
4. 两类都要求 `name` 非空。

模型只产出**草稿**；落库仍走既有 `POST /semantic/{terms,metrics}`（草稿/审核流），
所以「AI 生成」不会绕过审核。⚠️ 草稿里的 `definition` 是模型写的，**必须有人的判据**，
本模块不假装能验证它 —— 前端只负责原样展示 + 让人改。
"""
from __future__ import annotations

import json
import re

import sqlglot
from sqlglot import exp


class DraftError(ValueError):
    """草稿不合格。`str(e)` 就是给用户看的那句话（路由层转 400）。"""


_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)

_CJK_RE = re.compile(r"[㐀-鿿]")
#: 全角标点**不可能**出现在合法 SQL 里 ⇒ 出现就是说明文字（中文列名不会带标点）。
_FW_PUNCT_RE = re.compile(r"[，。；：、！？]")
_FW_PAREN_RE = re.compile(r"（[^（）]*）")


def _mask_quoted(text: str) -> str:
    """把字符串字面量 / 反引号标识符换成空格（**等长**）。

    判"中文说明"时必须先遮掉引号里的内容：`status = '在逃'` 里的中文是**数据**，
    不是说明；中文列名用反引号包着时同理。
    """
    chars = list(text or "")
    i, n, quote = 0, len(chars), ""
    while i < n:
        c = chars[i]
        if quote:
            chars[i] = " "
            if c == "\\" and i + 1 < n:
                chars[i + 1] = " "
                i += 2
                continue
            if c == quote:
                if quote == "'" and i + 1 < n and chars[i + 1] == "'":
                    chars[i + 1] = " "
                    i += 2
                    continue
                quote = ""
            i += 1
            continue
        if c in "'\"`":
            quote = c
            chars[i] = " "
        i += 1
    return "".join(chars)


def _strip_comments(text: str) -> str:
    """去掉 `--` / `#` 行注释与 `/* */` 块注释（引号内的原样保留）。"""
    out: list[str] = []
    i, n, quote = 0, len(text or ""), ""
    while i < n:
        c = text[i]
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == quote:
                if quote == "'" and i + 1 < n and text[i + 1] == "'":
                    out.append(text[i + 1])
                    i += 2
                    continue
                quote = ""
            i += 1
            continue
        if c in "'\"`":
            quote = c
            out.append(c)
            i += 1
            continue
        if c == "-" and i + 1 < n and text[i + 1] == "-":
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i = min(i + 2, n)
            continue
        if c == "#":
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def clean_sqlish(text: str) -> tuple[str, list[str]]:
    """把模型写的「SQL + 中文说明」整理成纯 SQL。返回 `(sql, 动过什么的说明)`。

    ⚠️ 只做**不会改变语义**的动作：去围栏 / 去注释 / 去**全角**括号里的说明 /
    去末尾「`) 中文`、`10000 元`」这类尾巴 / 去结尾分号。中文**列名/别名**一律保留，
    它们和说明文字的区别在别处判（`_prose_error`）。返回的说明必须进 `warnings`，
    ⛔ 不能悄悄改。
    """
    notes: list[str] = []
    raw = _FENCE_RE.sub("", (text or "").strip()).strip()
    cur = _strip_comments(raw).strip()
    if cur != raw:
        notes.append("已去掉 SQL 注释")
    while True:
        nxt = _FW_PAREN_RE.sub("", cur)
        if nxt == cur:
            break
        cur = nxt
        notes.append("已去掉全角括号里的中文说明")
    tail = re.search(r'(?<=[)\d\'"`])\s+([㐀-鿿][㐀-鿿\w]*)\s*$', cur)
    if tail:
        notes.append(f"已去掉末尾的中文说明：「{tail.group(1)}」")
        cur = cur[: tail.start()].rstrip()
    cur = cur.strip().rstrip(";").strip()
    return cur, notes


def _prose_error(text: str, field: str) -> None:
    """去掉引号内容后仍有全角标点 ⇒ 这是句子，不是 SQL ⇒ 拒收（让人把话写进 definition）。"""
    if _FW_PUNCT_RE.search(_mask_quoted(text)):
        raise DraftError(
            f"{field} 里出现了中文说明文字；请把解释写进 definition，{field}只写 SQL")


#: 片段以这些**从句关键字**开头 ⇒ 它不是口径（`FROM case_bank_card` 就是这么来的）。
_CLAUSE_HEAD_RE = re.compile(
    r"^\s*(FROM|JOIN|INNER\s+JOIN|LEFT\s+JOIN|RIGHT\s+JOIN|CROSS\s+JOIN|"
    r"WHERE|GROUP\s+BY|ORDER\s+BY|HAVING|LIMIT|OFFSET|UNION)\b", re.IGNORECASE)
#: 整段只有一个标识符（可能带库前缀/反引号）：可能是列名，也可能只是表名。
#: 🔴 分隔符必须是 `[.\s]+` **不能是 `*`**：`*` 允许空分隔 ⇒ 一串连续字母可以在
#: 「一个标识符」和「多个相邻标识符」之间任意切分 ⇒ 长串 + 末尾非法字符时**指数回溯**
#: （2026-11-14 实测：20 字符即 0.02s，30 字符挂死进 100% CPU，批量刷新卡死在一条上）。
_IDENT_PART = r"[`\"\[]?[\w$㐀-鿿]+[`\"\]]?"
_IDENT_ONLY_RE = re.compile(
    r"^\s*" + _IDENT_PART + r"(?:[.\s]+" + _IDENT_PART + r")*\s*$")

#: 单条 AI 产物（片段/整条 SQL）的字符上限。超了直接拒收 —— 既是产品口径（口径片段
#: 不该有这么长），也是**正则/解析的安全边界**（病态输入不进入回溯）。
_MAX_SQL_CHARS = 8000


def _too_long(text: str, field: str) -> None:
    if len(text) > _MAX_SQL_CHARS:
        raise DraftError(
            f"{field}过长（{len(text)} 字符，上限 {_MAX_SQL_CHARS}）；"
            "请只给条件片段或一条 SELECT，不要贴整段说明")


def _base_name(name: str) -> str:
    return (name or "").strip().strip("`\"[] ").split(".")[-1].strip("`\"[] ").lower()


#: `FROM 表 [别名]` / `FROM 表 JOIN ...`：本仓既有术语片段的主流写法。
_FROM_STYLE_RE = re.compile(r"^FROM\b", re.IGNORECASE)
#: FROM 风格里**必须**有的内容证据 —— 只写 `FROM db.表` 不算（`db.表` 会被当成列引用）。
_FROM_PREDICATE_RE = re.compile(r"\b(WHERE|ON)\b", re.IGNORECASE)


#: `表.列` 两段式（同 `semantic/dangling.py` 的口径，允许反引号、收汉字）。
_PAIR_RE = re.compile(
    r"[`\"\[]?([A-Za-z_㐀-鿿][\w$㐀-鿿]*)[`\"\]]?\s*\.\s*"
    r"[`\"\[]?([A-Za-z_㐀-鿿][\w$㐀-鿿]*)[`\"\]]?"
)
_TABLE_REF_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+([`\"\[\]\w$.]+)(?:\s+(?:AS\s+)?([A-Za-z_㐀-鿿][\w$㐀-鿿]*))?",
    re.IGNORECASE,
)
_ALIAS_STOP = frozenset({
    "where", "join", "inner", "left", "right", "cross", "on", "group", "order",
    "having", "limit", "union", "as", "using", "natural",
})


def _mask_strings(text: str) -> str:
    """只遮单/双引号里的内容（反引号标识符要留着 —— `表.`列`` 也得校验列存在）。"""
    chars = list(text or "")
    i, n, quote = 0, len(chars), ""
    while i < n:
        c = chars[i]
        if quote:
            chars[i] = " "
            if c == "\\" and i + 1 < n:
                chars[i + 1] = " "
                i += 2
                continue
            if c == quote:
                if quote == "'" and i + 1 < n and chars[i + 1] == "'":
                    chars[i + 1] = " "
                    i += 2
                    continue
                quote = ""
            i += 1
            continue
        if c in "'\"":
            quote = c
            chars[i] = " "
        i += 1
    return "".join(chars)


def _schema_map(tables) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for t in tables:
        cols = {str(c.get("name", "")).lower()
                for c in (getattr(t, "columns", None) or []) if c.get("name")}
        for key in {_base_name(getattr(t, "name", "")),
                    (getattr(t, "qualified_name", "") or "").strip().lower()}:
            if key:
                out[key] = cols
    return out


def _check_fragment_columns(text: str, tables, alias_map: dict[str, str]) -> None:
    """**严格**校验片段里的 `表.列`：表/列都必须在本次 schema 里。

    与体检（`semantic/dangling.py`）的口径**故意不同**：体检「宁漏不误」，前半段不认识
    就跳过；AI 草稿这里是「模型声称引用」，不认识的表/列就是编的 ⇒ 直接拒收。
    """
    schema = _schema_map(tables)
    for a, b in _PAIR_RE.findall(_mask_strings(text)):
        qualifier = str(a or "").strip().strip("`\"[] ").lower()
        column = str(b or "").strip().strip("`\"[] ").lower()
        if not qualifier or not column:
            continue
        if qualifier in schema:
            table = qualifier
        elif qualifier in alias_map:
            table = alias_map[qualifier]
        elif column in schema or column in alias_map:
            continue  # `db.表` / `db.别名`：这是表引用，不是列
        else:
            raise DraftError(
                f"SQL 片段引用了本次 schema 之外的标识符：{qualifier}.{column}；"
                "只能用下面列出的表/列")
        if column not in schema.get(table, set()):
            raise DraftError(f"表 {table} 里没有列 {column}（本次 schema 可见字段里没有）")


def _ast_columns(root, tables, what: str = "SQL") -> None:
    """AST 级列检查：**限定名**对照别名/表，**裸列名**对照本次 schema 的列并集。

    为什么要单做这一层：`_PAIR_RE` 只看得到 `表.列`，`SELECT amount FROM orders`
    或条件片段里的裸 `amount` 它一律看不见 —— 那正是"编造字段"最容易漏的形态。
    跳过 `SELECT x AS total ... ORDER BY total` 这类选择别名、CTE 名、子查询别名。
    """
    schema = _schema_map(tables)
    alias_map: dict[str, str] = {}
    for t in root.find_all(exp.Table):
        name = (t.name or "").strip().lower()
        alias = (t.alias or "").strip().lower()
        if name in schema and alias:
            alias_map[alias] = name
    derived = {(sq.alias or "").strip().lower() for sq in root.find_all(exp.Subquery)}
    ctes = {(c.alias_or_name or "").strip().lower() for c in root.find_all(exp.CTE)}
    select_aliases = {(a.alias or "").strip().lower() for a in root.find_all(exp.Alias)}
    skip = (derived | ctes | select_aliases) - {""}
    for col in root.find_all(exp.Column):
        name = (col.name or "").strip().strip("`\"[] ").lower()
        if not name or name == "*":
            continue
        qual = (col.table or "").strip().strip("`\"[] ").lower()
        if qual:
            if qual in alias_map:
                table = alias_map[qual]
            elif qual in schema:
                table = qual
            elif qual in skip:
                continue
            else:
                raise DraftError(
                    f"{what}引用了本次 schema 之外的标识符：{qual}.{name}；"
                    "只能用下面列出的表/列")
            if name not in schema.get(table, set()):
                raise DraftError(f"表 {table} 里没有列 {name}（本次 schema 可见字段里没有）")
        else:
            if name in skip:
                continue
            if any(name in cols for cols in schema.values()):
                continue
            raise DraftError(
                f"本次 schema 的表里没有列 {name}；只能用下面列出的字段")


def _check_sql_columns(sql: str, tables) -> None:
    """整条 SQL 的列检查；解析不了就跳过（形状校验已由 `sql_metric.validate` 做过）。"""
    from . import sql_metric as SM
    probe = sql or ""
    for token in SM.TOKENS:            # `{{start}}` 之类占位符会让解析器当场失败
        probe = probe.replace(token, "'2000-01-01'")
    try:
        root = sqlglot.parse_one(probe, read="mysql")
    except Exception:  # noqa: BLE001 —— 这里只加列检查，语法问题交给上游
        return
    if root is not None:
        _ast_columns(root, tables, "SQL ")


def _fragment_ast(text: str):
    """把条件片段包成一条最小 SELECT 再解析；两种包法都不成就返回 None（走正则兜底）。"""
    for candidate in (f"SELECT 1 WHERE {text}", f"SELECT 1 {text}"):
        try:
            return sqlglot.parse_one(candidate, read="mysql")
        except Exception:  # noqa: BLE001
            continue
    return None


def _fragment_aliases(text: str, tables) -> dict[str, str]:
    """从 `FROM 表 别名` / `JOIN 表 AS 别名` 建别名表。"""
    schema = _schema_map(tables)
    aliases: dict[str, str] = {}
    for m in _TABLE_REF_RE.finditer(_mask_strings(text)):
        ref = _base_name(m.group(1))
        alias = (m.group(2) or "").strip().strip("`\"[] ").lower()
        if ref in schema and alias and alias not in _ALIAS_STOP:
            aliases[alias] = ref
    return aliases


def _check_fragment_tables(text: str, tables) -> None:
    """片段里出现的 `FROM/JOIN 表` 必须都在本次 schema 里。

    整条 SELECT 由 `sql_metric.validate` 统一验表；这条管的是**条件片段里的子查询**
    （如 `user_id IN (SELECT user_id FROM payments)`）——否则模型能在子查询里偷偷引用
    一张没给它的表，而 `_PAIR_RE` 只看 `表.列`、看不到裸表名。
    """
    schema = _schema_map(tables)
    for m in _TABLE_REF_RE.finditer(_mask_strings(text)):
        if _base_name(m.group(1)) not in schema:
            raise DraftError(
                f"SQL 片段引用了本次 schema 之外的表：{m.group(1)}；只能用下面列出的表")


def validate_fragment(fragment, tables) -> tuple[str, list[str]]:
    """校验**术语的 SQL 片段**（AI 只生成这一块时走这里）。返回 `(片段, warnings)`。"""
    warnings: list[str] = []
    text, notes = clean_sqlish(str(fragment or ""))
    warnings.extend(notes)
    if not text:
        raise DraftError("模型没有给出可用的 SQL 片段，请重试")
    _too_long(text, "SQL 片段")
    _prose_error(text, "SQL 片段")
    if _CJK_RE.search(_mask_quoted(text)):
        warnings.append("SQL 片段里含中文：中文列名/字符串数据/别名可忽略；若是解释文字请删掉")
    text, is_query = _check_term_fragment(text, tables)
    if is_query:
        warnings.append("SQL 片段是整条查询，已按只读口径校验")
        _check_sql_columns(text, tables)
    else:
        _check_fragment_tables(text, tables)
        root = _fragment_ast(text)
        if root is not None:
            _ast_columns(root, tables, "SQL 片段")   # 含裸列名，正则看不到
        else:
            _check_fragment_columns(text, tables, _fragment_aliases(text, tables))
    return text, warnings


def _check_term_fragment(fragment: str, tables) -> tuple[str, bool]:
    """术语的 SQL 片段必须是**说得出内容**的形态，返回 `(片段, 是否整条查询)`。

    合法形态（判据 = 有没有落在列/条件上）：
    1. 列引用 `orders.amount`；
    2. 条件表达式 `orders.amount > 10000 AND orders.status = 'paid'`；
    3. 本仓既有风格 `FROM 表 WHERE 列 = 值`（出厂语义包就是这么写的，
       见 `semantic/ontology.py` 的 `_TABLE_REF_RE`）——但**必须有 WHERE/ON/列引用**；
    4. 整条只读 SELECT（过 `sql_metric.validate`）。

    ⛔ 只写表名（`orders`）或 `FROM 表名` 不算口径：它只说了"哪张表"，没说"算什么"。
    """
    text = (fragment or "").strip()
    if not text:
        return "", False
    table_names = {_base_name(getattr(t, "name", "")) for t in tables}
    if re.match(r"^(SELECT|WITH)\b", text, re.IGNORECASE):
        from . import sql_metric as SM
        try:
            return SM.validate(text, tables), True
        except SM.SqlMetricError as e:
            raise DraftError(f"SQL 片段不是合法的只读查询：{e}") from e
    if _FROM_STYLE_RE.match(text) and _FROM_PREDICATE_RE.search(text):
        return text, False
    if _CLAUSE_HEAD_RE.match(text):
        raise DraftError(
            "SQL 片段只写了 FROM/JOIN/WHERE 从句，说明不了术语口径；请至少落到具体列"
            "（表.列）或条件（表.列 > 10000），或写整条只读 SELECT")
    if _IDENT_ONLY_RE.match(text) and _base_name(text) in table_names:
        raise DraftError(
            f"SQL 片段只有表名 `{text}`，说明不了术语口径；请写具体列（表.列）或条件，"
            "说不清就留空")
    return text, False


def parse_draft_json(text: str) -> dict:
    """从模型输出里取一个 JSON 对象。容忍 ```json 围栏与前后废话。"""
    raw = _FENCE_RE.sub("", (text or "").strip()).strip()
    m = _JSON_RE.search(raw)
    if not m:
        raise DraftError("模型没有返回 JSON 草稿，请重试")
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise DraftError(f"模型返回的 JSON 解析失败：{e.msg}") from e
    if not isinstance(data, dict):
        raise DraftError("模型返回的草稿不是一个对象")
    return data


def schema_context(tables, *, max_tables: int = 60, max_chars: int = 16000):
    """把 schema 压成提示词文本。返回 `(text, 用了哪些表, 是否被截断)`。

    🔴 截断要**明说**（第三个返回值）：被截断时提示词里只有一部分表，模型看不见的表
    它可能"编出来"——路由层把这件事放进 `warnings`，界面必须显示。
    """
    lines: list[str] = []
    used: list[str] = []
    truncated = False
    for t in sorted(tables, key=lambda x: getattr(x, "name", ""))[:max_tables]:
        cols = getattr(t, "columns", None) or []
        head = f"### {getattr(t, 'name', '')}"
        comment = (getattr(t, "comment", "") or "").strip()
        if comment:
            head += f" — {comment}"
        body = []
        for c in cols[:60]:
            bits = [str(c.get("name", "")), str(c.get("type", ""))]
            if c.get("primary_key"):
                bits.append("PK")
            note = (c.get("comment") or "").strip()
            if note:
                bits.append("— " + note)
            body.append("  - " + " ".join(x for x in bits if x))
        block = head + ("\n" + "\n".join(body) if body else "")
        if len("\n\n".join(lines)) + len(block) > max_chars:
            truncated = True
            break
        lines.append(block)
        used.append(getattr(t, "name", ""))
    return "\n\n".join(lines), used, truncated


def build_prompts(*, kind: str, target: str, name: str, context: str,
                  n_tables: int, definition: str = "", hint: str = "",
                  category: str = "", current: str = "") -> tuple[str, str]:
    """拼 system / user。路由与批量脚本**共用这一份** —— 两处各写一份必然漂移。"""
    if kind == "term" and target == "sql_fragment":
        system = (
            "你是数据口径专家。只能使用下面给出的表和列；表/列不在其中就绝不能写。\n"
            "为给定业务术语生成一段可直接放进语义层的 SQL 片段，必须落到**具体字段**：\n"
            "- 首选条件：`表.列 = 值` / `表.列 > 值` / `表.列 IN (...)`，多个条件用 AND；\n"
            "- 也可以只引用单列（表.列）；术语对应整行时可用 `FROM 表 WHERE 条件`；\n"
            "- 只有确实需要多表/聚合时才写整条只读 SELECT。\n"
            "⛔ 不要只写表名、不要光秃秃的 `FROM 表名`；⛔ 不要中文解释、不要注释、"
            "不要 AS 别名说明。不确定就返回空字符串。\n"
            "只输出 JSON：{\"sql_fragment\": \"...\"}"
        )
    elif kind == "term":
        system = (
            "你是资深数据治理/业务术语专家。只能依据下面给出的表和列作答。\n"
            "只输出一个 JSON 对象，不要 markdown 围栏、不要解释。键：\n"
            "  name: 术语名（与用户给的一致）\n"
            "  aliases: 别名数组\n"
            "  definition: 一句中文业务定义（要能判断边界）\n"
            "  sql_fragment: 术语落到哪个/哪些字段。合法形态：列引用（orders.amount）、"
            "条件表达式（orders.amount > 10000）、带条件的 FROM 片段"
            "（FROM orders WHERE status = 'paid'）、或整条只读 SELECT。"
            "⛔ 只写表名或光秃秃的 `FROM 表名`（没有 WHERE/ON/具体列）不算口径；"
            "⛔ 不要中文解释、不要注释；说不清就填空字符串\n"
            "表/列不在 schema 里就绝不能编造。"
        )
    else:
        system = (
            "你是资深数据建模/指标口径专家。只能使用下面给出的表和列；"
            "表或列不在其中就绝不能写进答案。\n"
            "只输出一个 JSON 对象，不要 markdown 围栏、不要解释。键：\n"
            "  name: 指标名（与用户给的一致）\n"
            "  aliases: 别名数组\n"
            "  definition: 一句中文业务定义（算什么、不算什么）\n"
            "  source_kind: \"table\" 或 \"sql\"\n"
            "  default_table: 表型必填，单表裸名（可带别名，如 \"orders o\"）\n"
            "  expr: 表型必填，只写聚合表达式本身（例：SUM(o.amount)）；"
            "不要 SELECT/FROM、不要 AS 别名、不要注释或中文说明（说明写进 definition）\n"
            "  sql_text: SQL 型必填，一条只读 SELECT；不要注释和分号；"
            "按时间窗口统计时用 {{start}} / {{end}} 占位符\n"
            "  time_column: 时间列名，没有就空字符串\n"
            "  format: 展示格式（如 \"0.00\"），没有就空字符串\n"
            "规则：能用单表 + 聚合就选 table；需要 JOIN/子查询才选 sql。"
        )
    if kind == "term" and target == "sql_fragment":
        user = (
            f"术语：{name}\n"
            f"定义：{definition or '（未填）'}\n"
            f"现有片段：{current or '（空）'}\n"
            f"补充要求：{hint or '（无）'}\n\n"
            f"数据源 schema（{n_tables} 张表）：\n{context}"
        )
    else:
        lines = [f"名称：{name}"]
        if definition:
            lines.append(f"现有定义：{definition}")
        if current:
            lines.append(f"现有口径：{current}")
        lines.append(f"分组：{category or '（未填）'}")
        lines.append(f"补充要求：{hint or '（无）'}")
        user = "\n".join(lines) + f"\n\n数据源 schema（{n_tables} 张表）：\n{context}"
    return system, user


def _fragment_refs(text: str) -> set[str]:
    """从已有片段里取可能引用的表名（`FROM 表` / `表.列` / `库.表` 都取各段）。"""
    masked = _mask_strings(text or "")
    refs: set[str] = set()
    for m in _TABLE_REF_RE.finditer(masked):
        refs.add(_base_name(m.group(1)))
    for a, b in _PAIR_RE.findall(masked):
        refs.add(_base_name(a))
        refs.add(_base_name(b))
    return {r for r in refs if r}


def select_relevant_tables(question: str, tables, *, extra_text: str = "",
                           max_tables: int = 12):
    """把 schema 缩到「注释认出的主表 + 一跳外键邻居」，返回 `(tables, info)`。

    复用 `db/table_hint.resolve_table_by_comment`（业务说法 → 库注释认表，确定性）：
    - 认得出主表 ⇒ 只喂它和与它有直接外键关系的表（够 JOIN），其余表模型看不见；
    - 认不出（泛词/没注释/没有中文）⇒ **原样返回全部**，⛔ 不拿"最高分那张"凑数
      （`table_hint` 的三条纪律照旧：泛词只降权、判不出就返回空、只在这批表里认）；
    - `extra_text`（如现有片段 `FROM orders ...`）里出现的表一并纳入种子。

    ⚠️ 调用方必须传**已过 ACL 的表**；这里只在传入集合内选，绝不扩表。
    """
    tables = list(tables or [])
    info = {"narrowed": False, "matched": "", "seeds": [], "neighbor_count": 0}
    if not tables:
        return tables, info
    from ..db.table_hint import resolve_table_by_comment

    hit, basis = resolve_table_by_comment(question, tables)
    names = {getattr(t, "name", ""): t for t in tables}
    seeds = {ref for ref in _fragment_refs(extra_text) if ref in names}
    if hit:
        seeds.add(hit)
    if not seeds:
        return tables, info

    chosen = set(seeds)
    for t in tables:
        for fk in (getattr(t, "foreign_keys", None) or []):
            other = _base_name(fk.get("referred_table", ""))
            if t.name in seeds and other in names:
                chosen.add(other)
            if other in seeds:
                chosen.add(t.name)
    # 种子优先、其余按原表序；超出上限时只砍邻居
    ordered = ([t for t in tables if t.name in seeds]
               + [t for t in tables if t.name in chosen and t.name not in seeds])
    selected = ordered[:max_tables]
    info.update({
        "narrowed": True, "matched": hit, "seeds": sorted(seeds),
        "neighbor_count": sum(1 for t in selected if t.name not in seeds),
        "basis": basis,
    })
    return selected, info


def _table_alias(default_table: str) -> tuple[str, str]:
    """`orders o` ⇒ (`orders`, `o`)。表型指标的 `default_table` 允许带别名。"""
    parts = (default_table or "").strip().split()
    if not parts:
        return "", ""
    return parts[0].strip("`"), (parts[1] if len(parts) > 1 else "")


def _check_expr(expr: str, table, *, aliases: tuple[str, ...] = ()) -> None:
    """表型 `expr`：语法可解析，且每个列都属于 `table`（表别名也算它）。"""
    try:
        tree = sqlglot.parse_one(f"SELECT {expr}", read="mysql")
    except Exception as e:  # noqa: BLE001 —— sqlglot 的异常类型跨版本不稳定
        raise DraftError(f"表达式语法解析失败：{e}") from e
    name = (getattr(table, "name", "") or "").split(".")[-1].strip("`").lower()
    columns = {str(c.get("name", "")).lower()
               for c in (getattr(table, "columns", None) or []) if c.get("name")}
    quals = {name} | {(a or "").strip("`").lower() for a in aliases if a}
    bad: list[str] = []
    for col in tree.find_all(exp.Column):
        qualifier = (col.table or "").lower()
        if qualifier and qualifier not in quals:
            bad.append(f"{col.table}.{col.name}")
        elif col.name.lower() not in columns:
            bad.append(col.name)
    if bad:
        raise DraftError(
            f"表达式引用了表 {name or '?'} 之外的列/标识符：{', '.join(sorted(set(bad)))}")


def validate_draft(draft: dict, tables, kind: str = "metric") -> tuple[dict, list[str]]:
    """校验并规范化草稿。返回 `(draft, warnings)`；不合格抛 `DraftError`。"""
    warnings: list[str] = []
    out = dict(draft or {})
    name = str(out.get("name") or "").strip()
    if not name:
        raise DraftError("模型没有给出名称，请把指标/术语名称填好后重试")
    out["name"] = name
    by_name = {(getattr(t, "name", "") or "").split(".")[-1].strip("`").lower(): t
               for t in tables}

    if kind == "term":
        if not str(out.get("definition") or "").strip():
            raise DraftError("模型没有给出定义，请重试")
        raw_fragment = str(out.get("sql_fragment") or "")
        if raw_fragment.strip():
            fragment, notes = validate_fragment(raw_fragment, tables)
            warnings.extend(notes)
            out["sql_fragment"] = fragment
        else:
            out.pop("sql_fragment", None)
        return out, warnings

    # ── 指标 ────────────────────────────────────────────────
    if not tables:
        raise DraftError("当前数据源没有可用表，无法生成指标口径")
    source_kind = str(out.get("source_kind") or "").strip().lower()
    sql_text = str(out.get("sql_text") or "").strip()
    if source_kind not in {"table", "sql"}:
        source_kind = "sql" if sql_text else "table"
    out["source_kind"] = source_kind

    if not str(out.get("definition") or "").strip():
        warnings.append("模型没给业务定义，保存前请补一句")

    if source_kind == "sql":
        if not sql_text:
            raise DraftError("模型没有给出 SQL 语句，请重试")
        _too_long(sql_text, "SQL")
        if _strip_comments(sql_text) != sql_text:
            warnings.append("已去掉 SQL 里的注释")
        from . import sql_metric as SM
        try:
            out["sql_text"] = SM.validate(sql_text, tables)
        except SM.SqlMetricError as e:
            raise DraftError(f"生成的 SQL 不合规：{e}") from e
        # `SM.validate` 只验表；列（尤其裸列名）也要落在本次 schema 里。
        _check_sql_columns(out["sql_text"], tables)
        out.pop("default_table", None)
        out.pop("expr", None)
        return out, warnings

    default_table = str(out.get("default_table") or "").strip()
    table_name, alias = _table_alias(default_table)
    base = table_name.split(".")[-1].strip("`").lower()
    table = by_name.get(base)
    if table is None:
        raise DraftError(
            f"生成口径用的表 `{table_name or '?'}` 不在当前数据源的可见表里")
    out["default_table"] = default_table
    expr, notes = clean_sqlish(str(out.get("expr") or ""))
    warnings.extend(notes)
    if not expr:
        raise DraftError("模型没有给出表达式，请重试")
    _prose_error(expr, "SQL 表达式")
    if _CJK_RE.search(_mask_quoted(expr)):
        warnings.append("SQL 表达式里含中文：中文列名/字符串数据可忽略，说明文字请删掉")
    # 别名与表名都算合法限定符：`orders o` 里模型可能写 `o.amount`
    _check_expr(expr, table, aliases=(alias,) if alias else ())
    out["expr"] = expr
    out.pop("sql_text", None)
    return out, warnings

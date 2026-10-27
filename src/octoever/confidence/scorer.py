"""
SQL 置信度评分 —— 两层架构:
  Layer 1: 信号打分（纯计算，< 1ms）
  Layer 2: LLM 语义校验（仅中间分触发，~200 token，0.5s）

⚠️ 分数只说明「这条 SQL 合不合法、跑不跑得动」，**不说明它回答了问题** ——
后者全靠 Layer 2。所以「只有 1 个候选」绝不能给高分（见 `_consistency_score`），
否则单候选路径（指标优先 / 编辑模式）会直接跳过唯一那层语义校验。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

from ..llm.base import GenerationResult

logger = logging.getLogger(__name__)


@dataclass
class ConfidenceScore:
    score: int = 0           # 0-100
    level: str = "low"       # high | medium | low
    details: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    semantic_check: str = ""  # ACCEPT | REJECT | UNCERTAIN | skipped


# ── Layer 1: 信号打分 ──

def _sql_skeleton(sql: str) -> str:
    """提取 SQL 骨架（去值、保留结构）。"""
    s = sql.upper().strip()
    s = re.sub(r"'[^']*'", "'?'", s)
    s = re.sub(r'\b\d+(?:\.\d+)?\b', '?', s)
    s = re.sub(r'\s+', ' ', s)
    return s


def _nonempty_skeletons(candidates: list[GenerationResult]) -> list[str]:
    """各候选的 SQL 骨架（跳过空 SQL）。长度 = **参与了比对**的候选数。"""
    return [_sql_skeleton(r.sql) for r in candidates if r.sql.strip()]


def _consistency_score(candidates: list[GenerationResult]) -> int:
    """一致性：候选 SQL 结构有多像。

    🔴 **少于 2 个候选必须返回 0，⛔ 不能返回 30**（2026-10-27 改）。

    没有第二个候选就没有「一致」这件事 —— 记 30 分等于白送，而它正是
    「错得很整齐的 SQL 拿 100 分、还被跳过语义校验」的根因：
    指标优先（`semantic/metric_first.py`）与编辑模式都只有 1 个候选，六项信号
    天然凑满 100 ⇒ `level="high"` ⇒ `api/pipeline.py` 只在 `medium` 时才跑的
    LLM 语义校验**一次都没跑过**。用户实测：问「男女受害者平均年龄有差异吗」
    拿到 `SELECT COUNT(*) AS metric_value FROM case_info`，置信度 100。

    记 0 之后单候选最高 70 分（`medium`）⇒ 语义校验必定触发。
    ⛔ 别改成 15/30：15 分时「其他五项全满」= 85 仍 ≥80，闸门又会失效。
    ⚠️ 判据是**候选个数**，不是去重骨架数：3 路同温不同候选写出逐字相同的 SQL
    是**真的达成了一致**，那 30 分该给（去重数=1 不代表没比对过）。
    """
    skeletons = _nonempty_skeletons(candidates)
    if len(skeletons) < 2:
        return 0
    unique = len(set(skeletons))
    if unique == 1:
        return 30
    elif unique == 2:
        return 15
    else:
        return 10


def _syntax_score(is_valid: bool, was_fixed: bool) -> int:
    """语法：第一次就过 vs 需要修复。"""
    if is_valid and not was_fixed:
        return 20
    elif is_valid and was_fixed:
        return 10
    else:
        return 0


def _parse_schema_map(schema_text: str) -> dict[str, set[str]]:
    r"""解析 to_prompt_text 风格 schema → {表名_lower: {列名_lower}}。

    兼容新旧两种格式：
    - 旧: `[users]: id (INTEGER) PK, name (VARCHAR) | FK: ...`（列在表头行内）
    - 新: `[users]` 表头行 + 下一行起 `  col TYPE — 注释`（列在缩进行）
    列提取要求 `(` 前有空白（`\b([a-z_][a-z0-9_]*)\s+\(`），避免误抓 DECIMAL(10,2)
    这类类型名与 FK 段的 `orders(id)`。缩进列行要求 `列名 + 空白 + 大写类型` 开头，
    `-- 样例:` / `-- 可用值:` 块与 doc/semantic 前缀行不匹配表头 → 全部跳过。
    空 map 由调用方回退旧逻辑。
    """
    schema_map: dict[str, set[str]] = {}
    col_re = re.compile(r'\b([a-z_][a-z0-9_]*)\s+\(')
    header_re = re.compile(r'\s*\[([^\]]+)\](?::\s*(.*))?$')
    indented_col_re = re.compile(r'^\s{2,}([a-z_][a-z0-9_]*)\s+[A-Za-z_]')
    current: str | None = None
    for line in schema_text.splitlines():
        m = header_re.match(line)
        if m:
            name = m.group(1).strip().lower()
            body = (m.group(2) or "").strip()
            current = name
            if body:
                cols = {c.lower() for c in col_re.findall(body)}
                if cols:
                    schema_map.setdefault(name, set()).update(cols)
            continue
        # 新格式：当前表头后的缩进列行 `  col TYPE — 注释`
        if current is not None:
            cm = indented_col_re.match(line)
            if cm:
                schema_map.setdefault(current, set()).add(cm.group(1).lower())
    return schema_map


def _sql_refs(sql: str) -> tuple[set[str], set[str], dict[str, str], list[tuple[str, str]]] | None:
    """用 sqlglot AST 提取 SQL 引用 → (tables, ctes, alias_map, columns)。

    - tables: 所有被引用表名（小写，含 CTE 体内部表）
    - ctes:   CTE 名（小写，用 alias_or_name —— 实测 c.name 恒为空串）
    - alias_map: {别名_lower: 真实表名_lower}，逐条记录（自连接两个别名都要映射）
    - columns: [(列名_lower, 限定符_lower)]，未限定列限定符为 ""，`*` 列跳过

    解析失败（含反引号方言等）返回 None，调用方回退 legacy regex 逻辑。
    方言贯通（复用 validator 的 _DIALECT_MAP 作 read 参数）留作未来优化。
    """
    # 剥 markdown fence（照抄 SQLExecutor.is_dml 的 3 行）
    clean = sql.strip()
    if clean.startswith("```"):
        clean = clean.split("\n", 1)[-1].rsplit("```", 1)[0].strip()

    try:
        statements = sqlglot.parse(clean)
    except Exception:
        return None
    if not statements or statements[0] is None:  # parse("") 实测返回 [None]
        return None

    tables: set[str] = set()
    ctes: set[str] = set()
    alias_map: dict[str, str] = {}
    columns: list[tuple[str, str]] = []

    for stmt in statements:
        if stmt is None:
            continue
        for c in stmt.find_all(exp.CTE):
            ctes.add(c.alias_or_name.lower())
        for t in stmt.find_all(exp.Table):
            tables.add(t.name.lower())
            if t.alias:
                alias_map[t.alias.lower()] = t.name.lower()
        for col in stmt.find_all(exp.Column):
            name = col.name.lower()
            if name == "*":  # users.* 会产生 ('*', 'users')
                continue
            columns.append((name, col.table.lower() if col.table else ""))

    return tables, ctes, alias_map, columns


def _columns_score_legacy(sql: str, schema_text: str) -> tuple[int, list[str]]:
    """列存在（legacy 回退）：AST 解析失败或 schema 无法结构化解析时的保险丝。"""
    warnings: list[str] = []
    # 简单提取：所有形如 table.column 或单独 column_name 的标识符
    identifiers = set(re.findall(r'\b(?:[a-z_][a-z0-9_]*\.)?([a-z_][a-z0-9_]*)\b', sql, re.I))
    schema_lower = schema_text.lower()
    missing = [
        c for c in identifiers
        if c.lower() not in ('select', 'from', 'where', 'and', 'or', 'as', 'on',
                             'join', 'left', 'right', 'inner', 'outer', 'cross',
                             'group', 'by', 'order', 'having', 'limit', 'offset',
                             'union', 'all', 'distinct', 'case', 'when', 'then',
                             'else', 'end', 'in', 'not', 'null', 'is', 'like',
                             'between', 'exists', 'asc', 'desc', 'count', 'sum',
                             'avg', 'min', 'max', 'true', 'false', 'cast', 'coalesce')
        and c.lower() not in schema_lower
    ]
    if not missing:
        return 20, []
    elif len(missing) <= 2:
        return 10, [f"列 '{m}' 未在 schema 中找到" for m in missing]
    else:
        return 0, [f"{len(missing)} 个列不在 schema 中: {', '.join(missing[:5])}"]


def _columns_score(sql: str, schema_text: str) -> tuple[int, list[str]]:
    """列存在：AST 精确比对 SQL 列引用与 schema 列集。

    限定符经别名映射到真实表后命中 schema → 查该表列集；否则查引用表列并集
    （ref_union = ∪ schema[表] for 表 in tables-ctes），比全局并集更精准：
    `SELECT email FROM orders`（email 只在 users）能判缺失。
    """
    schema_map = _parse_schema_map(schema_text)
    refs = _sql_refs(sql)
    if not schema_map or refs is None:
        return _columns_score_legacy(sql, schema_text)

    tables, ctes, alias_map, columns = refs
    ref_union: set[str] = set()
    for t in tables - ctes:
        ref_union |= schema_map.get(t, set())

    missing_raw: list[str] = []
    for col, qual in columns:
        base = alias_map.get(qual, qual)
        cols = schema_map[base] if base in schema_map else ref_union
        if col not in cols:
            missing_raw.append(col)

    # 去重保序（自连接等重复引用同一缺失列只报一次）
    seen: set[str] = set()
    missing = [m for m in missing_raw if not (m in seen or seen.add(m))]

    if not missing:
        return 20, []
    elif len(missing) <= 2:
        return 10, [f"列 '{m}' 未在 schema 中找到" for m in missing]
    else:
        return 0, [f"{len(missing)} 个列不在 schema 中: {', '.join(missing[:5])}"]


def _tables_score_legacy(sql: str, schema_text: str) -> tuple[int, list[str]]:
    """表覆盖（legacy 回退）：AST 解析失败或 schema 无法结构化解析时的保险丝。"""
    # 匹配 FROM / JOIN 后的表名
    tables = set(re.findall(
        r'\b(?:FROM|JOIN)\s+([a-z_][a-z0-9_.]*)', sql, re.I))
    schema_lower = schema_text.lower()
    missing = [t for t in tables if t.lower() not in schema_lower]
    if not missing:
        return 5, []
    else:
        return 2, [f"表 '{t}' 未在 schema 中" for t in missing]


def _tables_score(sql: str, schema_text: str) -> tuple[int, list[str]]:
    """表覆盖：AST 精确比对引用的真实表（剔除 CTE 引用）与 schema 表集。"""
    schema_map = _parse_schema_map(schema_text)
    refs = _sql_refs(sql)
    if not schema_map or refs is None:
        return _tables_score_legacy(sql, schema_text)

    tables, ctes, _, _ = refs
    missing = [t for t in tables - ctes if t not in schema_map]
    if not missing:
        return 5, []
    else:
        return 2, [f"表 '{t}' 未在 schema 中" for t in missing]


def _join_warnings(sql: str, schema_text: str) -> list[str]:
    """检测 SQL 是否用了 FK 列但没 JOIN 关联表。

    FK 关系仍从 schema 的 `| FK:` 段提取（regex 原样保留）；joined 表集合改为复用
    _sql_refs 并剔除 CTE 引用，消掉「CTE 内表误触发建议 JOIN」的现存假阳性。
    """
    warnings: list[str] = []
    # 从 schema 提取 FK 关系: col_name -> table(col)
    fk_map: dict[str, str] = {}
    for m in re.finditer(r'(\w+)\s*->\s*(\w+)\(', schema_text):
        fk_map[m.group(1).lower()] = m.group(2)

    if not fk_map:
        return []

    refs = _sql_refs(sql)
    if refs is None:
        joined_tables = set(re.findall(
            r'\b(?:FROM|JOIN)\s+([a-z_][a-z0-9_.]*)', sql, re.I))
    else:
        tables, ctes, _, _ = refs
        joined_tables = tables - ctes

    sql_lower = sql.lower()
    for fk_col, ref_table in fk_map.items():
        # 检查 SQL 是否引用了 FK 列
        if re.search(rf'\b{re.escape(fk_col)}\b', sql_lower):
            # 检查是否 JOIN 了关联表
            if ref_table.lower() not in joined_tables:
                warnings.append(
                    f"SQL 使用了 '{fk_col}'，建议 JOIN {ref_table} 获取关联数据")

    return warnings


def _execution_score(success: bool) -> int:
    return 15 if success else 0


def _result_score(row_count: int) -> tuple[int, list[str]]:
    """结果合理性：行数是否正常。"""
    if 1 <= row_count <= 1000:
        return 10, []
    elif row_count == 0:
        return 5, ["查询返回 0 行，可能条件过严"]
    elif row_count <= 100000:
        return 7, []
    else:
        return 3, [f"返回 {row_count:,} 行，数据量较大"]


def compute_signals(
    candidates: list[GenerationResult],
    chosen_sql: str,
    is_valid: bool,
    was_fixed: bool,
    schema_text: str,
    execution_success: bool,
    row_count: int,
) -> ConfidenceScore:
    """Layer 1: 信号打分（纯计算）。"""
    c = _consistency_score(candidates)
    # 单候选时一致性分是 0 —— 原因必须**看得见**，否则用户只看到一个没有解释的 70。
    cons_warn = ([] if len(_nonempty_skeletons(candidates)) >= 2 else
                 ["只有一个候选 SQL，没有可比对象 ⇒ 一致性不加分（单候选最高中置信）"])
    s = _syntax_score(is_valid, was_fixed)
    col, col_warn = _columns_score(chosen_sql, schema_text)
    t, tbl_warn = _tables_score(chosen_sql, schema_text)
    e = _execution_score(execution_success)
    r, res_warn = _result_score(row_count)
    join_warn = _join_warnings(chosen_sql, schema_text)

    total = c + s + col + t + e + r
    level = "high" if total >= 80 else ("medium" if total >= 50 else "low")

    return ConfidenceScore(
        score=total,
        level=level,
        details={
            "consistency": c,
            "syntax": s,
            "columns": col,
            "tables": t,
            "execution": e,
            "result": r,
        },
        warnings=col_warn + tbl_warn + res_warn + join_warn + cons_warn,
    )


# ── Layer 2: LLM 语义校验 ──

_SEMANTIC_CHECK_PROMPT = """你是一个 SQL 审查员。判断以下 SQL 是否正确回答了用户问题。

用户问题: {question}
生成的 SQL: {sql}
返回: {row_count} 行
列: {columns}
前 3 行样例: {sample_rows}

请只回答一个词:
- ACCEPT: SQL 准确回答了问题
- REJECT: SQL 有错误，没有正确回答问题
- UNCERTAIN: 需要更多信息才能判断

然后简要说明原因（20 字以内）。
回答格式: ACCEPT|原因"""


async def semantic_check(
    question: str,
    sql: str,
    columns: list[str],
    rows: list[list],
    row_count: int,
) -> tuple[str, str]:
    """Layer 2: 用轻量 LLM 做语义校验。仅中间分调用。

    Returns:
        (decision, reason): ACCEPT|REJECT|UNCERTAIN, 简短原因
    """
    try:
        from ..interpreter import _get_light_llm
        from langchain_core.messages import HumanMessage

        llm = _get_light_llm("scorer")
        sample = rows[:3] if rows else []
        sample_str = str(sample) if sample else "(无数据)"
        col_str = ", ".join(columns[:10]) if columns else "(无)"

        prompt = _SEMANTIC_CHECK_PROMPT.format(
            question=question, sql=sql, row_count=row_count,
            columns=col_str, sample_rows=sample_str,
        )
        response = await llm.ainvoke([HumanMessage(content=prompt)])
        text = (response.content if hasattr(response, "content")
                else str(response)).strip()

        for decision in ("ACCEPT", "REJECT", "UNCERTAIN"):
            if text.upper().startswith(decision):
                reason = text[len(decision):].lstrip("|：: ").strip()[:50]
                return decision, reason

        return "UNCERTAIN", "解析失败"
    except Exception as e:
        logger.warning(f"语义校验异常: {e}")
        return "UNCERTAIN", str(e)[:50]


def finalize(
    signal: ConfidenceScore,
    llm_decision: str = "",
    llm_reason: str = "",
) -> ConfidenceScore:
    """综合 Layer 1 + Layer 2，返回最终评分。"""
    signal.semantic_check = llm_decision or "skipped"

    if llm_decision == "ACCEPT":
        signal.score = max(signal.score, 60)  # LLM 认可至少给中置信
        signal.level = "high" if signal.score >= 80 else "medium"
    elif llm_decision == "REJECT":
        signal.score = min(signal.score, 39)  # LLM 否决直接归低分
        signal.level = "low"
        signal.warnings.append(f"LLM 语义检查 REJECT: {llm_reason}")

    return signal


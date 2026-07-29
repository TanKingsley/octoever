"""
SQL 置信度评分 —— 两层架构:
  Layer 1: 信号打分（纯计算，< 1ms）
  Layer 2: LLM 语义校验（仅中间分触发，~200 token，0.5s）
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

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


def _consistency_score(candidates: list[GenerationResult]) -> int:
    """一致性：候选 SQL 结构有多像。"""
    skeletons = [_sql_skeleton(r.sql) for r in candidates if r.sql.strip()]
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


def _columns_score(sql: str, schema_text: str) -> tuple[int, list[str]]:
    """列存在：SQL 中的列名是否能在 schema 里找到。"""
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


def _tables_score(sql: str, schema_text: str) -> tuple[int, list[str]]:
    """表覆盖：SQL 引用的表是否都在 schema 里。"""
    # 匹配 FROM / JOIN 后的表名
    tables = set(re.findall(
        r'\b(?:FROM|JOIN)\s+([a-z_][a-z0-9_.]*)', sql, re.I))
    schema_lower = schema_text.lower()
    missing = [t for t in tables if t.lower() not in schema_lower]
    if not missing:
        return 5, []
    else:
        return 2, [f"表 '{t}' 未在 schema 中" for t in missing]


def _join_warnings(sql: str, schema_text: str) -> list[str]:
    """检测 SQL 是否用了 FK 列但没 JOIN 关联表。"""
    warnings: list[str] = []
    # 从 schema 提取 FK 关系: col_name -> table(col)
    fk_map: dict[str, str] = {}
    for m in re.finditer(r'(\w+)\s*->\s*(\w+)\(', schema_text):
        fk_map[m.group(1).lower()] = m.group(2)

    if not fk_map:
        return []

    sql_lower = sql.lower()
    joined_tables = set(re.findall(
        r'\b(?:FROM|JOIN)\s+([a-z_][a-z0-9_.]*)', sql, re.I))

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
        warnings=col_warn + tbl_warn + res_warn + join_warn,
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

        llm = _get_light_llm()
        sample = rows[:3] if rows else []
        sample_str = str(sample) if sample else "(无数据)"
        col_str = ", ".join(columns[:10]) if columns else "(无)"

        prompt = _SEMANTIC_CHECK_PROMPT.format(
            question=question, sql=sql, row_count=row_count,
            columns=col_str, sample_rows=sample_str,
        )
        response = await llm.ainvoke([HumanMessage(content=prompt)])
        import asyncio as _a; _a.ensure_future(_record_cost(response, "scorer"))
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

async def _record_cost(response, label: str):
    try:
        from ..cost.store import record_llm_cost
        await record_llm_cost(response, model_label=label)
    except Exception:
        pass

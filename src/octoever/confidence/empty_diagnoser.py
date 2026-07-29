"""
空结果诊断 —— 查询返回 0 行时，分析原因并用 LLM 生成具体重试建议。
输出前端洞察卡片格式: {"cards": [{"title": "...", "body": "..."}]}
"""

from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger(__name__)


async def diagnose(
    question: str,
    sql: str,
    columns: list[str],
    schema_text: str,
    row_count: int,
) -> str:
    """诊断空结果原因，返回 insight 文本（前端 card 格式 JSON）。

    仅当 row_count == 0 时调用。使用轻量 LLM 生成个性化重试建议。
    """
    if row_count > 0:
        return ""

    cards: list[dict[str, str]] = []

    # 1. 检查 WHERE 条件是否过严
    where_card = _diagnose_where(sql)
    if where_card:
        cards.append(where_card)

    # 2. 建议查看实际数据分布
    data_card = _suggest_data_preview(sql, schema_text)
    if data_card:
        cards.append(data_card)

    # 3. LLM 生成具体的重试建议（根据实际问题和 SQL 上下文）
    retry_card = await _generate_retry_suggestions(question, sql, schema_text)
    cards.append(retry_card)

    # 4. 通用排查建议（精简，避免跟 LLM 生成的重叠）
    cards.append({
        "title": "🔍 通用排查",
        "body": (
            "• **查看表样例**：在用户中心 → Schema 管理中查看表结构和示例数据\n"
            "• **逐步放宽**：每次只加一个条件，确认哪一步开始返回 0 行"
        ),
    })

    result = {"cards": cards}
    return json.dumps(result, ensure_ascii=False)


def _diagnose_where(sql: str) -> dict[str, str] | None:
    """检查 WHERE 条件是否可能过严。"""
    sql_upper = sql.upper()
    where_count = sql_upper.count(" WHERE ") + sql_upper.count("\nWHERE ")
    and_count = sql_upper.count(" AND ")

    if where_count == 0:
        return None  # 没有 WHERE 但返回 0 行，可能是表确实为空

    # 多个 AND 条件 → 可能过严
    if and_count >= 3:
        return {
            "title": "⚠️ 查询条件可能过严",
            "body": (
                f"SQL 包含 **{and_count} 个 AND 条件**，可能导致没有数据同时满足所有条件。\n\n"
                "• 尝试去掉部分条件，逐步缩小范围\n"
                "• 确认每个 AND 条件之间是「且」还是「或」的关系"
            ),
        }

    if and_count >= 1:
        return {
            "title": "🔎 请确认筛选条件",
            "body": (
                "SQL 包含 WHERE 条件，返回 0 行可能因为：\n"
                "• 日期范围选择了无数据的区间\n"
                "• 字段值不匹配（如查 'active' 但实际值是 'ACTIVE'）\n"
                "• 筛选的值在数据中不存在"
            ),
        }

    return None


def _suggest_data_preview(sql: str, schema_text: str) -> dict[str, str] | None:
    """建议通过数据预览了解实际数据。"""
    # 从 SQL 中提取涉及的表名
    tables = set(re.findall(
        r'\bFROM\s+([a-z_][a-z0-9_]*)', sql, re.I))
    tables.update(re.findall(
        r'\bJOIN\s+([a-z_][a-z0-9_]*)', sql, re.I))

    if not tables:
        return None

    table_list = "、".join(sorted(tables)[:3])
    return {
        "title": "📊 查看表数据",
        "body": (
            f"涉及的表：**{table_list}**\n\n"
            f"建议先查看这些表有什么数据：\n"
            f"• 「{list(tables)[0] if tables else 'xxx'} 表有哪些字段」\n"
            f"• 「{list(tables)[0] if tables else 'xxx'} 表有哪些数据」\n"
            "了解实际数据分布后再调整查询条件"
        ),
    }


_RETRY_PROMPT = """用户查询数据库返回了 **0 条结果**，请帮用户分析原因并给出 3 条具体的重试建议。

用户问题: {question}
SQL: {sql}
相关表: {schema_context}

要求:
1. 简要分析为什么可能返回空结果（1-2 句话，针对性强）
2. 给出 3 条具体的重试示例（必须是具体问题，包含字段名或值，用户可以直接复制提问）
3. 输出格式: 分析原因|建议1|建议2|建议3（用 | 分隔每个部分）"""


async def _generate_retry_suggestions(
    question: str, sql: str, schema_text: str,
) -> dict[str, str]:
    """用轻量 LLM 生成具体的重试建议。"""
    try:
        from ..interpreter import _get_light_llm
        from langchain_core.messages import HumanMessage

        llm = _get_light_llm()
        # 只取 schema 的前 500 字符做上下文（够 LLM 知道有哪些表和字段了）
        schema_ctx = schema_text[:500] if schema_text else "(未知)"

        prompt = _RETRY_PROMPT.format(
            question=question, sql=sql, schema_context=schema_ctx,
        )
        response = await llm.ainvoke([HumanMessage(content=prompt)])
        import asyncio as _a; _a.ensure_future(_record_cost(response, "emptydiag"))
        text = (response.content if hasattr(response, "content")
                else str(response)).strip()

        # 解析 LLM 输出: 原因|建议1|建议2|建议3
        parts = text.split("|")
        if len(parts) < 3:
            return {
                "title": "💡 建议重试",
                "body": f"当前 SQL: `{_sql_short(sql[:200])}`\n\n{text}",
            }

        reason = parts[0].strip()
        suggestions = [s.strip() for s in parts[1:4] if s.strip()]

        body = f"**分析**：{reason}\n\n**试试这样问：**\n"
        for s in suggestions:
            body += f"• 「{s}」\n"
        return {"title": "💡 分析 & 重试建议", "body": body}

    except Exception as e:
        logger.warning(f"LLM 重试建议生成失败: {e}")
        return {
            "title": "💡 建议重试",
            "body": (
                f"当前 SQL: `{_sql_short(sql[:200])}`\n\n"
                "• 「看看这张表有什么数据」\n"
                "• 「统计一下有多少条记录」\n"
                "• 「查看表结构」"
            ),
        }


def _sql_short(sql: str) -> str:
    """精简 SQL 用于展示。"""
    s = sql.strip().replace("\n", " ")
    if len(s) > 150:
        s = s[:147] + "..."
    return s

async def _record_cost(response, label: str):
    try:
        from ..cost.store import record_llm_cost
        await record_llm_cost(response, model_label=label)
    except Exception:
        pass

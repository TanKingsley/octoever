"""
空结果诊断 —— 查询返回 0 行时，自动分析原因并给出建议。
输出前端洞察卡片格式: {"cards": [{"title": "...", "body": "..."}]}
"""

from __future__ import annotations

import json
import re

from ..db.connector import DatabaseConnector


def diagnose(
    question: str,
    sql: str,
    columns: list[str],
    schema_text: str,
    row_count: int,
) -> str:
    """诊断空结果原因，返回 insight 文本（前端 card 格式 JSON）。

    仅当 row_count == 0 时调用。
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

    # 3. 通用排查建议
    cards.append({
        "title": "🔍 排查建议",
        "body": (
            "• **检查数据范围**：确认查询的时间段 / 筛选条件是否包含有效数据\n"
            "• **检查字段映射**：确认自然语言中的关键词 → SQL 字段的映射是否正确\n"
            "• **试试放宽条件**：去掉部分 WHERE 条件，逐步缩小范围\n"
            "• **查看表样例**：在用户管理 → Schema 管理 中查看表结构和示例数据"
        ),
    })

    # 4. 推荐重试方式
    cards.append({
        "title": "💡 建议重试",
        "body": (
            f"当前 SQL: `{_sql_short(sql[:200])}`\n\n"
            "可以试试这样问：\n"
            f"• 「{_relax_question(question)}」\n"
            "• 「看看这张表有什么数据」\n"
            "• 「统计一下有多少条记录」"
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


def _sql_short(sql: str) -> str:
    """精简 SQL 用于展示。"""
    s = sql.strip().replace("\n", " ")
    if len(s) > 150:
        s = s[:147] + "..."
    return s


def _relax_question(question: str) -> str:
    """给原始问题一个放宽版本的建议。"""
    # 去掉"最大"、"最高"、"最近"等限制性描述
    relaxed = question
    for word in ["最大", "最小", "最高", "最低", "最近", "大于", "小于", "等于",
                 "不超过", "不低于", "排名", "前十", "前10", "top", "TOP"]:
        relaxed = relaxed.replace(word, "")
    # 去掉数字
    relaxed = re.sub(r'\d+', '', relaxed)
    relaxed = re.sub(r'\s+', ' ', relaxed).strip()
    if len(relaxed) < 3:
        return "查看所有数据"
    return relaxed or "查看所有数据"

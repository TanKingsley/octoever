"""
时间智能 —— 规则初筛（0 token）+ 轻量 LLM 解析（~150 token）。

将自然语言中的时间表达转为具体日期范围，注入 Schema prompt 帮助 LLM 生成准确 SQL。
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta

logger = logging.getLogger(__name__)

# ── 规则初筛：是否有时间表达 ──

_TIME_PATTERNS: list[str] = [
    # 相对时间
    r"(上上个?|上|下下个?|下|[本这])\s*(个?\s*)?(周|星期|月|季度?|年)",
    r"(最近|近|过去|未来|接下来|往后)\s*\d+\s*(天|周|月|年|小时|分钟)",
    r"(昨天|前天|今天|明天|后天|大前天|大后天)",
    r"(去年|今年|明年|前年|后年)",
    r"(上|本|这|下)\s*(半年)",
    r"(上半年|下半年|Q[1-4]|第[一二三四]季度)",
    r"(同比|环比|YOY|QOQ|YTD|MTD|QTD)",
    r"最近\s*(一|两|三|四|五|六|七|八|九|十)?\s*(周|月|年|季度)",
    # 绝对时间
    r"(20\d{2})\s*年\s*(\d{1,2})?\s*月?",
    r"(\d{1,2})\s*月\s*(\d{1,2})?\s*日?",
    r"(20\d{2}-\d{2}-\d{2})",
    r"(元旦|春节|清明|劳动|端午|中秋|国庆|圣诞|新年)",
    # 范围
    r"(从|自|由|自从|from).*(到|至|直到|to)",
    r"(之间|以来|以内|之后|之前|之后)",
]


def has_time_expression(question: str) -> bool:
    """规则初筛：问题是否包含时间表达。0 token。"""
    q = question.strip()
    for pat in _TIME_PATTERNS:
        if re.search(pat, q):
            return True
    return False


# ── LLM 时间解析 ──

_TIME_PARSE_PROMPT = """你是一个时间解析器。当前日期是 {today}。

请把以下问题中的时间表达解析为具体的日期范围或具体日期。

问题: {question}

要求:
1. 输出格式: 具体日期说明（不需要 JSON，直接自然语言写清楚）
2. 如果时间表达是相对的（"上个月"、"最近7天"），请基于当前日期 {today} 计算
3. 如果包含多个时间段，分别列出
4. 如果有模糊表达无法确定具体日期，给出最可能的解读
5. 60 字以内
6. 如果是同比/环比，标明对比的两个时间段
7. 如果是 YTD/MTD/QTD，解释含义并计算

示例:
- "上个月的案件" → 2026-06-01 到 2026-06-30
- "最近7天" → 2026-07-03 到 2026-07-09
- "今年Q1同比" → 2026-01-01~2026-03-31 对比 2025-01-01~2025-03-31
- "本周" → 本周一(7月6日)到周日(7月12日)
"""


async def resolve(question: str) -> str:
    """LLM 解析时间表达，返回具体时间描述。~150 token，0.5s。"""
    try:
        from ..interpreter import _get_light_llm
        from langchain_core.messages import HumanMessage

        llm = _get_light_llm()
        today = date.today().strftime("%Y-%m-%d (%A)")
        prompt = _TIME_PARSE_PROMPT.format(today=today, question=question)
        response = await llm.ainvoke([HumanMessage(content=prompt)])
        import asyncio as _a; _a.ensure_future(_record_cost(response, "timeresolve"))
        text = (response.content if hasattr(response, "content")
                else str(response)).strip()
        logger.info(f"⏰ 时间解析: '{question[:50]}...' → {text[:80]}")
        return text
    except Exception as e:
        logger.warning(f"时间解析失败: {e}")
        return ""

async def _record_cost(response, label: str):
    try:
        from ..cost.store import record_llm_cost
        await record_llm_cost(response, model_label=label)
    except Exception:
        pass

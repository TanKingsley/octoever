"""
推荐追问生成器 —— 基于当前查询结果生成自然语言跟进问题。
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from langchain_core.messages import HumanMessage, SystemMessage

from .prompts import FOLLOWUP_SYSTEM_PROMPT, FOLLOWUP_USER_PROMPT

logger = logging.getLogger(__name__)


@dataclass
class FollowupResult:
    """追问结果。"""
    questions: list[str] = field(default_factory=list)


class FollowupGenerator:
    """使用轻量模型生成推荐追问。"""

    def __init__(self):
        from . import _get_light_llm_creative
        self._llm = _get_light_llm_creative()

    async def generate(
        self,
        question: str,
        sql: str,
        columns: list[str],
        rows: list[list],
        row_count: int,
        insight_text: str = "",
        template_id: str | None = None,
    ) -> FollowupResult:
        """根据查询结果生成推荐追问。

        Args:
            question: 用户原始问题
            sql: 执行的 SQL
            columns: 列名列表
            rows: 数据行
            row_count: 总行数
            insight_text: 已生成的洞察文本
            template_id: 洞察模板 ID，为空则使用默认模板

        Returns:
            FollowupResult 包含 3-5 个推荐追问
        """
        if not rows or not columns:
            return FollowupResult(questions=[
                "能帮我看看有哪些数据表吗？",
                "数据库里大概有多少数据？",
                "最近一周的数据趋势如何？",
            ])

        # 加载自定义模板（如果有）
        followup_prompt = FOLLOWUP_SYSTEM_PROMPT
        if template_id:
            from .template_store import get_insight_template_store
            tpl = get_insight_template_store().get(template_id)
            if tpl and tpl.followup_system_prompt:
                followup_prompt = tpl.followup_system_prompt

        insight_preview = (insight_text or "")[:800]

        try:
            messages = [
                SystemMessage(content=followup_prompt),
                HumanMessage(content=FOLLOWUP_USER_PROMPT.format(
                    question=question,
                    sql=sql,
                    total_rows=row_count,
                    columns_list=", ".join(str(c) for c in columns),
                    insight=insight_preview,
                )),
            ]
            response = await self._llm.ainvoke(messages)
            import asyncio as _a; _a.ensure_future(_record_followup_cost(response))
            content = (response.content or "").strip()
            questions = self._parse_json_array(content)
            if questions:
                return FollowupResult(questions=questions[:5])
        except Exception as e:
            logger.warning(f"追问生成失败: {e}")

        return self._fallback(columns, rows)

    def _parse_json_array(self, text: str) -> list[str]:
        """从 LLM 响应中提取 JSON 数组。"""
        # 尝试直接解析
        try:
            result = json.loads(text)
            if isinstance(result, list) and all(isinstance(q, str) for q in result):
                return [q for q in result if q.strip()]
        except json.JSONDecodeError:
            pass

        # 尝试提取 ```json ... ``` 代码块
        code_match = re.search(r'```(?:json)?\s*(\[.*?\])\s*```', text, re.DOTALL)
        if code_match:
            try:
                result = json.loads(code_match.group(1))
                if isinstance(result, list):
                    return [q for q in result if isinstance(q, str) and q.strip()]
            except json.JSONDecodeError:
                pass

        # 正则兜底：提取所有带引号的字符串
        quoted = re.findall(r'"([^"]{5,80})"', text)
        if quoted:
            return [q.strip() for q in quoted if q.strip()][:5]

        return []

    def _fallback(self, columns: list[str], rows: list[list]) -> FollowupResult:
        """LLM 失败时的通用追问降级。"""
        col_names = [str(c) for c in columns[:3]]
        questions = [
            "能按时间维度看看变化趋势吗？",
        ]
        if len(col_names) >= 2:
            questions.append(f"按 {col_names[0]} 分类统计 {col_names[1]} 的情况如何？")
        if len(rows) > 5:
            questions.append("能只看排名前 3 的数据吗？")
        questions.append("能把这些数据导出成 Excel 吗？")
        return FollowupResult(questions=questions[:5])


async def _record_followup_cost(response):
    try:
        from ..cost.store import record_llm_cost
        await record_llm_cost(response, model_label="followup")
    except Exception:
        pass

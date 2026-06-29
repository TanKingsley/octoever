"""
结果洞察分析器 —— 将 SQL 执行结果转化为自然语言业务解读。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from langchain_core.messages import HumanMessage, SystemMessage

from .prompts import INTERPRET_SYSTEM_PROMPT, INTERPRET_USER_PROMPT

logger = logging.getLogger(__name__)

MAX_PREVIEW_ROWS = 20
MAX_PREVIEW_CHARS = 2000


@dataclass
class InsightResult:
    """解读结果。"""
    insight_text: str = ""
    analysis_type: str = "summary"
    key_metrics: dict[str, str] = field(default_factory=dict)
    confidence: str = "medium"


class InsightAnalyzer:
    """使用轻量模型将 SQL 查询结果解读为业务洞察。"""

    def __init__(self):
        from . import _get_light_llm
        self._llm = _get_light_llm()

    async def analyze(
        self,
        question: str,
        sql: str,
        columns: list[str],
        rows: list[list],
        row_count: int,
        schema_prompt: str = "",
        template_id: str | None = None,
    ) -> InsightResult:
        """分析查询结果并生成自然语言洞察。

        Args:
            question: 用户原始问题
            sql: 执行的 SQL
            columns: 列名列表
            rows: 数据行（完整或截断）
            row_count: 总行数
            schema_prompt: 数据库 schema（可选，用于上下文）
            template_id: 洞察模板 ID，为空则使用默认模板

        Returns:
            InsightResult 包含洞察文本和分析元信息
        """
        # 无数据：跳过 LLM 调用
        if not rows or not columns:
            return InsightResult(
                insight_text="该查询未返回任何数据，请尝试调整查询条件或扩大查询范围。",
                analysis_type="empty",
                confidence="high",
            )

        # 加载自定义模板（如果有）
        system_prompt = INTERPRET_SYSTEM_PROMPT
        if template_id:
            from .template_store import get_insight_template_store
            tpl = get_insight_template_store().get(template_id)
            if tpl and tpl.insight_system_prompt:
                system_prompt = tpl.insight_system_prompt

        # 智能注入结构化输出要求（仅当模板未定义结构时）
        _has_structure = any(kw in system_prompt for kw in (
            '## ', '板块', '输出格式', '结构化', '小标题', '标题划分',
            '一级标题', '二级标题', '###', '卡片',
        ))
        if not _has_structure:
            _format_hint = (
                "\n\n## 输出格式（必须严格遵守）\n"
                "你必须使用 ## 二级标题划分内容板块，禁止使用 > 引用、**粗体标题**、数字编号等其他格式。\n"
                "每个 ## 标题独占一行，标题下方为该板块的具体内容。\n\n"
                "正确格式示例：\n"
                "## 核心结论\n一句话总结最重要的分析发现。\n\n"
                "## 关键发现\n- **指标名**：具体数值及变化\n- **指标名**：具体数值及变化\n\n"
                "## 数据摘要\n- 总记录数：xxx 条\n- 时间范围：xxx\n\n"
                "## 风险提示\n列出需要关注的异常或风险点，每条单独一行。\n\n"
                "根据实际分析内容灵活调整板块数量和标题命名，2-5 个板块。"
            )
            # 放在 system_prompt 开头（优先级高于末尾追加）
            system_prompt = _format_hint + "\n\n" + system_prompt

        # 构建结果预览（截断行数和字符数）
        preview_rows = self._build_preview_table(columns, rows)
        results_table = self._trim_preview(preview_rows)

        try:
            messages = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=INTERPRET_USER_PROMPT.format(
                    question=question,
                    sql=sql,
                    preview_rows=min(len(rows), MAX_PREVIEW_ROWS),
                    total_rows=row_count,
                    results_table=results_table,
                )),
            ]
            response = await self._llm.ainvoke(messages)
            insight_text = (response.content or "").strip()
            analysis_type = self._detect_analysis_type(question, columns, rows)

            return InsightResult(
                insight_text=insight_text,
                analysis_type=analysis_type,
                key_metrics={"rows": str(row_count), "columns": str(len(columns))},
                confidence="medium",
            )
        except Exception as e:
            logger.warning(f"解读生成失败，降级为简单描述: {e}")
            return self._fallback(question, columns, rows, row_count)

    def _build_preview_table(self, columns: list[str], rows: list[list]) -> str:
        """构建 Markdown 表格预览。"""
        lines = ["| " + " | ".join(str(c) for c in columns) + " |"]
        lines.append("| " + " | ".join("---" for _ in columns) + " |")
        for row in rows[:MAX_PREVIEW_ROWS]:
            cells = [str(v) if v is not None else "" for v in row]
            lines.append("| " + " | ".join(cells) + " |")
        return "\n".join(lines)

    def _trim_preview(self, table: str) -> str:
        """截断过长的预览文本。"""
        if len(table) <= MAX_PREVIEW_CHARS:
            return table
        return table[:MAX_PREVIEW_CHARS] + "\n\n*(结果已截断)*"

    def _detect_analysis_type(
        self, question: str, columns: list[str], rows: list[list]
    ) -> str:
        """根据问题和数据特征检测分析类型。"""
        q = question.lower()
        if any(w in q for w in ("趋势", "增长", "下降", "变化", "trend", "over time")):
            return "trend"
        if any(w in q for w in ("排名", "top", "前十", "最大", "最多", "排行", "第几")):
            return "ranking"
        if any(w in q for w in ("对比", "比较", "vs", "同比", "环比", "差异")):
            return "comparison"
        if len(rows) == 1:
            return "summary"
        return "mixed"

    def _fallback(
        self, question: str, columns: list[str], rows: list[list], row_count: int
    ) -> InsightResult:
        """LLM 调用失败时的降级方案。"""
        col_names = "、".join(str(c) for c in columns[:5])
        if len(columns) > 5:
            col_names += f" 等 {len(columns)} 列"

        if row_count == 1:
            parts = []
            for i, col in enumerate(columns):
                val = rows[0][i] if i < len(rows[0]) else ""
                parts.append(f"- **{col}**: {val}")
            text = f"> 查询结果（共 1 条记录）\n\n" + "\n".join(parts)
        else:
            text = (
                f"> 查询返回 **{row_count}** 条记录\n\n"
                f"包含字段：{col_names}\n\n"
                f"可在 📊 表格 标签页查看详细数据并进行排序筛选。"
            )

        return InsightResult(
            insight_text=text,
            analysis_type="summary",
            key_metrics={"rows": str(row_count)},
            confidence="low",
        )

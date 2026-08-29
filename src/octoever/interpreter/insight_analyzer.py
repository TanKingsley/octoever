"""
结果洞察分析器 —— 将 SQL 执行结果转化为自然语言业务解读。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable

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

    def __init__(self, tenant_id: str = "default"):
        from . import _get_light_llm
        self._tenant_id = tenant_id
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
        on_chunk: Callable[[str, str], None] | None = None,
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
            on_chunk: 非空时走 raw openai 实时流式，逐段回调 (reasoning, content)
                供前端实时展示思考与解读文本。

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
        from .template_store import get_insight_template_store
        system_prompt = INTERPRET_SYSTEM_PROMPT
        _json_format = False
        if template_id:
            tpl = get_insight_template_store(self._tenant_id).get(template_id)
        else:
            tpl = get_insight_template_store(self._tenant_id).get_default()
        if tpl and tpl.insight_system_prompt:
            system_prompt = tpl.insight_system_prompt
            _json_format = getattr(tpl, 'json_format', False)

        _tpl_name = tpl.name if (tpl and hasattr(tpl,'name')) else '默认'
        logger.info(f"洞察模板: {_tpl_name} | JSON: {_json_format} | id: {template_id or '默认'}")

        # json_format：JSON 输出指令多位置强化（仅此分支，文本模式 json_format=False 零改动）。
        # 回归背景：模板 system prompt 内「用 markdown 风格输出/末尾加 📌 段落」等散文要求
        # 与「必须只输出 JSON」自相矛盾，强指令模型（deepseek 低温）能扛住，PA 平台
        # （temperature 被丢弃 + 平台人格）直接崩向散文。因此把 JSON 指令同时放到
        # ① system 前置（既有）② system 末尾（距用户消息最近的强制位置）③ 用户消息前置。
        _json_req = ""
        if _json_format:
            _tpl_json = getattr(tpl, 'json_template', '') if tpl else ''
            if _tpl_json:
                _json_req = (
                    "## 输出格式要求\n"
                    f"必须只输出 JSON 格式，严格遵循以下模板：{_tpl_json}\n"
                    "不要包含任何 markdown 标记或其他文字。"
                )
            else:
                _json_req = (
                    "## 输出格式要求\n"
                    '你必须只输出 JSON 格式：{"cards":[{"title":"标题","body":"内容"}]}\n'
                    "title 和 body 的内容根据下方 Prompt 要求自行决定。\n"
                    "不要包含任何 markdown 标记或其他文字。"
                )
            # ① 前置到 system prompt（既有行为，保留）
            system_prompt = _json_req + "\n\n" + system_prompt
            # ② 追加到 system prompt 末尾 —— 压过模板内散文风格要求
            system_prompt += (
                "\n\n## 最终输出格式（最高优先级）\n"
                "上面「输出格式要求」中的 JSON 模板是唯一允许的输出格式，优先于本提示中"
                "任何其它风格或格式要求（包括 markdown 加粗、`- ` 要点、`> ` 引用行、📌 段落）。"
                "你的回答必须且只能是合法 JSON，以 { 开头、以 } 结尾，"
                "不要输出任何 JSON 之外的文字或 markdown 标记。"
            )

        # 构建结果预览（截断行数和字符数）
        preview_rows = self._build_preview_table(columns, rows)
        results_table = self._trim_preview(preview_rows)

        try:
            user_prompt = INTERPRET_USER_PROMPT.format(
                question=question,
                sql=sql,
                preview_rows=min(len(rows), MAX_PREVIEW_ROWS),
                total_rows=row_count,
                results_table=results_table,
            )
            if _json_req:
                # ③ 用户消息前置 —— 最后一条消息里的格式指令位置最强，双保险
                user_prompt = _json_req + "\n\n请直接输出结果。\n\n" + user_prompt
            messages = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_prompt),
            ]
            if on_chunk is not None:
                from ..llm.langchain_agent import astream_completion
                full_text, _reasoning, usage = await astream_completion(
                    self._llm, messages,
                    on_chunk=on_chunk,
                    temperature=self._llm.temperature or 0.3,
                )
                insight_text = (full_text or "").strip()
            else:
                response = await self._llm.ainvoke(messages)
                insight_text = (response.content or "").strip()
            if _json_format:
                # LLM 输出可能带 ```json 围栏/围栏未闭合/尾随文字/数组 body，
                # 归一化为可解析的标准 JSON（json_repair 兜底），保证前端卡片可渲染。
                from ..utils.json_extract import normalize_insight_json
                insight_text = normalize_insight_json(insight_text)
            logger.info(f"LLM原始输出: {insight_text[:300]}")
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

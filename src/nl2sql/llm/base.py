"""
LLM 提供者抽象接口 —— 统一 OpenAI / Anthropic / 等后端。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal


@dataclass
class GenerationResult:
    """LLM 生成结果。"""
    sql: str
    explanation: str = ""
    raw_response: str = ""
    tokens_used: int = 0
    model: str = ""


class LLMProvider(ABC):
    """LLM 提供者的抽象基类。

    所有具体的 LLM 实现（OpenAI、Anthropic、vLLM）都应继承此类。
    """

    @abstractmethod
    async def generate_sql(
        self,
        question: str,
        schema_prompt: str,
        fewshot_prompt: str = "",
        dialect: str = "SQL",
        conversation_history: str = "",
        system_prompt_template: str | None = None,
        user_prompt_template: str | None = None,
    ) -> GenerationResult:
        """根据问题 + schema + few-shot 生成 SQL。

        Args:
            question: 用户的自然语言问题
            schema_prompt: 数据库 schema 的文本描述
            fewshot_prompt: 检索到的 few-shot 示例文本（可选）
            dialect: 目标 SQL 方言
            conversation_history: 多轮对话历史 prompt（可选）
            system_prompt_template: 自定义 System Prompt 模板（可选）
            user_prompt_template: 自定义 User Prompt 模板（可选）

        Returns:
            GenerationResult 包含生成的 SQL 和元信息
        """
        ...

    @abstractmethod
    async def explain_sql(self, sql: str, schema_prompt: str) -> str:
        """用自然语言解释一段 SQL 的含义。"""
        ...

    @abstractmethod
    async def fix_sql(self, sql: str, error_message: str, schema_prompt: str) -> GenerationResult:
        """根据错误信息尝试修复 SQL。"""
        ...

    @abstractmethod
    async def interpret_results(
        self,
        question: str,
        sql: str,
        columns: list[str],
        rows: list[list],
        row_count: int,
        schema_prompt: str = "",
    ) -> str:
        """将 SQL 执行结果解读为自然语言业务洞察。

        Args:
            question: 用户的原始自然语言问题
            sql: 生成并执行的 SQL
            columns: 结果列名列表
            rows: 结果数据行（可能被截断，用于 LLM 预览）
            row_count: 完整结果行数
            schema_prompt: 数据库 schema 文本（可选）

        Returns:
            自然语言洞察文本（markdown 格式）
        """
        ...

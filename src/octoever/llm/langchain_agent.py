"""
LangChain SQL Agent —— 高度可控的 SQL 生成 Agent。

相比 Vanna，LangChain 方案更灵活：
- 支持自定义 tool（查询 schema、执行 SQL、查文档等）
- 多轮对话 + 工具调用
- 更强的错误恢复和重试
- 可接入任意 LLM 后端
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from langchain_community.agent_toolkits import create_sql_agent
from langchain_community.utilities import SQLDatabase
from langchain_anthropic import ChatAnthropic
from langchain_openai import ChatOpenAI
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from ..config import settings
from .base import GenerationResult, LLMProvider

logger = logging.getLogger(__name__)

# LangChain SQL Agent 的 system prompt 模板
SQL_AGENT_PROMPT = """You are an expert SQL query generator. Your task is to convert natural
language questions into valid, efficient SQL queries.

## Database Schema
{schema_prompt}

## Reference Examples
{fewshot_prompt}

## Rules
1. Always use the exact table and column names as shown in the schema.
2. Use appropriate JOINs when querying across multiple tables.
3. Add meaningful aliases for readability.
4. Include comments explaining complex logic.
5. Use LIMIT for queries that might return many rows.
6. Prefer standard SQL that works across databases unless a dialect is specified.
7. If the question is ambiguous, make reasonable assumptions and note them.
8. If the question cannot be answered with the given schema, explain why.

## Output Format
Return ONLY the SQL query, wrapped in a single markdown code block.
If you need to explain anything, put it in SQL comments (-- comment).
"""


def _build_llm(
    provider: str = "openai",
    model: str | None = None,
    temperature: float = 0.0,
) -> BaseChatModel:
    """构造 LangChain 兼容的 LLM 实例。"""
    provider = provider or settings.llm_provider

    if provider == "anthropic":
        return ChatAnthropic(
            model=model or settings.sql_gen_model,
            temperature=temperature,
            api_key=settings.anthropic_api_key,
        )
    elif provider == "ollama":
        try:
            from langchain_ollama import ChatOllama
        except ImportError:
            raise ImportError("使用 Ollama 需要安装 langchain-ollama: pip install langchain-ollama")
        return ChatOllama(
            model=model or settings.sql_gen_model,
            temperature=temperature,
            base_url=settings.ollama_base_url,
        )
    else:
        import httpx

        kwargs: dict[str, Any] = dict(
            model=model or settings.sql_gen_model,
            temperature=temperature,
            api_key=settings.openai_api_key,
        )
        if settings.openai_base_url:
            kwargs["base_url"] = settings.openai_base_url
        # 禁用系统代理（避免 macOS 失效代理导致 SSL 失败）
        kwargs["http_client"] = httpx.Client(trust_env=False, timeout=60.0)
        return ChatOpenAI(**kwargs)


class LangChainSQLAgent(LLMProvider):
    """LangChain SQL Agent 封装。

    支持两种模式：
    1. Direct 模式：直接调用 LLM，传入 schema + fewshot prompt 生成 SQL
    2. Agent 模式：使用 LangChain SQL Agent，支持工具调用和数据库交互
    """

    def __init__(
        self,
        database_url: str | None = None,
        provider: str = "openai",
        model: str | None = None,
        mode: str = "direct",
    ):
        """
        Args:
            database_url: 数据库连接 URL
            provider: LLM 提供者
            model: 模型名称
            mode: "direct" (单次生成) 或 "agent" (工具调用)
        """
        self.database_url = database_url or settings.database_url
        self.provider = provider
        self.model = model or settings.sql_gen_model
        self.mode = mode
        self._llm = _build_llm(provider, model)

        # Agent 模式下初始化 SQLDatabase
        self._sql_db: SQLDatabase | None = None
        self._agent: Any = None
        if mode == "agent":
            self._init_agent()

    def _init_agent(self) -> None:
        """初始化 LangChain SQL Agent。"""
        try:
            self._sql_db = SQLDatabase.from_uri(self.database_url)
            self._agent = create_sql_agent(
                llm=self._llm,
                db=self._sql_db,
                agent_type="openai-tools",  # 使用 tool-calling 模式
                verbose=False,
                max_iterations=5,
                max_execution_time=settings.sql_timeout,
                early_stopping_method="force",
            )
        except Exception as e:
            logger.error(f"Failed to initialize LangChain SQL Agent: {e}")
            self._agent = None

    # ---- Direct 模式 ----

    async def generate_sql(
        self,
        question: str,
        schema_prompt: str,
        fewshot_prompt: str = "",
        dialect: str = "SQL",
        conversation_history: str = "",
        system_prompt_template: str | None = None,
        user_prompt_template: str | None = None,
        temperature: float | None = None,
        last_sql: str = "",
    ) -> GenerationResult:
        """生成 SQL（Direct 模式：异步 LLM 调用，不阻塞事件循环）。

        Args:
            conversation_history: 多轮对话的上下文 prompt（可为空）。
            system_prompt_template: 自定义 System Prompt 模板（支持 {variables}）。
            user_prompt_template: 自定义 User Prompt 模板（支持 {variables}）。
            temperature: 可选覆盖 LLM 温度（用于多候选并行生成）。
            last_sql: 上一轮 SQL（用于迭代编辑模式）。
        """
        if self.mode == "agent" and self._agent is not None:
            return self._generate_via_agent(question)

        # 构建模板变量
        template_vars = {
            "schema_prompt": schema_prompt or "(Schema not provided)",
            "fewshot_prompt": fewshot_prompt or "(No reference examples)",
            "question": question,
            "dialect": dialect,
            "conversation_history": conversation_history or "",
            "last_sql": last_sql or "",
        }

        # System prompt
        if system_prompt_template:
            try:
                sys_prompt = system_prompt_template.format(**template_vars)
            except KeyError as e:
                logger.warning(f"模板变量缺失 {e}，回退到默认 prompt")
                sys_prompt = SQL_AGENT_PROMPT.format(
                    schema_prompt=template_vars["schema_prompt"],
                    fewshot_prompt=template_vars["fewshot_prompt"],
                )
        else:
            sys_prompt = SQL_AGENT_PROMPT.format(
                schema_prompt=template_vars["schema_prompt"],
                fewshot_prompt=template_vars["fewshot_prompt"],
            )
            if conversation_history:
                sys_prompt += f"\n\n{conversation_history}"

        # User prompt
        if user_prompt_template:
            try:
                usr_prompt = user_prompt_template.format(**template_vars)
            except KeyError as e:
                logger.warning(f"模板变量缺失 {e}，回退到默认 user prompt")
                usr_prompt = f"Question: {question}\n\nGenerate {dialect} query:"
        else:
            usr_prompt = f"Question: {question}\n\nGenerate {dialect} query:"

        messages = [
            SystemMessage(content=sys_prompt),
            HumanMessage(content=usr_prompt),
        ]

        try:
            old_temp = self._llm.temperature
            if temperature is not None:
                self._llm.temperature = temperature
            response = await self._llm.ainvoke(messages)
            if temperature is not None:
                self._llm.temperature = old_temp
            asyncio.ensure_future(
                _record_llm_call(response, model_label="nl2sql", task_name=question[:50])
            )
            content = response.content if hasattr(response, "content") else str(response)
            sql = self._extract_sql(content)

            # Token 计数
            tokens = 0
            if hasattr(response, "response_metadata"):
                tokens = response.response_metadata.get("token_usage", {}).get("total_tokens", 0)

            return GenerationResult(
                sql=sql,
                explanation="",
                raw_response=content,
                tokens_used=tokens,
                model=self.model,
            )
        except Exception as e:
            logger.error(f"SQL generation failed: {e}")
            return GenerationResult(sql="", explanation=str(e))

    def close(self) -> None:
        """释放 httpx 连接池等底层资源。"""
        try:
            client = getattr(self._llm, 'client', None)
            if client and hasattr(client, 'close'):
                client.close()
        except Exception:
            pass

    def _generate_via_agent(self, question: str) -> GenerationResult:
        """通过 LangChain SQL Agent 生成 SQL（工具调用模式）。"""
        if self._agent is None:
            return GenerationResult(sql="", explanation="Agent not initialized")

        try:
            result = self._agent.invoke({"input": question})
            output = result.get("output", "")
            # Agent 输出可能包含中间步骤——提取最终的 SQL
            sql = self._extract_sql(output)
            return GenerationResult(sql=sql, raw_response=output, model=self.model)
        except Exception as e:
            logger.error(f"Agent generation failed: {e}")
            return GenerationResult(sql="", explanation=str(e))

    # ---- 解释与修复 ----

    async def explain_sql(self, sql: str, schema_prompt: str) -> str:
        """解释 SQL 的含义。"""
        messages = [
            SystemMessage(
                content=f"You are an SQL expert. Explain the following SQL in plain "
                f"business-friendly Chinese (中文).\n\nSchema:\n{schema_prompt}"
            ),
            HumanMessage(content=f"Explain this SQL:\n```sql\n{sql}\n```"),
        ]
        try:
            response = await self._llm.ainvoke(messages)
            asyncio.ensure_future(_record_llm_call(response, model_label="explain", task_name=sql[:50]))
            return response.content if hasattr(response, "content") else str(response)
        except Exception as e:
            return f"Explanation failed: {e}"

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

        使用轻量模型（light_model）以节省成本。
        """
        from ..interpreter.insight_analyzer import InsightAnalyzer

        analyzer = InsightAnalyzer()
        result = await analyzer.analyze(
            question=question,
            sql=sql,
            columns=columns,
            rows=rows,
            row_count=row_count,
            schema_prompt=schema_prompt,
        )
        return result.insight_text

    async def fix_sql(self, sql: str, error_message: str, schema_prompt: str) -> GenerationResult:
        """根据错误信息修复 SQL。"""
        messages = [
            SystemMessage(
                content=f"You are an SQL expert. Fix the broken SQL based on the error.\n\n"
                f"Schema:\n{schema_prompt}"
            ),
            HumanMessage(
                content=f"Original SQL:\n```sql\n{sql}\n```\n\n"
                f"Error:\n{error_message}\n\n"
                f"Provide the fixed SQL in a code block."
            ),
        ]
        try:
            response = await self._llm.ainvoke(messages)
            asyncio.ensure_future(_record_llm_call(response, model_label="fix_sql", task_name=sql[:50]))
            content = response.content if hasattr(response, "content") else str(response)
            fixed = self._extract_sql(content)
            return GenerationResult(sql=fixed, raw_response=content, model=self.model)
        except Exception as e:
            return GenerationResult(sql="", explanation=str(e))

    # ---- Helpers ----

    @staticmethod
    def _extract_sql(text: str) -> str:
        """从 LLM 输出中提取 SQL，支持多种格式。

        处理的格式（按优先级）：
        1. ```sql SELECT ... ```  (标准 markdown 代码块)
        2. ``` SELECT ... ```     (无语言标识的代码块)
        3. 以 SELECT/WITH/EXPLAIN 开头的纯文本
        4. 回退到原始文本
        """
        import re

        text = text.strip()
        if not text:
            return ""

        # 1. 优先匹配 ```sql ... ``` 或 ``` ... ``` 代码块
        # 使用 re.DOTALL 让 . 匹配换行
        pattern = r"```(?:sql|SQL)?\s*\n?(.*?)```"
        matches = re.findall(pattern, text, re.DOTALL)
        if matches:
            # 返回第一个非空匹配
            for match in matches:
                sql = match.strip()
                if sql and _looks_like_sql(sql):
                    return sql

        # 2. 如果没有任何代码块，尝试找以 SQL 关键字开头的行
        sql_keywords = r"^\s*(SELECT|WITH|EXPLAIN|DESCRIBE|SHOW|INSERT|CREATE)\b"
        lines = text.split("\n")
        sql_lines = []
        started = False
        for line in lines:
            if re.match(sql_keywords, line, re.IGNORECASE):
                started = True
            if started:
                sql_lines.append(line)
        if sql_lines:
            return "\n".join(sql_lines).strip()

        # 3. 回退：返回原文本
        return text


def _looks_like_sql(text: str) -> bool:
    """快速判断文本是否像 SQL。"""
    import re
    sql_keywords = r"^\s*(SELECT|WITH|EXPLAIN|DESCRIBE|SHOW|INSERT|CREATE|UPDATE|DELETE|ALTER|DROP)\b"
    return bool(re.match(sql_keywords, text, re.IGNORECASE))


async def _record_llm_call(response, model_label: str = "", task_name: str = "") -> None:
    """记录 LLM 调用成本（异步，不抛异常）。"""
    try:
        # 延迟导入避免循环依赖
        from ..cost.store import record_llm_cost
        await record_llm_cost(response, model_label=model_label, task_name=task_name or "")
    except Exception:
        pass

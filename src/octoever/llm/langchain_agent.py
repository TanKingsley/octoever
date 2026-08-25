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
from typing import Any, Callable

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
1. Use ONLY the table and column names exactly as shown in the schema. Never invent a table or
   column name — fabricating one is the most expensive failure (it fails at the database).
   If the question needs a field that is NOT in the schema, do NOT make one up; say the field is
   missing or use a real column from the schema instead.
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
    cost_label: str = "",
    cost_username: str = "",
    base_url: str | None = None,
    api_key: str | None = None,
) -> BaseChatModel:
    """构造 LangChain 兼容的 LLM 实例（可选自动成本追踪）。

    ``base_url`` / ``api_key`` 允许调用方显式覆盖（如模型连通性测试），
    避免通过全局 ``settings`` 临时改写造成并发竞态；未提供时回退到 settings。
    """
    provider = provider or settings.llm_provider

    llm = None
    if provider == "anthropic":
        llm = ChatAnthropic(
            model=model or settings.sql_gen_model,
            temperature=temperature,
            api_key=api_key if api_key is not None else settings.anthropic_api_key,
            max_tokens=settings.llm_max_tokens,
        )
    elif provider == "ollama":
        try:
            from langchain_ollama import ChatOllama
        except ImportError:
            raise ImportError("使用 Ollama 需要安装 langchain-ollama: pip install langchain-ollama")
        llm = ChatOllama(
            model=model or settings.sql_gen_model,
            temperature=temperature,
            base_url=base_url if base_url is not None else settings.ollama_base_url,
        )
    else:
        import httpx

        kwargs: dict[str, Any] = dict(
            model=model or settings.sql_gen_model,
            temperature=temperature,
            api_key=api_key if api_key is not None else settings.openai_api_key,
            # 输出上限 + 重试次数显式化：防啰嗦输出拖长生成耗时，
            # 重试叠加的服务端延迟也可控可见（0=关闭自动重试）
            max_tokens=settings.llm_max_tokens,
            max_retries=settings.llm_max_retries,
        )
        # 关闭 deepseek-v4-flash 默认开启的思考模式：SQL 任务用不到 CoT，
        # 思考会在修复提示上跑出 2 万+ token 内部推理（实测单次 205s）
        if settings.llm_reasoning_effort:
            kwargs["reasoning_effort"] = settings.llm_reasoning_effort
        _url = base_url if base_url is not None else settings.openai_base_url
        if _url:
            kwargs["base_url"] = _url
        # 禁用系统代理（避免 macOS 失效代理导致 SSL 失败）
        kwargs["http_client"] = httpx.Client(trust_env=False, timeout=60.0)
        llm = ChatOpenAI(**kwargs)

    if cost_label:
        from ..cost.store import wrap_llm
        return wrap_llm(llm, cost_label, cost_username)
    return llm


def _to_openai_message(m: BaseMessage) -> dict:
    """langchain BaseMessage → openai chat message dict（BaseMessage 无 to_openai()）。"""
    role = {"system": "system", "human": "user", "ai": "assistant"}.get(m.type, "user")
    return {"role": role, "content": m.content}


def _usage_val(usage: Any, key: str) -> int:
    """兼容 dict / pydantic 对象的 token 用量取值。"""
    if isinstance(usage, dict):
        return int(usage.get(key, 0) or 0)
    return int(getattr(usage, key, 0) or 0)


async def astream_completion(
    llm: Any,
    messages: list[BaseMessage],
    on_chunk: Callable[[str, str], None] | None = None,
    temperature: float = 0.0,
    timeout: float | None = None,
    suppress_reasoning: bool = False,
) -> tuple[str, str, dict]:
    """Raw openai 流式调用，保留 deepseek 的 reasoning_content（langchain 流式会剥掉）。

    langchain-openai 的流式路径（_convert_delta_to_message_chunk）只保留
    content/tool_calls，丢弃 reasoning_content —— 因此这里绕开 langchain，
    直接用底层 AsyncCompletions 客户端流式消费，把「思考 + 输出」逐段回调给
    ``on_chunk(reasoning, content)``（如 pipeline 实时推给前端）。

    Args:
        llm: CostTrackingLLM 包装或裸 ChatOpenAI（.model / .async_client 可访问）。
        messages: langchain 消息列表。
        on_chunk: 每个 delta 回调 (reasoning_text, content_text)。
        temperature: 覆盖 LLM 温度（多候选并行用）。
        timeout: 整体流式超时（s），None=不限。

    Returns:
        (full_text, full_reasoning, usage)
    """
    import time

    t0 = time.time()
    # 兼容 CostTrackingLLM 包装与裸 ChatOpenAI：裸 ChatOpenAI 没有 model 属性（初始化别名），
    # 实际模型名在 model_name 上；CostTrackingLLM.__getattr__ 转发过来同样只拿得到 model_name
    _model = getattr(llm, "model", None) or getattr(llm, "model_name", None)
    payload: dict[str, Any] = {
        "model": _model,
        "messages": [_to_openai_message(m) for m in messages],
        "stream": True,
        "temperature": temperature,
        # 对齐非流式路径的输出上限（deepseek 原生参数名；个别端点不认时见下方降级重试）
        "max_tokens": settings.llm_max_tokens,
        "stream_options": {"include_usage": True},  # 尾部块携带 token 用量
    }
    if settings.llm_reasoning_effort and not suppress_reasoning:
        payload["reasoning_effort"] = settings.llm_reasoning_effort

    stream_ctl = llm.async_client  # langchain-openai 直接暴露 AsyncCompletions
    full_text = ""
    full_reasoning = ""
    usage: Any = None

    def _consume(chunk: Any) -> None:
        nonlocal full_text, full_reasoning, usage
        if getattr(chunk, "usage", None):
            usage = chunk.usage
        if not chunk.choices:
            return
        delta = chunk.choices[0].delta
        c = getattr(delta, "content", None) or ""
        r = getattr(delta, "reasoning_content", None) or ""
        if c:
            full_text += c
        if r:
            full_reasoning += r
        if on_chunk and (c or r):
            on_chunk(r, c)

    async def _run() -> None:
        stream = await stream_ctl.create(**payload)
        async for chunk in stream:
            _consume(chunk)

    try:
        async with asyncio.timeout(timeout):  # timeout=None 即不限制
            await _run()
    except asyncio.TimeoutError:
        # 超时语义交给调用方（fix_sql 据此返回超时标记而非静默等待；generate_sql 无超时不触发）
        raise
    except Exception as e:
        # 仅当尚未收到任何内容（多为 create 阶段参数不被端点接受）才降级重试，
        # 避免流中途断开时重试导致已推内容重复；中途断开则保留已收内容返回
        if not full_text and not full_reasoning:
            logger.warning(f"[cost] LLM stream 首次失败，尝试降级参数重试: {e}")
            payload.pop("stream_options", None)
            if "max_tokens" in payload:
                payload["max_completion_tokens"] = payload.pop("max_tokens")
            try:
                async with asyncio.timeout(timeout):
                    await _run()
            except asyncio.TimeoutError:
                logger.warning(f"[cost] LLM stream [{getattr(llm, '_label', '')}] 降级重试后超时")
            except Exception as e2:
                logger.error(f"[cost] LLM stream 降级重试仍失败: {e2}")
        else:
            logger.warning(f"[cost] LLM stream 流中途中断，返回已收内容: {e}")

    # 耗时 + 成本日志（对齐 CostTrackingLLM.ainvoke 的 [cost] 格式）
    elapsed = time.time() - t0
    if elapsed >= 0.5:
        in_t = _usage_val(usage, "prompt_tokens")
        out_t = _usage_val(usage, "completion_tokens")
        logger.info(
            f"[cost] LLM stream [{getattr(llm, '_label', '')}] 耗时 {elapsed:.2f}s | "
            f"input={in_t}tok output={out_t}tok | 输出 {len(full_text)} 字符 | 思考 {len(full_reasoning)} 字符"
        )
    return full_text, full_reasoning, usage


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
        self._llm = _build_llm(provider, model, cost_label="nl2sql")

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
        on_chunk: Callable[[str, str], None] | None = None,
    ) -> GenerationResult:
        """生成 SQL（Direct 模式：异步 LLM 调用，不阻塞事件循环）。

        Args:
            conversation_history: 多轮对话的上下文 prompt（可为空）。
            system_prompt_template: 自定义 System Prompt 模板（支持 {variables}）。
            user_prompt_template: 自定义 User Prompt 模板（支持 {variables}）。
            temperature: 可选覆盖 LLM 温度（用于多候选并行生成）。
            last_sql: 上一轮 SQL（用于迭代编辑模式）。
            on_chunk: 非空时走 raw openai 实时流式，逐段回调 (reasoning, content)
                供前端实时展示思考与输出；为空保持原 ainvoke 一次性返回。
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
            # 兜底：模板若未注入 schema/few-shot（如占位符模板 "test prompt"），
            # 生成会零 grounding 而幻觉表/列。这里按原始入参补齐，保证至少带 schema。
            if schema_prompt and schema_prompt not in sys_prompt:
                sys_prompt += f"\n\n## Database Schema\n{schema_prompt}"
            if fewshot_prompt and fewshot_prompt not in sys_prompt:
                sys_prompt += f"\n\n## Reference Examples\n{fewshot_prompt}"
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
            if on_chunk is not None:
                # 实时流式：思考 + 输出逐段回调（temperature 直接进 payload，无需改实例温度）
                full_text, _reasoning, usage = await astream_completion(
                    self._llm, messages,
                    on_chunk=on_chunk,
                    temperature=temperature if temperature is not None else (self._llm.temperature or 0.0),
                )
                content = full_text
                # deepseek 思考模式会把输出预算全烧在 reasoning_content 上，visible content 可能为 0 字符——
                # 模型思考完了却没写出 SQL，抽取出来就是空候选，最后前端报「查询未返回有效 SQL」。
                # 此时关掉思考重试一次，保证拿到可见答案。
                if not content.strip():
                    logger.warning(
                        "SQL 生成可见输出为空（推理吃满输出预算）→ 关闭思考重试一次 "
                        f"(question={question[:40]!r})"
                    )
                    full_text, _reasoning, usage = await astream_completion(
                        self._llm, messages,
                        on_chunk=on_chunk,
                        temperature=temperature if temperature is not None else (self._llm.temperature or 0.0),
                        suppress_reasoning=True,
                    )
                    content = full_text
                sql = self._extract_sql(content)
                tokens = _usage_val(usage, "prompt_tokens") + _usage_val(usage, "completion_tokens")
                return GenerationResult(
                    sql=sql,
                    explanation="",
                    raw_response=content,
                    tokens_used=tokens,
                    model=self.model,
                )
            old_temp = self._llm.temperature
            if temperature is not None:
                self._llm.temperature = temperature
            response = await self._llm.ainvoke(messages)
            if temperature is not None:
                self._llm.temperature = old_temp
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

    async def fix_sql(
        self, sql: str, error_message: str, schema_prompt: str,
        on_chunk: Callable[[str, str], None] | None = None,
    ) -> GenerationResult:
        """根据错误信息修复 SQL。

        ainvoke 外包一层 ``asyncio.wait_for`` 超时：修复调用是 Step 6 最大的单点耗时
        （实测 19~34s，慢时可达 60s+ 且等待期间无任何日志，看起来像卡死）。
        超时后放弃修复并明确返回，而不是无限静默等待。
        ``on_chunk`` 非空时走实时流式（思考 + 修复 SQL 逐段回调），同样受超时约束。
        """
        logger.info(
            f"[fix] 开始修复: schema={len(schema_prompt)}字符 sql={len(sql)}字符 "
            f"err={error_message[:100]} 超时={settings.sql_fix_timeout}s"
        )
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
            if on_chunk is not None:
                full_text, _reasoning, usage = await astream_completion(
                    self._llm, messages,
                    on_chunk=on_chunk,
                    temperature=self._llm.temperature or 0.0,
                    timeout=settings.sql_fix_timeout,
                )
                fixed = self._extract_sql(full_text)
                return GenerationResult(sql=fixed, raw_response=full_text, model=self.model)
            response = await asyncio.wait_for(
                self._llm.ainvoke(messages), timeout=settings.sql_fix_timeout
            )
            content = response.content if hasattr(response, "content") else str(response)
            fixed = self._extract_sql(content)
            return GenerationResult(sql=fixed, raw_response=content, model=self.model)
        except asyncio.TimeoutError:
            logger.warning(f"[fix] LLM 修复超时（>{settings.sql_fix_timeout}s），放弃修复")
            return GenerationResult(sql="", explanation=f"LLM 修复超时（>{settings.sql_fix_timeout}s）")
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



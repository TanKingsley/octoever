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
from .model_pool import ModelPool

logger = logging.getLogger(__name__)

# 「流式拿不到 usage ⇒ 这笔调用不计价」的告警去重键（(标签, 模型)）。
# 这类端点每次调用都会命中，逐次告警会把日志淹掉；它要传达的是「配置需要改」，一次就够。
_stream_usage_warned: set[tuple[str, str]] = set()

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


class _ReasoningPreservingChatOpenAI(ChatOpenAI):
    """`ChatOpenAI` 的**唯一**改动：把流里的 `delta.reasoning_content` 捡回来。

    🔴 为什么需要它 —— 本仓长期认为「走 `astream` 就拿不到 deepseek 的思考」，
    这个结论**只对一半**：丢思考的是 langchain-openai 的**转换函数**，不是 `astream` 本身。
    `_convert_delta_to_message_chunk`（base.py:325-379）**只读五个键**
    （`id`/`role`/`content`/`function_call`/`tool_calls`）⇒ `reasoning_content`
    既不在 `content` 里、也不进 `additional_kwargs`，凭空消失。
    ⛔ 别改用 `ainvoke` 绕：非流式的 `_convert_dict_to_message`（:140-181）同样丢它。
    ⛔ 也别自己裸打 `async_client.create` 再手搓 `tool_calls` 合并 —— 那要重写
    分片合并与 usage 记账两条**已经正确**的逻辑，只为换一个字段（净亏）。

    🟢 挂载点 `_convert_chunk_to_generation_chunk`（base.py:910-962，被 `_stream`
    在 :1131 逐块调用）是**唯一**不必重写上面任何逻辑的位置：原始 `chunk` 字典到这一层
    还带着 `reasoning_content`。上游 `_stream` 先做 `chunk.model_dump()`（:1130），
    而 openai 的 `ChoiceDelta` 是 `extra="allow"` ⇒ 未声明的键**留得住**
    （实测：`model_dump()` 原样带出）。丢弃只发生在它**之后**那一步。

    🟢 装进 `additional_kwargs` 是安全的，两条都实读过源码（不是推断）：
    * **不会被回传**：`_convert_message_to_dict`（:253-306）只放行 `name` /
      `tool_calls` / `function_call` / `audio` / `__openai_role__`，其余键一律不转发。
      这条很要紧 —— 累积的 `acc` 会进 `messages` 再发下一轮，而 deepseek
      不接收入参里的 `reasoning_content`（转回去会 400）。
    * **累积正确**：`AIMessageChunk.__add__` 走 `merge_dicts`，它对 `str` 值是
      **拼接**（`langchain_core/utils/_merge.py`：`merged[right_k] += right_v`）
      ⇒ 累加后 `acc.additional_kwargs["reasoning_content"]` 就是本轮思考全文。

    ⚠️ **只对 OpenAI 兼容通道有效**：anthropic / ollama 没有这个字段
    （它们的思考在 `content` 的块里），那两个 provider 下仍然拿不到 ——
    是**显式降级**，不是回归。⛔ 别去 `content` 的块里翻替代品：思考混进正文会被前端
    当成答案的一部分显示出来。
    """

    def _convert_chunk_to_generation_chunk(
        self,
        chunk: dict,
        default_chunk_class: Any,
        base_generation_info: dict | None,
    ) -> Any:
        gen = super()._convert_chunk_to_generation_chunk(
            chunk, default_chunk_class, base_generation_info)
        if gen is None:
            # `content.delta` / `delta is None` 的块，父类本来就不产消息，照旧跳过
            return None
        choices = chunk.get("choices") or []
        if not choices:
            return gen
        delta = choices[0].get("delta") or {}
        r = delta.get("reasoning_content")
        if r:
            gen.message.additional_kwargs["reasoning_content"] = r
        return gen


def _build_llm(
    provider: str = "openai",
    model: str | None = None,
    temperature: float = 0.0,
    cost_label: str = "",
    cost_username: str = "",
    base_url: str | None = None,
    api_key: str | None = None,
    stream_usage: bool = False,
    record_type: str = "",
) -> BaseChatModel:
    """构造 LangChain 兼容的 LLM 实例（可选自动成本追踪）。

    ``base_url`` / ``api_key`` 允许调用方显式覆盖（如模型连通性测试），
    避免通过全局 ``settings`` 临时改写造成并发竞态；未提供时回退到 settings。

    ``stream_usage``（v0.112 新增，**默认关 ⇒ 存量调用点行为一字不变**）：
    🔴 只对 OpenAI 兼容分支生效。langchain-openai 仅在「默认 base_url + 默认 client」
    时才自动打开它；**本仓一律配了自定义 base_url**（deepseek 等）⇒ 它保持 None
    ⇒ 请求里不带 `stream_options.include_usage` ⇒ **流式响应里根本没有 usage**。
    后果：任何走 `astream` 的调用方都拿不到 token 数，**记不了账**。
    智能调度（agent）的最终答案轮正是流式 ⇒ 必须显式打开它才记得到账
    （见 agent/loop.py 与 docs/archive/agent-design.md）。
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
        # 🔴 **两个都必须给** —— `http_client` 只管**同步**那条。langchain-openai 对异步
        # **另建一个 client**（`openai.AsyncOpenAI`），拿不到这个实例，默认 `trust_env=True`
        # ⇒ 照样读系统代理。而智能调度全程走异步（`ainvoke` / `astream`），所以 2026-10-05
        # 之前这里**只挡住了同步、异步一直在走代理**：症状是「开关代理就
        # `模型调用失败：Connection error.`」，且代理配置在 client **构造那一刻**就读进
        # httpx 的 mounts 固化，进程几点起的就一直用那时代理的状态（只有重启能换过来）。
        # ⛔ 删掉下面任意一行，代理一开智能调度就会哑。
        kwargs["http_client"] = httpx.Client(trust_env=False, timeout=60.0)
        kwargs["http_async_client"] = httpx.AsyncClient(trust_env=False, timeout=60.0)
        if stream_usage:
            # 见 docstring：自定义 base_url 下必须显式要，否则流式响应无 usage
            kwargs["stream_usage"] = True
        # 🆕 用子类而不是 `ChatOpenAI`：唯一区别是把流里的 `reasoning_content` 捡回来
        # （走 `astream` 的调用方此前恒拿不到思考）。见该类 docstring 的取舍。
        # ⚠️ anthropic / ollama 分支**不改** —— 那两个 provider 没有这个字段。
        llm = _ReasoningPreservingChatOpenAI(**kwargs)

    if cost_label:
        from ..cost.store import wrap_llm
        return wrap_llm(llm, cost_label, cost_username,
                        record_type=record_type)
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
    raise_on_failure: bool = False,
) -> tuple[str, str, dict]:
    """LLM 流式调用，保留 deepseek 的 reasoning_content（langchain 流式会剥掉）。

    双通道：
    1. OpenAI 兼容（ChatOpenAI / deepseek 等，有 ``async_client``）：绕开 langchain，
       直接用底层 AsyncCompletions 客户端流式消费，保留 reasoning_content，
       把「思考 + 输出」逐段回调给 ``on_chunk(reasoning, content)``。
    2. 非 OpenAI 兼容（本地 Ollama / Anthropic 等，无 ``async_client``）：走 langchain
       原生 ``llm.astream(messages)`` 通用流式，reasoning_content 尽力取、usage 从
       usage_metadata 折算 —— 模型池里混用 ollama + openai 均可故障切换。

    Args:
        llm: CostTrackingLLM 包装或裸 ChatModel（.model / .model_name 可访问）。
        messages: langchain 消息列表。
        on_chunk: 每个 delta 回调 (reasoning_text, content_text)。
        temperature: 覆盖 LLM 温度（多候选并行用）。
        timeout: 整体流式超时（s），None=不限。
        raise_on_failure: 仅「无任何输出且调用失败」时向上抛异常（OpenAI 兼容通道为
            create 失败 + 降级参数重试仍失败；非 OpenAI 兼容通道为 astream 失败），
            供模型池故障切换捕获。默认 False 保持现状（静默返回空串），对
            insight / routes_query 等现有调用方零回归。流中途断开返回部分内容不抛。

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

    # langchain-openai 直接暴露 AsyncCompletions；ChatOllama 等无 async_client → None。
    # 🔴 `CostTrackingLLM` 现在把它换成了**记账垫片**（`_AsyncCompletionsShim`），
    # 语义不变：仍是「拿得到 async_client 就走裸打 `create`、否则走通用 astream」。
    # ⚠️ `FailoverLLM` 仍**刻意不暴露**它 ⇒ 池化路径恒走通用通道，两条通道结构互斥
    # —— `CostTrackingLLM` 的两个流式出口因此不需要幂等去重（见该类的 docstring）。
    stream_ctl = getattr(llm, "async_client", None)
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

    async def _run_openai() -> None:
        stream = await stream_ctl.create(**payload)
        async for chunk in stream:
            _consume(chunk)

    async def _run_generic() -> None:
        # 非 OpenAI 兼容模型（本地 Ollama / Anthropic 等）：没有 async_client，
        # 走 langchain 原生流式接口 astream。reasoning_content 取 AIMessageChunk 属性
        # （多数模型没有，取空即可）；usage_metadata 的 input/output_tokens 对齐
        # _usage_val 的 prompt/completion_tokens 口径。
        nonlocal full_text, full_reasoning, usage
        async for chunk in llm.astream(messages):
            raw_c = getattr(chunk, "content", None) or ""
            c = raw_c if isinstance(raw_c, str) else "".join(str(x) for x in raw_c)
            r = getattr(chunk, "reasoning_content", None) or ""
            if c:
                full_text += c
            if r:
                full_reasoning += r
            if on_chunk and (c or r):
                on_chunk(r, c)
            um = getattr(chunk, "usage_metadata", None) or {}
            if um:
                usage = {
                    "prompt_tokens": int(um.get("input_tokens", 0) or 0),
                    "completion_tokens": int(um.get("output_tokens", 0) or 0),
                    "total_tokens": int(um.get("total_tokens", 0) or 0),
                }
        # 🔴 拿不到 usage ⇒ 这笔调用**不会被计价**（记账代理见 usage 为空会直接跳过）。
        # 以前这里彻底静默，于是「漏账看不见」—— 生产日志里 13 次
        # `[cost] LLM stream ... input=1086tok output=6526tok` 就是这么来的：
        # OpenAI 兼容分支硬编码了 `stream_options`，通用分支没有。
        # ⚠️ 按 (标签, 模型) 只告警一次：这类端点**每次调用都会命中**，
        # 逐次告警会淹掉日志，而它要传达的是「这个配置需要改」。
        if usage is None:
            key = (getattr(llm, "_label", "") or "", _model or "")
            if key not in _stream_usage_warned:
                _stream_usage_warned.add(key)
                logger.warning(
                    f"[成本] {key[0] or '-'} [{key[1] or '-'}] 流式**未拿到 usage** ⇒ 本次调用不计价。"
                    f"OpenAI 兼容端点需要 `stream_usage=True`（构造期）或端点回传 "
                    f"stream_options.include_usage；模型池候选经 ModelPool(stream_usage=True) 打开"
                )

    _run = _run_openai if stream_ctl is not None else _run_generic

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
            if stream_ctl is None:
                # 非 OpenAI 兼容模型没有可降级的 openai 参数，直接交给调用方决定是否抛
                logger.warning(f"[cost] LLM stream 失败（非 OpenAI 兼容模型，无降级参数重试）: {e}")
                if raise_on_failure:
                    raise
            else:
                logger.warning(f"[cost] LLM stream 首次失败，尝试降级参数重试: {e}")
                payload.pop("stream_options", None)
                if "max_tokens" in payload:
                    payload["max_completion_tokens"] = payload.pop("max_tokens")
                try:
                    async with asyncio.timeout(timeout):
                        await _run_openai()
                except asyncio.TimeoutError:
                    logger.warning(f"[cost] LLM stream [{getattr(llm, '_label', '')}] [{_model or '-'}] 降级重试后超时")
                    if raise_on_failure:
                        raise
                except Exception as e2:
                    logger.error(f"[cost] LLM stream 降级重试仍失败: {e2}")
                    if raise_on_failure:
                        raise
        else:
            logger.warning(f"[cost] LLM stream 流中途中断，返回已收内容: {e}")

    # 耗时 + 成本日志（对齐 CostTrackingLLM.ainvoke 的 [cost] 格式）
    elapsed = time.time() - t0
    if elapsed >= 0.5:
        in_t = _usage_val(usage, "prompt_tokens")
        out_t = _usage_val(usage, "completion_tokens")
        logger.info(
            f"[cost] LLM stream [{getattr(llm, '_label', '')}] [{_model or '-'}] 耗时 {elapsed:.2f}s | "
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

        # 多模型池（按优先级故障切换）：llm_models 配置为空时 None → 所有路径行为与单模型一致
        self._pool: ModelPool | None = None
        try:
            if settings.llm_models.strip():
                self._pool = ModelPool(settings.llm_models)
        except Exception as e:
            logger.warning(f"[model_pool] 模型池初始化失败，回退单模型: {e}")
        # agent 模式 failover 时按 entry.key 懒重建的 agent 缓存（不预建 N 条 DB 连接）
        self._agents: dict[str, Any] = {}

        # Agent 模式下初始化 SQLDatabase
        self._sql_db: SQLDatabase | None = None
        self._agent: Any = None
        if mode == "agent":
            self._init_agent()

    def _build_agent(self, llm: Any) -> Any:
        """用指定 LLM 构建 LangChain SQL Agent（agent 模式 failover 时按 entry 重建）。

        SQLDatabase 只建一次并复用（首个 entry 构建时创建），避免 failover 时重复连库。
        """
        try:
            if self._sql_db is None:
                self._sql_db = SQLDatabase.from_uri(self.database_url)
            return create_sql_agent(
                llm=llm,
                db=self._sql_db,
                agent_type="openai-tools",  # 使用 tool-calling 模式
                verbose=False,
                max_iterations=5,
                max_execution_time=settings.sql_timeout,
                early_stopping_method="force",
            )
        except Exception as e:
            logger.error(f"Failed to initialize LangChain SQL Agent: {e}")
            return None

    def _init_agent(self) -> None:
        """初始化默认主模型的 LangChain SQL Agent。"""
        self._sql_db = None
        self._agent = self._build_agent(self._llm)

    # ---- Direct 模式 ----

    def _pool_candidates(self) -> list[tuple[Any, str, Any]]:
        """返回 [(llm, 显示名, pool_entry 或 None)]：池内健康条目按优先级优先；
        池为空或全部不可用时回退默认主模型 self._llm（None 标记 = 非池条目，不做冷却记账）。"""
        if self._pool is None:
            return [(self._llm, self.model, None)]
        entries = self._pool.healthy_llms()
        if entries:
            return [(e.llm, e.name or e.model, e) for e in entries]
        return [(self._llm, self.model, None)]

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
        on_prompt: Callable[[str, str], None] | None = None,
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
            on_prompt: 非空时在**真正调用模型之前**回调 (system_text, user_text) 原文，
                供「思考过程」面板展示原始完整提示词。多候选择优时由调用方自己去重。

        模型池模式：按优先级遍历健康条目，失败（抛异常）→ 冷却该模型切下一模型；
        空内容不记冷却（非故障）同样切下一模型。池为空/全不可用时回退默认主模型。
        """
        if self.mode == "agent":
            res = self._generate_via_agent(question)
            if res is not None:
                return res
            # agent 不可用（未初始化/构建失败）→ 回退直接生成（与旧行为一致）

        if self._pool is None:
            # 单模型旧路径：外层兜底返回空，不向上抛
            try:
                return await self._generate_once(
                    self._llm, self.model, question=question,
                    schema_prompt=schema_prompt, fewshot_prompt=fewshot_prompt,
                    dialect=dialect, conversation_history=conversation_history,
                    system_prompt_template=system_prompt_template,
                    user_prompt_template=user_prompt_template,
                    temperature=temperature, last_sql=last_sql, on_chunk=on_chunk,
                    on_prompt=on_prompt,
                )
            except Exception as e:
                logger.error(f"SQL generation failed: {e}")
                return GenerationResult(sql="", explanation=str(e))

        candidates = self._pool_candidates()
        last_err = ""
        for llm, name, entry in candidates:
            try:
                res = await self._generate_once(
                    llm, name, question=question,
                    schema_prompt=schema_prompt, fewshot_prompt=fewshot_prompt,
                    dialect=dialect, conversation_history=conversation_history,
                    system_prompt_template=system_prompt_template,
                    user_prompt_template=user_prompt_template,
                    temperature=temperature, last_sql=last_sql, on_chunk=on_chunk,
                    on_prompt=on_prompt,
                )
                if res.sql.strip():
                    if entry is not None:
                        self._pool.mark_success(entry)
                        logger.info(f"[model_pool] SQL 生成命中模型 {name}")
                    return res
                # 空内容不记冷却（可能只是模型输出空），切下一模型
                logger.warning(f"[model_pool] 模型 {name} 输出为空 SQL，切换下一模型")
                last_err = res.explanation or f"模型 {name} 未返回有效 SQL"
                continue
            except Exception as e:
                if entry is not None:
                    self._pool.mark_failure(entry)
                    logger.warning(f"[model_pool] 模型 {name} 失败，冷却 {settings.llm_failover_cooldown}s 后自动恢复: {e}")
                else:
                    logger.error(f"SQL generation failed ({name}): {e}")
                last_err = str(e)
                continue
        # 池内全部条目失败/空输出 → 兜底默认主模型（self._llm）再试一次。
        # 此前仅在「查询开始时 healthy_llms 为空」才回退默认主模型；若候选是中途才全失败的，
        # 循环耗尽后直接返回空 SQL，单池条目（如 poweragent 418）会让当次查询白白失败。
        # candidates 若已含默认主模型（entry 为 None，池空/无池场景），无需重复兜底。
        if candidates and all(e is not None for _, _, e in candidates):
            logger.warning(f"[model_pool] 池内 {len(candidates)} 个模型均未产出有效 SQL，兜底默认主模型 {self.model}")
            try:
                return await self._generate_once(
                    self._llm, self.model, question=question,
                    schema_prompt=schema_prompt, fewshot_prompt=fewshot_prompt,
                    dialect=dialect, conversation_history=conversation_history,
                    system_prompt_template=system_prompt_template,
                    user_prompt_template=user_prompt_template,
                    temperature=temperature, last_sql=last_sql, on_chunk=on_chunk,
                    on_prompt=on_prompt,
                )
            except Exception as e:
                logger.error(f"[model_pool] 兜底默认主模型 {self.model} 也失败: {e}")
                return GenerationResult(sql="", explanation=str(e))
        return GenerationResult(sql="", explanation=last_err or "所有模型均失败")

    async def _generate_once(
        self, llm: Any, model_name: str, *,
        question: str, schema_prompt: str, fewshot_prompt: str,
        dialect: str, conversation_history: str,
        system_prompt_template: str | None, user_prompt_template: str | None,
        temperature: float | None, last_sql: str,
        on_chunk: Callable[[str, str], None] | None,
        on_prompt: Callable[[str, str], None] | None = None,
    ) -> GenerationResult:
        """单模型一次 SQL 生成（Direct 模式）。异常向上抛，由池循环捕获记冷却。

        与旧 generate_sql 内体一致，仅 self._llm → 参数 llm、self.model → model_name、
        astream_completion 加 raise_on_failure=True（create 阶段失败向上抛而非静默空串）。
        """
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

        # 🆕 「思考过程」面板第 5 组「原始完整 Prompt」：把**真正发给模型的两段原文**交出去。
        # ⚠️ 位置必须在这一步之后 —— 模板 `.format()` 与「schema/fewshot 没进模板就补齐」
        #    两步都已做完，否则面板里显示的与模型看到的是两份东西（比不显示更坏）。
        # ⛔ 观测不许拖垮生成：回调异常一律吞掉。
        if on_prompt is not None:
            try:
                on_prompt(sys_prompt, usr_prompt)
            except Exception as e:
                logger.warning(f"on_prompt 回调失败（忽略）: {e}")

        if on_chunk is not None:
            # 实时流式：思考 + 输出逐段回调（temperature 直接进 payload，无需改实例温度）
            full_text, _reasoning, usage = await astream_completion(
                llm, messages,
                on_chunk=on_chunk,
                temperature=temperature if temperature is not None else (llm.temperature or 0.0),
                raise_on_failure=True,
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
                    llm, messages,
                    on_chunk=on_chunk,
                    temperature=temperature if temperature is not None else (llm.temperature or 0.0),
                    suppress_reasoning=True,
                    raise_on_failure=True,
                )
                content = full_text
            sql = self._extract_sql(content)
            tokens = _usage_val(usage, "prompt_tokens") + _usage_val(usage, "completion_tokens")
            return GenerationResult(
                sql=sql,
                explanation="",
                raw_response=content,
                tokens_used=tokens,
                model=model_name,
            )
        old_temp = llm.temperature
        if temperature is not None:
            llm.temperature = temperature
        response = await llm.ainvoke(messages)
        if temperature is not None:
            llm.temperature = old_temp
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
            model=model_name,
        )

    def set_context(self, label: str | None = None, username: str = "", tenant_id: str | None = None) -> None:
        """透传成本追踪上下文到默认主模型 + 池内已构建条目（CostTrackingLLM.set_context）。

        pipeline 每次查询前调用，保证池内条目的成本记录也带 username/label/tenant。
        """
        llms = [self._llm]
        if self._pool is not None:
            llms += [e.llm for e in self._pool._entries if e.llm is not None]
        for llm in llms:
            if hasattr(llm, "set_context"):
                try:
                    llm.set_context(label=label or "", username=username, tenant_id=tenant_id)
                except Exception as e:
                    logger.warning(f"set_context 失败: {e}")

    def close(self) -> None:
        """释放 httpx 连接池等底层资源。"""
        try:
            client = getattr(self._llm, 'client', None)
            if client and hasattr(client, 'close'):
                client.close()
        except Exception:
            pass
        if self._pool is not None:
            self._pool.close()

    @staticmethod
    def _invoke_agent(agent: Any, question: str, model_name: str = "") -> GenerationResult:
        """invoke agent 一次；异常向上抛（供模型池循环 mark_failure）。"""
        result = agent.invoke({"input": question})
        output = result.get("output", "") if isinstance(result, dict) else str(result)
        sql = LangChainSQLAgent._extract_sql(output)
        return GenerationResult(sql=sql, raw_response=output, model=model_name)

    def _generate_via_agent(self, question: str) -> GenerationResult | None:
        """通过 LangChain SQL Agent 生成 SQL（工具调用模式，支持模型池故障切换）。

        池模式：按优先级遍历池内健康模型（agent 按 entry 懒构建并缓存，避免预建 N 条 DB 连接），
        全挂回退默认主模型 agent。无任何可用 agent 时返回 None（调用方回退直接生成，与旧行为一致）。
        """
        if self._pool is None:
            # 无池：默认主模型 agent（旧行为）
            if self._agent is None:
                return None
            try:
                return self._invoke_agent(self._agent, question, self.model)
            except Exception as e:
                logger.error(f"Agent generation failed: {e}")
                return GenerationResult(sql="", explanation=str(e))

        candidates = self._pool.healthy_llms()
        if not candidates:
            # 池内无健康条目 → 回退默认主模型 agent
            if self._agent is None:
                return None
            try:
                return self._invoke_agent(self._agent, question, self.model)
            except Exception as e:
                logger.error(f"Agent generation failed (default): {e}")
                return GenerationResult(sql="", explanation=str(e))

        last_err = ""
        for e in candidates:
            agent = self._agents.get(e.key)
            if agent is None:
                agent = self._build_agent(e.llm)
                if agent is None:
                    last_err = e.build_error or f"模型 {e.name or e.model} Agent 构建失败"
                    continue
                self._agents[e.key] = agent
            try:
                res = self._invoke_agent(agent, question, e.name or e.model)
                if res.sql.strip():
                    self._pool.mark_success(e)
                    logger.info(f"[model_pool] Agent 命中模型 {e.name or e.model}")
                    return res
                last_err = res.explanation or f"模型 {e.name or e.model} 未返回有效 SQL"
                continue
            except Exception as ex:
                self._pool.mark_failure(e)
                logger.warning(f"[model_pool] Agent 模型 {e.name or e.model} 失败，冷却切换: {ex}")
                last_err = str(ex)
                continue
        # 池内全部失败 → 回退默认主模型 agent
        if self._agent is not None:
            try:
                return self._invoke_agent(self._agent, question, self.model)
            except Exception as ex:
                last_err = str(ex)
        return GenerationResult(sql="", explanation=last_err or "所有模型均失败")

    # ---- 解释与修复 ----

    async def explain_sql(self, sql: str, schema_prompt: str) -> str:
        """解释 SQL 的含义（模型池：按优先级遍历，失败冷却切换）。"""
        if self._pool is None:
            try:
                return await self._explain_once(self._llm, self.model, sql, schema_prompt)
            except Exception as e:
                return f"Explanation failed: {e}"
        last_err = ""
        for llm, name, entry in self._pool_candidates():
            try:
                text = await self._explain_once(llm, name, sql, schema_prompt)
                if text and not text.startswith("Explanation failed:"):
                    if entry is not None:
                        self._pool.mark_success(entry)
                        logger.info(f"[model_pool] SQL 解释命中模型 {name}")
                    return text
                last_err = text or f"模型 {name} 解释失败"
                continue
            except Exception as e:
                if entry is not None:
                    self._pool.mark_failure(entry)
                    logger.warning(f"[model_pool] 模型 {name} 解释失败，冷却切换: {e}")
                last_err = str(e)
                continue
        return f"Explanation failed: {last_err}"

    async def _explain_once(self, llm: Any, model_name: str, sql: str, schema_prompt: str) -> str:
        """单模型一次 SQL 解释。异常向上抛，由池循环捕获记冷却。"""
        messages = [
            SystemMessage(
                content=f"You are an SQL expert. Explain the following SQL in plain "
                f"business-friendly Chinese (中文).\n\nSchema:\n{schema_prompt}"
            ),
            HumanMessage(content=f"Explain this SQL:\n```sql\n{sql}\n```"),
        ]
        response = await llm.ainvoke(messages)
        return response.content if hasattr(response, "content") else str(response)

    async def interpret_results(
        self,
        question: str,
        sql: str,
        columns: list[str],
        rows: list[list],
        row_count: int,
        schema_prompt: str = "",
        tenant_id: str = "default",
    ) -> str:
        """将 SQL 执行结果解读为自然语言业务洞察。

        使用轻量模型（light_model）以节省成本。
        """
        from ..interpreter.insight_analyzer import InsightAnalyzer

        analyzer = InsightAnalyzer(tenant_id=tenant_id)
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
        if self._pool is None:
            try:
                return await self._fix_once(self._llm, self.model, sql, error_message, schema_prompt, on_chunk)
            except asyncio.TimeoutError:
                logger.warning(f"[fix] LLM 修复超时（>{settings.sql_fix_timeout}s），放弃修复")
                return GenerationResult(sql="", explanation=f"LLM 修复超时（>{settings.sql_fix_timeout}s）")
            except Exception as e:
                return GenerationResult(sql="", explanation=str(e))

        # 模型池：按优先级遍历，失败（含超时）冷却切换
        last_err = ""
        for llm, name, entry in self._pool_candidates():
            try:
                res = await self._fix_once(llm, name, sql, error_message, schema_prompt, on_chunk)
                if res.sql.strip():
                    if entry is not None:
                        self._pool.mark_success(entry)
                        logger.info(f"[model_pool] SQL 修复命中模型 {name}")
                    return res
                last_err = res.explanation or f"模型 {name} 未返回修复 SQL"
                continue
            except asyncio.TimeoutError:
                if entry is not None:
                    self._pool.mark_failure(entry)
                last_err = f"LLM 修复超时（>{settings.sql_fix_timeout}s）"
                logger.warning(f"[model_pool] 模型 {name} 修复超时，冷却切换")
                continue
            except Exception as e:
                if entry is not None:
                    self._pool.mark_failure(entry)
                    logger.warning(f"[model_pool] 模型 {name} 修复失败，冷却切换: {e}")
                last_err = str(e)
                continue
        return GenerationResult(sql="", explanation=last_err or "所有模型均失败")

    async def _fix_once(
        self, llm: Any, model_name: str, sql: str, error_message: str,
        schema_prompt: str, on_chunk: Callable[[str, str], None] | None,
    ) -> GenerationResult:
        """单模型一次 SQL 修复。异常（含超时）向上抛，由池循环捕获记冷却。"""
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
        if on_chunk is not None:
            full_text, _reasoning, _usage = await astream_completion(
                llm, messages,
                on_chunk=on_chunk,
                temperature=llm.temperature or 0.0,
                timeout=settings.sql_fix_timeout,
                raise_on_failure=True,
            )
            fixed = self._extract_sql(full_text)
            return GenerationResult(sql=fixed, raw_response=full_text, model=model_name)
        response = await asyncio.wait_for(
            llm.ainvoke(messages), timeout=settings.sql_fix_timeout
        )
        content = response.content if hasattr(response, "content") else str(response)
        fixed = self._extract_sql(content)
        return GenerationResult(sql=fixed, raw_response=content, model=model_name)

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
            # 🔴 2026-10-27：碰到**收尾围栏就停**。模型写出「说明 + ```sql + `-- 注释` + SELECT … + ```」
            # 时，块内容以注释开头 ⇒ `_looks_like_sql` 判假 ⇒ 代码块那条路放弃、落到这里，
            # 而这里原先会一直收集到文本末尾 —— 结尾的 ``` 被当成 SQL 的一部分
            # ⇒ 校验直接报「SQL 语法不正确，请检查语句结构」（实测 line 23 col 3 就是这个反引号）。
            if started and line.strip().startswith("```"):
                break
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



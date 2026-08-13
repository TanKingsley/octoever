"""
查询管线 —— schema → fewshot → cache → LLM → 校验 → 执行 → 洞察 → 记录。
从 routes_query.py 中提取，独立可测试。
"""

from __future__ import annotations

import asyncio, re
import logging
import time
from datetime import date, datetime
from decimal import Decimal
from typing import Callable

from ..config import settings
from ..llm.base import GenerationResult
from ..llm.langchain_agent import LangChainSQLAgent
from ..db.executor import SQLExecutor
from .deps import (
    get_connector, get_executor, get_validator, get_engine,
    get_schema_retriever, get_fewshot_retriever, get_fewshot_store,
    get_cache, get_history_store, get_conversation_store, get_prompt_store,
    ensure_schema_indexed, insight_to_text,
)
from .schemas import NLQueryRequest

logger = logging.getLogger(__name__)


# ---- Layer 3: LLM 变量填值 ----

async def _llm_fill_variables(
    engine: LangChainSQLAgent,
    sql_template: str,
    cached_question: str,
    new_question: str,
    new_var_map: dict[str, str],
) -> str | None:
    """用 LLM 将 SQL 模板中的变量值替换为新的值。"""
    from langchain_core.messages import HumanMessage, SystemMessage

    prompt = f"""You are an SQL variable substitution tool. Replace the variables in the SQL template
based on the new question. ONLY change literal values (numbers, strings, dates, time expressions).
Do NOT change any SQL keywords, table names, column names, or structure.

## Old Question
{cached_question}

## New Question
{new_question}

## Variable Mapping
""" + "\n".join(f"- {{{k}}} → {v}" for k, v in new_var_map.items()) + f"""

## SQL Template
{sql_template}

Return ONLY the modified SQL, no explanation."""

    messages = [
        SystemMessage(content="You are a precise SQL variable substitution tool. Return only SQL."),
        HumanMessage(content=prompt),
    ]
    try:
        result = await engine._llm.ainvoke(messages)
        text = result.content if hasattr(result, "content") else str(result)
        if text and text.strip():
            return text.strip()
    except Exception as e:
        logger.warning(f"LLM 变量填值失败: {e}")
    return None


# ---- 意图分类 ----

_INTENT_LLM_PROMPT = """判断以下用户输入的意图，只回答一个词: chat / meta / edit / query

- chat: 闲聊、打招呼（"你好"、"谢谢"）
- meta: 询问数据库结构（"有哪些表"、"表结构"、"字段"、"这个数据库有什么"）
- edit: 对上一轮 SQL 做微调（"只看上个月的"、"按金额排序"、"加上条件"）
- query: 数据查询（默认）

只输出一个词，不要解释。"""


async def _classify_intent(question: str) -> str:
    """判断意图：规则初筛（0 token）+ LLM 兜底（~35 token）。"""
    ql = question.lower().strip()
    # 闲聊：关键词
    chat_keywords = ["你好", "谢谢", "再见", "您好", "hi", "hello", "thanks", "bye", "你是谁", "帮助", "help"]
    if any(ql == kw or ql.startswith(kw + " ") or ql == kw for kw in chat_keywords):
        return "chat"
    # 元数据：正则初筛
    meta_patterns = [
        r"(有几|多少|什么|啥|哪些|都有哪些|所有|全部|列出|几张|多少张).*表",
        r"(数据库|db).*有.*(表|什么|啥|哪些)",
        r"显示.*表",
        r".*表.*(结构|字段|列|有哪些列|有哪些字段|schema|信息|数据|内容|干嘛|做什么|用途)",
        r"^(表|table).*(信息|数据|内容|结构|干嘛|做什么)",
        r"^(查看|看看|看下).*(表|数据库|schema)",
    ]
    for pat in meta_patterns:
        if re.search(pat, ql):
            return "meta"
    # 编辑：正则初筛
    edit_patterns = [
        r"^(只看|只要|仅看|去掉|加上|改成|换成|换为|改为)",
        r"(按|按照|用).*(排序|倒序|正序|分组|排列)",
        r"^(不要|去除|移除).*",
        r"^(限制|只要前|只要top|只要 TOP).*",
    ]
    for pat in edit_patterns:
        if re.search(pat, ql):
            return "edit"

    # 正则未命中 + 短问题（< 25 字或包含疑问词）→ LLM 兜底判断
    is_short = len(ql) <= 25
    has_question_words = any(w in ql for w in ("什么", "怎么", "如何", "哪些", "有没有", "可以", "能", "what", "how"))
    if is_short or has_question_words:
        try:
            from ..interpreter import _get_light_llm
            from langchain_core.messages import HumanMessage
            llm = _get_light_llm("precheck")
            prompt = _INTENT_LLM_PROMPT + f"\n\n用户输入: {question}"
            response = await llm.ainvoke([HumanMessage(content=prompt)])
            intent = (response.content if hasattr(response, "content")
                      else str(response)).strip().lower()
            if intent in ("chat", "meta", "edit", "query"):
                return intent
        except Exception:
            pass

    return "query"


# ---- 主管线 ----

async def run_pipeline(
    req: NLQueryRequest,
    request_id: str,
    on_event: Callable[[dict], None] | None = None,
    username: str = "",
    tenant_id: str = "default",
) -> dict:
    """共享查询流水线：schema → fewshot → cache → LLM → 校验 → 执行。

    Args:
        req: 查询请求
        request_id: 日志追踪 ID
        on_event: 可选 SSE 事件回调
        username: 当前用户

    Returns:
        dict 包含 SQLResult 所需的所有字段
    """
    def _emit(data: dict) -> None:
        if on_event:
            on_event(data)

    gen_result = GenerationResult(sql="")  # 初始值，各分支覆盖
    candidate_results: list[GenerationResult] = []

    # ============================================================
    #  Step 0 — 语义解析
    # ============================================================
    t0 = time.perf_counter()
    semantic_context = ""
    try:
        from ..semantic.resolver import SemanticResolver
        resolver = SemanticResolver()
        resolve_result = resolver.resolve(req.question)
        if resolve_result.prompt_snippet:
            semantic_context = resolve_result.prompt_snippet
            logger.info(f"[{request_id}] Step 0/8 — 语义匹配: {len(resolve_result.matched_terms)} terms, {len(resolve_result.matched_metrics)} metrics")
        else:
            logger.info(f"[{request_id}] Step 0/8 — 无语义词匹配")
    except Exception as e:
        logger.warning(f"[{request_id}] Step 0/8 — 语义解析失败（非致命）: {e}")

    # ============================================================
    #  Step 1 — Schema 检索
    # ============================================================
    t1 = time.perf_counter()
    logger.info(f"[{request_id}] Step 1/8 — Schema 检索开始 (top_k={req.top_k_schema})")
    schema_prompt = ""
    schema_retriever = None
    try:
        schema_retriever = await ensure_schema_indexed(tenant_id)
        schema_prompt = await schema_retriever.retrieve_prompt(req.question, top_k=req.top_k_schema)
    except Exception as e:
        logger.warning(f"[{request_id}] Step 1/8 — Schema 向量检索失败，降级为全量 DDL: {e}")
    if not schema_prompt:
        # 降级：直接取全表 DDL，但限制 15 张防止 token 爆炸
        all_tables = get_connector(tenant_id).get_all_tables_info()
        capped = all_tables[:15]
        schema_prompt = "\n".join(t.to_prompt_text() for t in capped)
        if len(all_tables) > 15:
            schema_prompt += f"\n-- (共 {len(all_tables)} 张表，仅展示前 15 张)"
        _emit({"stage": "schema", "status": "degraded", "reason": f"fallback_ddl ({len(capped)}/{len(all_tables)})"})
    else:
        _emit({"stage": "schema", "status": "done", "elapsed_ms": round((time.perf_counter()-t1)*1000)})
    if semantic_context:
        schema_prompt = semantic_context + "\n" + schema_prompt
    logger.info(f"[{request_id}] Step 1/8 — Schema 检索完成 ({time.perf_counter()-t1:.2f}s, {len(schema_prompt)} chars)")

    # 1.5. 业务文档检索
    t15 = time.perf_counter()
    doc_context = ""
    if settings.doc_retrieval_enabled:
        try:
            from ..utils.doc_store import DocStore
            doc_store = DocStore(provider=schema_retriever.provider if schema_retriever else None)
            doc_context = await doc_store.retrieve(req.question)
            if doc_context:
                schema_prompt = doc_context + "\n" + schema_prompt
                logger.info(f"[{request_id}] Step 1.5/8 — 文档检索: {len(doc_context)} chars")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 1.5/8 — 文档检索失败: {e}")
    logger.info(f"[{request_id}] Step 1.5/8 — 文档检索 ({time.perf_counter()-t15:.2f}s, {'hit' if doc_context else 'skip'})")

    # ============================================================
    #  Step 2 — Few-shot 检索
    # ============================================================
    t2 = time.perf_counter()
    logger.info(f"[{request_id}] Step 2/8 — Few-shot 检索开始 (top_k={req.top_k_fewshot})")
    fewshot_prompt = ""
    try:
        fewshot_retriever = get_fewshot_retriever(tenant_id)
        if schema_retriever is not None:
            fewshot_retriever._provider = schema_retriever.provider
        fewshot_prompt = await fewshot_retriever.retrieve_prompt(req.question, top_k=req.top_k_fewshot)
    except Exception as e:
        logger.warning(f"[{request_id}] Step 2/8 — Few-shot 检索失败，降级为空: {e}")
    if fewshot_prompt:
        _emit({"stage": "fewshot", "status": "done", "elapsed_ms": round((time.perf_counter()-t2)*1000)})
    else:
        _emit({"stage": "fewshot", "status": "degraded", "reason": "fallback_empty"})
    logger.info(f"[{request_id}] Step 2/8 — Few-shot 检索完成 ({time.perf_counter()-t2:.2f}s, {len(fewshot_prompt)} chars)")

    # ============================================================
    #  Step 3 — 语义缓存
    # ============================================================
    from_cache = False
    gen_result = GenerationResult(sql="")
    # DML 类问题跳过缓存（避免返回旧 SELECT）
    _dml_keywords = ["修改", "删除", "插入", "更新", "添加", "新增", "改成", "改为", "改成", "删除掉",
                     "update", "delete", "insert", "drop", "alter", "replace"]
    _is_dml_question = any(kw in req.question.lower() for kw in _dml_keywords)
    cache = get_cache(tenant_id)
    if cache is not None and not _is_dml_question:
        t_cache = time.perf_counter()
        logger.info(f"[{request_id}] Step 3/8 — 语义缓存查询开始")
        try:
            cache_result = await cache.lookup(req.question)
            if cache_result.source in ("cache_direct", "cache_substituted"):
                from_cache = True
                gen_result = GenerationResult(sql=cache_result.sql or "", tokens_used=0, model="cache")
                _emit({"stage": "cache", "status": "hit", "source": cache_result.source, "elapsed_ms": round((time.perf_counter()-t_cache)*1000)})
                logger.info(f"[{request_id}] Step 3/8 — 缓存命中 (source={cache_result.source}, {time.perf_counter()-t_cache:.2f}s)")
            elif cache_result.source == "cache_llm_fill_needed":
                fill_sql = await _llm_fill_variables(
                    engine=get_engine(tenant_id), sql_template=cache_result.cached_sql_template or "",
                    cached_question=cache_result.cached_original_q or "",
                    new_question=req.question, new_var_map=cache_result.var_map or {},
                )
                if fill_sql:
                    from_cache = True
                    gen_result = GenerationResult(sql=fill_sql, tokens_used=0, model="cache+llm_fill")
                    _emit({"stage": "cache", "status": "fill", "elapsed_ms": round((time.perf_counter()-t_cache)*1000)})
                    logger.info(f"[{request_id}] Step 3/8 — 缓存 L3 填充成功 ({time.perf_counter()-t_cache:.2f}s)")
                else:
                    _emit({"stage": "cache", "status": "fill_failed", "elapsed_ms": round((time.perf_counter()-t_cache)*1000)})
                    logger.info(f"[{request_id}] Step 3/8 — 缓存 L3 填充失败")
            else:
                _emit({"stage": "cache", "status": "miss", "elapsed_ms": round((time.perf_counter()-t_cache)*1000)})
                logger.info(f"[{request_id}] Step 3/8 — 缓存未命中 ({time.perf_counter()-t_cache:.2f}s)")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 3/8 — 缓存查询失败，跳过: {e}")
            _emit({"stage": "cache", "status": "degraded", "reason": "error"})
    else:
        logger.info(f"[{request_id}] Step 3/8 — 缓存未启用，跳过")

    # ============================================================
    #  Step 4 — 上下文 + Prompt 模板
    # ============================================================
    t4 = time.perf_counter()
    logger.info(f"[{request_id}] Step 4/8 — 上下文 + Prompt 模板构建开始")
    conv_history = ""
    if req.conversation_id:
        conv_store = get_conversation_store(tenant_id)
        conv_history = conv_store.build_context_prompt(req.conversation_id)
        logger.info(f"[{request_id}] Step 4/8 — 对话上下文: {len(conv_history)} chars")
    else:
        logger.info(f"[{request_id}] Step 4/8 — 无对话上下文")

    # 编辑模式：取得上一轮 SQL 作为修改基础
    _intent = await _classify_intent(req.question)
    is_edit = (_intent == "edit" and conv_history)
    last_sql = ""
    if is_edit:
        conv_store = get_conversation_store(tenant_id)
        turns = conv_store.get_turns(req.conversation_id, limit=1)
        if turns:
            last_sql = turns[0].sql
            logger.info(f"[{request_id}] Step 4/8 — 迭代编辑模式: last_sql={last_sql[:80]}...")

    sys_tpl, usr_tpl = None, None
    if req.prompt_template_id:
        tpl = get_prompt_store(tenant_id).get(req.prompt_template_id)
        if tpl:
            sys_tpl, usr_tpl = tpl.system_prompt, tpl.user_prompt
            logger.info(f"[{request_id}] Step 4/8 — Prompt 模板: {tpl.name}")
    if sys_tpl is None:
        default_tpl = get_prompt_store(tenant_id).get_default()
        sys_tpl, usr_tpl = default_tpl.system_prompt, default_tpl.user_prompt
        logger.info(f"[{request_id}] Step 4/8 — Prompt 模板: 默认")

    # 编辑模式：替换 System Prompt（不从头生成，仅修改现有 SQL）
    _EDIT_SYS = """You are a SQL editor. Your job is to MODIFY an existing SQL query based on a natural language instruction.
- Keep the query structure unchanged when possible
- Only change what the instruction asks for (add/remove conditions, change ordering, add columns, etc.)
- Do NOT generate a completely new query unless the instruction requires it
- Return ONLY the modified SQL, no explanation

{schema_prompt}
{fewshot_prompt}"""
    if is_edit and last_sql:
        sys_tpl = _EDIT_SYS
        usr_tpl = "Existing SQL:\n{last_sql}\n\nInstruction: {question}\n\nReturn ONLY the modified SQL:"

    logger.info(f"[{request_id}] Step 4/8 — 上下文 + Prompt 模板完成 ({time.perf_counter()-t4:.2f}s)")

    # 4.5. 时间智能：规则初筛 → LLM 解析时间表达
    t45 = time.perf_counter()
    time_context = ""
    from ..utils.time_resolver import has_time_expression, resolve as resolve_time
    if has_time_expression(req.question):
        try:
            time_context = await resolve_time(req.question)
            if time_context:
                schema_prompt = f"-- ⏰ 时间上下文: {time_context}\n\n{schema_prompt}"
                logger.info(f"[{request_id}] Step 4.5/8 — 时间解析: {time_context[:80]}")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 4.5/8 — 时间解析失败: {e}")
    logger.info(f"[{request_id}] Step 4.5/8 — 时间智能 ({time.perf_counter()-t45:.2f}s, {'hit' if time_context else 'skip'})")

    # ============================================================
    #  Step 5 — LLM 生成 SQL（3 路并行，不同温度 → 取最优）
    # ============================================================
    engine = get_engine(tenant_id)
    # 每次查询前更新成本追踪上下文
    try:
        if hasattr(engine._llm, "set_context"):
            engine._llm.set_context(label="nl2sql", username=username)
        from ..interpreter import _get_light_llm as _light, _get_light_llm_creative as _creative
        for _fn in (_light, _creative):
            try:
                _llm = _fn()
                if hasattr(_llm, "set_context"):
                    _llm.set_context(username=username)
            except Exception:
                pass
    except Exception:
        pass
    if not from_cache:
        t5 = time.perf_counter()
        # 编辑模式：1 路生成（确定性高，省 token）
        if is_edit:
            logger.info(f"[{request_id}] Step 5/8 — 迭代编辑 SQL 生成 (model={settings.sql_gen_model})")
            candidate_results = [await engine.generate_sql(
                question=req.question, schema_prompt=schema_prompt,
                fewshot_prompt=fewshot_prompt, dialect=req.dialect,
                conversation_history=conv_history,
                system_prompt_template=sys_tpl, user_prompt_template=usr_tpl,
                temperature=0, last_sql=last_sql,
            )]
            total_tokens = candidate_results[0].tokens_used or 0
            _emit({"stage": "llm", "status": "done",
                   "tokens": total_tokens, "model": engine.model,
                   "elapsed_ms": round((time.perf_counter()-t5)*1000),
                   "candidates": 1, "mode": "edit"})
            logger.info(f"[{request_id}] Step 5/8 — 编辑生成完成 ({time.perf_counter()-t5:.2f}s, tokens={total_tokens})")
        else:
            logger.info(f"[{request_id}] Step 5/8 — 多候选 SQL 生成开始 (model={settings.sql_gen_model}, 2-way parallel)")
            candidate_results = await asyncio.gather(
                engine.generate_sql(question=req.question, schema_prompt=schema_prompt,
                    fewshot_prompt=fewshot_prompt, dialect=req.dialect,
                    conversation_history=conv_history,
                    system_prompt_template=sys_tpl, user_prompt_template=usr_tpl,
                    temperature=0),
                engine.generate_sql(question=req.question, schema_prompt=schema_prompt,
                    fewshot_prompt=fewshot_prompt, dialect=req.dialect,
                    conversation_history=conv_history,
                    system_prompt_template=sys_tpl, user_prompt_template=usr_tpl,
                    temperature=0.5),
            )
            total_tokens = sum(r.tokens_used for r in candidate_results if r.tokens_used)
            _emit({"stage": "llm", "status": "done",
                   "tokens": total_tokens, "model": engine.model,
                   "elapsed_ms": round((time.perf_counter()-t5)*1000),
                   "candidates": 2})
            logger.info(f"[{request_id}] Step 5/8 — 2 候选生成完成 ({time.perf_counter()-t5:.2f}s, total_tokens={total_tokens})")
    else:
        _emit({"stage": "llm", "status": "skipped", "reason": "cache_hit"})
        logger.info(f"[{request_id}] Step 5/8 — LLM 生成跳过（缓存命中）")

    # ============================================================
    #  Step 6 — 校验（多候选择优，替代串行修复）
    # ============================================================
    t6 = time.perf_counter()

    # 6a. DML 提前检测：先剥 markdown 再检查（LLM 输出通常带 ```sql ... ```）
    is_dml = False
    if gen_result.sql and SQLExecutor.is_dml(gen_result.sql):
        is_dml = True
        logger.info(f"[{request_id}] Step 6/8 — 检测到 DML (gen_result)")
    elif candidate_results:
        for r in candidate_results:
            if r.sql and SQLExecutor.is_dml(r.sql):
                is_dml = True
                gen_result = r
                logger.info(f"[{request_id}] Step 6/8 — 检测到 DML (candidate)")
                break
    if is_dml:
        logger.info(f"[{request_id}] Step 6/8 — DML 跳过语法校验，等待确认/审批")

    logger.info(f"[{request_id}] Step 6/8 — SQL 校验开始（多候选择优）" + (" [DML已跳过]" if is_dml else ""))
    validator = get_validator(dialect=req.dialect.lower()) if req.dialect and req.dialect.upper() != "SQL" else get_validator()
    validation_errors: list[str] = []
    retry_count = 0

    if is_dml:
        # DML 操作：只做语法校验，不拦增删改类型
        validation = validator.validate_syntax(gen_result.sql)
        if not validation.is_valid:
            logger.info(f"[{request_id}] Step 6/8 — DML 语法错误，尝试修复")
            fix_result = await engine.fix_sql(
                sql=gen_result.sql,
                error_message="; ".join(validation.errors),
                schema_prompt=schema_prompt,
            )
            if fix_result.sql and fix_result.sql != gen_result.sql:
                gen_result = fix_result
                validation = validator.validate_syntax(gen_result.sql)
        validation_errors = validation.errors if not validation.is_valid else []
        retry_count = 0
        logger.info(f"[{request_id}] Step 6/8 — DML 校验{'通过' if not validation_errors else f'失败({len(validation_errors)} errors)'}")

    elif not from_cache:
        # 并行校验所有候选，选第一条通过的
        validations = [validator.validate_syntax(r.sql) for r in candidate_results]
        best_idx = -1
        best_error_count = 999
        for i, (r, v) in enumerate(zip(candidate_results, validations)):
            if v.is_valid and r.sql.strip():
                best_idx = i
                break
            err_len = len(v.errors)
            if err_len < best_error_count and r.sql.strip():
                best_error_count = err_len
                best_idx = i

        if best_idx >= 0:
            gen_result = candidate_results[best_idx]
            validation = validations[best_idx]
            chosen = "first-valid" if validation.is_valid else f"best-of-3 ({best_error_count} errors)"
            logger.info(f"[{request_id}] Step 6/8 — 候选选择: {chosen} (idx={best_idx})")
        else:
            gen_result = candidate_results[0]
            validation = validations[0]

        if not validation.is_valid:
            retry_count = 1
            logger.info(f"[{request_id}] Step 6/8 — 候选均不合法，尝试修复（{best_error_count} errors）")
            fix_result = await engine.fix_sql(
                sql=gen_result.sql,
                error_message="; ".join(validation.errors),
                schema_prompt=schema_prompt,
            )
            if fix_result.sql and fix_result.sql != gen_result.sql:
                gen_result = fix_result
                validation = validator.validate_syntax(gen_result.sql)
        validation_errors = validation.errors if not validation.is_valid else []
    else:
        # 缓存命中：直接校验
        validation = validator.validate_syntax(gen_result.sql)
        if not validation.is_valid:
            logger.info(f"[{request_id}] Step 6/8 — 缓存 SQL 校验失败，重新生成...")
            gen_result = await engine.generate_sql(
                question=req.question, schema_prompt=schema_prompt,
                fewshot_prompt=fewshot_prompt, dialect=req.dialect,
                conversation_history=conv_history,
                system_prompt_template=sys_tpl, user_prompt_template=usr_tpl,
            )
            from_cache = False
            validation = validator.validate_syntax(gen_result.sql)
        validation_errors = validation.errors if not validation.is_valid else []
    if validation_errors:
        from ..utils.error_i18n import translate_validation_errors
        validation_errors = translate_validation_errors(validation_errors)
    _emit({"stage": "validation", "status": "pass" if not validation_errors else "fail", "errors": validation_errors, "retries": retry_count, "elapsed_ms": round((time.perf_counter()-t6)*1000)})
    logger.info(f"[{request_id}] Step 6/8 — SQL 校验{'通过' if not validation_errors else f'失败({len(validation_errors)} errors)'} (retries={retry_count}, {time.perf_counter()-t6:.2f}s)")

    # Cache write
    if not from_cache and gen_result.sql and not validation_errors and not is_dml and cache is not None:
        try:
            await cache.store(req.question, gen_result.sql)
            logger.info(f"[{request_id}] Step 6/8 — 有效 SQL 已写入缓存")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 6/8 — 缓存写入失败（非致命）: {e}")

    # 6.5. SQL 解释（可选）
    t65 = time.perf_counter()
    explanation = ""
    if req.include_explanation and gen_result.sql:
        logger.info(f"[{request_id}] Step 6.5/8 — SQL 解释生成开始")
        explanation = await engine.explain_sql(gen_result.sql, schema_prompt)
        logger.info(f"[{request_id}] Step 6.5/8 — SQL 解释完成 ({time.perf_counter()-t65:.2f}s)")
    else:
        logger.info(f"[{request_id}] Step 6.5/8 — SQL 解释跳过")

    # 6.6. 置信度预评分（执行前信号：一致性+语法+列存在+表覆盖）
    from ..confidence.scorer import ConfidenceScore, compute_signals, semantic_check, finalize as finalize_score
    confidence: ConfidenceScore | None = None
    if not from_cache and gen_result.sql:
        signal = compute_signals(
            candidates=candidate_results if candidate_results else [gen_result],
            chosen_sql=gen_result.sql,
            is_valid=not validation_errors,
            was_fixed=retry_count > 0,
            schema_text=schema_prompt,
            execution_success=True,  # 乐观假设（执行后修正）
            row_count=0,
        )
        confidence = signal
        logger.info(f"[{request_id}] Step 6.6/8 — 置信度预评分: {confidence.score}/100 ({confidence.level})")

    # ============================================================
    #  Step 7 — 执行 + 结果解读 + 推荐追问
    # ============================================================
    t7 = time.perf_counter()
    executed, columns, rows_data, row_count, truncated, exec_err = False, [], [], 0, False, None

    # 7a. DML 检测并跳过自动执行（需确认/审批）
    # 直接检查 gen_result.sql，不依赖 Step 6 is_dml 变量（可能因 markdown 未剥离漏检）
    if not is_dml and gen_result.sql and SQLExecutor.is_dml(gen_result.sql):
        is_dml = True
    if is_dml:
        _emit({"stage": "execution", "status": "skipped", "reason": "dml_detected"})
        logger.info(f"[{request_id}] Step 7/8 — DML 跳过自动执行，等待确认/审批")

    # 7b. 执行 SQL
    if req.execute and gen_result.sql and not validation_errors and not is_dml:
        logger.info(f"[{request_id}] Step 7/8 — 执行 SQL 开始")
        exec_result = await get_executor(tenant_id).execute_async(gen_result.sql)
        executed = True
        if exec_result.success:
            columns = exec_result.columns
            rows_data = []
            for r in exec_result.rows:
                clean_row = []
                for v in r:
                    if isinstance(v, (bytes, bytearray)):
                        clean_row.append(v.decode('utf-8', errors='replace'))
                    elif isinstance(v, (datetime, date)):
                        clean_row.append(v.isoformat())
                    elif isinstance(v, Decimal):
                        clean_row.append(float(v))
                    elif v is None:
                        clean_row.append(None)
                    else:
                        clean_row.append(v)
                rows_data.append(clean_row)
            row_count = exec_result.row_count
            truncated = exec_result.truncated
            if req.enable_masking and rows_data:
                try:
                    from ..utils.data_masking import get_masker
                    rows_data = get_masker().apply(columns, rows_data)
                    logger.info(f"[{request_id}] Step 7/8 — 数据脱敏已应用")
                except Exception as e:
                    logger.warning(f"[{request_id}] Step 7/8 — 脱敏失败: {e}")
            _emit({"stage": "execution", "status": "done", "row_count": row_count, "truncated": truncated, "elapsed_ms": round((time.perf_counter()-t7)*1000)})
            logger.info(f"[{request_id}] Step 7/8 — 执行完成 ({row_count} rows{' truncated' if truncated else ''}, {time.perf_counter()-t7:.2f}s)")
        else:
            # DML 需确认/审批 → 不是错误，标记跳过
            if exec_result.error == "DML_REQUIRES_APPROVAL":
                is_dml = True
                exec_err = None
                _emit({"stage": "execution", "status": "skipped", "reason": "dml_detected"})
                logger.info(f"[{request_id}] Step 7/8 — DML 跳过自动执行，等待确认/审批")
            else:
                from ..utils.error_i18n import translate
                exec_err = translate(exec_result.error, context="db")
                _emit({"stage": "execution", "status": "error", "error": exec_err})
                logger.warning(f"[{request_id}] Step 7/8 — 执行失败: {exec_err}")
    elif not req.execute:
        _emit({"stage": "execution", "status": "skipped"})
        logger.info(f"[{request_id}] Step 7/8 — 执行跳过 (execute=false)")
    else:
        _emit({"stage": "execution", "status": "skipped"})
        logger.info(f"[{request_id}] Step 7/8 — 执行跳过 (缺少 SQL 或校验失败)")

    # 7a2. 置信度最终评分（补上执行+结果信号；中间分触发 LLM 语义校验）
    if confidence is not None:
        confidence = compute_signals(
            candidates=candidate_results if candidate_results else [gen_result],
            chosen_sql=gen_result.sql,
            is_valid=not validation_errors,
            was_fixed=retry_count > 0,
            schema_text=schema_prompt,
            execution_success=executed and not exec_err,
            row_count=row_count,
        )
        # 中间分 → 调轻量 LLM 做语义校验
        if confidence.level == "medium":
            logger.info(f"[{request_id}] Step 7a2/8 — LLM 语义校验（中间分 {confidence.score}）")
            try:
                decision, reason = await semantic_check(
                    question=req.question, sql=gen_result.sql,
                    columns=columns, rows=rows_data, row_count=row_count,
                )
                confidence = finalize_score(confidence, decision, reason)
                logger.info(f"[{request_id}] Step 7a2/8 — 语义校验: {decision} ({reason})")
            except Exception as e:
                logger.warning(f"[{request_id}] Step 7a2/8 — 语义校验失败: {e}")
        else:
            confidence = finalize_score(confidence)
        if confidence is not None:
            _emit({"stage": "confidence", "status": "done",
                   "score": confidence.score, "level": confidence.level,
                   "details": confidence.details, "warnings": confidence.warnings,
                   "semantic_check": confidence.semantic_check})
            logger.info(f"[{request_id}] Step 7a2/8 — 置信度: {confidence.score}/100 ({confidence.level})")

    # 7b 前：空结果诊断（0 行输出，无需 LLM）
    insight = ""
    followup_questions: list[str] = []
    analysis_type = ""
    if executed and row_count == 0 and gen_result.sql:
        from ..confidence.empty_diagnoser import diagnose
        insight = await diagnose(
            question=req.question, sql=gen_result.sql, columns=columns,
            schema_text=schema_prompt, row_count=row_count,
        )
        analysis_type = "empty_diagnosis"
        logger.info(f"[{request_id}] Step 7b/8 — 空结果诊断完成 ({len(insight)} chars)")
        _emit({"stage": "insight", "status": "done", "analysis_type": "empty_diagnosis"})

    # 7b. 结果解读 + 推荐追问
    if req.include_insight and executed and rows_data and gen_result.sql:
        t_insight = time.perf_counter()
        logger.info(f"[{request_id}] Step 7/8 — 结果解读 + 推荐追问开始 (model={settings.light_model}, parallel)")
        try:
            from ..interpreter.insight_analyzer import InsightAnalyzer
            from ..interpreter.followup_generator import FollowupGenerator

            analyzer = InsightAnalyzer()
            generator = FollowupGenerator()

            logger.info(f"[{request_id}] Step 7/8 — 洞察: template_id={req.insight_template_id or '(默认)'}")
            insight_task = analyzer.analyze(
                question=req.question, sql=gen_result.sql,
                columns=columns, rows=rows_data, row_count=row_count,
                schema_prompt=schema_prompt, template_id=req.insight_template_id,
            )
            followup_task = generator.generate(
                question=req.question, sql=gen_result.sql,
                columns=columns, rows=rows_data, row_count=row_count,
                insight_text="", template_id=req.insight_template_id,
            )

            insight_result, followup_result = await asyncio.gather(insight_task, followup_task)

            insight = insight_result.insight_text
            analysis_type = insight_result.analysis_type
            followup_questions = followup_result.questions
            logger.info(f"[{request_id}] Step 7/8 — 解读+追问并行完成 (insight={analysis_type}, followup={len(followup_questions)} questions, {time.perf_counter()-t_insight:.2f}s)")

            _emit({"stage": "insight", "status": "done", "analysis_type": analysis_type, "followup_count": len(followup_questions), "elapsed_ms": round((time.perf_counter()-t_insight)*1000)})
        except Exception as e:
            logger.warning(f"[{request_id}] Step 7/8 — 解读失败: {e}")
            col_names = "、".join(str(c) for c in columns[:5]) if columns else ""
            if len(columns) > 5:
                col_names += f" 等 {len(columns)} 列"
            insight = (f"> ⚠️ AI 解读暂时不可用，以下为数据摘要\n\n**基本信息**：\n- 查询返回 **{row_count}** 条记录\n- 包含字段：{col_names}\n\n可在 📊 表格 标签页查看详细数据并进行排序筛选。")
            analysis_type = "summary"
            followup_questions = []
            _emit({"stage": "insight", "status": "degraded", "error": str(e)[:100]})
    elif not req.include_insight:
        logger.info(f"[{request_id}] Step 7/8 — 解读跳过 (include_insight=false)")
    elif not rows_data:
        logger.info(f"[{request_id}] Step 7/8 — 解读跳过 (无数据)")

    # ============================================================
    #  Step 8 — 记录历史 + 对话
    # ============================================================
    t8 = time.perf_counter()
    logger.info(f"[{request_id}] Step 8/8 — 记录历史 + 对话开始")
    history_id = ""
    if gen_result.sql:
        try:
            history_entry = get_history_store(tenant_id).add(
                question=req.question, sql=gen_result.sql, dialect=req.dialect,
                row_count=row_count if executed else 0, from_cache=from_cache,
                insight=insight_to_text(insight), followup_questions=followup_questions,
                analysis_type=analysis_type, created_by=username,
            )
            history_id = history_entry.id
            logger.info(f"[{request_id}] Step 8/8 — 历史已记录 (id={history_id})")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 8/8 — 历史记录失败: {e}")
    conv_id_out = req.conversation_id
    try:
        conv_store = get_conversation_store(tenant_id)
        if not conv_id_out:
            conv = conv_store.create(title=req.question[:40])
            conv_id_out = conv.id
            logger.info(f"[{request_id}] Step 8/8 — 新对话已创建: {conv.id}")
        columns_summary = ", ".join(str(c) for c in columns[:5]) if columns else ""
        key_insight = insight[:200] if insight else ""
        conv_store.add_turn(
            conv_id_out, req.question, gen_result.sql,
            row_count=row_count if executed else 0,
            columns=columns, columns_summary=columns_summary,
            executed=executed, execution_error=exec_err or "",
            key_insight=key_insight,
            insight=insight,  # 原始洞察（JSON/卡片），前端按格式渲染
            followup_questions=followup_questions,
            analysis_type=analysis_type,
            rows=(rows_data or [])[:3],  # 仅存前 3 行预览，完整数据在查询历史
        )
        logger.info(f"[{request_id}] Step 8/8 — 对话已追加 (conv={conv_id_out})")
    except Exception as e:
        logger.warning(f"[{request_id}] Step 8/8 — 对话记录失败（非致命）: {e}")
    logger.info(f"[{request_id}] Step 8/8 — 记录完成 ({time.perf_counter()-t8:.2f}s)")

    # 8b. 知识库自动积累：优质查询自动入库
    _conf_score = confidence.score if confidence else 0
    if (executed and row_count > 0 and not is_dml and not from_cache
            and _conf_score >= 80 and gen_result.sql):
        try:
            from ..fewshot.store import FewShotExample
            example = FewShotExample(question=req.question, sql=gen_result.sql, tags=["auto"])
            store = get_fewshot_store(tenant_id)
            if store.add_auto(example):
                store.save()
                # 同步到向量检索器
                try:
                    retriever = get_fewshot_retriever(tenant_id)
                    await retriever.add_example(example)
                except Exception:
                    pass
                logger.info(f"[{request_id}] Step 8b/8 — 知识库自动入库 (confidence={_conf_score})")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 8b/8 — 知识库入库失败: {e}")

    total_ms = round((time.perf_counter() - t0) * 1000)
    logger.info(f"[{request_id}] Pipeline 总耗时: {total_ms}ms ({total_ms/1000:.1f}s)")

    from ..utils.audit_log import audit
    audit(username or "用户", "查询", f"查询: {req.question[:80]}", "")

    return dict(
        question=req.question,
        sql=gen_result.sql, explanation=explanation, executed=executed,
        columns=columns, rows=rows_data, row_count=row_count, truncated=truncated,
        execution_error=exec_err, validation_errors=validation_errors,
        retry_count=retry_count, from_cache=from_cache, conversation_id=conv_id_out,
        insight=insight, followup_questions=followup_questions, analysis_type=analysis_type,
        total_elapsed_ms=total_ms, history_id=history_id, is_dml=is_dml,
        confidence={"score": confidence.score, "level": confidence.level,
                    "details": confidence.details, "warnings": confidence.warnings,
                    "semantic_check": confidence.semantic_check} if confidence else None,
    )

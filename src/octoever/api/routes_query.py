"""
路由 —— 查询管线/系统/Schema
"""
from __future__ import annotations

import asyncio, json, logging, re, time, uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, AsyncGenerator

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse, Response
import openpyxl

from ..config import settings
from ..cache import CacheResult, SemanticCache
from ..db.connector import DatabaseConnector
from ..db.executor import SQLExecutor
from ..fewshot.retriever import FewShotRetriever
from ..fewshot.store import FewShotExample, FewShotStore
from ..llm.base import GenerationResult
from ..llm.langchain_agent import LangChainSQLAgent
from ..auth import create_token, UserStore
from .deps import (
    get_tenant, fix_llm_json, insight_to_text,
    get_connector, get_executor, get_validator, get_engine,
    get_schema_retriever, get_fewshot_store, get_fewshot_retriever,
    get_cache, get_history_store, get_annotation_store,
    get_conversation_store, get_prompt_store, get_stats_aggregator,
    shutdown_resources, reset_schema_index, ensure_schema_indexed,
    quote_identifier, audit_action,
)
from .schemas import (
    AnnotationCreate, AnnotationListOut, AnnotationOut, AnnotationUpdate,
    AuthLoginRequest, ChangePasswordRequest,
    ConversationDetailOut, ConversationOut, ConversationTurnOut, ConversationUpdateRequest,
    DashboardOut, ExportRequest, FormatSQLRequest,
    HealthResponse, HistoryEntryOut, HistoryListOut, HistoryStatsOut,
    InsightTemplateCreate, InsightTemplateUpdate,
    NLQueryRequest, ExecuteSQLRequest, PaginationParams,
    ProfileUpdateRequest, TOTPVerifyRequest, TOTPDisableRequest,
    PromptTemplateCreate, PromptTemplateOut, PromptTemplateUpdate, PromptVariablesOut,
    SemanticTermCreate, SemanticTermUpdate,
    SemanticMetricCreate, SemanticMetricUpdate,
    SemanticRelationCreate, SemanticRelationUpdate,
    SQLResult, SchemaInfo,
    TrainBatchRequest, TrainExampleRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter()


import platform as _platform
_start_time = __import__("time").time()

import platform as _platform
_start_time = time.time()

@router.get("/system")
async def system_info():
    """系统信息。"""
    return {
        "version": __import__("octoever").__version__,
        "python": _platform.python_version(),
        "platform": _platform.platform(),
        "uptime_seconds": round(time.time() - _start_time),
        "modules": {
            "auth": "JWT",
            "embedding": settings.embedding_provider,
            "llm": settings.llm_provider,
        },
    }


@router.get("/health", response_model=HealthResponse)
async def health_check():
    """健康检查 —— 数据库 + ChromaDB + Embedding + LLM 配置。"""
    from ..config import settings

    # 1. 数据库
    db_ok = False
    db_dialect = ""
    table_count = 0
    try:
        connector = get_connector()
        db_ok = connector.test_connection()
        db_dialect = connector._get_dialect_name()
        table_count = len(connector.get_table_names()) if db_ok else 0
    except Exception as e:
        logger.warning(f"数据库健康检查失败: {e}")

    # 2. ChromaDB
    chroma_ok = False
    try:
        retriever = get_schema_retriever()
        # 尝试访问 collection 验证 ChromaDB 可用
        _ = retriever._collection.count()
        chroma_ok = True
    except Exception as e:
        logger.warning(f"ChromaDB 健康检查失败: {e}")

    # 3. Embedding（仅检查配置，不实际加载模型避免阻塞）
    embedding_ok = True
    embedding_model = settings.embedding_model
    if settings.embedding_provider == "local":
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError:
            embedding_ok = False
    elif settings.embedding_provider == "openai":
        embedding_ok = bool(settings.openai_api_key)

    # 4. LLM 配置检查（不实际调用，省钱）
    llm_configured = False
    engine_mode = ""
    engine_model = ""
    try:
        engine = get_engine()
        engine_mode = engine.mode
        engine_model = engine.model
        if settings.llm_provider == "openai":
            llm_configured = bool(settings.openai_api_key)
        elif settings.llm_provider == "anthropic":
            llm_configured = bool(settings.anthropic_api_key)
    except Exception as e:
        logger.warning(f"LLM 配置检查失败: {e}")

    # 综合判定
    if db_ok and chroma_ok and embedding_ok:
        status = "ok"
    elif db_ok:
        status = "degraded"
    else:
        status = "down"

    return HealthResponse(
        status=status,
        database_connected=db_ok,
        database_dialect=db_dialect,
        table_count=table_count,
        engine=engine_mode,
        model=engine_model,
        llm_configured=llm_configured,
        chroma_ok=chroma_ok,
        embedding_ok=embedding_ok,
        embedding_model=embedding_model,
    )


@router.get("/schema", response_model=SchemaInfo)
async def get_schema():
    """获取数据库完整 schema 信息。"""
    connector = get_connector()
    tables = connector.get_all_tables_info()
    return SchemaInfo(
        tables=[{
            "name": t.name,
            "columns": t.columns,
            "foreign_keys": t.foreign_keys,
        } for t in tables],
        ddl=connector.get_full_ddl(),
    )


@router.post("/schema/index")
async def index_schema():
    """手动重建 schema 向量索引。"""
    connector = get_connector()
    retriever = get_schema_retriever()
    tables = connector.get_all_tables_info()
    retriever.clear_index()
    await retriever.index_tables(tables)
    _SCHEMA_INDEXED["default"] = True
    return {"status": "ok", "indexed_tables": len(tables)}


@router.get("/schema/profile")
async def get_schema_profile(table: str | None = None):
    """获取表数据画像：行数、列 NULL 比例、去重值数。

    不传 table 返回空列表（快速），传 table 只查该表（按需加载）。
    优化为单条聚合 SQL，避免 N+1 查询。
    """
    if not table:
        return {"tables": []}

    connector = get_connector()
    executor = get_executor()

    # 取该表的列信息
    try:
        table_info = connector.get_table_info(table)
    except Exception:
        raise HTTPException(status_code=404, detail=f"Table {table} not found")

    tp: dict = {"name": table, "row_count": 0, "columns": []}

    if not table_info.columns:
        return {"tables": [tp]}

    # 构建单条聚合 SQL，一次性获取行数 + 每列的 NULL 数 + DISTINCT 数
    quoted_table = quote_identifier(table)
    agg_parts = ["COUNT(*) AS __row_count__"]
    col_names = []
    for col in table_info.columns:
        cn = col["name"]
        col_names.append(cn)
        qcn = quote_identifier(cn)
        agg_parts.append(f"COUNT(*) - COUNT({qcn}) AS __null_{len(col_names)}__")
        agg_parts.append(f"COUNT(DISTINCT {qcn}) AS __distinct_{len(col_names)}__")

    agg_sql = f"SELECT {', '.join(agg_parts)} FROM {quoted_table}"

    try:
        agg_res = executor.execute(agg_sql)
        if agg_res.success and agg_res.rows:
            row = agg_res.rows[0]
            tp["row_count"] = row[0] if row[0] is not None else 0
            for i, cn in enumerate(col_names):
                null_count = row[1 + i * 2] if row[1 + i * 2] is not None else 0
                distinct_count = row[2 + i * 2] if row[2 + i * 2] is not None else 0
                cp: dict = {"name": cn, "type": table_info.columns[i].get("type", ""),
                            "pk": table_info.columns[i].get("primary_key", False),
                            "null_pct": round(null_count / max(tp["row_count"], 1) * 100, 1),
                            "distinct_count": distinct_count}
                tp["columns"].append(cp)
    except Exception as e:
        logger.warning(f"Schema 画像聚合查询失败 (table={table}): {e}")

    return {"tables": [tp]}


# 闲聊关键词——直接走 LLM 回复，不触发 SQL 流水线
_CHAT_KEYWORDS = [
    "你好", "谢谢", "帮助", "怎么用", "功能", "是什么", "能做什么",
    "介绍", "说明", "解释", "请问", "谁是", "有什么", "哪些",
    "hello", "hi", "help", "what can", "who are", "thanks",
    "你是谁", "你能", "你会", "怎么样", "如何",
]


async def _classify_intent(question: str) -> str:
    """快速判断意图：chat（闲聊）或 sql（查询）。"""
    q_lower = question.lower().strip()
    # 关键词快速判断
    for kw in _CHAT_KEYWORDS:
        if kw in q_lower:
            return "chat"
    # SQL 特征：包含数字、日期、统计、查询等
    sql_hints = ["查询", "统计", "多少", "平均", "最大", "最小", "数量", "排名",
                 "select", "count", "sum", "avg", "max", "min",
                 "大于", "小于", "等于", "筛选", "分组", "排序", "对比",
                 "昨天", "今天", "本月", "上月", "今年", "去年"]
    for kw in sql_hints:
        if kw in q_lower:
            return "sql"
    # 模糊边界：短问题可能是闲聊，长问题可能是 SQL
    if len(question) < 8:
        return "chat"
    return "sql"


async def _run_query_pipeline(
    req: NLQueryRequest,
    request_id: str,
    on_event: "Callable[[dict], None] | None" = None,
    username: str = "",
) -> dict:
    """共享查询流水线：schema → fewshot → cache → LLM → 校验 → 执行。

    Args:
        req: 查询请求
        request_id: 日志追踪 ID
        on_event: 可选 SSE 事件回调，每阶段结束时调用
        username: 当前用户（用于历史记录归属）

    Returns:
        dict 包含 SQLResult 所需的所有字段
    """
    def _emit(data: dict) -> None:
        if on_event:
            on_event(data)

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
    try:
        schema_retriever = await ensure_schema_indexed()
        schema_prompt = await schema_retriever.retrieve_prompt(req.question, top_k=req.top_k_schema)
    except Exception as e:
        logger.warning(f"[{request_id}] Step 1/8 — Schema 向量检索失败，降级为全量 DDL: {e}")
    if not schema_prompt:
        schema_prompt = get_connector().get_schema_prompt()
        _emit({"stage": "schema", "status": "degraded", "reason": "fallback_ddl"})
    else:
        _emit({"stage": "schema", "status": "done", "elapsed_ms": round((time.perf_counter()-t1)*1000)})
    # 注入语义上下文
    if semantic_context:
        schema_prompt = semantic_context + "\n" + schema_prompt
    logger.info(f"[{request_id}] Step 1/8 — Schema 检索完成 ({time.perf_counter()-t1:.2f}s, {len(schema_prompt)} chars)")

    # ============================================================
    #  Step 2 — Few-shot 检索（复用 Schema 的 provider）
    # ============================================================
    t2 = time.perf_counter()
    logger.info(f"[{request_id}] Step 2/8 — Few-shot 检索开始 (top_k={req.top_k_fewshot})")
    fewshot_prompt = ""
    try:
        fewshot_retriever = get_fewshot_retriever()
        fewshot_retriever._provider = schema_retriever.provider if 'schema_retriever' in dir() else None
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
    cache = get_cache()
    if cache is not None:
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
                    engine=get_engine(), sql_template=cache_result.cached_sql_template or "",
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
        conv_store = get_conversation_store()
        conv_history = conv_store.build_context_prompt(req.conversation_id)
        logger.info(f"[{request_id}] Step 4/8 — 对话上下文: {len(conv_history)} chars")
    else:
        logger.info(f"[{request_id}] Step 4/8 — 无对话上下文")

    sys_tpl, usr_tpl = None, None
    if req.prompt_template_id:
        tpl = get_prompt_store().get(req.prompt_template_id)
        if tpl:
            sys_tpl, usr_tpl = tpl.system_prompt, tpl.user_prompt
            logger.info(f"[{request_id}] Step 4/8 — Prompt 模板: {tpl.name}")
    if sys_tpl is None:
        default_tpl = get_prompt_store().get_default()
        sys_tpl, usr_tpl = default_tpl.system_prompt, default_tpl.user_prompt
        logger.info(f"[{request_id}] Step 4/8 — Prompt 模板: 默认")
    logger.info(f"[{request_id}] Step 4/8 — 上下文 + Prompt 模板完成 ({time.perf_counter()-t4:.2f}s)")

    # ============================================================
    #  Step 5 — LLM 生成 SQL
    # ============================================================
    engine = get_engine()
    if not from_cache:
        t5 = time.perf_counter()
        logger.info(f"[{request_id}] Step 5/8 — LLM 生成 SQL 开始 (model={settings.sql_gen_model})")
        gen_result = await engine.generate_sql(
            question=req.question, schema_prompt=schema_prompt,
            fewshot_prompt=fewshot_prompt, dialect=req.dialect,
            conversation_history=conv_history,
            system_prompt_template=sys_tpl, user_prompt_template=usr_tpl,
        )
        _emit({"stage": "llm", "status": "done", "tokens": gen_result.tokens_used, "model": gen_result.model, "elapsed_ms": round((time.perf_counter()-t5)*1000)})
        logger.info(f"[{request_id}] Step 5/8 — LLM 生成完成 ({time.perf_counter()-t5:.2f}s, tokens={gen_result.tokens_used})")
    else:
        _emit({"stage": "llm", "status": "skipped", "reason": "cache_hit"})
        logger.info(f"[{request_id}] Step 5/8 — LLM 生成跳过（缓存命中）")

    # ============================================================
    #  Step 6 — 校验 + 自动修复
    # ============================================================
    t6 = time.perf_counter()
    logger.info(f"[{request_id}] Step 6/8 — SQL 校验开始")
    validator = get_validator(dialect=req.dialect.lower()) if req.dialect and req.dialect.upper() != "SQL" else get_validator()
    validation_errors: list[str] = []
    retry_count = 0
    validation = validator.validate_syntax(gen_result.sql)

    if not validation.is_valid and from_cache:
        logger.info(f"[{request_id}] Step 6/8 — 缓存 SQL 校验失败，重新生成...")
        gen_result = await engine.generate_sql(
            question=req.question, schema_prompt=schema_prompt,
            fewshot_prompt=fewshot_prompt, dialect=req.dialect,
            conversation_history=conv_history,
            system_prompt_template=sys_tpl, user_prompt_template=usr_tpl,
        )
        from_cache = False
        validation = validator.validate_syntax(gen_result.sql)

    if not from_cache:
        while not validation.is_valid and retry_count < settings.sql_fix_max_retries:
            retry_count += 1
            logger.info(f"[{request_id}] Step 6/8 — 修复尝试 {retry_count}/2: {validation.errors}")
            fix_result = await engine.fix_sql(sql=gen_result.sql, error_message="; ".join(validation.errors), schema_prompt=schema_prompt)
            if fix_result.sql and fix_result.sql != gen_result.sql:
                gen_result = fix_result
            else:
                break
            validation = validator.validate_syntax(gen_result.sql)

    validation_errors = validation.errors if not validation.is_valid else []
    if validation_errors:
        from ..utils.error_i18n import translate_validation_errors
        validation_errors = translate_validation_errors(validation_errors)
    _emit({"stage": "validation", "status": "pass" if not validation_errors else "fail", "errors": validation_errors, "retries": retry_count, "elapsed_ms": round((time.perf_counter()-t6)*1000)})
    logger.info(f"[{request_id}] Step 6/8 — SQL 校验{'通过' if not validation_errors else f'失败({len(validation_errors)} errors)'} (retries={retry_count}, {time.perf_counter()-t6:.2f}s)")

    # Cache write
    if not from_cache and gen_result.sql and not validation_errors and cache is not None:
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

    # ============================================================
    #  Step 7 — 执行 + 结果解读 + 推荐追问
    # ============================================================
    t7 = time.perf_counter()
    executed, columns, rows_data, row_count, truncated, exec_err = False, [], [], 0, False, None

    # 7a. 执行 SQL
    if req.execute and gen_result.sql and not validation_errors:
        logger.info(f"[{request_id}] Step 7/8 — 执行 SQL 开始")
        exec_result = await get_executor().execute_async(gen_result.sql)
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
            # 数据脱敏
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

    # 7b. 结果解读 + 推荐追问
    insight = ""
    followup_questions: list[str] = []
    analysis_type = ""
    if req.include_insight and executed and rows_data and gen_result.sql:
        t_insight = time.perf_counter()
        logger.info(f"[{request_id}] Step 7/8 — 结果解读 + 推荐追问开始 (model={settings.light_model}, parallel)")
        try:
            from ..interpreter.insight_analyzer import InsightAnalyzer
            from ..interpreter.followup_generator import FollowupGenerator

            analyzer = InsightAnalyzer()
            generator = FollowupGenerator()

            # 并行执行解读和追问（互不依赖）
            logger.info(f"[{request_id}] Step 7/8 — 洞察: template_id={req.insight_template_id or '(默认)'}")
            insight_task = analyzer.analyze(
                question=req.question,
                sql=gen_result.sql,
                columns=columns,
                rows=rows_data,
                row_count=row_count,
                schema_prompt=schema_prompt,
                template_id=req.insight_template_id,
            )
            followup_task = generator.generate(
                question=req.question,
                sql=gen_result.sql,
                columns=columns,
                rows=rows_data,
                row_count=row_count,
                insight_text="",  # 不依赖洞察，并行执行
                template_id=req.insight_template_id,
            )

            insight_result, followup_result = await asyncio.gather(
                insight_task, followup_task
            )

            insight = insight_result.insight_text
            analysis_type = insight_result.analysis_type
            followup_questions = followup_result.questions
            logger.info(f"[{request_id}] Step 7/8 — 解读+追问并行完成 (insight={analysis_type}, followup={len(followup_questions)} questions, {time.perf_counter()-t_insight:.2f}s)")

            _emit({
                "stage": "insight",
                "status": "done",
                "analysis_type": analysis_type,
                "followup_count": len(followup_questions),
                "elapsed_ms": round((time.perf_counter() - t_insight) * 1000),
            })
        except Exception as e:
            logger.warning(f"[{request_id}] Step 7/8 — 解读失败: {e}")
            # 降级：生成基本数据摘要，确保前端洞察 tab 有内容
            col_names = "、".join(str(c) for c in columns[:5]) if columns else ""
            if len(columns) > 5:
                col_names += f" 等 {len(columns)} 列"
            insight = (
                f"> ⚠️ AI 解读暂时不可用，以下为数据摘要\n\n"
                f"**基本信息**：\n"
                f"- 查询返回 **{row_count}** 条记录\n"
                f"- 包含字段：{col_names}\n\n"
                f"可在 📊 表格 标签页查看详细数据并进行排序筛选。"
            )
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
            history_entry = get_history_store().add(question=req.question, sql=gen_result.sql, dialect=req.dialect, row_count=row_count if executed else 0, from_cache=from_cache, insight=insight_to_text(insight), followup_questions=followup_questions, analysis_type=analysis_type, created_by=username)
            history_id = history_entry.id
            logger.info(f"[{request_id}] Step 8/8 — 历史已记录 (id={history_id})")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 8/8 — 历史记录失败: {e}")
    conv_id_out = req.conversation_id
    try:
        conv_store = get_conversation_store()
        if not conv_id_out:
            # 首次查询 → 自动创建对话，以问题为标题
            conv = conv_store.create(title=req.question[:40])
            conv_id_out = conv.id
            logger.info(f"[{request_id}] Step 8/8 — 新对话已创建: {conv.id}")
        columns_summary = ", ".join(str(c) for c in columns[:5]) if columns else ""
        key_insight = insight[:200] if insight else ""
        conv_store.add_turn(
            conv_id_out, req.question, gen_result.sql,
            row_count=row_count if executed else 0,
            columns=columns,
            columns_summary=columns_summary,
            executed=executed,
            execution_error=exec_err or "",
            key_insight=key_insight,
            insight=insight_to_text(insight),
            followup_questions=followup_questions,
            analysis_type=analysis_type,
            rows=(rows_data or [])[:200],  # 每轮最多存储 200 行，防文件膨胀
        )
        logger.info(f"[{request_id}] Step 8/8 — 对话已追加 (conv={conv_id_out})")
    except Exception as e:
        logger.warning(f"[{request_id}] Step 8/8 — 对话记录失败（非致命）: {e}")
    logger.info(f"[{request_id}] Step 8/8 — 记录完成 ({time.perf_counter()-t8:.2f}s)")

    total_ms = round((time.perf_counter() - t0) * 1000)
    logger.info(f"[{request_id}] Pipeline 总耗时: {total_ms}ms ({total_ms/1000:.1f}s)")
    # 操作日志
    from ..utils.audit_log import audit; audit(username or "用户", "查询", f"查询: {req.question[:80]}", "")
    return dict(
        question=req.question,
        sql=gen_result.sql, explanation=explanation, executed=executed,
        columns=columns, rows=rows_data, row_count=row_count, truncated=truncated,
        execution_error=exec_err, validation_errors=validation_errors,
        retry_count=retry_count, from_cache=from_cache, conversation_id=conv_id_out,
        insight=insight, followup_questions=followup_questions, analysis_type=analysis_type,
        total_elapsed_ms=total_ms, history_id=history_id,
    )


@router.post("/query", response_model=SQLResult)
async def natural_language_query(req: NLQueryRequest, request: Request):
    """核心接口：自然语言 → SQL → (可选执行)。"""
    request_id = uuid.uuid4().hex[:8]
    username = request.scope.get("username", "")
    logger.info(f"[{request_id}] 收到查询: {req.question[:100]}...")
    t0 = time.perf_counter()
    try:
        # 意图分类：闲聊直接走 LLM，不触发 SQL 流水线
        intent = await _classify_intent(req.question)
        if intent == "chat":
            engine = get_engine()
            chat_result = await engine.generate_sql(
                question=req.question,
                schema_prompt="(chat mode)",
                fewshot_prompt="",
            )
            # 提取 LLM 回复文本（非 SQL）
            import re as _re
            chat_text = chat_result.raw_response or ""
            # 如果包含代码块，说明 LLM 误判为 SQL，走正常流水线
            if "```sql" not in chat_text.lower() and "```" not in chat_text:
                return SQLResult(
                    sql="",
                    explanation=chat_text[:settings.sse_rows_cap] or "你好！我是 NL2SQL 助手，可以帮你把自然语言转成 SQL 查询。试试输入「查询所有用户」吧！",
                    executed=False,
                )

        data = await _run_query_pipeline(req, request_id, username=username)
        logger.info(f"[{request_id}] 请求完成，总耗时 {time.perf_counter()-t0:.3f}s")
        return SQLResult(**data)
    except Exception as e:
        logger.exception(f"[{request_id}] 查询失败")
        raise HTTPException(status_code=500, detail="查询处理失败，请检查服务日志或稍后重试")


@router.post("/query/stream")
async def natural_language_query_stream(req: NLQueryRequest, request: Request):
    """SSE 流式查询：每个阶段实时推送进度事件。

    事件格式：`data: {"stage":"...", ...}\n\n`
    阶段：schema → fewshot → cache → llm → validation → execution → done
    """
    async def event_stream() -> AsyncGenerator[str, None]:
        request_id = uuid.uuid4().hex[:8]
        username = request.scope.get("username", "")
        logger.info(f"[{request_id}] SSE 流式查询: {req.question[:100]}...")
        t0 = time.perf_counter()
        events: list[dict] = []

        def _collect(data: dict) -> None:
            events.append(data)

        try:
            data = await _run_query_pipeline(req, request_id, on_event=_collect, username=username)
            total_ms = round((time.perf_counter()-t0)*1000)

            for ev in events:
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

            yield f"data: {json.dumps({'stage': 'done', 'question': data['question'], 'sql': data['sql'], 'explanation': data['explanation'], 'executed': data['executed'], 'columns': data['columns'], 'rows': (data['rows'] or [])[:settings.sse_rows_cap], 'row_count': data['row_count'], 'truncated': data['truncated'], 'execution_error': data['execution_error'], 'validation_errors': data['validation_errors'], 'retry_count': data['retry_count'], 'from_cache': data['from_cache'], 'conversation_id': data['conversation_id'], 'insight': data['insight'], 'followup_questions': data['followup_questions'], 'analysis_type': data['analysis_type'], 'total_elapsed_ms': total_ms, 'history_id': data.get('history_id', '')}, ensure_ascii=False)}\n\n"

        except Exception as e:
            logger.exception(f"[{request_id}] SSE 查询失败")
            yield f"data: {json.dumps({'stage': 'error', 'error': '查询处理失败，请检查服务日志'}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/export")
async def export_data(req: ExportRequest):
    """导出查询结果为 XLSX 或 CSV 文件。"""
    if req.format == "csv":
        # CSV with BOM for Excel compatibility
        bom = "﻿"
        lines = [bom + ",".join(req.columns)]
        for row in req.rows:
            lines.append(",".join(f'"{str(v).replace(chr(34), chr(34)+chr(34))}"' for v in row))
        csv_data = "\n".join(lines)
        return Response(
            content=csv_data.encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=query_result.csv"},
        )

    # XLSX
    try:
        import io
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment

        wb = Workbook()
        ws = wb.active
        ws.title = "查询结果"

        # Header row
        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="4F46E5", end_color="4F46E5", fill_type="solid")
        for col_idx, col_name in enumerate(req.columns, 1):
            cell = ws.cell(row=1, column=col_idx, value=col_name)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center")

        # Data rows
        for row_idx, row in enumerate(req.rows, 2):
            for col_idx, val in enumerate(row, 1):
                ws.cell(row=row_idx, column=col_idx, value=val if val is not None else "")

        # Auto-fit column width
        for col_idx in range(1, len(req.columns) + 1):
            max_width = len(str(req.columns[col_idx - 1]))
            for row in req.rows[:100]:  # 只看前 100 行估算
                cell_val = str(row[col_idx - 1]) if col_idx - 1 < len(row) else ""
                max_width = max(max_width, min(len(cell_val), 50))
            ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = max_width + 2

        output = io.BytesIO()
        wb.save(output)
        output.seek(0)

        return Response(
            content=output.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": "attachment; filename=query_result.xlsx"},
        )
    except ImportError:
        raise HTTPException(status_code=501, detail="openpyxl not installed. pip install openpyxl")


@router.post("/format-sql")
async def format_sql(req: FormatSQLRequest):
    """格式化 SQL（用于前端 SQL 编辑器美化）。"""
    from ..validator.sql_validator import SQLValidator
    v = SQLValidator()
    formatted = v.format(req.sql, pretty=True)
    return {"original": req.sql, "formatted": formatted}


@router.post("/execute", response_model=SQLResult)
async def execute_sql(req: ExecuteSQLRequest):
    """直接执行 SQL（安全模式：只读 + 超时 + 行数限制）。"""
    validator = get_validator()
    validation = validator.validate_syntax(req.sql)
    if not validation.is_valid:
        return SQLResult(sql=req.sql, validation_errors=validation.errors)

    executor = get_executor()
    result = await executor.execute_async(req.sql)

    clean_rows = []
    if result.success:
        for r in result.rows:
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
            clean_rows.append(clean_row)

    return SQLResult(
        sql=req.sql,
        executed=True,
        columns=result.columns if result.success else [],
        rows=clean_rows,
        row_count=result.row_count if result.success else 0,
        truncated=result.truncated if result.success else False,
        execution_error=result.error if not result.success else None,
    )


# ---- Layer 3: LLM 变量填值（轻量调用） ----

async def _llm_fill_variables(
    engine: LangChainSQLAgent,
    sql_template: str,
    cached_question: str,
    new_question: str,
    new_var_map: dict[str, str],
) -> str | None:
    """用 LLM 将 SQL 模板中的变量值替换为新的值。

    这是一个极轻量的 LLM 调用（~150-250 token），
    只做变量替换不做完整 SQL 生成。
    """
    from langchain_core.messages import HumanMessage, SystemMessage

    prompt = f"""You are an SQL variable substitution tool. Replace the variables in the SQL template
based on the new question. ONLY change literal values (numbers, strings, dates, time expressions).
Do NOT change any SQL keywords, table names, column names, or structure.

## Old Question
{cached_question}

## Cached SQL Template
{sql_template}

## New Question
{new_question}

## Variables extracted from new question
{json.dumps(new_var_map, ensure_ascii=False)}

## Rules
1. Replace only literal values that correspond to the changed variables
2. Keep all SQL keywords, table names, column names, joins, GROUP BY, ORDER BY exactly as-is
3. Adapt date/time expressions to the target database format
4. Preserve the exact SQL dialect and formatting
5. Return ONLY the modified SQL, wrapped in ```sql ... ```

## Example
Template: SELECT * FROM orders WHERE amount > 100 AND date = '2024-06-22'
Old Q: 查询金额大于100且日期为2024-06-22的订单
New Q: 查询金额大于500且日期为2024-06-21的订单
Output: ```sql
SELECT * FROM orders WHERE amount > 500 AND date = '2024-06-21';
```"""

    try:
        llm = engine._llm  # 复用引擎的 LLM 实例
        messages = [
            SystemMessage(content=prompt),
            HumanMessage(content="Fill variables in the SQL template based on the new question."),
        ]
        response = await llm.ainvoke(messages)
        content = response.content if hasattr(response, "content") else str(response)

        # 提取 SQL
        import re
        match = re.search(r"```(?:sql)?\s*\n?(.*?)```", content, re.DOTALL | re.IGNORECASE)
        if match:
            return match.group(1).strip()
        return content.strip()
    except Exception as e:
        logger.warning(f"LLM 填值调用失败: {e}")
        return None


async def _llm_fill_variables(
    engine: LangChainSQLAgent,
    sql_template: str,
    cached_question: str,
    new_question: str,
    new_var_map: dict[str, str],
) -> str | None:
    """用 LLM 将 SQL 模板中的变量值替换为新的值。

    这是一个极轻量的 LLM 调用（~150-250 token），
    只做变量替换不做完整 SQL 生成。
    """
    from langchain_core.messages import HumanMessage, SystemMessage

    prompt = f"""You are an SQL variable substitution tool. Replace the variables in the SQL template
based on the new question. ONLY change literal values (numbers, strings, dates, time expressions).
Do NOT change any SQL keywords, table names, column names, or structure.

## Old Question
{cached_question}

## Cached SQL Template
{sql_template}

## New Question
{new_question}

## Variables extracted from new question
{json.dumps(new_var_map, ensure_ascii=False)}

## Rules
1. Replace only literal values that correspond to the changed variables
2. Keep all SQL keywords, table names, column names, joins, GROUP BY, ORDER BY exactly as-is
3. Adapt date/time expressions to the target database format
4. Preserve the exact SQL dialect and formatting
5. Return ONLY the modified SQL, wrapped in ```sql ... ```

## Example
Template: SELECT * FROM orders WHERE amount > 100 AND date = '2024-06-22'
Old Q: 查询金额大于100且日期为2024-06-22的订单
New Q: 查询金额大于500且日期为2024-06-21的订单
Output: ```sql
SELECT * FROM orders WHERE amount > 500 AND date = '2024-06-21';
```"""

    try:
        llm = engine._llm  # 复用引擎的 LLM 实例
        messages = [
            SystemMessage(content=prompt),
            HumanMessage(content="Fill variables in the SQL template based on the new question."),
        ]
        response = await llm.ainvoke(messages)
        content = response.content if hasattr(response, "content") else str(response)

        # 提取 SQL
        import re
        match = re.search(r"```(?:sql)?\s*\n?(.*?)```", content, re.DOTALL | re.IGNORECASE)
        if match:
            return match.group(1).strip()
        return content.strip()
    except Exception as e:
        logger.warning(f"LLM 填值调用失败: {e}")
        return None


@router.post("/polish-text")
async def polish_text(req: dict):
    """用轻量 LLM 润色文本（静默，不记录历史）。"""
    text = req.get("text", "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="文本不能为空")
    from ..llm.langchain_agent import _build_llm
    from langchain_core.messages import SystemMessage, HumanMessage
    llm = _build_llm(model=settings.light_model, temperature=0.3)
    messages = [
        SystemMessage(content="你是文本润色助手。优化输入文本为更专业、更清晰的业务语言。直接输出优化后的文本，不要解释，不要加引号。"),
        HumanMessage(content=text),
    ]
    response = await llm.ainvoke(messages)
    return {"original": text, "polished": (response.content or "").strip()}


@router.post("/generate-report")
async def generate_report(req: dict, request: Request):
    """基于看板数据生成自然语言周报/月报。"""
    cards = req.get("cards", [])
    title = req.get("title", "数据报告")
    if not cards:
        raise HTTPException(status_code=400, detail="无看板数据")
    # 构建卡片数据摘要
    summary_lines = [f"## {title}"]
    for i, card in enumerate(cards[:10]):
        summary_lines.append(f"### 卡片{i+1}: {card.get('question','')}")
        summary_lines.append(f"SQL: {card.get('sql','')}")
        if card.get("rows"):
            rows = card["rows"][:5]
            cols = card.get("columns", [])
            if cols:
                summary_lines.append("| " + " | ".join(str(c) for c in cols) + " |")
                summary_lines.append("| " + " | ".join("---" for _ in cols) + " |")
                for row in rows:
                    summary_lines.append("| " + " | ".join(str(v) if v is not None else "" for v in row) + " |")
        summary_lines.append("")
    data_text = "\n".join(summary_lines)
    # 调用轻量模型生成报告
    from ..llm.langchain_agent import _build_llm
    from langchain_core.messages import SystemMessage, HumanMessage
    llm = _build_llm(model=settings.light_model, temperature=0.3)
    messages = [
        SystemMessage(content="你是数据分析报告撰写专家。根据看板数据生成一份简洁的周报/月报摘要。用中文输出，包含：总体概览、关键指标、趋势分析、需要关注的问题。使用 markdown 格式。"),
        HumanMessage(content=data_text + "\n\n请生成数据报告摘要："),
    ]
    response = await llm.ainvoke(messages)
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "报告导出",
          f"生成看板报告: {title}, cards={len(cards)}",
          request.client.host if request.client else "")
    return {"report": (response.content or "").strip()}


# ---- 轻量分析（直接调 LLM，不走 SQL 管线） ----

@router.post("/analyze")
async def analyze_data(req: dict, request: Request):
    """直接调 LLM 分析数据，不触发 SQL 管线。"""
    from ..llm.langchain_agent import _build_llm
    from langchain_core.messages import HumanMessage
    prompt = req.get("prompt", "")
    if not prompt:
        raise HTTPException(status_code=400, detail="Missing prompt")
    try:
        llm = _build_llm(model=settings.light_model, temperature=0.3)
        logger.info(f"[analyze] 请求分析，prompt 长度={len(prompt)}")
        logger.debug(f"[analyze] prompt:\n{prompt}")
        response = await llm.ainvoke([HumanMessage(content=prompt)])
        text = response.content if hasattr(response, "content") else str(response)
        logger.info(f"[analyze] 分析完成，结果长度={len(text)}")
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "轻量分析",
              f"轻量分析: prompt={prompt[:80]}...",
              request.client.host if request.client else "")
        return {"analysis": text}
    except Exception as e:
        logger.error(f"[analyze] 分析失败: {e}")
        raise HTTPException(status_code=500, detail=f"分析失败: {str(e)[:200]}")


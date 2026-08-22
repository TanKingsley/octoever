"""
路由 —— 查询管线/系统/Schema
"""
from __future__ import annotations

import asyncio, hashlib, json, logging, re, time, uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, AsyncGenerator

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse, Response
import openpyxl

from ..config import settings
from ..cache import CacheResult, SemanticCache
from ..db.db_profile import get_db_profile
from ..db.executor import SQLExecutor
from ..fewshot.retriever import FewShotRetriever
from ..fewshot.store import FewShotExample, FewShotStore
from ..llm.base import GenerationResult
from ..llm.langchain_agent import LangChainSQLAgent
from ..auth import create_token, UserStore
from .pipeline import run_pipeline, _classify_intent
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
async def system_info(request: Request):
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
async def health_check(request: Request, response: Response):
    """健康检查 —— 数据库 + ChromaDB + Embedding + LLM 配置。"""
    from ..config import settings

    # 1. 数据库
    db_ok = False
    db_dialect = ""
    table_count = 0
    try:
        connector = get_connector(get_tenant(request))
        db_ok = connector.test_connection()
        db_dialect = connector._get_dialect_name()
        table_count = len(connector.get_table_names()) if db_ok else 0
    except Exception as e:
        logger.warning(f"数据库健康检查失败: {e}")

    # 2. ChromaDB（真实探测：降级为桩客户端说明不可达）
    chroma_ok = False
    try:
        from ..chroma import get_chroma_client, _StubClient
        chroma_ok = not isinstance(get_chroma_client(), _StubClient)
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
        engine = get_engine(get_tenant(request))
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

    # 服务不可用时返回 503，使编排层 healthcheck（curl -sf）真正生效
    if status == "down":
        response.status_code = 503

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
async def get_schema(request: Request):
    """获取数据库完整 schema 信息。"""
    connector = get_connector(get_tenant(request))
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
async def index_schema(request: Request):
    """手动重建 schema 向量索引。"""
    connector = get_connector(get_tenant(request))
    retriever = get_schema_retriever(get_tenant(request))
    tables = connector.get_all_tables_info()
    retriever.clear_index()
    await retriever.index_tables(tables)
    from .deps import _SCHEMA_INDEXED
    _SCHEMA_INDEXED[get_tenant(request)] = True
    logger.info(f"重建索引完成: tables={len(tables)}")
    return {"status": "ok", "indexed_tables": len(tables)}


@router.get("/schema/profile")
async def get_schema_profile(request: Request, table: str | None = None):
    """获取表数据画像：行数、列 NULL 比例、去重值数。

    不传 table 返回空列表（快速），传 table 只查该表（按需加载）。
    优化为单条聚合 SQL，避免 N+1 查询。
    """
    if not table:
        return {"tables": []}

    connector = get_connector(get_tenant(request))
    executor = get_executor(get_tenant(request))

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


@router.get("/schema/preview/{table_name}")
async def preview_table(request: Request, table_name: str):
    """预览单张表：列信息 + 样例数据（0 LLM 调用，复用采样缓存）。"""
    connector = get_connector(get_tenant(request))
    # 查找表
    tables = connector.get_all_tables_info()
    target = None
    for t in tables:
        if t.name.lower() == table_name.lower():
            target = t
            break
    if not target:
        raise HTTPException(status_code=404, detail=f"表 '{table_name}' 不存在")

    # 复用已有采样缓存（5 分钟 TTL）
    sample_rows = connector.get_table_sample(target.name, limit=5) or []

    return {
        "table_name": target.name,
        "columns": target.columns,
        "foreign_keys": target.foreign_keys,
        "sample_rows": sample_rows,
        "sample_count": len(sample_rows),
    }


def _get_aux_prompt(tenant_id: str, key: str, fallback: str) -> str:
    """辅助提示词（meta/闲聊）：从模板存储取可编辑模板，缺失则惰性种子化。

    模板 id 用 `{key}_{md5(tenant)[:6]}` 命名空间——PromptTemplate.id 是全局主键，
    裸 key 会跨 tenant 撞。id 不以 builtin_ 开头 → 管理后台可编辑。"""
    store = get_prompt_store(tenant_id)
    if store is None:
        return fallback
    tpl_id = f"{key}_{hashlib.md5(tenant_id.encode()).hexdigest()[:6]}"
    try:
        tpl = store.get(tpl_id)
        if tpl and tpl.system_prompt:
            return tpl.system_prompt
        store.create_with_id(tpl_id, name=f"{key}（系统辅助·可编辑）",
                             system_prompt=fallback,
                             description="惰性种子化的辅助提示词，可在管理后台编辑",
                             is_default=False)
    except Exception as e:
        logger.warning(f"辅助模板 {key} 读取/种子化失败，用内置兜底: {e}")
    return fallback


_CHAT_SYS = """你是 OctoEver 数据查询助手，用中文与用户轻松交谈。
用户可能只是打招呼/闲聊（你好、谢谢、再见、问你能做什么），也可能提出数据查询问题。
- 闲聊：直接友好回应，一句话即可，不要生成任何 SQL 或代码。
- 数据查询：简短引导用户说清要查什么，同样不要生成 SQL。
只输出纯文本回复，不要使用任何 markdown 代码块（```）围栏。"""


async def _build_chat_result(question: str, tenant_id: str) -> dict:
    """闲聊回复：用专用闲聊 prompt 调轻量 LLM，不触发 SQL 生成流水线。

    曾复用 SQL 生成引擎（SQL_AGENT_PROMPT + "(chat mode)"），真实 LLM 对着
    "请生成 SQL"的指令回闲聊时经常包代码块/带 SQL 注释，被误判为"LLM 误判成 SQL"
    而漏回完整 SQL 流水线——闲聊又走了一次 SQL 生成。改用独立 chat prompt 后稳定。
    """
    try:
        from langchain_core.messages import HumanMessage, SystemMessage
        from ..interpreter import _get_light_llm
        llm = _get_light_llm("chat")
        sys_prompt = _get_aux_prompt(tenant_id, "chat_default", _CHAT_SYS)
        resp = await llm.ainvoke([
            SystemMessage(content=sys_prompt),
            HumanMessage(content=question),
        ])
        text = (resp.content if hasattr(resp, "content") else str(resp)).strip()
    except Exception as e:
        logger.warning(f"闲聊回复失败，用默认话术: {e}")
        text = ""
    return {
        "sql": "",
        "explanation": (text[:settings.sse_rows_cap]
                        or "你好！我是数据查询助手，可以帮你把自然语言转成 SQL 查询。试试输入「查询所有用户」吧！"),
        "executed": False,
    }


_META_PROMPT = """你是 OctoEver 的数据库结构讲解助手。下面是当前数据库的「表概览」（已理解每张表的用途与字段含义）和原始表结构摘要。

【数据库表概览】
{profile}

【原始表结构摘要】
{schema}

用户问题：{question}

只输出结果，不要额外解释，不要使用代码块围栏：
- 问「有哪些表 / 数据库结构 / 当前数据库情况」→ 每行输出 `表名|一句话说明`（10字以内），优先使用表概览中的用途。
- 问「介绍下XX表 / XX表的结构/字段/用途」→ 先写一句该表用途的中文介绍（20~30字，结合表概览与该表字段），再单独一行输出 `## TABLE 表名`，表名必须与上面列出的完全一致。
若表概览为空，则以原始表结构摘要为准作答。"""


async def _build_meta_result(question: str, tenant_id: str) -> dict:
    """元数据问题：实时内省数据库表结构，不调 SQL 生成。

    - 泛指"有哪些表" → 全表清单（表名/列数/说明）；
    - 指向具体表（"介绍下XX表"）→ 该表结构卡片（用途 + 全部字段/类型/说明）。
    表详情来自 live introspection（information_schema），无需额外维护表详情数据。
    """
    connector = get_connector(tenant_id)
    tables = connector.get_all_tables_info()

    def _schema_summary(max_cols: int = 100) -> str:
        lines = []
        for t in tables:
            cols = ", ".join(
                f"{c['name']}({c['type']})"
                + (f" — {c['comment']}" if c.get("comment") else "")
                for c in t.columns[:max_cols]
            )
            head = f"{t.name}" + (f" — {t.comment}" if getattr(t, "comment", "") else "")
            lines.append(f"{head}: {cols}")
        return "\n".join(lines)

    # 全库表概览（指纹缓存，失败不致命）：让 LLM 不用每次从原始列堆重新推导表用途
    profile = ""
    if settings.db_profile_enabled:
        try:
            profile = await get_db_profile(tenant_id)
        except Exception as e:
            logger.warning(f"表概览获取失败，meta 退化为纯结构摘要: {e}")

    table_descriptions: dict[str, str] = {}
    single_table: str | None = None
    single_intro: str = ""
    try:
        from ..interpreter import _get_light_llm
        from langchain_core.messages import HumanMessage
        llm = _get_light_llm("meta")
        prompt = _get_aux_prompt(tenant_id, "meta_default", _META_PROMPT).format(
            profile=profile, schema=_schema_summary(), question=question)
        resp = await llm.ainvoke([HumanMessage(content=prompt)])
        text = (resp.content if hasattr(resp, "content") else str(resp)).strip()
        # 具体表模式：`## TABLE <name>` 之前的文本 = 用途介绍
        m = re.search(r"^##\s*TABLE\s+(\S+)\s*$", text, re.M)
        if m and any(t.name == m.group(1) for t in tables):
            single_table = m.group(1)
            before = text[:m.start()].strip()
            single_intro = " ".join(before.split())[:120]
        else:
            # 全表清单模式：每行 `表名|说明`
            for line in text.split("\n"):
                parts = line.strip().split("|", 1)
                if len(parts) == 2:
                    table_descriptions[parts[0].strip()] = parts[1].strip()
    except Exception:
        pass  # LLM 不可用时降级为字段名

    # —— 单表详情卡片 ——
    if single_table:
        t = next(x for x in tables if x.name == single_table)
        rows = [[c["name"], c["type"], c.get("comment") or ""] for c in t.columns]
        return {
            "question": question,
            "sql": f"-- 表结构介绍：{t.name}",
            "explanation": single_intro or f"「{t.name}」表结构（{len(t.columns)} 个字段）：",
            "columns": ["字段名", "类型", "说明"],
            "rows": rows, "row_count": len(rows),
            "executed": True, "from_cache": False,
        }

    # —— 全表清单 ——
    rows: list[list] = []
    for t in tables:
        desc = table_descriptions.get(t.name, "")
        if not desc:
            desc = ", ".join(c["name"] for c in t.columns[:4])
            if len(t.columns) > 4:
                desc += f" (+{len(t.columns) - 4})"
        rows.append([t.name, len(t.columns), desc])
    return {
        "question": question,
        "sql": "-- 系统内省（元数据总结，~100 token）",
        "explanation": f"数据库共有 {len(tables)} 张表",
        "columns": ["表名", "列数", "说明"], "rows": rows, "row_count": len(rows),
        "executed": True, "from_cache": False,
    }


@router.post("/query", response_model=SQLResult)
async def natural_language_query(req: NLQueryRequest, request: Request):
    """核心接口：自然语言 → SQL → (可选执行)。"""
    request_id = uuid.uuid4().hex[:8]
    username = request.scope.get("username", "")
    logger.info(f"[{request_id}] 收到查询: {req.question[:100]}...")
    t0 = time.perf_counter()
    try:
        # 意图分类：闲聊/元数据直接短路，不触发 SQL 流水线
        intent = await _classify_intent(req.question)
        if intent == "chat":
            chat_result = await _build_chat_result(req.question, get_tenant(request))
            if chat_result:
                return SQLResult(**chat_result)
        # 元数据问题：直接返回内省结果，不调 SQL 生成
        if intent == "meta":
            return SQLResult(**await _build_meta_result(req.question, get_tenant(request)))

        data = await run_pipeline(req, request_id, username=username, tenant_id=get_tenant(request), intent_hint=intent)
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
        queue: asyncio.Queue[dict] = asyncio.Queue()

        # 回调：pipeline 内部 _emit 触发时，实时入队
        def _collect(data: dict) -> None:
            try:
                queue.put_nowait(data)
            except asyncio.QueueFull:
                pass  # 队列满则丢弃（理论上不会）

        # 后台运行 pipeline，事件通过 queue 实时流出
        async def _run_pipeline():
            try:
                intent = await _classify_intent(req.question)
                # 闲聊 / 元数据短路：不触发 SQL 流水线（与 /query 端点一致）
                if intent == "chat":
                    chat_result = await _build_chat_result(req.question, get_tenant(request))
                    if chat_result:
                        chat_result["total_elapsed_ms"] = round((time.perf_counter()-t0)*1000)
                        await queue.put({"stage": "done", **chat_result})
                        return
                if intent == "meta":
                    meta_result = await _build_meta_result(req.question, get_tenant(request))
                    await queue.put({
                        "stage": "done", **meta_result,
                        "total_elapsed_ms": round((time.perf_counter()-t0)*1000),
                    })
                    return
                data = await run_pipeline(req, request_id, on_event=_collect, username=username, tenant_id=get_tenant(request), intent_hint=intent)
                total_ms = round((time.perf_counter()-t0)*1000)
                await queue.put({
                    'stage': 'done', 'question': data['question'], 'sql': data['sql'],
                    'explanation': data['explanation'], 'executed': data['executed'],
                    'columns': data['columns'],
                    'rows': (data['rows'] or [])[:settings.sse_rows_cap],
                    'row_count': data['row_count'], 'truncated': data['truncated'],
                    'execution_error': data['execution_error'],
                    'validation_errors': data['validation_errors'],
                    'retry_count': data['retry_count'], 'from_cache': data['from_cache'],
                    'conversation_id': data['conversation_id'], 'insight': data['insight'],
                    'followup_questions': data['followup_questions'],
                    'analysis_type': data['analysis_type'], 'total_elapsed_ms': total_ms,
                    'history_id': data.get('history_id', ''),
                    'confidence': data.get('confidence'),
                    'is_dml': data.get('is_dml', False),
                })
            except Exception as e:
                logger.exception(f"[{request_id}] SSE 查询失败")
                await queue.put({
                    'stage': 'error',
                    'error': '查询处理失败，请检查服务日志',
                })

        task = asyncio.create_task(_run_pipeline())

        # 首条 SSE 注释：强制 flush，防止 iOS Safari 缓冲
        yield ":ok\n\n"

        while True:
            ev = await queue.get()
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
            if ev.get('stage') in ('done', 'error'):
                break

        await task  # 确保 task 完成，捕获未处理的异常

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
async def export_data(request: Request, req: ExportRequest):
    """导出查询结果为 XLSX 或 CSV 文件。"""
    logger.info(f"数据导出: format={req.format} rows={len(req.rows)}")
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
async def format_sql(request: Request, req: FormatSQLRequest):
    """格式化 SQL（用于前端 SQL 编辑器美化）。"""
    from ..validator.sql_validator import SQLValidator
    v = SQLValidator()
    formatted = v.format(req.sql, pretty=True)
    return {"original": req.sql, "formatted": formatted}


@router.post("/execute", response_model=SQLResult)
async def execute_sql(req: ExecuteSQLRequest, request: Request):
    """直接执行 SQL（安全模式：只读 + 超时 + 行数限制）。"""
    # 角色门控：直接执行原始 SQL 属于分析师及以上能力，viewer/editor 走自然语言查询接口
    role = request.scope.get("role", "")
    if role not in ("admin", "super_admin", "analyst"):
        raise HTTPException(status_code=403, detail="仅分析师及以上角色可直接执行 SQL")
    username = request.scope.get("username", "")
    logger.info(f"SQL 执行: user={username} sql={req.sql[:200]}")
    validator = get_validator()
    validation = validator.validate_syntax(req.sql)
    if not validation.is_valid:
        return SQLResult(sql=req.sql, validation_errors=validation.errors)

    executor = get_executor(get_tenant(request))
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

    from ..utils.audit_log import audit
    detail = f"直接执行 SQL: {req.sql[:120]}"
    if req.board_name:
        detail += f"（看板: {req.board_name}）"
    audit(username, "SQL执行", detail, request.client.host if request.client else "")
    return SQLResult(
        sql=req.sql,
        executed=True,
        columns=result.columns if result.success else [],
        rows=clean_rows,
        row_count=result.row_count if result.success else 0,
        truncated=result.truncated if result.success else False,
        execution_error=result.error if not result.success else None,
    )


@router.post("/polish-text")
async def polish_text(request: Request, req: dict):
    """用轻量 LLM 润色文本（静默，不记录历史）。"""
    text = req.get("text", "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="文本不能为空")
    from ..llm.langchain_agent import _build_llm
    from langchain_core.messages import SystemMessage, HumanMessage
    llm = _build_llm(model=settings.light_model, temperature=0.3, cost_label="explain")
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
    llm = _build_llm(model=settings.light_model, temperature=0.3, cost_label="explain")
    messages = [
        SystemMessage(content="你是数据分析报告撰写专家。根据看板数据生成一份简洁的周报/月报摘要。用中文输出，包含：总体概览、关键指标、趋势分析、需要关注的问题。使用 markdown 格式。"),
        HumanMessage(content=data_text + "\n\n请生成数据报告摘要："),
    ]
    response = await llm.ainvoke(messages)
    logger.info(f"报告生成: title={title} cards={len(cards)}")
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
        llm = _build_llm(model=settings.light_model, temperature=0.3, cost_label="analyze")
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


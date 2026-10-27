"""
路由 —— 查询管线/系统/Schema
"""
from __future__ import annotations

import asyncio, json, logging, re, time, uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, AsyncGenerator, Callable

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse, Response
import openpyxl

from ..config import settings
from ..cache import CacheResult, SemanticCache
from ..db.db_profile import get_db_profile
from ..db.table_hint import resolve_table_by_comment
from ..db.executor import SQLExecutor
from ..db.tenant_connector import resolve_db_scope
from ..fewshot.retriever import FewShotRetriever
from ..fewshot.store import FewShotExample, FewShotStore
from ..llm.base import GenerationResult
from ..llm.langchain_agent import LangChainSQLAgent
from ..auth import create_token, UserStore
from ..utils.tracing import trace_context
from ..utils.module_gate import require_module
from ..utils.sample_rows import fetch_sample
from .pipeline import run_pipeline, _classify_intent
from .deps import (
    get_tenant, fix_llm_json, insight_to_text,
    get_connector, get_executor, get_validator, get_engine,
    get_schema_retriever, get_fewshot_store, get_fewshot_retriever,
    get_cache, get_history_store, get_annotation_store,
    get_conversation_store, get_aux_prompt, get_stats_aggregator,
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
    NLQueryRequest, ExecuteSQLRequest, ExecuteCuratedRequest, PaginationParams,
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


def _parse_db_names(raw: str | None) -> list[str] | None:
    """解析 GET 端点的逗号分隔多库选择参数；空/无 → None。

    与 POST 请求体（NLQueryRequest.db_names 为 list）语义一致，
    供 /schema、/schema/profile、/schema/preview 等查询参数端点使用。
    """
    if not raw:
        return None
    out: list[str] = []
    for n in str(raw).split(","):
        s = (n or "").strip()
        if s and s not in out:
            out.append(s)
    return out or None


import platform as _platform
_start_time = __import__("time").time()

import platform as _platform
_start_time = time.time()

# 🔴 能力闸门（商业分层）：本文件是数据问答的 HTTP 面，但**不能整片 router 挂闸** ——
# 下面 /system 与 /health 是同 router 的平台端点，挂上闸门会让
# `/api/v1/health` 返回 403 ⇒ **容器被判 unhealthy → 反复重启 → 全站故障**。
# 所以逐端点挂：除 /system、/health 外全部。归属声明见 cost/store.py 的 MODULE_ROUTES。
_GATE = [Depends(require_module("nl2sql"))]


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


def _acl_tables(tables, tenant_id: str, role: str,
                datasource_id: str = "", db_name: str = "") -> list:
    """按列级权限裁表：整表列全被裁的直接消失（⛔ 不返回空列的表）。"""
    from ..utils.column_acl import filter_table_info

    out = []
    for t in tables:
        info, _ = filter_table_info(
            t, tenant_id=tenant_id, role=role,
            datasource_id=datasource_id or "",
            db_name=db_name or getattr(t, "db_name", "") or "")
        if info is not None:
            out.append(info)
    return out


@router.get("/schema", response_model=SchemaInfo, dependencies=_GATE)
async def get_schema(request: Request, datasource_id: str | None = None, db_name: str | None = None,
                     ignore_scope: bool = False, db_names: str | None = None):
    """获取数据库完整 schema 信息。

    ignore_scope=true 时不过滤业务表白名单（供「表范围」弹窗展示全部表，
    否则已配置范围后只能看到范围内表，无法重新勾选被排除的表）。
    db_names 逗号分隔多库选择；≥2 个触发跨库模式，返回的表带 `db.table` 限定名与 db_name 分组键。
    """
    tenant_id = get_tenant(request)
    # 折叠：db_names 去重后 0/1 个并入单库路径（与流水线 resolve_db_scope 一致），≥2 才跨库
    _db_name, _db_names = resolve_db_scope(db_name, _parse_db_names(db_names))
    if _db_names:
        # 多库：服务器级连接跨库内省，限定名返回；业务表白名单按每表 db_name 套范围
        connector = get_connector(tenant_id, datasource_id, None, _db_names)
        tables = connector.get_multi_db_tables_info(_db_names)
        if datasource_id and not ignore_scope:
            from ..utils.datasource_store import get_datasource_store
            _store = get_datasource_store()
            tables = [t for t in tables
                      if _store.get_table_scope(tenant_id, datasource_id, t.db_name) is None
                      or t.name in _store.get_table_scope(tenant_id, datasource_id, t.db_name)]
        tables = _acl_tables(tables, tenant_id, request.scope.get("role", ""), datasource_id or "")
        return SchemaInfo(
            tables=[{
                "name": t.qualified_name,
                "db_name": t.db_name,
                "columns": t.columns,
                "foreign_keys": t.foreign_keys,
            } for t in tables],
            ddl="\n\n".join(t.to_ddl() for t in tables),
        )
    # 实例级数据源（自身 db_name 留空）未选中库 → 服务器级连接无默认库，连表都列不出来。
    # 直接返回空 schema，避免 500；前端会引导先选库。
    if datasource_id and not (_db_name or "").strip():
        from ..utils.datasource_store import get_datasource_store
        ds_item = get_datasource_store().get(tenant_id, datasource_id)
        if ds_item is not None and not (ds_item.get("db_name") or "").strip():
            return SchemaInfo(tables=[], ddl="")
    connector = get_connector(tenant_id, datasource_id, _db_name)
    tables = connector.get_all_tables_info()
    if datasource_id and not ignore_scope:
        from ..utils.datasource_store import get_datasource_store
        scope = get_datasource_store().get_table_scope(tenant_id, datasource_id, _db_name)
        if scope is not None:
            tables = [t for t in tables if t.name in scope]
    tables = _acl_tables(tables, tenant_id, request.scope.get("role", ""), datasource_id or "", _db_name or "")
    return SchemaInfo(
        tables=[{
            "name": t.name,
            "columns": t.columns,
            "foreign_keys": t.foreign_keys,
        } for t in tables],
        # DDL 必须基于过滤后的 tables 构建：get_full_ddl() 会重新拉全表，绕过业务表白名单
        ddl="\n\n".join(t.to_ddl() for t in tables),
    )


def _prune_stale_cache(tables, tenant_id: str, datasource_id: str | None,
                       db_name: str | None, db_names: list[str] | None) -> int:
    """schema 重建后清理 SQL 语义缓存中引用失效表/列的脏条目（prune_invalid 接线）。

    表/字段白名单与管线校验同源（同 get_validator + get_all_tables_info），
    格式对齐 scripts/clean_sql_cache.py。失败仅 log，不阻塞索引重建。
    """
    try:
        cache = get_cache(tenant_id, datasource_id, db_name, db_names)
        if cache is None:
            return 0
        table_names = {t.name for t in tables}
        schema_columns: dict[str, set[str]] = {}
        for t in tables:
            schema_columns.setdefault(t.name.lower(), set()).update(
                (c.get("name") or "").lower() for c in t.columns
            )
        return cache.prune_invalid(get_validator(), table_names, schema_columns)
    except Exception as e:
        logger.warning(f"schema 重建后缓存清理失败: {e}")
        return 0


@router.post("/schema/index", dependencies=_GATE)
async def index_schema(request: Request, datasource_id: str | None = None, db_name: str | None = None,
                       db_names: str | None = None):
    """手动重建 schema 向量索引。db_names 逗号分隔多库选择，≥2 触发跨库重建。"""
    tenant_id = get_tenant(request)
    _db_name, _db_names = resolve_db_scope(db_name, _parse_db_names(db_names))
    if _db_names:
        from ..db.tenant_connector import _multi_db_key
        connector = get_connector(tenant_id, datasource_id, None, _db_names)
        # 🔴 手动重建必须**先让内省缓存失效**：`get_*_tables_info` 默认走缓存（TTL 30s），
        #    建表/落库后 30 秒内点「重建索引」拿到的是**建表前的清单** ⇒ 重建出一个不含
        #    新表的索引，接口照回 200、前端照弹「索引已重建」——点了跟没点一样且不报错。
        #    `get_connector` 按 (tenant, ds, db, url) 缓存实例 ⇒ 清的就是 `/schema` 那一个。
        connector.invalidate_schema_cache()
        retriever = get_schema_retriever(tenant_id, datasource_id, None, _db_names)
        tables = connector.get_multi_db_tables_info(_db_names)
        if datasource_id:
            from ..utils.datasource_store import get_datasource_store
            _store = get_datasource_store()
            tables = [t for t in tables
                      if _store.get_table_scope(tenant_id, datasource_id, t.db_name) is None
                      or t.name in _store.get_table_scope(tenant_id, datasource_id, t.db_name)]
        retriever.clear_index()
        await retriever.index_tables(tables)
        # ⚠️ 必须走 `_schema_mark`（值 = (时间戳, 表集合)）：直接写 `True` 会让下一次
        #    `_schema_fresh_hit` 的 `ts, names = hit` 解包抛 TypeError。
        from .deps import _schema_mark
        _schema_mark(f"{tenant_id}\0{datasource_id or ''}\0{_multi_db_key(_db_names)}",
                     frozenset(t.qualified_name for t in tables))
        pruned = _prune_stale_cache(tables, tenant_id, datasource_id, None, _db_names)
        logger.info(f"重建索引完成(多库): tables={len(tables)} 缓存清理={pruned}")
        return {"status": "ok", "indexed_tables": len(tables), "pruned": pruned}
    # 实例级数据源未选中库 → 无默认库可连，直接返回空索引（与 /schema 一致）
    if datasource_id and not (_db_name or "").strip():
        from ..utils.datasource_store import get_datasource_store
        ds_item = get_datasource_store().get(tenant_id, datasource_id)
        if ds_item is not None and not (ds_item.get("db_name") or "").strip():
            return {"status": "ok", "indexed_tables": 0, "skipped": "no-db-selected"}
    connector = get_connector(tenant_id, datasource_id, _db_name)
    # 🔴 同多库分支：手动重建前必须清内省缓存，否则 TTL 内的「重建」用的是建表前的清单。
    connector.invalidate_schema_cache()
    retriever = get_schema_retriever(tenant_id, datasource_id, _db_name)
    tables = connector.get_all_tables_info()
    if datasource_id:
        from ..utils.datasource_store import get_datasource_store
        scope = get_datasource_store().get_table_scope(tenant_id, datasource_id, _db_name)
        if scope is not None:
            tables = [t for t in tables if t.name in scope]
    retriever.clear_index()
    await retriever.index_tables(tables)
    # 键必须用**解析后**的 `_db_name`（`resolve_db_scope` 可能补出默认库）；
    # 写原始 `db_name` 会与查询路径的键不一致 ⇒ 标记永远命不中、每 TTL 都重建。
    from .deps import _schema_mark
    _schema_mark(f"{tenant_id}\0{datasource_id or ''}\0{_db_name or ''}",
                 frozenset(t.name for t in tables))
    pruned = _prune_stale_cache(tables, tenant_id, datasource_id, _db_name, None)
    logger.info(f"重建索引完成: tables={len(tables)} 缓存清理={pruned}")
    return {"status": "ok", "indexed_tables": len(tables), "pruned": pruned}


@router.get("/schema/profile", dependencies=_GATE)
async def get_schema_profile(request: Request, table: str | None = None, datasource_id: str | None = None,
                             db_name: str | None = None, db_names: str | None = None):
    """获取表数据画像：行数、列 NULL 比例、去重值数。

    不传 table 返回空列表（快速），传 table 只查该表（按需加载）。
    优化为单条聚合 SQL，避免 N+1 查询。多库时 table 传 `db.table` 限定名。
    """
    if not table:
        return {"tables": []}

    tenant_id = get_tenant(request)
    _db_name, _db_names = resolve_db_scope(db_name, _parse_db_names(db_names))

    if _db_names:
        # 多库：限定表名拆分 → 服务器级连接 + `db`.`table` 聚合 SQL
        from ..db.connector import split_qualified
        connector = get_connector(tenant_id, datasource_id, None, _db_names)
        executor = get_executor(tenant_id, datasource_id, None, _db_names)
        _qdb, _tbl = split_qualified(table)
        infos = connector.get_multi_db_tables_info(_db_names)
        table_info = next((t for t in infos if t.qualified_name.lower() == table.lower()), None)
        if table_info is None:
            raise HTTPException(status_code=404, detail=f"Table {table} not found")
        quoted_table = connector._quote_qualified(_qdb or table_info.db_name, table_info.name)
    else:
        connector = get_connector(tenant_id, datasource_id, _db_name)
        executor = get_executor(tenant_id, datasource_id, _db_name)
        # 取该表的列信息
        try:
            table_info = connector.get_table_info(table)
        except Exception:
            raise HTTPException(status_code=404, detail=f"Table {table} not found")
        quoted_table = quote_identifier(table)

    # 🔴 列级权限（批 1-6）：**在拼聚合 SQL 之前**裁列。聚合本身会泄露
    # 「看不见的列」的 NULL 比例/去重数 ⇒ 不是出口删字段就能补的。
    from ..utils.column_acl import filter_table_info
    visible_info, _ = filter_table_info(
        table_info, tenant_id=tenant_id, role=request.scope.get("role", ""),
        datasource_id=datasource_id or "",
        db_name=(getattr(table_info, "db_name", "") or _db_name or ""))
    if visible_info is None:
        raise HTTPException(status_code=404, detail=f"Table {table} not found")
    table_info = visible_info

    tp: dict = {"name": table, "row_count": 0, "columns": []}

    if not table_info.columns:
        return {"tables": [tp]}

    # 构建单条聚合 SQL，一次性获取行数 + 每列的 NULL 数 + DISTINCT 数
    agg_parts = ["COUNT(*) AS __row_count__"]
    col_names = []
    for col in table_info.columns:
        cn = col["name"]
        col_names.append(cn)
        qcn = quote_identifier(cn)
        agg_parts.append(f"COUNT(*) - COUNT({qcn}) AS __null_{len(col_names)}__")
        agg_parts.append(f"COUNT(DISTINCT {qcn}) AS __distinct_{len(col_names)}__")

    agg_sql = f"SELECT {', '.join(agg_parts)} FROM {quoted_table}"

    # ---- 行级权限：画像里的 `COUNT(*)` / `COUNT(DISTINCT)` 会泄露「看不见的行的统计」----
    # 与查询同一条接缝。`/schema/preview` 的采样原先在 connector 内部执行、本批未覆盖；
    # ✅ 批 1-5 已收口（`utils/sample_rows.py`，见 `docs/archive/preview-sample-governance-design.md`）。
    from ..utils.rls_policy import apply_rls
    _rls = apply_rls(sql=agg_sql, tenant_id=tenant_id,
                     username=request.scope.get("username", ""),
                     role=request.scope.get("role", ""),
                     datasource_id=datasource_id or "", db_name=_db_name or "",
                     audit_ip=request.client.host if request.client else "")
    if _rls.blocked:
        raise HTTPException(status_code=403, detail=_rls.blocked)
    if _rls.applied:
        agg_sql = _rls.sql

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


@router.get("/schema/preview/{table_name}", dependencies=_GATE)
async def preview_table(request: Request, table_name: str, datasource_id: str | None = None, db_name: str | None = None,
                        db_names: str | None = None):
    """预览单张表：列信息 + 样例数据（0 LLM 调用）。

    🔴 **样例数据走治理链**（批 1-5，`utils/sample_rows.py`）：RLS → executor → 出口脱敏。
    旧实现直接 `connector.get_table_sample()`，那份 SQL 在连接层拼并执行，
    三条治理一条都不走；而且它复用的缓存**键只有表名**、连接器是空间级单例，
    注入 RLS 后会把 A 的行喂给 B。

    多库时 table_name 传 `db.table` 限定名，返回 table_name 亦为限定名。
    """
    tenant_id = get_tenant(request)
    _db_name, _db_names = resolve_db_scope(db_name, _parse_db_names(db_names))
    if _db_names:
        connector = get_connector(tenant_id, datasource_id, None, _db_names)
        tables = connector.get_multi_db_tables_info(_db_names)
        target = None
        for t in tables:
            if t.qualified_name.lower() == table_name.lower():
                target = t
                break
        if not target:
            raise HTTPException(status_code=404, detail=f"表 '{table_name}' 不存在")
    else:
        connector = get_connector(tenant_id, datasource_id, _db_name)
        tables = connector.get_all_tables_info()
        target = None
        for t in tables:
            if t.name.lower() == table_name.lower():
                target = t
                break
        if not target:
            raise HTTPException(status_code=404, detail=f"表 '{table_name}' 不存在")

    # 🔴 列级权限（批 1-6）：整表列全被裁 ⇒ 404「不存在」（⛔ 不是 403 ——
    # 403 等于告诉对方「这张表存在，只是不给你看」）。
    from ..utils.column_acl import filter_table_info
    visible, _ = filter_table_info(
        target, tenant_id=tenant_id, role=request.scope.get("role", ""),
        datasource_id=datasource_id or "",
        db_name=(getattr(target, "db_name", "") or _db_name or ""))
    if visible is None:
        raise HTTPException(status_code=404, detail=f"表 '{table_name}' 不存在")
    _visible_names = [str(c.get("name") or "") for c in visible.columns]

    # 🔴 采样**只选可见列**（⛔ `SELECT *` 后再裁：值已经进过进程/审计日志，
    # 「先取后删」不是授权，只是掩饰）。
    sample = await fetch_sample(
        tenant_id=tenant_id,
        username=request.scope.get("username", ""),
        role=request.scope.get("role", ""),
        table=target.qualified_name,
        datasource_id=datasource_id or "",
        db_name=None if _db_names else _db_name,
        db_names=_db_names,
        limit=5,
        audit_ip=request.client.host if request.client else "",
        visible_columns=_visible_names,
    )
    if sample.blocked:
        raise HTTPException(status_code=403, detail=sample.blocked)

    return {
        "table_name": target.qualified_name,
        "columns": visible.columns,
        "foreign_keys": visible.foreign_keys,
        "sample_rows": sample.rows,
        "sample_count": len(sample.rows),
        # 采样失败 ≠ 这张表没有数据 —— 两个字段分开说，别让前端把失败画成空表
        "sample_error": sample.error or None,
        "rls_applied": sample.rls_applied,
    }


# 辅助提示词 `get_aux_prompt` 已搬到 `api/deps.py` —— agent 包要复用它，
# 而 agent 的 import 白名单不放行 routes_query（见 tests/test_agent_tools.py）。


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
        sys_prompt = get_aux_prompt(tenant_id, "chat_default", _CHAT_SYS)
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


_RAG_ANSWER_CAP = 1500  # RAG 答案长度上限（知识库长答案，比闲聊的 sse_rows_cap 宽裕）
_RAG_TOP_K = 10         # RAG 问答召回片段数（显式覆盖知识库 top_k，平衡上下文长度与召回覆盖）
_RAG_DISCLAIMER = "知识库中未检索到相关文档，以下内容仅供参考"  # 未命中免责声明（后端判定，非模型自觉）
# 可靠性判定阈值（基于 top-1 召回分）：精排（cross-encoder）与向量/混合分量纲不同，
# 未开精排时用更低的判定档位（bge-small-zh 余弦 top 相关片段一般在 0.4~0.6）。
_RAG_HIGH_SCORE = 0.70   # 精排 top-1 ≥ 此分 → 🟢 可靠
_RAG_MID_SCORE = 0.50    # 精排 top-1 ≥ 此分 → 🟡 需核实；未达 → ⚪ 仅供参考
_RAG_HIGH_SCORE_VEC = 0.55
_RAG_MID_SCORE_VEC = 0.40


def _rag_reliability(hits: list[dict]) -> dict:
    """基于 top-1 召回分判定 RAG 答案可靠性。

    返回 {level, score, reason, basis}。level: high(🟢)/medium(🟡)/low(⚪)。
    依据分数量纲选择判定档位：命中项 source 含 "rerank" 视为精排分，否则向量/混合分。
    """
    if not hits:
        return {"level": "low", "score": 0.0, "basis": "none",
                "reason": "未检索到相关文档，回答基于通用知识"}
    top = max(float(h.get("score") or 0.0) for h in hits)
    rerank = any(h.get("source") == "rerank" for h in hits)
    hi, mid = (_RAG_HIGH_SCORE, _RAG_MID_SCORE) if rerank else (_RAG_HIGH_SCORE_VEC, _RAG_MID_SCORE_VEC)
    if top >= hi:
        return {"level": "high", "score": round(top, 3), "basis": "rerank" if rerank else "vector",
                "reason": "召回片段相关度高，回答有可靠依据"}
    if top >= mid:
        return {"level": "medium", "score": round(top, 3), "basis": "rerank" if rerank else "vector",
                "reason": "召回片段相关度一般，建议核实关键信息"}
    return {"level": "low", "score": round(top, 3), "basis": "rerank" if rerank else "vector",
            "reason": "召回片段相关度低，回答可能基于通用知识"}


def _extract_json(text: str) -> dict | None:
    """从模型输出中提取第一个 JSON 对象（容忍 ```json 围栏与前后杂文）。"""
    if not text:
        return None
    s = re.sub(r"```[a-zA-Z]*", "", text) if "```" in text else text
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(s[start:end + 1])
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


async def _rag_self_check(question: str, answer: str, snippets: list[dict],
                          llm, tag: str) -> dict | None:
    """LLM 自检：评估回答是否忠实于召回片段（第二段轻量调用）。

    返回 {grounded: 完全|部分|未|None, confidence: float|None, used: [片段序号],
    reason: str}；调用失败 / 解析失败一律降级返回 None，绝不影响答案。
    """
    try:
        from langchain_core.messages import HumanMessage, SystemMessage
        lines = "\n".join(
            f"{i + 1}. [{h.get('doc_name') or '未知文档'}] {(h.get('text') or '')[:400]}"
            for i, h in enumerate(snippets))
        prompt = (
            "你是回答可靠性评估器。判断给出的【回答】是否忠实于【召回片段】，"
            "以及置信度。\n\n"
            f"【问题】\n{question}\n\n"
            f"【回答】\n{answer}\n\n"
            f"【召回片段】\n{lines}\n\n"
            "只输出一个 JSON 对象，不要任何多余文字、不要代码围栏：\n"
            '{"grounded": "完全|部分|未", "confidence": 0~1 小数, '
            '"used": [回答实际依赖的片段序号数组，可为空数组], "reason": "一句话理由"}'
        )
        resp = await llm.ainvoke([
            SystemMessage(content="可靠性评估：只输出 JSON。"),
            HumanMessage(content=prompt),
        ])
        content = resp.content if hasattr(resp, "content") else str(resp)
        obj = _extract_json(content) or {}
        grounded = obj.get("grounded")
        if grounded not in ("完全", "部分", "未"):
            grounded = None
        try:
            confidence = float(obj.get("confidence"))
        except (TypeError, ValueError):
            confidence = None
        if confidence is not None and not (0 <= confidence <= 1):
            confidence = None
        used_raw = obj.get("used")
        used = []
        if isinstance(used_raw, list):
            for u in used_raw:
                if isinstance(u, bool):
                    continue
                if isinstance(u, (int, float)):
                    used.append(int(u))
                elif isinstance(u, str) and u.strip().isdigit():
                    used.append(int(u))
        used = [u for u in used if 1 <= u <= len(snippets)]
        # JSON 存在但解析不出任何有效字段 → 视为自检不可用，降级为 None
        if grounded is None and confidence is None:
            logger.info(f"{tag} 自检输出无有效字段（降级为不可用）: {content[:80]!r}")
            return None
        result = {
            "grounded": grounded,
            "confidence": confidence,
            "used": used,
            "reason": (obj.get("reason") or "")[:120],
        }
        logger.info(f"{tag} 自检 依据={grounded} 置信度={confidence} 引用片段={used} "
                    f"理由={result['reason'][:40]!r}")
        return result
    except Exception as e:
        logger.warning(f"{tag} 自检失败（降级，不影响回答）: {e}")
        return None

_RAG_SYS = """你是 OctoEver 反诈业务知识助手，请依据用户消息中的「相关资料」回答。

要求：
1. 用简洁、清晰、有条理的中文直接回答，给出结论与关键依据，不要罗列无关内容。
2. 若「相关资料」包含实际文档片段，直接依据片段内容回答；即使片段与问题关联较弱、
   未能完全覆盖问题，也禁止在回答中加入「未检索到相关文档」之类的表述。
3. 若「相关资料」为「（未检索到相关文档）」占位，则基于你的通用业务知识尽力回答，
   不要在回答中自行添加未命中说明（系统会自动标注）。
4. 仅输出回答正文，不要生成任何 SQL，不要使用 ``` 代码块围栏。
5. 若用户消息中包含「对话上下文」，请结合其中的历史问题与回答理解当前问题，
   对代词/省略/延续的指代以历史内容为准澄清后再回答。"""

# RAG 回答生成的模型池（与 SQL 主链路池各自独立冷却）
_rag_pool_cache: tuple[str, Any] | None = None  # (settings.llm_models 快照, ModelPool)


def _get_rag_pool() -> Any | None:
    """懒构建 RAG 回答生成的模型池，按 settings.llm_models 值缓存。

    配置热更新（llm_models 变化）时自动重建；池为空/未配置 → None，
    调用方回退 light_model 单模型（与改造前行为一致）。
    """
    global _rag_pool_cache
    src = settings.llm_models
    if _rag_pool_cache is not None and _rag_pool_cache[0] == src:
        return _rag_pool_cache[1]
    if not (src or "").strip():
        _rag_pool_cache = (src, None)
        return None
    try:
        from ..llm.model_pool import ModelPool
        # `stream_usage=True`：RAG 生成走 `astream_completion`（SSE），而池化后经
        # `FailoverLLM` 落到通用 `astream` 通道 ⇒ 不显式要 usage 就**记不了账**。
        pool = ModelPool(src, cost_label="rag", temperature=0.3, stream_usage=True)
    except Exception as e:
        logger.warning(f"[rag] RAG 模型池初始化失败，回退单模型: {e}")
        pool = None
    _rag_pool_cache = (src, pool)
    return pool


async def _build_rag_answer(question: str, tenant_id: str, kb_id: str | None = None,
                            folder_id: str | None = None, request_id: str = "",
                            conversation_id: str | None = None,
                            created_by: str = "",
                            on_event: Callable[[dict], None] | None = None) -> dict:
    """RAG 问答：直接基于知识库业务文档回答，不生成/执行 SQL。

    检索目标三选一（与 pipeline Step 1.5 一致）：kb_id 单库 / folder_id 文件夹
    （跨其下全部知识库）/ 都为空用租户默认知识库；
    未命中 / 检索关闭时仍走模型生成（给「未检索到相关文档」占位），
    绝不回退 SQL 管线。答案放在 HumanMessage，system prompt 只放指令——
    管理员编辑模板删掉占位符也不丢正文上下文。

    多轮上下文（conversation_id 非空且 conversation_context_enabled）：
    参考前几轮问题及回答，判断当前问题是否需要改写（contextualize），
    检索与生成都用改写后的自包含问题，并把本轮 RAG 轮次持久化
    （analysis_type="rag"，答案存 insight）。
    """
    tag = f"[{request_id}][rag]" if request_id else "[rag]"
    t0 = time.perf_counter()
    kb_label = f"folder:{folder_id}" if folder_id else (kb_id or "默认知识库")
    logger.info(f"{tag} 开始 RAG 问答 question={question[:80]!r} kb={kb_label}")

    # ---- 实时"思考过程"展示辅助（复用 pipeline 事件协议，供 SSE 流式前端过程卡渲染）----
    # 非流式（/query 端点）on_event=None → 全部 no-op，行为与之前完全一致。
    def _emit(data: dict) -> None:
        if on_event:
            on_event(data)

    def _think(text: str, step: str = "") -> None:
        _emit({"stage": "think", "text": text, "step": step})

    def _mk_llm_delta_cb(phase: str, step: str):
        """LLM 流式回调闭包：reasoning/content 约每 40 字符攒一批发 llm_delta 事件。"""
        st = {"rbuf": "", "tbuf": "", "rl": 0, "tl": 0}

        def _cb(reasoning: str, text: str) -> None:
            if reasoning:
                st["rbuf"] += reasoning
            if text:
                st["tbuf"] += text
            if len(st["rbuf"]) - st["rl"] >= 40 or len(st["tbuf"]) - st["tl"] >= 40:
                st["rl"], st["tl"] = len(st["rbuf"]), len(st["tbuf"])
                _emit({"stage": "llm_delta", "phase": phase, "step": step, "cand": 0,
                       "reasoning": st["rbuf"], "text": st["tbuf"]})
                st["rbuf"], st["tbuf"] = "", ""

        return _cb

    # 多轮上下文：参考前几轮问题及回答，判断当前问题是否需要改写（镜像 pipeline Step 0.5）
    effective_question = question
    retrieval_query = question
    history_digest = ""
    conv_store = None
    if settings.conversation_context_enabled and conversation_id:
        try:
            from ..conversation.contextualizer import build_history_digest, contextualize
            from ..conversation.store import get_conversation_store
            conv_store = get_conversation_store(tenant_id)
            turns = conv_store.get_query_turns(
                conversation_id, limit=settings.conversation_context_turns)
            if turns:
                _think("分析对话上下文，判断是否为追问…", "rag_ctx")
                ctx = await contextualize(question, turns)
                effective_question = ctx.effective_question or question
                retrieval_query = ctx.retrieval_query or effective_question
                history_digest = build_history_digest(turns)
                _think("上下文理解完成，改写=" + str(ctx.rewritten), "rag_ctx")
                logger.info(f"{tag} 多轮上下文 关联 {len(turns)} 轮，"
                            f"改写={ctx.rewritten} 问题「{effective_question[:80]}」")
        except Exception as e:
            logger.warning(f"{tag} 多轮上下文理解失败（按独立问题继续）: {e}")

    context = "（未检索到相关文档）"
    sources: list[dict] = []
    snippets: list[dict] = []
    had_hits = False  # 命中与否由后端判定，免责声明据此决定，不交给模型自行判断
    try:
        from ..utils.doc_store import get_doc_store, resolve_folder_kb_ids
        if settings.doc_retrieval_enabled:
            store = get_doc_store(tenant_id)
            # 检索目标：folder_id（跨其下全部知识库）> kb_id > 租户默认
            effective_kb = kb_id
            skip_retrieve = False
            if folder_id:
                try:
                    folder_ids = resolve_folder_kb_ids(tenant_id, folder_id)
                except Exception as e:
                    logger.warning(f"{tag} 文件夹解析失败（按未命中继续）: {e}")
                    folder_ids = []
                if folder_ids:
                    effective_kb = folder_ids  # 列表 → test_retrieve 跨库检索
                    logger.info(f"{tag} 文件夹检索 folder={folder_id} 覆盖 {len(folder_ids)} 个知识库")
                else:
                    skip_retrieve = True
                    logger.info(f"{tag} 文件夹 {folder_id} 下暂无知识库 → 按未命中继续")
            # 阶段1 检索配置：method / min_score / rerank 开关（get_config 读取失败不阻断检索）
            try:
                _cfg = store.get_config(effective_kb)
                logger.info(f"{tag} 检索配置 method={_cfg.get('search_method') or 'vector'} "
                            f"top_k={_RAG_TOP_K} min_score={_cfg.get('min_score') or 0} "
                            f"rerank_enabled={bool(_cfg.get('rerank_enabled'))} kb={kb_label}")
            except Exception:
                logger.info(f"{tag} 检索配置 读取失败（忽略，继续检索）")
            t_retr = time.perf_counter()
            if skip_retrieve:
                res = []
            else:
                # 检索用改写后的自包含问题（无改写时等于原始问题）
                _think("检索业务文档，匹配相关知识…", "rag_retrieve")
                res = await store.test_retrieve(
                    retrieval_query or effective_question,
                    kb_id=effective_kb, top_k=_RAG_TOP_K)
            raw_n = len(res)
            errs = [h for h in res if "error" in h]
            if errs:
                logger.warning(f"{tag} 检索返回错误 {len(errs)} 条: {errs[0].get('error')}")
            # 阶段2 info 说明行（重排开启时生成）：检索模式/召回块数/返回条数/精排模型 摘要
            info_head = next((h.get("text") for h in res if h.get("source") == "info"), "")
            if info_head:
                logger.info(f"{tag} {info_head}")
            elif not errs:
                logger.info(f"{tag} 重排未开启 → 按召回分数排序返回（无精排阶段）")
            # 过滤 rerank 插入的 info 头部行 与 异常项 {error}
            hits = [h for h in res if h.get("source") != "info" and "error" not in h]
            had_hits = bool(hits)
            _think(f"召回 {len(hits)} 条相关文档" if hits else "未命中相关文档，改用模型回答", "rag_retrieve")
            retr_ms = round((time.perf_counter() - t_retr) * 1000)
            logger.info(f"{tag} 召回 原始 {raw_n} 条 → 过滤后 {len(hits)} 条，检索耗时 {retr_ms}ms")
            for h in hits:
                logger.info(f"{tag}   ├ 命中 score={h.get('score')} source={h.get('source')} "
                            f"chunk={h.get('chunk_index')} doc={h.get('doc_name')!r}")
            if hits:
                context = "\n\n".join(f"[{h['doc_name']}] {h['text']}" for h in hits)
                # 来源卡片：按 doc_name 去重（保留最高 score）、score 降序、≤5 条
                best: dict[str, dict] = {}
                for h in hits:
                    name = h.get("doc_name") or "未知文档"
                    if name not in best or (h.get("score") or 0) > (best[name].get("score") or 0):
                        best[name] = {
                            "doc_name": name,
                            "score": round(float(h.get("score") or 0), 3),
                            "doc_id": h.get("doc_id") or "",
                            "chunk_index": h.get("chunk_index") or 0,
                            "source": h.get("source") or "vector",
                        }
                sources = sorted(best.values(), key=lambda s: s["score"], reverse=True)[:5]
                # 召回片段：全量分块（不按 doc 去重），供前端展开折叠查看
                snippets = [
                    {
                        "doc_name": h.get("doc_name") or "未知文档",
                        "doc_id": h.get("doc_id") or "",
                        "chunk_index": h.get("chunk_index") or 0,
                        "score": round(float(h.get("score") or 0), 3),
                        "source": h.get("source") or "vector",
                        "text": (h.get("text") or "")[:300],
                    }
                    for h in hits
                ]
                logger.info(f"{tag} 后加工 来源去重 {len(sources)} 条，召回片段 {len(snippets)} 条，上下文 {len(context)} 字符")
            else:
                logger.info(f"{tag} 召回为空 → 按未命中继续（占位上下文，仍走模型生成）")
        else:
            logger.info(f"{tag} doc_retrieval_enabled=False 跳过检索 → 按未命中继续")
    except Exception as e:
        logger.warning(f"{tag} 文档检索失败（非致命），按未命中继续: {e}")

    llm = None
    text = ""
    try:
        from langchain_core.messages import HumanMessage, SystemMessage
        from ..llm.langchain_agent import astream_completion
        t_llm = time.perf_counter()
        sys_prompt = get_aux_prompt(tenant_id, "rag_default", _RAG_SYS)
        user_content = f"【相关资料】\n{context}\n\n【用户问题】\n{effective_question}"
        if history_digest:
            user_content = f"【对话上下文】\n{history_digest}\n\n{user_content}"
        _think("AI 生成回答…", "rag_generate")
        messages = [SystemMessage(content=sys_prompt), HumanMessage(content=user_content)]
        # 多模型池：按优先级取可用模型生成，失败冷却后切下一模型；池空回退 light_model（单模型）
        pool = _get_rag_pool()
        candidates = [(e.llm, e.name or e.model, e) for e in pool.healthy_llms()] if pool else []
        if not candidates:
            from ..interpreter import _get_light_llm
            candidates = [(_get_light_llm("rag"), settings.light_model, None)]
        win_model = ""
        for cand_llm, cand_name, entry in candidates:
            try:
                if on_event is not None:
                    # SSE 流式：思考 + 回答逐段推给前端过程卡（阶段标题显示「AI 生成回答」）
                    full_text, _reasoning, _usage = await astream_completion(
                        cand_llm, messages,
                        on_chunk=_mk_llm_delta_cb("rag_gen", "rag_generate"),
                        temperature=getattr(cand_llm, "temperature", None) or 0.0,
                        raise_on_failure=True,
                    )
                    text = full_text.strip()
                else:
                    resp = await cand_llm.ainvoke(messages)
                    text = (resp.content if hasattr(resp, "content") else str(resp)).strip()
                if text:
                    if entry is not None:
                        pool.mark_success(entry)
                        logger.info(f"{tag} 回答生成命中模型 {cand_name}")
                    win_model = cand_name
                    llm = cand_llm
                    break
                logger.info(f"{tag} 模型 {cand_name} 回答为空，切换下一候选")
            except Exception as ex:
                if entry is not None:
                    pool.mark_failure(entry)
                logger.warning(f"{tag} 模型 {cand_name} 生成失败，冷却并切换下一候选: {ex}")
                text = ""
                continue
        llm_ms = round((time.perf_counter() - t_llm) * 1000)
        logger.info(
            f"{tag} 模型生成 回答 {len(text)} 字符，耗时 {llm_ms}ms"
            + (f"，命中模型 {win_model}" if win_model else "")
        )
    except Exception as e:
        logger.warning(f"{tag} RAG 回答生成失败: {e}")
        text = ""

    # 自检（第二段轻量调用）：有命中且已生成回答时才评估，失败降级不影响答案
    self_check = None
    if llm is not None and had_hits and text:
        _think("内容自检，核对回答与检索原文…", "rag_check")
        self_check = await _rag_self_check(effective_question, text, snippets, llm, tag)

    # 可靠性判定（硬信号）：基于 top-1 召回分，与模型回答解耦
    reliability = _rag_reliability(hits if had_hits else [])

    # 免责声明以后端判定为准：有命中片段 → 剥除模型误加的声明（弱关联也禁报「未检索到」）；
    # 无命中且模型有回答 → 强制前置声明；text 为空则走兜底文案。
    if had_hits:
        if text.startswith(_RAG_DISCLAIMER):
            text = text[len(_RAG_DISCLAIMER):].lstrip("，。;；:：\n ")
    elif text and not text.startswith(_RAG_DISCLAIMER):
        text = f"{_RAG_DISCLAIMER}。\n\n{text}".strip()

    # RAG 召回证据打包：snippets(召回片段) / sources / reliability / self_check 一起落库，
    # 重放会话时完整还原知识库问答卡（此前只存答案文本，证据刷新即丢）。
    rag_meta = {
        "snippets": snippets or [],
        "sources": sources or [],
        "reliability": reliability or {},
        "self_check": self_check or {},
    }

    # 多轮持久化：把本轮 RAG 轮次写入对话（无 conversation_id 则先建对话，镜像 pipeline Step 8）
    conv_id_out = ""
    if settings.conversation_context_enabled:
        conv_id_out = conversation_id or ""
        try:
            if conv_store is None:
                from ..conversation.store import get_conversation_store
                conv_store = get_conversation_store(tenant_id)
            if not conv_id_out:
                conv_id_out = conv_store.create(title=question[:40]).id
            conv_store.add_turn(
                conv_id_out, question, sql="", row_count=0,
                key_insight=text[:150], insight=text, executed=False,
                analysis_type="rag", rag_meta=rag_meta)
            logger.info(f"{tag} 多轮持久化 轮次已写入 conversation={conv_id_out}")
        except Exception as e:
            logger.warning(f"{tag} 多轮持久化失败（不影响回答）: {e}")

    # 查询历史：RAG 问答也写入历史面板（analysis_type="rag"、无 SQL、insight=答案）
    history_id = ""
    if text.strip():
        try:
            entry = get_history_store(tenant_id).add(
                question=question, sql="", insight=text[:_RAG_ANSWER_CAP],
                analysis_type="rag", created_by=created_by, rag_meta=rag_meta,
            )
            history_id = entry.id
            logger.info(f"{tag} 历史已记录 id={history_id}")
        except Exception as e:
            logger.warning(f"{tag} 历史记录失败（不影响回答）: {e}")

    total_ms = round((time.perf_counter() - t0) * 1000)
    logger.info(f"{tag} 完成 来源 {len(sources)} 条，片段 {len(snippets)} 条，"
                f"可靠性={reliability['level']}，耗时 {total_ms}ms"
                + ("" if text else "（无回答，走兜底文案）"))
    return {
        "sql": "",
        "executed": False,
        "explanation": (text[:_RAG_ANSWER_CAP]
                        or "抱歉，知识库中没有找到相关信息。"),
        "sources": sources,
        "snippets": snippets,
        "reliability": reliability,
        "self_check": self_check,
        "conversation_id": conv_id_out or "",
        "effective_question": effective_question,
        "retrieval_query": retrieval_query,
        "history_id": history_id,
    }


# ── 追问的「主语是谁」：只用**高精度正向证据**，判不出来就当「不是在说上一张表」 ──
#
# 🔴 2026-10-27（同日二次返工）：原判据是**反着**写的 ——「不是清单类问法 ⇒ 沿用上一张表」，
# 于是清单问法得靠一份词表穷举（有哪些／有几张／哪几张…）。用户一句
# 「我在问你，有哪几张表啊」正好掉进词缝，被当成纯追问，端出了上一张表的字段卡。
# **词表永远补不完**，所以把默认方向翻过来：
#     有正向证据（指示代词 / 只问表内细节）⇒ 沿用上一张表；**其余一律回全库清单**。
# 这样漏判的代价从「答错一整张表」降级成「多答一屏清单，用户再问一句」。
_ANAPHORA_RE = re.compile(r"这(张|个|一)?表|该表|上面(那张|这个)?表|刚才(那张|的)?表|这张")
#: 表内细节的词 —— 出现即说明问的是「某张表的列」，不是在问「库里有几张表」
_COLUMN_DETAIL_WORDS = (
    "列", "字段", "主键", "索引", "外键", "约束", "注释", "结构", "含义", "类型",
    "用途", "作用", "干吗", "干嘛", "干什么", "做什么",
)
#: 明确在问**库级 / 多张表**（「数据库结构」含「结构」、「这些表都是干嘛的」含「干嘛」，
#: 但显然都不是在问某一张表 —— 单表卡片在语义上就是错的，回清单让模型逐表说）
_DB_SCOPE_RE = re.compile(
    r"数据库|全库|整个库|哪几?张表|几张表|哪些表|多少张表|表清单|表列表"
    r"|这些表|那些表|这几张表|那几张表|每张表|各表|它们")


def _is_table_followup(question: str) -> bool:
    """这句是否在追问**上一张表**（没逐字点名表名时的唯一入口，判不出来返回 False）。

    ⛔ 不要改成「排除法」（先猜它像清单问法、剩下都算追问）：排除法要求词表穷举，
    而追问是开放的（「所有列」「主键是什么」「这张表能干吗」……），清单问法是收口的。
    """
    q = (question or "").strip()
    if not q:
        return False
    if _ANAPHORA_RE.search(q):
        return True                  # 「这张表能干吗」「这张表呢」—— 指示代词最强
    if _DB_SCOPE_RE.search(q):
        return False                 # 「数据库结构」「有哪几张表」—— 库级问题
    # 🔴 「嫌疑人的表有哪些字段」：句子里出现「表」但不是指示代词 ⇒ 用户在**点名某张表**
    # （常常是业务说法），指的很可能是**另一张**表，绝不能当作在追问上一张。
    # 这里判不出是哪张就交给模型（`_META_PROMPT` 让它按字段/用途认表），⛔ 不猜上一张。
    if "表" in q:
        return False
    return any(w in q for w in _COLUMN_DETAIL_WORDS)


def _pick_named_table(question: str, tables) -> str:
    """问句里**逐字**点到哪张表 ⇒ 返回限定名；0 张或 ≥2 张 ⇒ 空串。

    🔴 2026-10-27：单表详情此前**只靠 LLM 是否照格式输出 `## TABLE 表名`**。
    问法只要不是「介绍下 XX 表」（例如「所有列返回给我看看」「XX 的列有哪些」），
    它就会落到全表清单 —— 用户问的是一张表，拿到的却是「目前数据库有哪几张表」。
    现在把「问句里出现表名」当**决定性证据**，不再依赖模型自觉。
    """
    q = (question or "").lower()
    if not q:
        return ""
    hits: dict[str, int] = {}
    for t in tables:
        for nm in (t.name, t.qualified_name):
            nm = (nm or "").strip().lower()
            if len(nm) < 3:            # ⛔ 太短的名字（id/db）到处都能撞上，别当表名
                continue
            if nm.isascii():
                # ascii 标识符按词边界匹配：`case_info` 不该被 `case_infos` 命中
                found = bool(re.search(r"(?<![0-9a-z_])" + re.escape(nm) + r"(?![0-9a-z_])", q))
            else:
                found = nm in q
            if found:
                hits[t.qualified_name] = max(hits.get(t.qualified_name, 0), len(nm))
    return next(iter(hits)) if len(hits) == 1 else ""


def _last_named_table(tenant_id: str, conversation_id: str, tables) -> str:
    """本次对话里**最近一次点名的表**（追问「所有列返回给我看看」时要用）。

    ⚠️ 必须用 `get_turns`（含 meta 轮）：`get_query_turns` 会把**没有 SQL** 的轮次
    滤掉，而「介绍下 XX 表」恰恰是这种轮 —— 换成它 = 永远找不到那张表。
    """
    try:
        store = get_conversation_store(tenant_id)
        for turn in reversed(store.get_turns(conversation_id, limit=8)):
            found = _pick_named_table(getattr(turn, "question", "") or "", tables)
            if found:
                return found
            # 🔴 业务说法的轮次（「受害人的表」）问题里**没有裸表名**，但 `_record` 把
            # 已判定的表写进了 key_insight ⇒ 这才是那种轮次唯一的表名来源。
            m = re.match(r"表结构问答：(\S+?)（", getattr(turn, "key_insight", "") or "")
            if m and any(t.qualified_name == m.group(1) for t in tables):
                return m.group(1)
    except Exception as e:  # noqa: BLE001 取历史失败必须回落全表清单，⛔ 别让 meta 500
        logger.warning(f"meta 追问取上文表名失败（非致命）: {e}")
    return ""


def _question_with_hint(question: str, prev_table: str) -> str:
    """把「认表」的交代拼进**问题文本**，⛔ 不要去加模板占位符。

    🔴 本模板会被惰性种子化进 DB（`deps.get_aux_prompt`），之后代码里改内置默认值
    **不会**回灌已有租户 —— 新增 `{prev_hint}` 这类占位符在那些租户上恒为空（静默失效）。
    拼进问题文本则与模板版本无关。
    """
    hint = [
        "【回答要求】用户若用业务说法指某张表（如「受害人的表」「涉案银行卡那张表」），"
        "按上面的表概览判断是哪一张，并输出 `## TABLE 表名`；只有真认不出才输出表清单。"
    ]
    if prev_table:
        hint.append(
            f"本对话上一轮问的是 {prev_table}：只有这句话确实在追问**刚才那张表**时才用它；"
            "用户点名了别的表或别的业务对象，就按用户说的来。"
        )
    return f"{question}\n\n" + "\n".join(hint)


_META_PROMPT = """你是 OctoEver 的数据库结构讲解助手。下面是当前数据库的「表概览」（已理解每张表的用途与字段含义）和原始表结构摘要。

【数据库表概览】
{profile}

【原始表结构摘要】
{schema}

用户问题：{question}

只输出结果，不要额外解释，不要使用代码块围栏：
- 问「有哪些表 / 数据库结构 / 当前数据库情况」→ 每行输出 `表名|一句话说明`（10字以内），优先使用表概览中的用途。
- **问题里出现了具体表名**（「介绍下XX表 / XX表的结构、字段、用途 / XX 有哪些列 / 列出 XX 的全部字段」）→ 先写一句该表用途的中文介绍（20~30字，结合表概览与该表字段），再单独一行输出 `## TABLE 表名`，表名必须与上面列出的完全一致。
- **用户用业务说法指某张表**（如「嫌疑人的表」「涉案银行卡那张表」）→ 按上面的用途与字段判断是哪一张，同样用 `## TABLE` 输出；只有真的认不出才输出清单。
⚠️ 只要问题点名了某张表，就**必须**用 `## TABLE` 那一条，哪怕它同时还说了「所有列 / 全部字段 / 所有数据」；只有完全没点名表时才用清单那一条。
若表概览为空，则以原始表结构摘要为准作答。"""


async def _build_meta_result(question: str, tenant_id: str, datasource_id: str | None = None, db_name: str | None = None,
                             db_names: list[str] | None = None, role: str = "",
                             conversation_id: str = "") -> dict:
    """元数据问题：实时内省数据库表结构，不调 SQL 生成。

    - 泛指"有哪些表" → 全表清单（表名/列数/说明）；
    - 指向具体表（"介绍下XX表" / "XX 的所有列"）→ 该表结构卡片（用途 + 全部字段/类型/说明）；
    - **问句里逐字点了表名 ⇒ 一定走单表卡片**（`_pick_named_table`，不依赖 LLM 输出格式）；
    - 没点名的追问（"所有列返回给我看看"）⇒ 沿用本次对话里最近一次点名的表。
    表详情来自 live introspection（information_schema），无需额外维护表详情数据。
    多库时表名用 `db.table` 限定名。
    """
    _db_name, _db_names = resolve_db_scope(db_name, db_names)
    if _db_names:
        connector = get_connector(tenant_id, datasource_id, None, _db_names)
        tables = connector.get_multi_db_tables_info(_db_names)
    else:
        connector = get_connector(tenant_id, datasource_id, _db_name)
        tables = connector.get_all_tables_info()

    # 🔴 列级权限（批 1-6）：元数据回答也在吐字段名 ⇒ 与 /schema 同一刀。
    # 整表不可见时连表名都不出现（否则「看不到的列」会被间接描述出来）。
    tables = _acl_tables(tables, tenant_id, role, datasource_id or "")

    # 定表三级证据，从硬到软：
    # ① 问句里**逐字点名**表名（`_pick_named_table`，决定性）；
    # ② 业务说法对得上**库里的注释**（`resolve_table_by_comment`，确定性但要求"领先够多"）；
    # ③ 都认不出 ⇒ 把"上一张表"当线索交给模型（模型不可用时才退回沿用）。
    # 🔴 2026-10-27（报障：「我想看下受害人里面主要有什么字段」答成了**嫌疑人**的表）：
    # 以前这里只有 ① 和"带字段类词就沿用上一张表"，于是**用户明明点了另一张表也被顶掉**。
    named_table = _pick_named_table(question, tables)
    table_basis = "问句里的表名" if named_table else ""
    if not named_table:
        named_table, table_basis = resolve_table_by_comment(question, tables)
        if named_table:
            logger.info(f"meta 按注释认表: {named_table} —— {table_basis}")
    prev_table = ""
    if not named_table and conversation_id and _is_table_followup(question):
        prev_table = _last_named_table(tenant_id, conversation_id, tables)

    # 多库：按库分组计数（保持选中库顺序），供 schema 摘要与 explanation 使用
    by_db: dict[str, list] = {}
    if _db_names:
        for _t in tables:
            by_db.setdefault(_t.db_name or "", []).append(_t)

    def _cols_line(t: TableInfo, max_cols: int) -> str:
        cols = ", ".join(
            f"{c['name']}({c['type']})"
            + (f" — {c['comment']}" if c.get("comment") else "")
            for c in t.columns[:max_cols]
        )
        # 外键关系（表间关联）：MySQL 驱动 referred_table 为同库裸名，
        # 多库模式下补当前库前缀，方便 LLM 回答「表之间有什么关系」。
        if t.foreign_keys:
            links = []
            for fk in t.foreign_keys:
                ref = f"{fk['referred_table']}.{fk['referred_column']}"
                if t.db_name and "." not in ref:
                    ref = f"{t.db_name}.{ref}"
                links.append(f"{fk['column']} → {ref}")
            cols += f" 【外键】{', '.join(links)}"
        return cols

    def _schema_summary(max_cols: int = 100) -> str:
        lines = []
        if _db_names:
            # 多库：按库分组 + 显式 database 标注，让 LLM 清楚每张表归属哪个库、库间关系
            for db in _db_names:
                grp = by_db.get(db)
                if not grp:
                    continue
                lines.append(f"### 数据库 {db}（{len(grp)} 张表）")
                for t in grp:
                    head = f"{t.qualified_name}" + (f" — {t.comment}" if getattr(t, "comment", "") else "")
                    lines.append(f"- {head}: {_cols_line(t, max_cols)}")
        else:
            # 单库保持原格式（仅追加外键信息，不改表名/结构）
            for t in tables:
                head = f"{t.qualified_name}" + (f" — {t.comment}" if getattr(t, "comment", "") else "")
                lines.append(f"{head}: {_cols_line(t, max_cols)}")
        return "\n".join(lines)

    # 全库表概览（指纹缓存，失败不致命）：让 LLM 不用每次从原始列堆重新推导表用途
    # 多库时跳过（db_profile 为 tenant 级单库指纹，对跨库无意义）
    profile = ""
    if settings.db_profile_enabled and not _db_names:
        try:
            # 🔴 必须带数据源：概览按数据源缓存，传空会拿到**默认库**的表概览（表结构摘要是对的，两半打架）
            profile = await get_db_profile(tenant_id, datasource_id=datasource_id or "")
        except Exception as e:
            logger.warning(f"表概览获取失败，meta 退化为纯结构摘要: {e}")

    table_descriptions: dict[str, str] = {}
    single_table: str | None = None
    single_intro: str = ""
    try:
        from ..interpreter import _get_light_llm
        from langchain_core.messages import HumanMessage
        llm = _get_light_llm("meta")
        prompt = get_aux_prompt(tenant_id, "meta_default", _META_PROMPT).format(
            profile=profile, schema=_schema_summary(),
            question=_question_with_hint(question, prev_table))
        resp = await llm.ainvoke([HumanMessage(content=prompt)])
        text = (resp.content if hasattr(resp, "content") else str(resp)).strip()
        # 具体表模式：`## TABLE <name>` 之前的文本 = 用途介绍
        m = re.search(r"^##\s*TABLE\s+(\S+)\s*$", text, re.M)
        if m and any(t.qualified_name == m.group(1) for t in tables):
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

    # 🔴 问句里点过名 ⇒ **以问句为准**：模型没吐 `## TABLE`、甚至吐成了全表清单，
    # 都不影响结果（这正是「问一张表却回一屏表清单」的修法）。
    if named_table:
        if named_table != single_table:
            single_intro = ""          # 原介绍是给另一张表写的 ⇒ ⛔ 别串台
        single_table = named_table
        single_intro = single_intro or table_descriptions.get(named_table, "")
    elif prev_table and not single_table and not table_descriptions:
        # 降级路径：模型不可用 / 输出格式不符 ⇒ 才退回沿用上一轮那张表。
        # ⛔ 模型给出清单时要照清单：那是模型自己判的「这句问的是整库」。
        single_table, single_intro = prev_table, ""

    def _record(result: dict, ref_table: str = "") -> dict:
        """把这一轮 meta 落进对话，并带回 `conversation_id`（落库失败**不致命**）。

        🔴 2026-10-27：meta 轮此前**什么都不写**，于是 `_last_named_table` 只看得到查询轮 ——
        「介绍下 case_info 表」→「所有列返回给我看看」这种**纯 meta 追问**永远拿不到上文表名，
        仍退回整库清单（用户当场报的「我刚问的是一张表的元数据，却回我有哪几张表」）。
        ⚠️ 顺带：只聊过表结构的会话以前**连会话都不会建**，对话列表里看不到。

        🔴 `sql` 必须存**空串**，⛔ 别把卡片里那句 `-- 表结构介绍：X` 存进去：
        `get_query_turns` 是按「有没有 SQL」筛上下文轮的，`build_context_prompt` 与
        编辑模式取 `last_sql` 都读它 —— 存了伪 SQL，下一句「把刚才的查询改一下」就会
        拿到一行注释当上一条 SQL。
        """
        nonlocal conversation_id
        try:
            conv_store = get_conversation_store(tenant_id)
            if not conversation_id:
                conversation_id = conv_store.create(title=question[:40]).id
            conv_store.add_turn(
                conversation_id, question, "",
                row_count=result.get("row_count", 0),
                columns=result.get("columns") or [],
                # 与查询轮不同，这里存**全部**行：单表卡片的正文就是这些行，
                # 只存 3 行会让「恢复会话」后的字段卡缺一半（查询轮的 3 行预览是给上下文省 token 的）。
                rows=result.get("rows") or [],
                executed=True,
                analysis_type="meta",
                # 🔴 `insight` / `key_insight` 分工（不是重复）：
                # `insight` 是**给人看**的正文（卡片照抄）；`key_insight` 是给**下一轮
                # 上下文改写**看的一行摘要，必须带表名 —— 否则「介绍下 case_info 表」→
                # 「看下这张表前五行数据」在 SQL 路径里认不出「这张表」是谁
                # （explanation 常常是模型写的一段介绍，里面没有表名）。
                insight=result.get("explanation", ""),
                key_insight=(f"表结构问答：{ref_table}（{len(result.get('rows') or [])} 个字段）"
                             if ref_table else (result.get("explanation") or "")[:200]),
            )
            result["conversation_id"] = conversation_id
        except Exception as e:  # noqa: BLE001 落库失败不许连累回答
            logger.warning(f"meta 对话记录失败（非致命）: {e}")
        return result

    # —— 单表详情卡片 ——
    if single_table:
        t = next(x for x in tables if x.qualified_name == single_table)
        rows = [[c["name"], c["type"], c.get("comment") or ""] for c in t.columns]
        return _record({
            "question": question,
            "sql": f"-- 表结构介绍：{t.qualified_name}",
            "explanation": single_intro or f"「{t.qualified_name}」表结构（{len(t.columns)} 个字段）：",
            "columns": ["字段名", "类型", "说明"],
            "rows": rows, "row_count": len(rows),
            "executed": True, "from_cache": False,
        }, ref_table=t.qualified_name)

    # —— 全表清单 ——
    rows: list[list] = []
    for t in tables:
        desc = table_descriptions.get(t.qualified_name, "")
        if not desc:
            desc = ", ".join(c["name"] for c in t.columns[:4])
            if len(t.columns) > 4:
                desc += f" (+{len(t.columns) - 4})"
            if t.foreign_keys:
                fk_names = ", ".join(fk["referred_table"] for fk in t.foreign_keys)
                desc += f"（关联: {fk_names}）"
        rows.append([t.qualified_name, len(t.columns), desc])
    if _db_names:
        counts = {db: len(by_db.get(db, [])) for db in _db_names}
        db_desc = "、".join(f"{db} {n} 张" for db, n in counts.items() if n)
        explanation = f"共 {len(_db_names)} 个数据库、{len(tables)} 张表（{db_desc}）"
    else:
        # 单库保持原措辞（既有测试精确断言该字符串）
        explanation = f"数据库共有 {len(tables)} 张表"
    return _record({
        "question": question,
        "sql": "-- 系统内省（元数据总结，~100 token）",
        "explanation": explanation,
        "columns": ["表名", "列数", "说明"], "rows": rows, "row_count": len(rows),
        "executed": True, "from_cache": False,
    })


@router.post("/query", response_model=SQLResult, dependencies=_GATE)
async def natural_language_query(req: NLQueryRequest, request: Request):
    """核心接口：自然语言 → SQL → (可选执行)。"""
    request_id = uuid.uuid4().hex[:8]
    # B6：请求级 trace 贯通 RAG/闲聊/meta/NL2SQL 全部日志（LOG_FORMAT=json 时自动带 trace_id 字段）
    with trace_context(f"q-{request_id}"):
        username = request.scope.get("username", "")
        logger.info(f"[{request_id}] 收到查询: {req.question[:100]}...")
        t0 = time.perf_counter()
        try:
            # RAG 问答：直接基于知识库回答，跳过意图分类与 SQL 管线（模式为权威）
            if req.qa_mode == "rag":
                return SQLResult(**await _build_rag_answer(req.question, get_tenant(request), req.kb_id,
                                                          folder_id=req.folder_id, request_id=request_id,
                                                          conversation_id=req.conversation_id,
                                                          created_by=username))
            # 意图分类：闲聊/元数据直接短路，不触发 SQL 流水线
            intent = await _classify_intent(req.question)
            if intent == "chat":
                chat_result = await _build_chat_result(req.question, get_tenant(request))
                if chat_result:
                    return SQLResult(**chat_result)
            # 元数据问题：直接返回内省结果，不调 SQL 生成
            if intent == "meta":
                return SQLResult(**await _build_meta_result(req.question, get_tenant(request), req.datasource_id, req.db_name, req.db_names, role=request.scope.get("role", ""), conversation_id=req.conversation_id or ""))

            data = await run_pipeline(req, request_id, username=username, tenant_id=get_tenant(request),
                                      role=request.scope.get("role", "viewer"),
                                      intent_hint=intent, datasource_id=req.datasource_id, db_name=req.db_name,
                                      db_names=req.db_names)
            logger.info(f"[{request_id}] 请求完成，总耗时 {time.perf_counter()-t0:.3f}s")
            return SQLResult(**data)
        except HTTPException:
            # 显式 HTTP 错误（如 run_pipeline 的能力闸门 403）照原样透传。
            # 🔴 必须排在 except Exception 之前：HTTPException 是 Exception 子类，
            # 少这一条则「模块未开通」在用户侧表现为 500「查询处理失败」。
            raise
        except Exception as e:
            logger.exception(f"[{request_id}] 查询失败")
            raise HTTPException(status_code=500, detail="查询处理失败，请检查服务日志或稍后重试")


@router.post("/query/stream", dependencies=_GATE)
async def natural_language_query_stream(req: NLQueryRequest, request: Request):
    """SSE 流式查询：每个阶段实时推送进度事件。

    事件格式：`data: {"stage":"...", ...}\n\n`
    阶段：schema → fewshot → cache → llm → validation → execution → done
    """
    async def event_stream() -> AsyncGenerator[str, None]:
        request_id = uuid.uuid4().hex[:8]
        # B6：header 日志带 trace；真正载体在下方 create_task 处（背景任务创建时拷贝本 context）
        with trace_context(f"q-{request_id}"):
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
                # RAG 问答：直接短路，跳过意图分类与 SQL 管线
                if req.qa_mode == "rag":
                    await queue.put({"stage": "rag"})
                    rag_result = await _build_rag_answer(req.question, get_tenant(request), req.kb_id,
                                                         folder_id=req.folder_id, request_id=request_id,
                                                         conversation_id=req.conversation_id,
                                                         created_by=username,
                                                         on_event=_collect)
                    rag_result["total_elapsed_ms"] = round((time.perf_counter() - t0) * 1000)
                    await queue.put({"stage": "done", **rag_result})
                    return
                intent = await _classify_intent(req.question)
                # 闲聊 / 元数据短路：不触发 SQL 流水线（与 /query 端点一致）
                if intent == "chat":
                    chat_result = await _build_chat_result(req.question, get_tenant(request))
                    if chat_result:
                        chat_result["total_elapsed_ms"] = round((time.perf_counter()-t0)*1000)
                        await queue.put({"stage": "done", **chat_result})
                        return
                if intent == "meta":
                    meta_result = await _build_meta_result(req.question, get_tenant(request), req.datasource_id, req.db_name, req.db_names, role=request.scope.get("role", ""), conversation_id=req.conversation_id or "")
                    await queue.put({
                        "stage": "done", **meta_result,
                        "total_elapsed_ms": round((time.perf_counter()-t0)*1000),
                    })
                    return
                data = await run_pipeline(req, request_id, on_event=_collect, username=username,
                                         tenant_id=get_tenant(request), role=request.scope.get("role", "viewer"),
                                         intent_hint=intent,
                                         datasource_id=req.datasource_id, db_name=req.db_name,
                                         db_names=req.db_names)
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
                    'as_of_note': data.get('as_of_note', ''),
                    # 行级权限：`sql` 已是注入后真正执行的那一份，这两个字段说明它被改过
                    'rls_applied': data.get('rls_applied', False),
                    'rls_rules': data.get('rls_rules', []),
                })
            except HTTPException as e:
                # 响应头此时早已发出 ⇒ 改不了状态码，只能作为流内错误事件送达。
                # code 供前端区分「模块未开通」与真正的运行失败。
                logger.info(f"[{request_id}] SSE 查询被拒: {e.detail}")
                await queue.put({
                    'stage': 'error', 'error': e.detail,
                    # 503 = 链路熔断短路（O-15）；其余 HTTPException 仍是能力闸门。
                    'code': 'breaker_open' if e.status_code == 503 else 'module_disabled',
                })
            except Exception as e:
                logger.exception(f"[{request_id}] SSE 查询失败")
                await queue.put({
                    'stage': 'error',
                    'error': '查询处理失败，请检查服务日志',
                })

        # B6：create_task 在本 context 内 → 背景任务继承 trace_id，pipeline 各模块日志 JSON 下全带
        with trace_context(f"q-{request_id}"):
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


def _csv_cell_safe(value) -> str:
    """Excel 公式注入防护：单元格以 =+-@ 或制表/回车开头时加单引号前缀。

    查询结果字段可能以 "=cmd()" 等开头，直接导出 CSV 后 Excel 打开会执行公式。
    """
    s = "" if value is None else str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


# ⚠️ 段边界匹配：这里只拦 /api/v1/export，**不会**命中平台的 /api/v1/export-report
# （那是 routes_crud_insight.py 的报告导出）。见 cost/store.matches_module。
@router.post("/export", dependencies=_GATE)
async def export_data(request: Request, req: ExportRequest):
    """导出查询结果为 XLSX 或 CSV 文件。"""
    logger.info(f"数据导出: format={req.format} rows={len(req.rows)}")
    if req.format == "csv":
        # CSV with BOM for Excel compatibility
        bom = "﻿"
        lines = [bom + ",".join(req.columns)]
        for row in req.rows:
            lines.append(",".join(f'"{str(_csv_cell_safe(v)).replace(chr(34), chr(34)+chr(34))}"' for v in row))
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


@router.post("/format-sql", dependencies=_GATE)
async def format_sql(request: Request, req: FormatSQLRequest):
    """格式化 SQL（用于前端 SQL 编辑器美化）。"""
    from ..validator.sql_validator import SQLValidator
    v = SQLValidator()
    formatted = v.format(req.sql, pretty=True)
    return {"original": req.sql, "formatted": formatted}


def _clean_execute_rows(result) -> list[list[Any]]:
    """把执行结果的行值清洗成可 JSON 序列化（bytes→utf-8、datetime/date→iso、Decimal→float）。

    /execute 与 /execute-curated 共用：SQLite/MySQL 驱动返回的原始值
    （bytes、datetime、Decimal 等）在响应序列化时会报错，这里统一清洗。
    """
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
    return clean_rows


@router.post("/execute", response_model=SQLResult, dependencies=_GATE)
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

    # ---- 行级权限：与 `run_pipeline` 同一条接缝（执行前注入，拒绝在留痕之前）----
    from ..utils.rls_policy import apply_rls
    _rls = apply_rls(sql=req.sql, tenant_id=get_tenant(request), username=username,
                     role=role, datasource_id=req.datasource_id or "",
                     db_name=req.db_name or "",
                     audit_ip=request.client.host if request.client else "")
    if _rls.blocked:
        raise HTTPException(status_code=403, detail=_rls.blocked)
    exec_sql = _rls.sql if _rls.applied else req.sql

    executor = get_executor(get_tenant(request), req.datasource_id, req.db_name, req.db_names)
    result = await executor.execute_async(exec_sql)

    clean_rows = _clean_execute_rows(result)

    # 🔴 列级权限出口（批 1-6）：直接执行也裁可见列（值层面的授权，不是改写用户 SQL）。
    from ..utils.column_acl import hidden_columns_any_table as _hidden_any_exec
    from ..utils.column_acl import trim_columns as _trim_cols_exec
    from ..utils.column_acl import trim_rows as _trim_rows_exec
    _out_cols = result.columns if result.success else []
    _out_rows = clean_rows
    _hidden_exec = _hidden_any_exec(get_tenant(request), role=role,
                                    datasource_id=req.datasource_id or "", db_name=req.db_name or "")
    if _hidden_exec and result.success:
        _out_cols, _keep_exec = _trim_cols_exec(_out_cols, _hidden_exec)
        _out_rows = _trim_rows_exec(_out_rows, _keep_exec)

    from ..utils.audit_log import audit
    detail = f"直接执行 SQL: {req.sql[:120]}"
    if _rls.applied:
        detail += f"｜行级权限规则 {_rls.rule_ids}"
    if req.board_name:
        detail += f"（看板: {req.board_name}）"
    audit(username, "SQL执行", detail, request.client.host if request.client else "")
    return SQLResult(
        sql=exec_sql,
        rls_applied=bool(_rls.applied),
        rls_rules=_rls.rule_details,
        executed=True,
        columns=_out_cols,
        rows=_out_rows,
        row_count=result.row_count if result.success else 0,
        truncated=result.truncated if result.success else False,
        execution_error=result.error if not result.success else None,
    )


@router.post("/execute-curated", response_model=SQLResult, dependencies=_GATE)
async def execute_curated(req: ExecuteCuratedRequest, request: Request):
    """点选即查：按已发布策展来源执行 SQL（viewer 可调）。

    业务侧（viewer）点问题库已发布问题 / 可见看板卡片时，前端**不传任意 SQL**，
    只传来源 id；SQL 由服务端从「已发布收藏 / board_can_see 通过的看板卡片」
    解析后走与 /execute 相同的只读执行链路。比放开 /execute 多一层来源校验，
    viewer 拿不到任意直查能力；/execute 仍保持 analyst+。
    """
    from ..utils.permissions import require_permission
    username = require_permission(request, "query")  # viewer+
    role = request.scope.get("role", "")
    tenant = get_tenant(request)
    source_label = ""
    question = ""

    if req.source_type == "favorite":
        if not req.favorite_id:
            raise HTTPException(status_code=400, detail="source_type=favorite 须提供 favorite_id")
        from ..utils.favorites_store import get_favorites_store
        fav = get_favorites_store(tenant).get(req.favorite_id)
        if not fav or not fav.published:
            raise HTTPException(status_code=404, detail="问题库收藏不存在或未发布")
        sql = fav.sql
        question = fav.question or fav.name or ""
        source_label = f"问题库收藏 id={req.favorite_id}"
    elif req.source_type == "card":
        if not req.board_id or not req.card_id:
            raise HTTPException(status_code=400, detail="source_type=card 须提供 board_id 与 card_id")
        from ..utils.board_store import board_can_see, get_board_store
        board = get_board_store(tenant).get_board(req.board_id)
        if not board:
            raise HTTPException(status_code=404, detail="看板不存在")
        if not board_can_see(board, username, role):
            raise HTTPException(status_code=403, detail="无权查看该看板")
        card = next((c for c in board.cards if str(c.id) == str(req.card_id)), None)
        if not card:
            raise HTTPException(status_code=404, detail="看板卡片不存在")
        sql = card.sql
        question = card.question or ""
        source_label = f"看板卡片 id={req.card_id}（board={req.board_id}）"
    else:
        raise HTTPException(status_code=400, detail="source_type 须为 favorite 或 card")

    if not sql or not sql.strip():
        raise HTTPException(status_code=400, detail="该来源无可用 SQL")

    logger.info(f"点选即查: user={username} source={source_label} sql={sql[:200]}")
    validator = get_validator()
    validation = validator.validate_syntax(sql)
    if not validation.is_valid:
        return SQLResult(question=question, sql=sql, validation_errors=validation.errors)

    # ---- 行级权限 ----
    # ⚠️ 本端点**没有数据源上下文**（`get_executor(tenant)` 跑的是空间默认库），
    # 所以只有 `datasource="*"` 的规则会参与匹配；`apply_rls` 对「有规则因缺数据源
    # 被跳过」会记一次 warning —— ⛔ 不能静默跳过，那是最容易漏的越权面。
    from ..utils.rls_policy import apply_rls
    _rls = apply_rls(sql=sql, tenant_id=tenant, username=username, role=role,
                     datasource_id="", db_name="",
                     audit_ip=request.client.host if request.client else "")
    if _rls.blocked:
        raise HTTPException(status_code=403, detail=_rls.blocked)
    exec_sql = _rls.sql if _rls.applied else sql

    executor = get_executor(tenant)
    result = await executor.execute_async(exec_sql)
    clean_rows = _clean_execute_rows(result)

    # 🔴 列级权限出口：本端点没有数据源上下文 ⇒ 只有 `datasource="*"` 的规则参与（同 RLS 口径）
    from ..utils.column_acl import hidden_columns_any_table as _hidden_any_cur
    from ..utils.column_acl import trim_columns as _trim_cols_cur
    from ..utils.column_acl import trim_rows as _trim_rows_cur
    _out_cols = result.columns if result.success else []
    _out_rows = clean_rows
    _hidden_cur = _hidden_any_cur(tenant, role=role, datasource_id="", db_name="")
    if _hidden_cur and result.success:
        _out_cols, _keep_cur = _trim_cols_cur(_out_cols, _hidden_cur)
        _out_rows = _trim_rows_cur(_out_rows, _keep_cur)

    from ..utils.audit_log import audit
    _detail = f"点选即查: {source_label}（{question[:50]}）"
    if _rls.applied:
        _detail += f"｜行级权限规则 {_rls.rule_ids}"
    audit(username, "SQL执行", _detail,
          request.client.host if request.client else "")
    return SQLResult(
        question=question,
        sql=exec_sql,
        rls_applied=bool(_rls.applied),
        rls_rules=_rls.rule_details,
        executed=True,
        columns=_out_cols,
        rows=_out_rows,
        row_count=result.row_count if result.success else 0,
        truncated=result.truncated if result.success else False,
        execution_error=result.error if not result.success else None,
    )


@router.post("/polish-text", dependencies=_GATE)
async def polish_text(request: Request, req: dict):
    """用轻量 LLM 润色文本（静默，不记录历史）。"""
    text = req.get("text", "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="文本不能为空")
    from ..interpreter import _get_light_llm
    from langchain_core.messages import SystemMessage, HumanMessage
    llm = _get_light_llm("explain")
    messages = [
        SystemMessage(content="你是文本润色助手。优化输入文本为更专业、更清晰的业务语言。直接输出优化后的文本，不要解释，不要加引号。"),
        HumanMessage(content=text),
    ]
    response = await llm.ainvoke(messages)
    return {"original": text, "polished": (response.content or "").strip()}


@router.post("/generate-report", dependencies=_GATE)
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
    from ..interpreter import _get_light_llm
    from langchain_core.messages import SystemMessage, HumanMessage
    llm = _get_light_llm("explain")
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

@router.post("/analyze", dependencies=_GATE)
async def analyze_data(req: dict, request: Request):
    """直接调 LLM 分析数据，不触发 SQL 管线。"""
    from ..interpreter import _get_light_llm
    from langchain_core.messages import HumanMessage
    prompt = req.get("prompt", "")
    if not prompt:
        raise HTTPException(status_code=400, detail="Missing prompt")
    try:
        llm = _get_light_llm("analyze")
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
        # 不把底层异常细节回给客户端（防配置/内部信息泄漏），完整信息留在服务端日志
        raise HTTPException(status_code=500, detail="分析失败，请稍后重试或检查服务配置")


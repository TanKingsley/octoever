"""
FastAPI 路由定义 —— 对外暴露 REST API。
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import re
import threading
import time
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, AsyncGenerator

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse, Response
import openpyxl

from ..cache import CacheResult, SemanticCache
from ..config import settings
from ..db.connector import DatabaseConnector
from ..db.executor import SQLExecutor
from ..fewshot.retriever import FewShotRetriever
from ..fewshot.store import FewShotExample, FewShotStore
from ..history.store import QueryHistoryStore
from ..annotation import AnnotationStore
from ..auth import create_token, UserStore
from ..conversation.store import ConversationStore
from ..prompt.store import PromptTemplateStore
from ..stats.aggregator import StatsAggregator
from ..schema.retriever import SchemaRetriever
from ..validator.sql_validator import SQLValidator
from ..llm.base import GenerationResult
from ..llm.langchain_agent import LangChainSQLAgent
from .schemas import (
    AnnotationCreate, AnnotationListOut, AnnotationOut, AnnotationUpdate,
    AuthLoginRequest, ChangePasswordRequest,
    ConversationDetailOut, ConversationOut, ConversationTurnOut,
    ConversationUpdateRequest,
    DashboardOut, ExportRequest, FormatSQLRequest,
    HealthResponse, HistoryEntryOut, HistoryListOut, HistoryStatsOut,
    InsightTemplateCreate, InsightTemplateUpdate,
    NLQueryRequest, ExecuteSQLRequest,
    PaginationParams,
    ProfileUpdateRequest, TOTPVerifyRequest, TOTPDisableRequest,
    PromptTemplateCreate, PromptTemplateOut, PromptTemplateUpdate, PromptVariablesOut,
    SemanticTermCreate, SemanticTermUpdate,
    SemanticMetricCreate, SemanticMetricUpdate,
    SemanticRelationCreate, SemanticRelationUpdate,
    SQLResult, SchemaInfo,
    TrainBatchRequest, TrainExampleRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["octoever"])

# ---- 辅助 ----
def _get_tenant(request: Request) -> str:
    """从请求上下文提取 tenant_id。"""
    return request.scope.get("tenant_id", "default")


def _fix_llm_json(text: str) -> str:
    """修复 LLM JSON 中 body 内未转义 ASCII 双引号：内部 \" 替换为中文引号。"""
    import re as _re3
    result = []
    i = 0
    body_prefix = '"body": "'
    while i < len(text):
        m = _re3.search(r'"body"\s*:\s*"', text[i:])
        if not m:
            result.append(text[i:])
            break
        result.append(text[i:i + m.end()])
        i += m.end()
        # 扫描 body 值：遇到 " 时，看后面是否紧跟 JSON 结构符
        while i < len(text):
            ch = text[i]
            if ch == '\\' and i + 1 < len(text):
                result.append(text[i:i+2]); i += 2; continue
            if ch == '"':
                after = text[i+1:].lstrip()
                if after[:1] in ('', ',', '}', ']', '\n') or after.startswith('"title"'):
                    break  # 真正的 JSON 结束引号
                result.append('“')  # 内部 " → "
                i += 1; continue
            result.append(ch); i += 1
        if i < len(text):
            result.append(text[i]); i += 1  # 结束引号
    return ''.join(result)


def _insight_to_text(insight: str) -> str:
    """将洞察内容（JSON cards 或 markdown）转为纯文本 markdown。"""
    if not insight:
        return ""
    text = insight.strip()

    # 去掉 ```json ... ``` 包裹
    match = re.match(r'```(?:json)?\s*([\s\S]*?)```', text)
    if match:
        text = match.group(1).strip()

    # JSON cards → markdown
    if text.startswith('{'):
        # 先尝试标准 JSON 解析
        parts = None
        try:
            data = json.loads(text)
            cards = data.get('cards') if isinstance(data, dict) else None
            if isinstance(cards, list) and cards:
                parts = []
                for c in cards:
                    parts.append(f"## {(c.get('title') or '').strip()}\n\n{(c.get('body') or '').strip()}")
        except (json.JSONDecodeError, TypeError):
            pass
        # JSON 解析失败 → 修复 LLM 常见错误（body 内未转义引号）后重试
        if parts is None:
            try:
                fixed = _fix_llm_json(text)
                data = json.loads(fixed)
                cards = data.get('cards') if isinstance(data, dict) else None
                if isinstance(cards, list) and cards:
                    parts = []
                    for c in cards:
                        parts.append(f"## {(c.get('title') or '').strip()}\n\n{(c.get('body') or '').strip()}")
            except (json.JSONDecodeError, TypeError):
                pass
        if parts:
            return "\n\n".join(parts)

    # 已是 markdown / 纯文本
    return insight.strip()


# ---- Auth 端点 (无需鉴权) ----
_user_store: UserStore | None = None
_lock_user = threading.Lock()

def _get_user_store() -> UserStore:
    global _user_store
    if _user_store is None:
        with _lock_user:
            if _user_store is None:
                _user_store = UserStore()
    return _user_store

@router.post("/auth/login")
async def auth_login(req: AuthLoginRequest, request: Request):
    """登录 → 返回 JWT Token。"""
    ok, user = _get_user_store().authenticate(req.username, req.password)
    if not ok:
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    _get_user_store().record_login(user.username)
    token = create_token(user.username, user.tenant_id, user.role, token_version=user.token_version)
    from ..utils.audit_log import audit; audit(user.username, "登录", f"用户 {user.username} 登录", request.client.host if request.client else "")
    return {"token": token, "tenant_id": user.tenant_id, "username": user.username, "role": user.role, "nickname": user.nickname or user.username}



@router.put("/auth/password")
async def change_password(req: ChangePasswordRequest, request: Request):
    """修改当前用户密码 → 递增 token_version 使所有旧 token 失效。"""
    username = request.scope.get("username", "")
    from ..auth.user_store import validate_password_strength
    err = validate_password_strength(req.new_password)
    if err:
        raise HTTPException(status_code=400, detail=err)
    store = _get_user_store()
    ok, new_token = store.change_password(username, req.old_password, req.new_password)
    if not ok:
        raise HTTPException(status_code=403, detail="旧密码错误")
    from ..utils.audit_log import audit; audit(username, "密码修改", f"用户 {username} 修改密码", request.client.host if request.client else "")
    return {"status": "ok", "message": "密码已更新，其它设备已登出", "token": new_token}


@router.get("/auth/profile")
async def get_profile(request: Request):
    """获取当前用户的账户信息。"""
    username = request.scope.get("username", "")
    user = _get_user_store().get(username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    return {
        "username": user.username,
        "nickname": user.nickname or user.username,
        "email": user.email,
        "avatar": user.avatar,
        "tenant_id": user.tenant_id,
        "role": user.role,
        "created_at": user.created_at,
        "last_login_at": user.last_login_at,
        "totp_enabled": user.totp_enabled,
    }


@router.put("/auth/profile")
async def update_profile(req: ProfileUpdateRequest, request: Request):
    """更新当前用户的昵称/头像/邮箱。"""
    username = request.scope.get("username", "")
    user = _get_user_store().get(username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    ok = _get_user_store().update_profile(
        username,
        nickname=req.nickname,
        email=req.email,
        avatar=req.avatar,
    )
    if not ok:
        raise HTTPException(status_code=409, detail="邮箱已被其他用户占用")
    return {"status": "ok", "message": "资料已更新"}


@router.get("/auth/sessions")
async def list_sessions(request: Request):
    """返回当前会话列表（基于 JWT 签发时间模拟）。"""
    username = request.scope.get("username", "")
    auth = request.headers.get("Authorization", "")
    token = auth.replace("Bearer ", "")
    try:
        import jwt as _jwt
        from ..config import settings as _settings
        payload = _jwt.decode(token, _settings.jwt_secret, algorithms=["HS256"])
        iat = payload.get("iat", 0)
        ip = request.client.host if request.client else ""
        import time as _time
        return [{
            "id": f"session_{iat}",
            "device": "当前会话",
            "ip": ip,
            "created_at": _time.strftime("%Y-%m-%d %H:%M:%SZ", _time.gmtime(iat)),
            "current": True,
        }]
    except Exception:
        return []


@router.delete("/auth/sessions")
async def revoke_all_sessions(request: Request):
    """全端登出：递增 token_version 使所有旧 token 失效。"""
    username = request.scope.get("username", "")
    user = _get_user_store().get(username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    user.token_version += 1
    _get_user_store()._save()
    from ..utils.audit_log import audit; audit(username, "会话注销", f"用户 {username} 全端登出", request.client.host if request.client else "")
    return {"status": "ok", "message": "所有设备已登出"}


@router.post("/auth/totp/setup")
async def setup_totp(request: Request):
    """生成 TOTP 密钥和 provisioning URI（需再次验证并启用）。"""
    username = request.scope.get("username", "")
    user = _get_user_store().get(username)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    import pyotp as _pyotp
    secret = _pyotp.random_base32()
    user.totp_secret = secret
    _get_user_store()._save()
    uri = _pyotp.totp.TOTP(secret).provisioning_uri(name=username, issuer_name="OctoEver")
    return {"secret": secret, "uri": uri, "qr_hint": f"otpauth://... (使用 pyotp 客户端扫描)"}


@router.post("/auth/totp/verify")
async def verify_totp(req: TOTPVerifyRequest, request: Request):
    """验证 TOTP 码并启用二次验证。"""
    username = request.scope.get("username", "")
    user = _get_user_store().get(username)
    if not user or not user.totp_secret:
        raise HTTPException(status_code=400, detail="请先设置 TOTP")
    import pyotp as _pyotp
    totp = _pyotp.TOTP(user.totp_secret)
    if not totp.verify(req.code):
        raise HTTPException(status_code=400, detail="验证码错误")
    user.totp_enabled = True
    _get_user_store()._save()
    return {"status": "ok", "message": "二次验证已启用"}


@router.delete("/auth/totp")
async def disable_totp(req: TOTPDisableRequest, request: Request):
    """关闭二次验证（需验证密码 + TOTP）。"""
    username = request.scope.get("username", "")
    ok, user = _get_user_store().authenticate(username, req.password)
    if not ok:
        raise HTTPException(status_code=403, detail="密码错误")
    import pyotp as _pyotp
    totp = _pyotp.TOTP(user.totp_secret)
    if not totp.verify(req.code):
        raise HTTPException(status_code=400, detail="验证码错误")
    user.totp_enabled = False
    user.totp_secret = ""
    _get_user_store()._save()
    return {"status": "ok", "message": "二次验证已关闭"}

# ---- 全局组件（懒加载 + 双重检查锁） ----

_connector: DatabaseConnector | None = None
_executor: SQLExecutor | None = None
_validator: SQLValidator | None = None
_engine: LangChainSQLAgent | None = None

_lock_connector = threading.Lock()
_lock_executor = threading.Lock()
_lock_validator = threading.Lock()
_lock_engine = threading.Lock()
_lock_validators_dialect = threading.Lock()
_validators_by_dialect: dict[str, SQLValidator] = {}


def _get_connector() -> DatabaseConnector:
    global _connector
    if _connector is None:
        with _lock_connector:
            if _connector is None:
                _connector = DatabaseConnector()
    return _connector


def _get_executor() -> SQLExecutor:
    global _executor
    if _executor is None:
        with _lock_executor:
            if _executor is None:
                _executor = SQLExecutor(_get_connector().engine)
    return _executor


def _get_validator(dialect: str | None = None) -> SQLValidator:
    """获取校验器：无方言用共享实例，有方言按 dialect 缓存。"""
    global _validator
    if dialect is None:
        if _validator is None:
            with _lock_validator:
                if _validator is None:
                    _validator = SQLValidator()
        return _validator

    # 按方言名小写缓存
    key = dialect.lower()
    if key not in _validators_by_dialect:
        with _lock_validators_dialect:
            if key not in _validators_by_dialect:
                _validators_by_dialect[key] = SQLValidator(dialect=dialect)
    return _validators_by_dialect[key]


# 租户级实例缓存 (LRU 上限 64 租户/组件，防止内存无限增长)
_TENANT_CACHE_MAXSIZE = 64

@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_schema_retriever_cached(tid: str) -> SchemaRetriever:
    return SchemaRetriever(tenant_id=tid)

def _get_schema_retriever(tid: str = "default") -> SchemaRetriever:
    return _get_schema_retriever_cached(tid)

@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_fewshot_store_cached(tid: str) -> FewShotStore:
    s = FewShotStore(tenant_id=tid)
    s.load()
    return s

def _get_fewshot_store(tid: str = "default") -> FewShotStore:
    return _get_fewshot_store_cached(tid)

@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_fewshot_retriever_cached(tid: str) -> FewShotRetriever:
    return FewShotRetriever(store=_get_fewshot_store(tid), tenant_id=tid)

def _get_fewshot_retriever(tid: str = "default") -> FewShotRetriever:
    return _get_fewshot_retriever_cached(tid)

def _get_engine() -> LangChainSQLAgent:
    global _engine
    if _engine is None:
        _engine = LangChainSQLAgent(mode=settings.sql_gen_mode)
    return _engine

def _get_cache(tid: str = "default") -> SemanticCache | None:
    if not settings.cache_enabled:
        return None
    return _get_cache_cached(tid)

@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_cache_cached(tid: str) -> SemanticCache:
    return SemanticCache(provider=_get_schema_retriever(tid).provider, tenant_id=tid)


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_history_store_cached(tid: str) -> QueryHistoryStore:
    return QueryHistoryStore(tenant_id=tid)

def _get_history_store(tid: str = "default") -> QueryHistoryStore:
    """获取查询历史存储实例。"""
    return _get_history_store_cached(tid)


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_annotation_store_cached(tid: str) -> AnnotationStore:
    return AnnotationStore(tenant_id=tid)

def _get_annotation_store(tid: str = "default") -> AnnotationStore:
    return _get_annotation_store_cached(tid)


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_stats_aggregator_cached(tid: str) -> StatsAggregator:
    return StatsAggregator(
        history_store=_get_history_store(tid),
        cache=_get_cache(tid),
        annotation_store=_get_annotation_store(tid),
    )

def _get_stats_aggregator(tid: str = "default") -> StatsAggregator:
    return _get_stats_aggregator_cached(tid)


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_conversation_store_cached(tid: str) -> ConversationStore:
    return ConversationStore(tenant_id=tid)

def _get_conversation_store(tid: str = "default") -> ConversationStore:
    return _get_conversation_store_cached(tid)


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_prompt_store_cached(tid: str) -> PromptTemplateStore:
    return PromptTemplateStore(tenant_id=tid)

def _get_prompt_store(tid: str = "default") -> PromptTemplateStore:
    return _get_prompt_store_cached(tid)


def shutdown_resources() -> None:
    """优雅关闭所有已初始化的资源（供 lifespan shutdown 调用）。"""
    global _connector, _executor, _engine

    # 1. 关闭 DB 连接池
    if _connector is not None and _connector._engine is not None:
        try:
            _connector._engine.dispose()
        except Exception as e:
            logger.warning(f"释放数据库连接池失败: {e}")

    # 2. 清除所有租户缓存（lru_cache 管理的实例会在 GC 时释放）
    _clear_tenant_caches()

    logger.info("所有资源已清理完毕")


def _clear_tenant_caches() -> None:
    """清除所有租户级 LRU 缓存（用于关闭和重置）。"""
    for fn in [_get_schema_retriever_cached, _get_fewshot_store_cached,
               _get_fewshot_retriever_cached, _get_cache_cached,
               _get_history_store_cached, _get_annotation_store_cached,
               _get_stats_aggregator_cached, _get_conversation_store_cached,
               _get_prompt_store_cached]:
        fn.cache_clear()


def _quote_identifier(name: str) -> str:
    """安全引用 SQL 标识符（表名/列名），只允许字母数字下划线。"""
    if not name or not name.replace("_", "").replace("-", "").isalnum():
        raise ValueError(f"Invalid identifier: {name}")
    return f'"{name}"' if not name.isidentifier() else name


# ---- Middleware: 确保 schema 已索引 ----

_SCHEMA_INDEXED: dict[str, bool] = {}

def reset_schema_index(tid: str = "default") -> None:
    """强制重建 Schema 索引（数据库结构变更后调用）。"""
    _SCHEMA_INDEXED.pop(tid, None)


async def _ensure_schema_indexed(tid: str = "default") -> SchemaRetriever:
    retriever = _get_schema_retriever(tid)
    if not _SCHEMA_INDEXED.get(tid):
        connector = _get_connector()
        tables = connector.get_all_tables_info()
        if tables:
            await retriever.index_tables(tables)
            _SCHEMA_INDEXED[tid] = True
    return retriever


# ---- Routes ----

import platform as _platform
_start_time = time.time()

@router.get("/system")
async def system_info():
    """系统信息。"""
    return {
        "version": "0.10.2",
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
        connector = _get_connector()
        db_ok = connector.test_connection()
        db_dialect = connector._get_dialect_name()
        table_count = len(connector.get_table_names()) if db_ok else 0
    except Exception as e:
        logger.warning(f"数据库健康检查失败: {e}")

    # 2. ChromaDB
    chroma_ok = False
    try:
        retriever = _get_schema_retriever()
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
        engine = _get_engine()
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
    connector = _get_connector()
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
    connector = _get_connector()
    retriever = _get_schema_retriever()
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

    connector = _get_connector()
    executor = _get_executor()

    # 取该表的列信息
    try:
        table_info = connector.get_table_info(table)
    except Exception:
        raise HTTPException(status_code=404, detail=f"Table {table} not found")

    tp: dict = {"name": table, "row_count": 0, "columns": []}

    if not table_info.columns:
        return {"tables": [tp]}

    # 构建单条聚合 SQL，一次性获取行数 + 每列的 NULL 数 + DISTINCT 数
    quoted_table = _quote_identifier(table)
    agg_parts = ["COUNT(*) AS __row_count__"]
    col_names = []
    for col in table_info.columns:
        cn = col["name"]
        col_names.append(cn)
        qcn = _quote_identifier(cn)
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
        schema_retriever = await _ensure_schema_indexed()
        schema_prompt = await schema_retriever.retrieve_prompt(req.question, top_k=req.top_k_schema)
    except Exception as e:
        logger.warning(f"[{request_id}] Step 1/8 — Schema 向量检索失败，降级为全量 DDL: {e}")
    if not schema_prompt:
        schema_prompt = _get_connector().get_schema_prompt()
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
        fewshot_retriever = _get_fewshot_retriever()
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
    cache = _get_cache()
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
                    engine=_get_engine(), sql_template=cache_result.cached_sql_template or "",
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
        conv_store = _get_conversation_store()
        conv_history = conv_store.build_context_prompt(req.conversation_id)
        logger.info(f"[{request_id}] Step 4/8 — 对话上下文: {len(conv_history)} chars")
    else:
        logger.info(f"[{request_id}] Step 4/8 — 无对话上下文")

    sys_tpl, usr_tpl = None, None
    if req.prompt_template_id:
        tpl = _get_prompt_store().get(req.prompt_template_id)
        if tpl:
            sys_tpl, usr_tpl = tpl.system_prompt, tpl.user_prompt
            logger.info(f"[{request_id}] Step 4/8 — Prompt 模板: {tpl.name}")
    if sys_tpl is None:
        default_tpl = _get_prompt_store().get_default()
        sys_tpl, usr_tpl = default_tpl.system_prompt, default_tpl.user_prompt
        logger.info(f"[{request_id}] Step 4/8 — Prompt 模板: 默认")
    logger.info(f"[{request_id}] Step 4/8 — 上下文 + Prompt 模板完成 ({time.perf_counter()-t4:.2f}s)")

    # ============================================================
    #  Step 5 — LLM 生成 SQL
    # ============================================================
    engine = _get_engine()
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
    validator = _get_validator(dialect=req.dialect.lower()) if req.dialect and req.dialect.upper() != "SQL" else _get_validator()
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
        exec_result = await _get_executor().execute_async(gen_result.sql)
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
            history_entry = _get_history_store().add(question=req.question, sql=gen_result.sql, dialect=req.dialect, row_count=row_count if executed else 0, from_cache=from_cache, insight=_insight_to_text(insight), followup_questions=followup_questions, analysis_type=analysis_type, created_by=username)
            history_id = history_entry.id
            logger.info(f"[{request_id}] Step 8/8 — 历史已记录 (id={history_id})")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 8/8 — 历史记录失败: {e}")
    conv_id_out = req.conversation_id
    try:
        conv_store = _get_conversation_store()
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
            insight=_insight_to_text(insight),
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
            engine = _get_engine()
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
    validator = _get_validator()
    validation = validator.validate_syntax(req.sql)
    if not validation.is_valid:
        return SQLResult(sql=req.sql, validation_errors=validation.errors)

    executor = _get_executor()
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


# ---- 语义缓存管理 ----

@router.get("/cache/stats")
async def cache_stats():
    """获取语义缓存统计信息。"""
    cache = _get_cache()
    if cache is None:
        return {"enabled": False}
    return {"enabled": True, **cache.stats()}


@router.delete("/cache")
async def clear_cache(request: Request):
    """清空语义缓存。"""
    cache = _get_cache()
    if cache is None:
        return {"status": "disabled", "cleared": 0}
    count = cache.clear()
    logger.info(f"语义缓存已清空，删除 {count} 条")
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更", f"清空语义缓存: {count} 条",
          request.client.host if request.client else "")
    return {"status": "ok", "cleared": count}


# ---- 查询历史 & 收藏 ----

@router.get("/history/hot")
async def hot_queries(limit: int = 10):
    """查询热榜：高频问题 Top N。"""
    store = _get_history_store()
    store._ensure_loaded()
    from collections import Counter
    counter = Counter()
    for e in store._entries:
        q = e.question.strip()
        if len(q) > 3:
            counter[q] += 1
    top = counter.most_common(limit)
    return [{"question": q, "count": c, "sql": "", "id": ""} for q, c in top if c >= 2]


@router.get("/history", response_model=HistoryListOut)
async def list_history(
    limit: int = 50,
    offset: int = 0,
    search: str = "",
    favorite_only: bool = False,
):
    """列出查询历史记录（支持搜索和收藏过滤）。"""
    store = _get_history_store()
    entries = store.list_all(limit=limit, offset=offset, search=search, favorite_only=favorite_only)
    total = store.count(favorite_only=favorite_only)
    fav_count = store.count(favorite_only=True)
    return HistoryListOut(
        entries=[HistoryEntryOut(**e.to_dict()) for e in entries],
        total=total,
        favorite_count=fav_count,
    )


@router.get("/history/stats", response_model=HistoryStatsOut)
async def history_stats():
    """获取查询历史统计信息。"""
    store = _get_history_store()
    return HistoryStatsOut(
        total=store.count(),
        favorite_count=store.count(favorite_only=True),
    )


@router.delete("/history/{entry_id}")
async def delete_history(entry_id: str):
    """删除单条历史记录。"""
    store = _get_history_store()
    if store.delete(entry_id):
        return {"status": "deleted", "id": entry_id}
    raise HTTPException(status_code=404, detail="History entry not found")


@router.delete("/history")
async def clear_history():
    """清空所有历史记录。"""
    store = _get_history_store()
    count = store.clear()
    logger.info(f"查询历史已清空，删除 {count} 条")
    return {"status": "ok", "cleared": count}


@router.post("/history/{entry_id}/favorite")
async def toggle_favorite(entry_id: str, request: Request):
    """切换收藏状态。"""
    store = _get_history_store()
    new_state = store.toggle_favorite(entry_id)
    if new_state is None:
        raise HTTPException(status_code=404, detail="History entry not found")
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "收藏管理",
          f"切换收藏: entry_id={entry_id}, state={new_state}",
          request.client.host if request.client else "")
    return {"status": "ok", "id": entry_id, "favorite": new_state}


# ---- Prompt 模板管理 ----

@router.get("/prompts/variables", response_model=PromptVariablesOut)
async def prompt_variables():
    """获取 Prompt 模板可用变量说明。"""
    return PromptVariablesOut(variables=PromptTemplateStore.get_variables())


@router.get("/prompts", response_model=list[PromptTemplateOut])
async def list_prompts():
    """列出所有 Prompt 模板。"""
    store = _get_prompt_store()
    return [PromptTemplateOut(**t.to_dict()) for t in store.list_all()]


@router.post("/prompts", response_model=PromptTemplateOut)
async def create_prompt(req: PromptTemplateCreate, request: Request):
    """创建 Prompt 模板。"""
    store = _get_prompt_store()
    tpl = store.create(
        name=req.name,
        system_prompt=req.system_prompt,
        user_prompt=req.user_prompt,
        description=req.description,
        is_default=req.is_default,
    )
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更", f"创建 Prompt 模板: {tpl.name}",
          request.client.host if request.client else "")
    return PromptTemplateOut(**tpl.to_dict())


@router.get("/prompts/{tpl_id}", response_model=PromptTemplateOut)
async def get_prompt(tpl_id: str):
    """获取 Prompt 模板详情。"""
    store = _get_prompt_store()
    tpl = store.get(tpl_id)
    if tpl is None:
        raise HTTPException(status_code=404, detail="Prompt template not found")
    return PromptTemplateOut(**tpl.to_dict())


@router.put("/prompts/{tpl_id}", response_model=PromptTemplateOut)
async def update_prompt(tpl_id: str, req: PromptTemplateUpdate, request: Request):
    """更新 Prompt 模板。"""
    store = _get_prompt_store()
    kwargs = {k: v for k, v in req.model_dump().items() if v is not None}
    if not kwargs:
        raise HTTPException(status_code=400, detail="No fields to update")
    tpl = store.update(tpl_id, **kwargs)
    if tpl is None:
        raise HTTPException(status_code=404, detail="Prompt template not found")
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更", f"更新 Prompt 模板: {tpl.name}",
          request.client.host if request.client else "")
    return PromptTemplateOut(**tpl.to_dict())


@router.delete("/prompts/{tpl_id}")
async def delete_prompt(tpl_id: str, request: Request):
    """删除 Prompt 模板（内置默认不可删除）。"""
    if tpl_id == "builtin_default":
        raise HTTPException(status_code=400, detail="Cannot delete builtin default template")
    store = _get_prompt_store()
    if store.delete(tpl_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"删除 Prompt 模板: id={tpl_id}",
              request.client.host if request.client else "")
        return {"status": "deleted", "id": tpl_id}
    raise HTTPException(status_code=404, detail="Prompt template not found")


@router.post("/prompts/{tpl_id}/default")
async def set_default_prompt(tpl_id: str, request: Request):
    """设为默认 Prompt 模板。"""
    store = _get_prompt_store()
    if store.set_default(tpl_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"设置默认 Prompt 模板: id={tpl_id}",
              request.client.host if request.client else "")
        return {"status": "ok", "id": tpl_id, "is_default": True}
    raise HTTPException(status_code=404, detail="Prompt template not found")


# ---- 洞察 Prompt 模板 ----

@router.get("/insight-templates")
async def list_insight_templates():
    """列出所有洞察模板。"""
    from ..interpreter.template_store import get_insight_template_store
    store = get_insight_template_store()
    return [t.to_dict() for t in store.list_all()]

@router.post("/insight-templates")
async def create_insight_template(req: InsightTemplateCreate, request: Request):
    """创建洞察模板。"""
    from ..interpreter.template_store import get_insight_template_store
    store = get_insight_template_store()
    tpl = store.create(
        name=req.name, description=req.description,
        insight_system_prompt=req.insight_system_prompt,
        followup_system_prompt=req.followup_system_prompt,
        json_format=req.json_format,
        json_template=req.json_template,
    )
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更", f"创建洞察模板: {tpl.name}",
          request.client.host if request.client else "")
    return tpl.to_dict()

@router.put("/insight-templates/{tpl_id}")
async def update_insight_template(tpl_id: str, req: InsightTemplateUpdate, request: Request):
    """更新洞察模板。"""
    from ..interpreter.template_store import get_insight_template_store
    store = get_insight_template_store()
    tpl = store.update(tpl_id, **req.model_dump(exclude_none=True))
    if tpl:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"更新洞察模板: {tpl.name}",
              request.client.host if request.client else "")
        return tpl.to_dict()
    raise HTTPException(status_code=404, detail="模板不存在或不可编辑")

@router.delete("/insight-templates/{tpl_id}")
async def delete_insight_template(tpl_id: str, request: Request):
    """删除洞察模板。"""
    from ..interpreter.template_store import get_insight_template_store
    store = get_insight_template_store()
    if store.delete(tpl_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"删除洞察模板: id={tpl_id}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="模板不存在或不可删除")

@router.post("/insight-templates/{tpl_id}/default")
async def set_default_insight_template(tpl_id: str, request: Request):
    """设为默认洞察模板。"""
    from ..interpreter.template_store import get_insight_template_store
    store = get_insight_template_store()
    if store.set_default(tpl_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"设置默认洞察模板: id={tpl_id}",
              request.client.host if request.client else "")
        return {"status": "ok", "id": tpl_id, "is_default": True}
    raise HTTPException(status_code=404, detail="模板不存在")


# ---- 洞察反馈 ----

@router.post("/insight-feedback")
async def submit_insight_feedback(req: dict, request: Request):
    """提交洞察质量反馈（👍/👎）。"""
    from ..utils.insight_feedback import get_insight_feedback_store
    store = get_insight_feedback_store()
    fb = store.add(
        question=req.get("question", ""),
        sql=req.get("sql", ""),
        insight_text=req.get("insight", ""),
        rating=req.get("rating", "up"),
        comment=req.get("comment", ""),
    )
    from ..utils.audit_log import audit
    q_text = req.get("question", "")[:50]
    audit(request.scope.get("username", ""), "洞察反馈", f"洞察反馈: rating={fb.rating}, question={q_text}...",
          request.client.host if request.client else "")
    return {"status": "ok", "id": fb.id}

@router.get("/insight-feedback/stats")
async def insight_feedback_stats():
    """获取洞察反馈统计。"""
    from ..utils.insight_feedback import get_insight_feedback_store
    return get_insight_feedback_store().stats()

@router.get("/insight-feedback/list")
async def insight_feedback_list():
    """列出所有洞察反馈（用于复盘优化）。"""
    from ..utils.insight_feedback import get_insight_feedback_store
    store = get_insight_feedback_store()
    store._ensure_loaded()
    return [f.to_dict() for f in store._items]


# ---- PDF / 报告导出 ----

@router.post("/export-report")
async def export_report(req: dict, request: Request):
    """生成 HTML 数据报告（浏览器打印为 PDF）。"""
    from datetime import datetime as _dt
    question = req.get("question", "")
    sql = req.get("sql", "")
    insight = req.get("insight", "")
    from ..utils.audit_log import audit
    _rows = req.get("rows", [])
    audit(request.scope.get("username", ""), "报告导出", f"导出报告: {question or '数据报告'}, rows={len(_rows)}",
          request.client.host if request.client else "")
    columns = req.get("columns", [])
    rows = req.get("rows", [])
    chart_img = req.get("chart_img", "")
    title = question or "数据报告"

    # 构建 HTML 报告
    row_html = ""
    if columns and rows:
        row_html = '<table><thead><tr>' + ''.join(f'<th>{c}</th>' for c in columns) + '</tr></thead><tbody>'
        for row in rows[:200]:
            row_html += '<tr>' + ''.join(f'<td>{v if v is not None else ""}</td>' for v in row) + '</tr>'
        row_html += '</tbody></table>'

    insight_html = f'<div class="insight">{insight}</div>' if insight else ''
    chart_html = f'<div style="text-align:center;margin:16px 0"><img src="{chart_img}" style="max-width:100%;border:1px solid #e2e8f0;border-radius:8px" alt="图表"></div>' if chart_img else ''

    html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><title>{title}</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,sans-serif;max-width:900px;margin:30px auto;padding:0 20px;color:#1a202c;line-height:1.6}}
h1{{font-size:20px;border-bottom:2px solid #4f46e5;padding-bottom:8px}}
.meta{{color:#718096;font-size:11px;margin-bottom:16px}}
.insight{{background:#eef2ff;padding:12px 16px;border-radius:8px;margin:16px 0;font-size:13px;white-space:pre-wrap}}
.insight strong{{color:#4f46e5}}
.sql{{background:#1e293b;color:#e2e8f0;padding:10px 14px;border-radius:6px;font-family:monospace;font-size:11px;overflow-x:auto;margin:10px 0}}
table{{width:100%;border-collapse:collapse;margin:16px 0;font-size:11px}}
th{{background:#f5f7fa;padding:8px 10px;text-align:left;border-bottom:2px solid #e2e8f0}}
td{{padding:6px 10px;border-bottom:1px solid #e2e8f0}}
tr:hover td{{background:#f8fafc}}
.footer{{text-align:center;color:#a0aec0;font-size:10px;margin-top:30px;border-top:1px solid #e2e8f0;padding-top:10px}}
@media print{{body{{margin:0}}}}
</style></head><body>
<h1>{title}</h1>
<div class="meta">生成时间: {_dt.now().strftime("%Y-%m-%d %H:%M")} | 共 {len(rows)} 条记录</div>
{insight_html}
{chart_html}
<div class="sql">{sql}</div>
{row_html}
<div class="footer">NL2SQL 数据报告 · 由 AI 自动生成</div>
</body></html>"""

    return Response(content=html, media_type="text/html; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=report_{_dt.now().strftime('%Y%m%d_%H%M')}.html"})


# ---- 文本润色 ----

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


# ---- 用户信息 ----

@router.get("/auth/me")
async def get_me(request: Request):
    from ..utils.permissions import get_user_info
    return get_user_info(request)


# ---- 语义层 ----

@router.get("/semantic")
async def get_semantic():
    """获取语义层完整配置。"""
    from ..semantic.store import get_semantic_store
    store = get_semantic_store()
    store._ensure_loaded()
    return {
        "terms": [t.to_dict() for t in store.terms],
        "metrics": [m.to_dict() for m in store.metrics],
        "relations": [r.to_dict() for r in store.relations],
        "term_folders": store.term_folders,
        "metric_folders": store.metric_folders,
    }

@router.post("/semantic/suggest/{ftype}")
async def suggest_semantic(ftype: str, req: dict):
    """AI 智能生成术语/指标建议（基于分组和已有数据）。"""
    from ..llm.langchain_agent import _build_llm
    from langchain_core.messages import SystemMessage, HumanMessage
    category = req.get("category", "")
    existing = req.get("existing", [])
    existing_text = "\n".join(f"- {e}" for e in existing[:20]) if existing else "无"
    cat_text = f"在「{category}」分组下" if category else ""
    prompt_type = "术语" if ftype == "term" else "业务指标"
    example = "名称,别名,一句话定义" if ftype == "term" else "名称,别名,SQL表达式"
    llm = _build_llm(model=settings.light_model, temperature=0.5)
    messages = [
        SystemMessage(content=f"你是{prompt_type}专家。基于已有{prompt_type}，{cat_text}生成5条可能的{prompt_type}建议。只返回JSON数组：[\"{example}\"]，不要其他文字。"),
        HumanMessage(content=f"已有{prompt_type}：\n{existing_text}\n\n请生成5条新{prompt_type}建议："),
    ]
    response = await llm.ainvoke(messages)
    text = (response.content or "").strip()
    import json as _json, re as _re
    try: suggestions = _json.loads(text) if text.startswith("[") else _json.loads(_re.search(r'\[.*\]', text, _re.DOTALL).group(0))
    except: suggestions = [s.strip() for s in text.split("\n") if s.strip() and len(s) > 3][:5]
    return {"suggestions": suggestions[:5]}


@router.post("/semantic/test")
async def test_semantic(req: dict):
    """测试语义匹配：输入问题，返回匹配到的术语/指标。"""
    from ..semantic.resolver import SemanticResolver
    question = req.get("question", "")
    if not question:
        return {"terms": [], "metrics": []}
    resolver = SemanticResolver()
    result = resolver.resolve(question)
    return {
        "terms": [{"name": t.name, "id": t.id, "category": t.category} for t in result.matched_terms],
        "metrics": [{"name": m.name, "id": m.id, "category": m.category} for m in result.matched_metrics],
        "prompt": result.prompt_snippet[:500] if result.prompt_snippet else "",
    }

@router.get("/semantic/stats")
async def semantic_stats():
    """获取语义命中统计。"""
    from ..config import settings
    import json as _json
    path = settings.project_root / "data" / "default" / "semantic_stats.json"
    if path.exists():
        return _json.loads(path.read_text())
    return {}


@router.get("/semantic/presets")
async def list_presets():
    """列出可用的行业预设。"""
    from ..semantic.presets import INDUSTRY_PRESETS
    return [{"name": k, "terms": len(v["terms"]), "metrics": len(v["metrics"])} for k, v in INDUSTRY_PRESETS.items()]

@router.get("/semantic/export")
async def export_semantic():
    """导出语义层为 Excel（xlsx）。"""
    from ..semantic.store import get_semantic_store
    import io as _io
    store = get_semantic_store(); store._ensure_loaded()
    wb = openpyxl.Workbook()
    # Terms sheet
    ws1 = wb.active; ws1.title = "术语"
    ws1.append(["名称", "别名", "定义", "SQL片段", "分组", "标签"])
    for t in store.terms: ws1.append([t.name, t.aliases, t.definition, t.sql_fragment, t.category, t.tags])
    # Metrics sheet
    ws2 = wb.create_sheet("指标")
    ws2.append(["名称", "别名", "表达式", "默认表", "默认过滤", "格式", "目标值", "分组"])
    for m in store.metrics: ws2.append([m.name, m.aliases, m.expr, m.default_table, m.default_filter, m.format, m.target, m.category])
    output = _io.BytesIO(); wb.save(output); output.seek(0)
    return Response(content=output.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename=semantic_export.xlsx"})

@router.post("/semantic/import")
async def import_semantic(file: UploadFile = File(...)):
    """从 Excel 导入语义层。"""
    from ..semantic.store import get_semantic_store
    import io as _io
    store = get_semantic_store()
    data = await file.read()
    wb = openpyxl.load_workbook(_io.BytesIO(data))
    imported = {"terms": 0, "metrics": 0}
    if "术语" in wb.sheetnames:
        ws = wb["术语"]
        for row in ws.iter_rows(min_row=2, values_only=True):
            if row[0]:
                store.add_term(str(row[0]), aliases=str(row[1] or ""), definition=str(row[2] or ""),
                               sql_fragment=str(row[3] or ""), category=str(row[4] or ""), tags=str(row[5] or ""))
                imported["terms"] += 1
    if "指标" in wb.sheetnames:
        ws = wb["指标"]
        for row in ws.iter_rows(min_row=2, values_only=True):
            if row[0]:
                store.add_metric(str(row[0]), aliases=str(row[1] or ""), expr=str(row[2] or ""),
                                 default_table=str(row[3] or ""), default_filter=str(row[4] or ""),
                                 format=str(row[5] or ""), target=str(row[6] or ""), category=str(row[7] or ""))
                imported["metrics"] += 1
    return {"status": "ok", "imported": imported}

@router.post("/semantic/presets/{name}")
async def import_preset(name: str, request: Request):
    """导入行业预设包。"""
    from ..semantic.presets import INDUSTRY_PRESETS
    from ..semantic.store import get_semantic_store
    if name not in INDUSTRY_PRESETS:
        raise HTTPException(status_code=404, detail="预设包不存在")
    preset = INDUSTRY_PRESETS[name]
    store = get_semantic_store()
    imported = {"terms": 0, "metrics": 0}
    for t in preset["terms"]:
        store.add_term(t["name"], aliases=t.get("aliases",""), definition=t.get("definition",""),
                       sql_fragment=t.get("sql_fragment",""), category=t.get("category",""), tags=t.get("tags",""))
        imported["terms"] += 1
    for m in preset["metrics"]:
        store.add_metric(m["name"], aliases=m.get("aliases",""), expr=m.get("expr",""),
                         default_table=m.get("default_table",""), default_filter=m.get("default_filter",""),
                         format=m.get("format",""), target=m.get("target",""), category=m.get("category",""))
        imported["metrics"] += 1
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "语义层配置",
          f"导入预设包: {name}, 术语={imported['terms']}, 指标={imported['metrics']}",
          request.client.host if request.client else "")
    return {"status": "ok", "imported": imported, "name": name}

@router.post("/semantic/folders/{ftype}")
async def add_folder(ftype: str, req: dict, request: Request):
    """添加术语/指标分组文件夹。ftype: 'terms' | 'metrics'"""
    from ..semantic.store import get_semantic_store
    name = req.get("name", "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="名称不能为空")
    folder_type = 'term' if ftype == 'terms' else 'metric'
    if get_semantic_store().add_folder(folder_type, name):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"添加文件夹: {ftype}/{name}",
              request.client.host if request.client else "")
        return {"status": "ok", "name": name}
    raise HTTPException(status_code=409, detail="分组已存在")

@router.delete("/semantic/folders/{ftype}/{name}")
async def delete_folder(ftype: str, name: str, request: Request):
    """删除分组文件夹。"""
    from ..semantic.store import get_semantic_store
    folder_type = 'term' if ftype == 'terms' else 'metric'
    if get_semantic_store().delete_folder(folder_type, name):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"删除文件夹: {ftype}/{name}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="分组不存在")

@router.post("/semantic/auto-discover")
async def auto_discover_relations(request: Request):
    """从数据库自动发现外键关联。"""
    from ..semantic.store import get_semantic_store
    from ..db.connector import DatabaseConnector
    connector = DatabaseConnector()
    tables = connector.get_table_names()
    store = get_semantic_store()
    discovered = 0
    for table_name in tables:
        try:
            info = connector.get_table_info(table_name)
            for fk in info.foreign_keys:
                from_col = f"{table_name}.{fk['column']}"
                to_col = fk['referred_table'] + "." + (fk.get('referred_column', 'id'))
                # 检查是否已存在
                existing = [r for r in store.relations if r.from_col == from_col and r.to_col == to_col]
                if not existing:
                    store.add_relation(from_col=from_col, to_col=to_col,
                                       join_type="LEFT JOIN",
                                       description=f"自动发现: {table_name} → {fk['referred_table']}")
                    discovered += 1
        except Exception as e:
            logger.warning(f"FK 自动发现失败 (table={table_name}): {e}")
    if discovered > 0:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置",
              f"自动发现关联: {discovered} 条, 共扫描 {len(tables)} 张表",
              request.client.host if request.client else "")
    return {"status": "ok", "discovered": discovered, "note": f"已从 {len(tables)} 张表中发现 {discovered} 条新关联"}

@router.post("/semantic/terms")
async def create_term(req: SemanticTermCreate, request: Request):
    from ..semantic.store import get_semantic_store
    t = get_semantic_store().add_term(req.name, **req.model_dump(exclude={"name"}))
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "语义层配置", f"创建术语: {req.name}",
          request.client.host if request.client else "")
    return t.to_dict()

@router.put("/semantic/terms/{tid}")
async def update_term(tid: str, req: SemanticTermUpdate, request: Request):
    from ..semantic.store import get_semantic_store
    t = get_semantic_store().update_term(tid, **req.model_dump(exclude_none=True))
    if t:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"更新术语: {t.name} (id={tid})",
              request.client.host if request.client else "")
        return t.to_dict()
    raise HTTPException(status_code=404, detail="术语不存在")

@router.delete("/semantic/terms/{tid}")
async def delete_term(tid: str, request: Request):
    from ..semantic.store import get_semantic_store
    if get_semantic_store().delete_term(tid):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"删除术语: id={tid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="术语不存在")

@router.post("/semantic/metrics")
async def create_metric(req: SemanticMetricCreate, request: Request):
    from ..semantic.store import get_semantic_store
    m = get_semantic_store().add_metric(req.name, **req.model_dump(exclude={"name"}))
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "语义层配置", f"创建指标: {req.name}",
          request.client.host if request.client else "")
    return m.to_dict()

@router.put("/semantic/metrics/{mid}")
async def update_metric(mid: str, req: SemanticMetricUpdate, request: Request):
    from ..semantic.store import get_semantic_store
    m = get_semantic_store().update_metric(mid, **req.model_dump(exclude_none=True))
    if m:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"更新指标: {m.name} (id={mid})",
              request.client.host if request.client else "")
        return m.to_dict()
    raise HTTPException(status_code=404, detail="指标不存在")

@router.delete("/semantic/metrics/{mid}")
async def delete_metric(mid: str, request: Request):
    from ..semantic.store import get_semantic_store
    if get_semantic_store().delete_metric(mid):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"删除指标: id={mid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="指标不存在")

@router.post("/semantic/relations")
async def create_relation(req: SemanticRelationCreate, request: Request):
    from ..semantic.store import get_semantic_store
    r = get_semantic_store().add_relation(**req.model_dump())
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "语义层配置",
          f"创建关联: {r.from_col} \u2192 {r.to_col}",
          request.client.host if request.client else "")
    return r.to_dict()

@router.put("/semantic/relations/{rid}")
async def update_relation(rid: str, req: SemanticRelationUpdate, request: Request):
    from ..semantic.store import get_semantic_store
    r = get_semantic_store().update_relation(rid, **req.model_dump(exclude_none=True))
    if r:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"更新关联: id={rid}",
              request.client.host if request.client else "")
        return r.to_dict()
    raise HTTPException(status_code=404, detail="关联不存在")

@router.delete("/semantic/relations/{rid}")
async def delete_relation(rid: str, request: Request):
    from ..semantic.store import get_semantic_store
    if get_semantic_store().delete_relation(rid):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"删除关联: id={rid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="关联不存在")


# ---- 收藏夹 ----

@router.post("/favorites/groups")
async def create_favorite_group(req: dict, request: Request):
    """创建分组（持久化）。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    name = req.get("name", "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="分组名不能为空")
    if store.add_group(name):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"创建收藏分组: {name}",
              request.client.host if request.client else "")
        return {"status": "ok", "name": name}
    raise HTTPException(status_code=409, detail="分组已存在")

@router.put("/favorites/groups/{name}")
async def rename_favorite_group(name: str, req: dict, request: Request):
    """重命名分组。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    new_name = req.get("name", "").strip()
    if not new_name:
        raise HTTPException(status_code=400, detail="新名称不能为空")
    if store.rename_group(name, new_name):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"重命名收藏分组: {name} \u2192 {new_name}",
              request.client.host if request.client else "")
        return {"status": "ok", "name": new_name}
    raise HTTPException(status_code=404, detail="分组不存在或不可重命名")

@router.delete("/favorites/groups/{name}")
async def delete_favorite_group(name: str, request: Request):
    """删除分组（收藏移回默认）。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    if store.delete_group(name):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"删除收藏分组: {name}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="分组不存在或不可删除")

@router.get("/favorites")
async def list_favorites(group: str = "", limit: int = 100, offset: int = 0):
    """列出收藏夹（支持按分组过滤和分页）。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    items = [f.to_dict() for f in store.list_all(group=group if group != "__all__" else "")]
    return {"items": items[offset:offset + limit], "total": len(items),
            "groups": store.list_groups()}

@router.post("/favorites")
async def create_favorite(req: dict, request: Request):
    """添加收藏。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    fav = store.add(
        name=req.get("name", req.get("question", "")[:50]),
        question=req.get("question", ""),
        sql=req.get("sql", ""),
        group=req.get("group", "默认"),
        insight=req.get("insight", ""),
        followup_questions=req.get("followup_questions", []),
        analysis_type=req.get("analysis_type", ""),
    )
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "收藏管理", f"添加收藏: {fav.name}",
          request.client.host if request.client else "")
    return fav.to_dict()

@router.put("/favorites/{fav_id}")
async def update_favorite(fav_id: str, req: dict, request: Request):
    """更新收藏（名称/分组）。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    fav = store.update(fav_id, **req)
    if fav:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"更新收藏: {fav.name}",
              request.client.host if request.client else "")
        return fav.to_dict()
    raise HTTPException(status_code=404, detail="收藏不存在")

@router.delete("/favorites/{fav_id}")
async def delete_favorite(fav_id: str, request: Request):
    """删除收藏。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    if store.delete(fav_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"删除收藏: id={fav_id}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="收藏不存在")

@router.delete("/favorites/by-question")
async def delete_favorite_by_question(req: dict, request: Request):
    """按问题文本删除收藏（取消收藏用）。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    question = req.get("question", "")
    if store.delete_by_question(question):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理",
              f"取消收藏: {question[:50]}...",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="收藏不存在")


# ---- 分享 ----

@router.post("/shares")
async def create_share(req: dict, request: Request):
    from ..utils.share_store import get_share_store
    s = get_share_store().create(
        question=req.get("question", ""), sql=req.get("sql", ""),
        insight=req.get("insight", ""), columns=req.get("columns", []),
        rows=req.get("rows", []), chart_img=req.get("chart_img", ""),
        expire_days=req.get("expire_days", 7))
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "分享管理", f"创建分享: id={s.id}, expire={req.get('expire_days', 7)}天",
          request.client.host if request.client else "")
    return {"id": s.id, "url": f"/share/{s.id}"}

@router.get("/shares/list")
async def list_shares():
    from ..utils.share_store import get_share_store
    store = get_share_store()
    store._ensure_loaded()
    return [{"id": k, "question": v.question, "created_at": v.created_at, "expires_at": v.expires_at} for k, v in store._items.items()]

@router.get("/shares/{sid}")
async def get_share(sid: str):
    from ..utils.share_store import get_share_store
    s = get_share_store().get(sid)
    if s: return s.to_dict()
    raise HTTPException(status_code=404, detail="分享不存在或已过期")

@router.delete("/shares/{sid}")
async def delete_share_admin(sid: str, request: Request):
    from ..utils.share_store import get_share_store
    if get_share_store().delete(sid):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "分享管理", f"删除分享: id={sid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="分享不存在")


# ---- 邮件推送 ----

@router.get("/email-schedule")
async def get_email_schedule():
    from ..utils.email_scheduler import get_email_scheduler
    return get_email_scheduler().get_config()

@router.put("/email-schedule")
async def set_email_schedule(req: dict, request: Request):
    from ..utils.email_scheduler import get_email_scheduler
    from ..utils.audit_log import audit
    u = request.scope.get("username", "") if request else ""
    audit(u or "匿名", "邮件配置", "更新邮件推送配置", request.client.host if request.client else "")
    return get_email_scheduler().set_config(**req)

@router.post("/email-schedule/test")
async def test_email():
    from ..utils.email_scheduler import get_email_scheduler
    return {"result": get_email_scheduler().send_test()}


# ---- 数据脱敏 ----

@router.get("/masking/config")
async def get_masking_config():
    from ..utils.data_masking import get_masker
    return get_masker().get_config()

@router.post("/masking/config")
async def set_masking_config(req: dict, request: Request):
    from ..utils.data_masking import get_masker
    masker = get_masker()
    table = req.get("table", "")
    column = req.get("column", "")
    rule = req.get("rule", "")
    if not table or not column:
        raise HTTPException(status_code=400, detail="table and column required")
    masker.set_config(table, column, rule)
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更",
          f"脱敏规则: {table}.{column} \u2192 {rule if rule else '取消'}",
          request.client.host if request.client else "")
    return {"status": "ok"}

@router.post("/masking/detect")
async def detect_masking(req: dict):
    from ..utils.data_masking import get_masker
    columns = req.get("columns", [])
    rows = req.get("rows", [])
    return {"detected": get_masker().auto_detect(columns, rows)}


# ---- 自然语言报告 ----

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


# ---- 操作日志 ----

@router.get("/audit-log")
async def get_audit_log(action: str = "", limit: int = 100, offset: int = 0):
    from ..utils.audit_log import get_audit_log
    return [e.to_dict() for e in get_audit_log().list(limit=limit, action=action)[offset:offset + limit]]


@router.get("/audit-log/actions")
async def get_audit_actions():
    """返回已有的操作类型列表（含颜色和计数），供前端筛选按钮使用。"""
    from ..utils.audit_log import get_action_types
    return get_action_types()


# ---- 业务看板 ----

@router.get("/boards")
async def list_boards(limit: int = 50, offset: int = 0):
    from ..utils.board_store import get_board_store
    boards = get_board_store().list_boards()
    return [b.to_dict() for b in boards[offset:offset + limit]]

@router.post("/boards")
async def create_board(req: dict, request: Request):
    from ..utils.board_store import get_board_store
    b = get_board_store().create_board(req.get("name", "新看板"))
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "看板管理", f"创建看板: {b.name} (id={b.id})",
          request.client.host if request.client else "")
    return b.to_dict()

@router.delete("/boards/{bid}")
async def delete_board(bid: str, request: Request):
    from ..utils.board_store import get_board_store
    if get_board_store().delete_board(bid):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "看板管理", f"删除看板: id={bid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="看板不存在")

@router.post("/boards/{bid}/cards")
async def add_board_card(bid: str, req: dict, request: Request):
    from ..utils.board_store import get_board_store
    card = get_board_store().add_card(bid,
        question=req.get("question", ""), sql=req.get("sql", ""),
        chart_type=req.get("chart_type", "bar"),
        x_col=req.get("x_col", 0), y_col=req.get("y_col", 1))
    if card:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "看板管理",
              f"添加卡片: bid={bid}, cid={card.id}, question={req.get('question', '')[:50]}",
              request.client.host if request.client else "")
        return card.to_dict()
    raise HTTPException(status_code=404, detail="看板不存在")

@router.put("/boards/{bid}")
async def update_board(bid: str, req: dict, request: Request):
    from ..utils.board_store import get_board_store
    if get_board_store().update_board(bid, **req):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "看板管理", f"更新看板: id={bid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="看板不存在")

@router.put("/boards/{bid}/cards/{cid}")
async def update_board_card(bid: str, cid: str, req: dict, request: Request):
    from ..utils.board_store import get_board_store
    if get_board_store().update_card(bid, cid, **req):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "看板管理", f"更新卡片: bid={bid}, cid={cid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="卡片不存在")

@router.delete("/boards/{bid}/cards/{cid}")
async def delete_board_card(bid: str, cid: str, request: Request):
    from ..utils.board_store import get_board_store
    if get_board_store().delete_card(bid, cid):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "看板管理", f"删除卡片: bid={bid}, cid={cid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="卡片不存在")

@router.put("/boards/{bid}/reorder")
async def reorder_cards(bid: str, req: dict, request: Request):
    from ..utils.board_store import get_board_store
    if get_board_store().reorder_cards(bid, req.get("card_ids", [])):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "看板管理",
              f"卡片排序: bid={bid}, count={len(req.get('card_ids', []))}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="看板不存在")


# ---- 多轮对话 ----

@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations():
    """列出所有对话会话（按更新时间倒序）。"""
    store = _get_conversation_store()
    convs = store.list_all()
    return [
        ConversationOut(
            id=c.id, title=c.title, created_at=c.created_at,
            updated_at=c.updated_at, turn_count=store.count_turns(c.id),
        )
        for c in convs
    ]


@router.post("/conversations", response_model=ConversationOut)
async def create_conversation():
    """创建新对话。"""
    store = _get_conversation_store()
    conv = store.create()
    return ConversationOut(
        id=conv.id, title=conv.title, created_at=conv.created_at,
        updated_at=conv.updated_at, turn_count=0,
    )


@router.get("/conversations/{conv_id}", response_model=ConversationDetailOut)
async def get_conversation(conv_id: str):
    """获取对话详情（含所有轮次）。"""
    store = _get_conversation_store()
    conv = store.get(conv_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    turns = store.get_all_turns(conv_id)
    return ConversationDetailOut(
        id=conv.id, title=conv.title, created_at=conv.created_at,
        updated_at=conv.updated_at,
        turns=[ConversationTurnOut(**t.to_dict()) for t in turns],
    )


@router.delete("/conversations/{conv_id}")
async def delete_conversation(conv_id: str):
    """删除对话及其所有轮次。"""
    store = _get_conversation_store()
    if store.delete(conv_id):
        return {"status": "deleted", "id": conv_id}
    raise HTTPException(status_code=404, detail="Conversation not found")


@router.delete("/conversations")
async def clear_all_conversations():
    """批量删除所有对话。"""
    store = _get_conversation_store()
    convs = store.list_all()
    count = 0
    for c in convs:
        if store.delete(c.id):
            count += 1
    logger.info(f"已删除 {count} 个对话")
    return {"status": "ok", "deleted": count}


@router.put("/conversations/{conv_id}")
async def update_conversation_title(conv_id: str, req: ConversationUpdateRequest):
    """更新对话标题。"""
    store = _get_conversation_store()
    conv = store.get(conv_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    store.update_title(conv_id, req.title)
    return {"status": "ok", "id": conv_id, "title": req.title}


# ---- 标注平台 ----

@router.get("/annotations", response_model=AnnotationListOut)
async def list_annotations(
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    search: str = "",
    min_rating: int = 0,
):
    """列出标注记录（支持按状态、评分过滤）。"""
    store = _get_annotation_store()
    entries = store.list_all(limit=limit, offset=offset, status=status, search=search, min_rating=min_rating)
    return AnnotationListOut(
        entries=[AnnotationOut(**e.to_dict()) for e in entries],
        total=store.count(status=status),
        stats=store.stats(),
    )


@router.post("/annotations", response_model=AnnotationOut)
async def create_annotation(req: AnnotationCreate, request: Request):
    """创建标注记录（从查询结果提交待审核）。"""
    store = _get_annotation_store()
    entry = store.add(question=req.question, original_sql=req.original_sql, tags=req.tags)
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "标注管理",
          f"创建标注: {entry.id}, question={req.question[:50]}...",
          request.client.host if request.client else "")
    return AnnotationOut(**entry.to_dict())


@router.put("/annotations/{entry_id}", response_model=AnnotationOut)
async def update_annotation(entry_id: str, req: AnnotationUpdate, request: Request):
    """更新标注（修正 SQL、评分、审核状态）。"""
    store = _get_annotation_store()
    kwargs = {k: v for k, v in req.model_dump().items() if v is not None}
    if not kwargs:
        raise HTTPException(status_code=400, detail="No fields to update")
    entry = store.update(entry_id, **kwargs)
    if entry is None:
        raise HTTPException(status_code=404, detail="Annotation not found")
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "标注管理",
          f"更新标注: {entry_id}, status={entry.status}",
          request.client.host if request.client else "")
    return AnnotationOut(**entry.to_dict())


@router.delete("/annotations/{entry_id}")
async def delete_annotation(entry_id: str, request: Request):
    """删除标注记录。"""
    store = _get_annotation_store()
    if store.delete(entry_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "标注管理", f"删除标注: id={entry_id}",
              request.client.host if request.client else "")
        return {"status": "deleted", "id": entry_id}
    raise HTTPException(status_code=404, detail="Annotation not found")


@router.get("/annotations/export")
async def export_annotations(status: str | None = None):
    """导出标注数据为 fine-tuning 格式 (JSONL compatible)。

    默认只导出 approved + corrected 状态的记录。
    """
    store = _get_annotation_store()
    status_list = [s.strip() for s in status.split(",")] if status else None
    data = store.export_training_data(status_filter=status_list)
    return {"count": len(data), "data": data}


# ---- 监控大盘 & 报表 ----

@router.get("/stats/dashboard", response_model=DashboardOut)
async def dashboard():
    """完整监控仪表盘数据。"""
    agg = _get_stats_aggregator()
    return DashboardOut(**agg.dashboard())


@router.get("/stats/overview")
async def stats_overview():
    """核心指标总览。"""
    agg = _get_stats_aggregator()
    return agg.overview()


@router.get("/stats/daily")
async def stats_daily(days: int = 30):
    """每日查询趋势。"""
    agg = _get_stats_aggregator()
    return agg.daily_trend(days=min(days, settings.stats_max_trend_days))


@router.get("/stats/tables")
async def stats_top_tables(limit: int = 10):
    """最常查询的表。"""
    agg = _get_stats_aggregator()
    return agg.top_tables(limit=min(limit, settings.stats_top_tables_limit))


# ---- Few-shot 管理 ----

@router.get("/examples")
async def list_examples(tag: str | None = None):
    """列出所有 few-shot 示例。"""
    store = _get_fewshot_store()
    if tag:
        return [e.to_dict() for e in store.search_by_tag(tag)]
    return [e.to_dict() for e in store.list_all()]


@router.post("/examples")
async def add_example(req: TrainExampleRequest, request: Request):
    """添加单条 few-shot 示例。"""
    store = _get_fewshot_store()
    retriever = _get_fewshot_retriever()
    example = FewShotExample(
        question=req.question,
        sql=req.sql,
        description=req.description,
        tags=[req.tag] if req.tag else [],
    )
    store.add(example)
    store.save()
    await retriever.add_example(example)
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "示例管理", f"添加示例: {example.id}, question={req.question[:50]}...",
          request.client.host if request.client else "")
    return {"status": "ok", "id": example.id}


@router.post("/examples/batch")
async def add_examples_batch(req: TrainBatchRequest, request: Request):
    """批量添加 few-shot 示例。"""
    store = _get_fewshot_store()
    retriever = _get_fewshot_retriever()
    examples = [
        FewShotExample(
            question=ex.question,
            sql=ex.sql,
            tags=[req.tag] if req.tag else [],
        )
        for ex in req.examples
    ]
    store.add_batch(examples)
    store.save()
    await retriever.build_index(examples)
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "示例管理", f"批量添加示例: {len(examples)} 条",
          request.client.host if request.client else "")
    return {"status": "ok", "count": len(examples)}


@router.delete("/examples/{example_id}")
async def delete_example(example_id: str, request: Request):
    """删除一条 few-shot 示例。"""
    store = _get_fewshot_store()
    if store.remove(example_id):
        store.save()
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "示例管理", f"删除示例: id={example_id}",
              request.client.host if request.client else "")
        return {"status": "deleted", "id": example_id}
    raise HTTPException(status_code=404, detail="Example not found")

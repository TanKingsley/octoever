"""
共享依赖 —— 全局单例组件、租户缓存、Schema 索引。
被 routes 下各子模块导入，避免循环依赖。
"""

from __future__ import annotations

import functools
import logging
import threading

from fastapi import Request

from ..cache import SemanticCache
from ..config import settings
from ..db.connector import DatabaseConnector
from ..db.executor import SQLExecutor
from ..fewshot.retriever import FewShotRetriever
from ..fewshot.store import FewShotStore
from ..history.store import QueryHistoryStore
from ..annotation import AnnotationStore
from ..conversation.store import ConversationStore
from ..prompt.store import PromptTemplateStore
from ..stats.aggregator import StatsAggregator
from ..schema.retriever import SchemaRetriever
from ..validator.sql_validator import SQLValidator
from ..llm.langchain_agent import LangChainSQLAgent

logger = logging.getLogger(__name__)

# ---- 全局单例 ----

_connector: DatabaseConnector | None = None
_lock_connector = threading.Lock()

_executor: SQLExecutor | None = None
_lock_executor = threading.Lock()

_validator: SQLValidator | None = None
_lock_validator = threading.Lock()
_validators_by_dialect: dict[str, SQLValidator] = {}
_lock_validators_dialect = threading.Lock()

_engine: LangChainSQLAgent | None = None
_embedding_provider: Any = None


def get_tenant(request: Request) -> str:
    """从请求上下文提取 tenant_id（由 TenantMiddleware 注入）。

    首次命中某租户时，延迟启动该租户的后台任务。
    """
    tenant_id = request.scope.get("tenant_id", "default")
    from octoever.tenant import ensure_tenant_active
    ensure_tenant_active(tenant_id)
    return tenant_id


def fix_llm_json(text: str) -> str:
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
        start = i + m.start()
        value_start = start + len(m.group())
        result.append(text[i:value_start])
        j = value_start
        depth = 1
        while j < len(text) and depth > 0:
            if text[j] == '\\' and j + 1 < len(text):
                j += 2
                continue
            if text[j] == '"':
                depth -= 1
            j += 1
        body_content = text[value_start:j - 1]
        result.append(body_content.replace('"', '“').replace('“', '“'))
        result.append('"')
        i = j
    return "".join(result)


def insight_to_text(insight: str) -> str:
    """将 JSON/Markdown 格式的洞察转换为纯文本摘要。"""
    if not insight:
        return ""
    insight = insight.strip()
    if insight.startswith("{"):
        try:
            import json as _json
            obj = _json.loads(insight)
            parts = []
            for k, v in obj.items():
                if isinstance(v, str) and v:
                    parts.append(f"{k}: {v[:200]}")
            return "; ".join(parts[:5]) if parts else insight[:200]
        except Exception:
            pass
    clean = insight.replace("#", "").replace("*", "").replace("`", "")
    return clean[:300]


# ---- 全局单例获取 ----

def get_connector() -> DatabaseConnector:
    global _connector
    if _connector is None:
        with _lock_connector:
            if _connector is None:
                _connector = DatabaseConnector()
    return _connector


def get_executor() -> SQLExecutor:
    global _executor
    if _executor is None:
        with _lock_executor:
            if _executor is None:
                _executor = SQLExecutor(get_connector().engine)
    return _executor


def get_validator(dialect: str | None = None) -> SQLValidator:
    """获取校验器：无方言用共享实例，有方言按 dialect 缓存。"""
    global _validator
    if dialect is None:
        if _validator is None:
            with _lock_validator:
                if _validator is None:
                    _validator = SQLValidator()
        return _validator

    key = dialect.lower()
    if key not in _validators_by_dialect:
        with _lock_validators_dialect:
            if key not in _validators_by_dialect:
                _validators_by_dialect[key] = SQLValidator(dialect=dialect)
    return _validators_by_dialect[key]


def get_engine() -> LangChainSQLAgent:
    global _engine
    if _engine is None:
        _engine = LangChainSQLAgent(mode=settings.sql_gen_mode)
    return _engine


def get_embedding_provider() -> Any:
    global _embedding_provider
    if _embedding_provider is None:
        from ..embedding import create_embedding_provider as _cep
        _embedding_provider = _cep()
    return _embedding_provider


# ---- 租户级 LRU 缓存 ----

_TENANT_CACHE_MAXSIZE = 64


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_schema_retriever_cached(tid: str) -> SchemaRetriever:
    return SchemaRetriever(provider=get_embedding_provider(), tenant_id=tid)


def get_schema_retriever(tid: str = "default") -> SchemaRetriever:
    return _get_schema_retriever_cached(tid)


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_fewshot_store_cached(tid: str) -> FewShotStore:
    s = FewShotStore(tenant_id=tid)
    s.load()
    return s


def get_fewshot_store(tid: str = "default") -> FewShotStore:
    return _get_fewshot_store_cached(tid)


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_fewshot_retriever_cached(tid: str) -> FewShotRetriever:
    return FewShotRetriever(store=get_fewshot_store(tid), tenant_id=tid)


def get_fewshot_retriever(tid: str = "default") -> FewShotRetriever:
    return _get_fewshot_retriever_cached(tid)


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_cache_cached(tid: str) -> SemanticCache:
    return SemanticCache(provider=get_schema_retriever(tid).provider, tenant_id=tid)


def get_cache(tid: str = "default") -> SemanticCache | None:
    if not settings.cache_enabled:
        return None
    return _get_cache_cached(tid)


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_history_store_cached(tid: str) -> QueryHistoryStore:
    return QueryHistoryStore(tenant_id=tid)


def get_history_store(tid: str = "default") -> QueryHistoryStore:
    return _get_history_store_cached(tid)


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_annotation_store_cached(tid: str) -> AnnotationStore:
    return AnnotationStore(tenant_id=tid)


def get_annotation_store(tid: str = "default") -> AnnotationStore:
    return _get_annotation_store_cached(tid)


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_conversation_store_cached(tid: str) -> ConversationStore:
    return ConversationStore(tenant_id=tid)


def get_conversation_store(tid: str = "default") -> ConversationStore:
    return _get_conversation_store_cached(tid)


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_prompt_store_cached(tid: str) -> PromptTemplateStore:
    return PromptTemplateStore(tenant_id=tid)


def get_prompt_store(tid: str = "default") -> PromptTemplateStore:
    return _get_prompt_store_cached(tid)


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_stats_aggregator_cached(tid: str) -> StatsAggregator:
    return StatsAggregator(
        history_store=get_history_store(tid),
        cache=get_cache(tid),
        annotation_store=get_annotation_store(tid),
    )


def get_stats_aggregator(tid: str = "default") -> StatsAggregator:
    return _get_stats_aggregator_cached(tid)


# ---- 资源管理 ----

def shutdown_resources() -> None:
    """优雅关闭所有已初始化的资源（供 lifespan shutdown 调用）。"""
    global _connector, _executor, _engine
    # 数据库连接池
    if _connector is not None and _connector._engine is not None:
        try:
            _connector._engine.dispose()
        except Exception as e:
            logger.warning(f"释放数据库连接池失败: {e}")
    # LLM 引擎（httpx 客户端）
    if _engine is not None:
        try:
            _engine.close()
        except Exception as e:
            logger.warning(f"释放 LLM 引擎资源失败: {e}")
    # Embedding 提供者（ThreadPoolExecutor）
    if _embedding_provider is not None:
        try:
            _embedding_provider.close()
        except Exception as e:
            logger.warning(f"释放 Embedding 资源失败: {e}")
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


# ---- Schema 索引 ----

_SCHEMA_INDEXED: dict[str, bool] = {}


def reset_schema_index(tid: str = "default") -> None:
    """强制重建 Schema 索引（数据库结构变更后调用）。"""
    _SCHEMA_INDEXED.pop(tid, None)


async def ensure_schema_indexed(tid: str = "default"):
    """确保 schema 已向量索引，返回 SchemaRetriever。"""
    retriever = get_schema_retriever(tid)
    if not _SCHEMA_INDEXED.get(tid):
        connector = get_connector()
        tables = connector.get_all_tables_info()
        if tables:
            await retriever.index_tables(tables)
            _SCHEMA_INDEXED[tid] = True
    return retriever


def quote_identifier(name: str) -> str:
    """安全引用 SQL 标识符（表名/列名），只允许字母数字下划线。

    使用 SQLAlchemy quoted_name 进行方言感知的引号包裹，
    防止 SQL 注入。仅允许标准 SQL 标识符字符。
    """
    import re
    from sqlalchemy.sql import quoted_name as _quoted_name
    if not name or not re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', name):
        raise ValueError(f"Invalid identifier: {name}")
    return str(_quoted_name(name, quote=True))


# ---- User Store（共享实例，auth 和 admin 共用） ----
import threading as _threading_deps
from ..auth import UserStore as _UserStoreType

_user_store: _UserStoreType | None = None
_lock_user = _threading_deps.Lock()

def get_user_store() -> _UserStoreType:
    global _user_store
    if _user_store is None:
        with _lock_user:
            if _user_store is None:
                _user_store = _UserStoreType()
    return _user_store


def audit_action(request: Request, action: str, detail: str) -> None:
    """记录操作审计。自动从 request.scope 提取用户和 IP。"""
    from ..utils.audit_log import audit
    audit(
        request.scope.get("username", ""),
        action,
        detail,
        request.client.host if request.client else "",
    )

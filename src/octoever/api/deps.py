"""
共享依赖 —— 全局单例组件、租户缓存、Schema 索引。
被 routes 下各子模块导入，避免循环依赖。
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import logging
import re
import threading
import time

from fastapi import Request

from ..cache import SemanticCache
from ..config import settings
from ..db import tenant_connector as _tenant_connector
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

_engine: dict[str, LangChainSQLAgent] = {}
_engine_lock = threading.Lock()

_validator: SQLValidator | None = None
_lock_validator = threading.Lock()
_validators_by_dialect: dict[str, SQLValidator] = {}
_lock_validators_dialect = threading.Lock()

_embedding_provider: Any = None
_embedding_provider_lock = threading.Lock()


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
            # 卡片结构 {"cards":[{"title","body"}]} → 拼成「**标题**\n正文」段落
            cards = obj.get("cards") if isinstance(obj, dict) else None
            if isinstance(cards, list):
                parts = []
                for c in cards:
                    if not isinstance(c, dict):
                        continue
                    title = str(c.get("title") or "").strip()
                    body = c.get("body") or ""
                    if isinstance(body, list):
                        body = "\n".join(str(x).strip() for x in body)
                    body = str(body).strip()
                    parts.append(f"**{title}**\n{body}" if title else body)
                if parts:
                    return "\n\n".join(p for p in parts if p)[:2000]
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

def get_connector(tenant_id: str = "default", datasource_id: str | None = None, db_name: str | None = None,
                  db_names: list[str] | None = None) -> DatabaseConnector:
    """获取某空间/数据源/库名的业务库连接（空间级单例，见 db.tenant_connector）。

    db_names ≥2 时进入多库模式：返回服务器级连接（无默认库），可跨库访问 `db.table`。
    """
    return _tenant_connector.get_connector(tenant_id, datasource_id, db_name, db_names)


def get_schema_whitelist(tid: str = "default") -> tuple[set[str], dict[str, set[str]]]:
    """表名/字段校验白名单（与管线 Step 6 `pipeline.py:805-814` 同源同参）。

    ⚠️ 用的是**空间级默认作用域**（不限定 datasource / db）—— 因为调用方（问题库收藏）
    **没有「来自哪个数据源/库」字段**，还原不出它当初生成时的作用域。所以调用方
    **只能把这个白名单的差异当警告、不能当拒收理由**（多库空间下会假阴性）。

    读不到 schema 一律返回**空集合** ⇒ 调用方的表/字段校验自动跳过（`SQLValidator.validate`
    里 `if table_names:` / `if schema_columns:` 两个分支都不进，退化成纯语法校验）——
    与 8b 一致，**不 fail-closed**：不能因为一次连接抖动就拒收人审过的样本。
    """
    table_names: set[str] = set()
    schema_columns: dict[str, set[str]] = {}
    try:
        for _t in get_connector(tid).get_all_tables_info():
            table_names.add(_t.qualified_name)
            schema_columns.setdefault(_t.qualified_name.lower(), set()).update(
                (c.get("name") or "").lower() for c in _t.columns
            )
    except Exception as e:  # noqa: BLE001
        logger.warning(f"读取 schema 白名单失败，本次跳过表/字段校验: {e}")
    return table_names, schema_columns


def get_executor(tenant_id: str = "default", datasource_id: str | None = None, db_name: str | None = None,
                 db_names: list[str] | None = None) -> SQLExecutor:
    """获取某空间/数据源/库名的业务库 SQL 执行器（空间级单例）。"""
    return _tenant_connector.get_executor(tenant_id, datasource_id, db_name, db_names)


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


def get_engine(tenant_id: str = "default", datasource_id: str | None = None, db_name: str | None = None,
               db_names: list[str] | None = None) -> LangChainSQLAgent:
    """获取某空间/数据源/库名的 LLM SQL 引擎（空间级单例，绑定其业务库 URL）。

    多库时连接服务器级 URL（无默认库），键含多库集合哈希。
    """
    _db, _names = _tenant_connector.resolve_db_scope(db_name, db_names)
    if _names:
        key = f"{tenant_id}\0{datasource_id or ''}\0{_tenant_connector._multi_db_key(_names)}"
    else:
        key = f"{tenant_id}\0{datasource_id or ''}\0{db_name or ''}"
    with _engine_lock:
        eng = _engine.get(key)
        if eng is None:
            url = _tenant_connector.resolve_datasource_url(tenant_id, datasource_id, _db)
            eng = LangChainSQLAgent(database_url=url, mode=settings.sql_gen_mode)
            _engine[key] = eng
        return eng


def get_embedding_provider() -> Any:
    global _embedding_provider
    if _embedding_provider is None:
        with _embedding_provider_lock:
            if _embedding_provider is None:
                from ..embedding import create_embedding_provider as _cep
                _embedding_provider = _cep()
    return _embedding_provider


# ---- 租户级 LRU 缓存 ----

_TENANT_CACHE_MAXSIZE = 64


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_schema_retriever_cached(tid: str, ds: str, db: str, dbsig: str, dbnames: tuple = ()) -> SchemaRetriever:
    if dbsig:
        return SchemaRetriever(provider=get_embedding_provider(), tenant_id=tid, datasource_id=ds,
                               db_names=list(dbnames))
    return SchemaRetriever(provider=get_embedding_provider(), tenant_id=tid, datasource_id=ds, db_name=db)


def get_schema_retriever(tid: str = "default", datasource_id: str | None = None, db_name: str | None = None,
                         db_names: list[str] | None = None) -> SchemaRetriever:
    _db, _names = _tenant_connector.resolve_db_scope(db_name, db_names)
    if _names:
        return _get_schema_retriever_cached(tid, datasource_id or "", "", _tenant_connector._multi_db_key(_names), tuple(_names))
    return _get_schema_retriever_cached(tid, datasource_id or "", _db or "", "", ())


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
def _get_cache_cached(tid: str, ds: str, db: str, dbsig: str, dbnames: tuple = (),
                      ontology: bool = False) -> SemanticCache:
    if dbsig:
        ret = get_schema_retriever(tid, ds, None, list(dbnames))
        return SemanticCache(provider=ret.provider, tenant_id=tid, datasource_id=ds,
                             db_names=list(dbnames), ontology=ontology)
    ret = get_schema_retriever(tid, ds, db)
    return SemanticCache(provider=ret.provider, tenant_id=tid, datasource_id=ds,
                         db_name=db, ontology=ontology)


def get_cache(tid: str = "default", datasource_id: str | None = None, db_name: str | None = None,
              db_names: list[str] | None = None, ontology: bool = False) -> SemanticCache | None:
    if not settings.cache_enabled:
        return None
    _db, _names = _tenant_connector.resolve_db_scope(db_name, db_names)
    if _names:
        return _get_cache_cached(tid, datasource_id or "", "", _tenant_connector._multi_db_key(_names),
                                 tuple(_names), ontology)
    return _get_cache_cached(tid, datasource_id or "", _db or "", "", (), ontology)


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


def aux_template_id(key: str, tenant_id: str) -> str:
    """辅助提示词的**模板 id**：`{key}_{md5(tenant)[:6]}`。

    🔴 **抽成独立函数是有意的**（2026-09-26）：调试工作台的提示词写面
    （`api/routes_agent.py::put_agent_prompt` / `rollback_agent_prompt`）必须往
    **同一个 id** 上写。id 公式若有第二份拷贝，漂移的形态是**"保存成功了但不生效"**：
    写面把值存进 tpl A，而 `agent/loop.py` 每轮读的是 `get_aux_prompt` 算出来的 tpl B
    —— 两边各自都"成功"，用户在界面上看到自己的新提示词，而**模型用的是旧的**，
    且没有任何报错、日志、异常。⇒ 唯一实现，读侧写侧都从这里取。

    命名空间的理由：`PromptTemplate.id` 是**全局主键**，裸 key 会跨 tenant 撞；
    id 不以 `builtin_` 开头 ⇒ 落在"可编辑"那一侧（`PromptTemplateStore.update` 对
    `BUILTIN_PRESETS` 里的 id 直接返回 `None`）。
    """
    return f"{key}_{hashlib.md5(tenant_id.encode()).hexdigest()[:6]}"


_SEED_DESC = "惰性种子化的辅助提示词，可在管理后台编辑"
_SEED_TAG_RE = re.compile(r"· seed:([0-9a-f]{12})")

#: 种子行的摘要标记：种下去时把**当时那份内置默认**的 sha1 前 12 位记进 description。
#: 之后代码里改了默认值，只要库里那份还是这个摘要，就证明**没人编辑过** ⇒ 可以自动刷新。
_SEED_TAGS_KEY_PREFIX = "· seed:"

#: 无法用摘要证明的**历史**种子（本机制上线前种子化的行）：已知旧默认值的 sha1 前 12 位。
#: 🔴 为什么要这份名单：这些行是种子化时抄下的快照，后来代码里改了默认值 ⇒ 线上一直用旧版，
#: 且**没有任何报错**（2026-10-27 实测：default 租户的 meta/rag 两行都是旧版）。
#: 逐字等于历史默认 ⇒ 一定是没人编辑过的 ⇒ 与带标记的行同等对待，直接刷成新版。
#: 新增一条：`python -c 'import hashlib;print(hashlib.sha1(旧文本.strip().encode()).hexdigest()[:12])'`
_LEGACY_SEED_TAGS: dict[str, frozenset[str]] = {
    "meta_default": frozenset({"6d81dc25f7cb"}),
    "rag_default": frozenset({"28e53f9a1421"}),
}

#: 已就"存的是旧版但判不出来"告过警的 (tenant, key)：⛔ 别每问一句刷一行日志
_seed_warned: set[tuple[str, str]] = set()


def _seed_tag(text: str) -> str:
    return hashlib.sha1((text or "").strip().encode()).hexdigest()[:12]


def _seed_description(text: str) -> str:
    return f"{_SEED_DESC}{_SEED_TAGS_KEY_PREFIX}{_seed_tag(text)}"


def _is_untouched_seed(tpl, key: str) -> bool:
    """库里这份是不是**没人编辑过的**种子快照？"""
    m = _SEED_TAG_RE.search(getattr(tpl, "description", "") or "")
    if m:
        return m.group(1) == _seed_tag(tpl.system_prompt)
    return _seed_tag(tpl.system_prompt) in _LEGACY_SEED_TAGS.get(key, frozenset())


def get_aux_prompt(tenant_id: str, key: str, fallback: str) -> str:
    """辅助提示词（meta/闲聊/agent）：从模板存储取可编辑模板，缺失则惰性种子化。

    模板 id 用 `aux_template_id(key, tenant_id)`（命名空间与理由见那个函数）。

    ⚠️ 本函数原在 `routes_query.py`，为供 `agent/loop.py` 复用而搬到 deps。
    **不能**从 routes_query import 它：agent 包的 import 白名单只放行
    `api.{pipeline,schemas,deps}`（见 tests/test_agent_tools.py），
    放行 routes_query 会把 1500 行的 HTTP 模块拖进 agent 的 import 图。
    搬到这里两边共用同一份实现，避免模板 id 命名空间在两处各写一遍而漂移。

    🔴 2026-10-27：种子化后**代码里改默认值对已有租户不生效**，而且是静默的
    （`system_prompt` 一存在就直接返回）。现在种子行带摘要标记，读时比对：
    - 内容与内置默认一致 → 直接用；
    - 摘要对得上 / 命中已知历史默认 → **自动刷成新版**（旧值进版本历史，可回滚）；
    - 对不上 → 判定为**用户编辑过**，一个字都不动，并告警一次让管理员来核。
    """
    store = get_prompt_store(tenant_id)
    if store is None:
        return fallback
    tpl_id = aux_template_id(key, tenant_id)
    try:
        tpl = store.get(tpl_id)
        if tpl and tpl.system_prompt:
            stored = tpl.system_prompt
            if (stored or "").strip() == (fallback or "").strip():
                return stored
            if _is_untouched_seed(tpl, key):
                try:
                    refreshed = store.update(tpl_id, system_prompt=fallback,
                                             description=_seed_description(fallback),
                                             author="system:seed-refresh")
                    if refreshed is not None:  # None = 行没了/写不进去 ⇒ ⛔ 别谎报"已刷新"
                        logger.info(f"辅助提示词 {key}（{tenant_id}）是未编辑过的旧种子，已自动刷新为内置默认")
                    return fallback
                except Exception as e:  # noqa: BLE001 刷新失败只影响"用不用新版"，不挡问答
                    logger.warning(f"辅助提示词 {key} 自动刷新失败，继续用旧版: {e}")
                    return stored
            if (tenant_id, key) not in _seed_warned:
                _seed_warned.add((tenant_id, key))
                logger.warning(
                    f"辅助提示词 {key}（{tenant_id}）与内置默认不一致，且无法判定是否为旧版种子"
                    f"（可能被编辑过）⇒ 保持现状。如需新版，请在管理后台核对。"
                )
            return stored
        store.create_with_id(tpl_id, name=f"{key}（系统辅助·可编辑）",
                             system_prompt=fallback,
                             description=_seed_description(fallback),
                             is_default=False)
    except Exception as e:  # noqa: BLE001 —— 模板存储任何故障都只该降级成内置兜底，绝不能挡住问答
        logger.warning(f"辅助模板 {key} 读取/种子化失败，用内置兜底: {e}")
    return fallback


@functools.lru_cache(maxsize=_TENANT_CACHE_MAXSIZE)
def _get_stats_aggregator_cached(tid: str) -> StatsAggregator:
    # 🔴 缓存走**工厂**不是现值：`get_cache()` 会建 chroma 集合（进程内首次 ~600ms），
    # 而聚合器上只有 `cache_stats()` 用它 —— 各 stats 端点与大屏的 nl2sql 块都不该替它
    # 付这笔钱。见 `stats/aggregator.py::StatsAggregator.__init__` 的说明。
    return StatsAggregator(
        history_store=get_history_store(tid),
        cache_factory=functools.partial(get_cache, tid),
        annotation_store=get_annotation_store(tid),
    )


def get_stats_aggregator(tid: str = "default") -> StatsAggregator:
    return _get_stats_aggregator_cached(tid)


# ---- 资源管理 ----

def shutdown_resources() -> None:
    """优雅关闭所有已初始化的资源（供 lifespan shutdown 调用）。"""
    # 数据库连接池（所有租户）
    _tenant_connector.dispose_all()
    # LLM 引擎（所有租户，httpx 客户端）
    for eng in _engine.values():
        try:
            eng.close()
        except Exception as e:
            logger.warning(f"释放 LLM 引擎资源失败: {e}")
    _engine.clear()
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

# D6：索引标记带 TTL + 上限 + 并发锁。值 = (置位时刻, 已验证表集合)：
# - TTL 内且表集合未变 → 跳过 Chroma 集合比对（落库频繁时省去每轮 Chroma 往返）；
# - 超 TTL / 表集合变了 → 走全量内省 + 比对 + 必要时重建；
# - 上限防止「租户×数据源×库」组合键无限增长（此前无 TTL/上限，键只增不删）；
# - 并发首查双重建：同 key 判定/重建用进程内 asyncio.Lock 串行化（分布式一致性
#   本就无法用进程内 dict 达成，TTL + 每次真重建兜底，跨进程漂移可自愈）。
_SCHEMA_INDEX_TTL_SECONDS = 300
_SCHEMA_INDEX_MAX_KEYS = 512
_SCHEMA_INDEXED: dict[str, tuple[float, frozenset[str]]] = {}
_SCHEMA_INDEX_LOCK = asyncio.Lock()


def _schema_mark(ds_key: str, table_names: frozenset[str]) -> None:
    """记录某 key 已索引：置位时刻 + 已验证表集合，并逐出超上限的最旧键。"""
    _SCHEMA_INDEXED[ds_key] = (time.monotonic(), table_names)
    if len(_SCHEMA_INDEXED) > _SCHEMA_INDEX_MAX_KEYS:
        # dict 保持插入序，超上限逐出最旧一条
        _SCHEMA_INDEXED.pop(next(iter(_SCHEMA_INDEXED)), None)


def _schema_fresh_hit(ds_key: str, db_names: frozenset[str]) -> bool:
    """TTL 内且表集合与上次验证一致 → 索引无需再比对（省 Chroma 往返）。"""
    hit = _SCHEMA_INDEXED.get(ds_key)
    if not hit:
        return False
    ts, names = hit
    return time.monotonic() - ts < _SCHEMA_INDEX_TTL_SECONDS and names == db_names


def reset_schema_index(tid: str = "default", datasource_id: str | None = None, db_name: str | None = None,
                       db_names: list[str] | None = None) -> None:
    """强制重建 Schema 索引（数据库结构变更后调用）。多库时按 db 集合哈希清对应键。"""
    _db, _names = _tenant_connector.resolve_db_scope(db_name, db_names)
    key = f"{tid}\0{datasource_id or ''}\0{_tenant_connector._multi_db_key(_names) if _names else (_db or '')}"
    _SCHEMA_INDEXED.pop(key, None)


def reset_schema_index_for_datasource(tid: str = "default", datasource_id: str | None = None) -> None:
    """清除某数据源所有库的 Schema 索引（数据源增删改后调用）。

    实例级数据源可索引多个库，键为 f"{tid}\0{ds}\0{db}"，需按前缀整体清。
    """
    prefix = f"{tid}\0{datasource_id or ''}\0"
    for k in [k for k in _SCHEMA_INDEXED if k.startswith(prefix)]:
        _SCHEMA_INDEXED.pop(k, None)


async def ensure_schema_indexed(tid: str = "default", datasource_id: str | None = None, db_name: str | None = None,
                                db_names: list[str] | None = None):
    """确保 schema 已向量索引，且与当前库表集合一致，返回 SchemaRetriever。

    db_names ≥2 时走多库分支（跨库内省 + 限定名集合比对）。单库行为与现状一致：
    一致性检查对比「已索引表名集合」与「当前库表名集合」，
    不一致（新增表 / 删除表 / 残留过期记录 / 索引为空）时自动清空重建。
    重建走 clear+index 而非 upsert，防止陈旧/演示表残留污染检索结果。

    D6：TTL 内且表集合一致的稳态请求直接短路（省 Chroma 集合比对往返）；
    判定/重建经进程内 asyncio.Lock 串行，杜绝并发首查双重建。
    """
    _db, _names = _tenant_connector.resolve_db_scope(db_name, db_names)
    if _names:
        return await _ensure_schema_indexed_multi(tid, datasource_id, _names)

    ds_key = f"{tid}\0{datasource_id or ''}\0{db_name or ''}"
    retriever = get_schema_retriever(tid, datasource_id, db_name)
    connector = get_connector(tid, datasource_id, db_name)
    db_tables = connector.get_all_tables_info()
    # 业务表白名单：数据源已配置范围时，只索引范围内表（未勾选表不进检索、不用于生成 SQL）
    if datasource_id:
        from ..utils.datasource_store import get_datasource_store
        scope = get_datasource_store().get_table_scope(tid, datasource_id, db_name)
        if scope is not None:
            db_tables = [t for t in db_tables if t.name in scope]
    db_names = frozenset(t.name for t in db_tables)

    async with _SCHEMA_INDEX_LOCK:
        # TTL 内且表集合与上次验证一致 → 索引必然一致，直接复用
        if _schema_fresh_hit(ds_key, db_names):
            return retriever

        try:
            indexed = retriever.get_indexed_table_names()
        except Exception as e:
            logger.warning(f"[{ds_key}] 读取已索引表清单失败，将重建: {e}")
            indexed = None

        if not db_tables:
            # 库无表：清掉陈旧索引，避免污染（空库查询走 fallback DDL）
            if indexed:
                logger.warning(f"[{ds_key}] 库无表但索引残留 {len(indexed)} 张，清空索引")
                retriever.clear_index()
            _schema_mark(ds_key, frozenset())
            return retriever

        # 首次进程内查询（键未置位）或与库不一致 → 重建；否则仅刷新 TTL 标记
        if ds_key not in _SCHEMA_INDEXED or indexed != db_names:
            logger.info(f"[{ds_key}] Schema 索引与库不一致（索引 {len(indexed or set())} 张 vs 库 {len(db_names)} 张），重建")
            await retriever.rebuild_index(db_tables)
        _schema_mark(ds_key, db_names)
    return retriever


async def _ensure_schema_indexed_multi(tid: str, datasource_id: str | None, names: list[str]):
    """多库模式：跨库内省全部选中库的表，按每表 db_name 套业务表白名单后建索引。

    索引表名用 `db.table` 限定名（Chroma 元数据 table_name 存限定名），
    一致性比对对象为限定名集合；键含多库集合哈希 → 选择变更即新索引，无脏命中。
    D6：与单库同语义——TTL 内集合一致直接短路 + 锁串行防双重建。
    """
    ds_key = f"{tid}\0{datasource_id or ''}\0{_tenant_connector._multi_db_key(names)}"
    retriever = get_schema_retriever(tid, datasource_id, None, names)
    connector = get_connector(tid, datasource_id, None, names)
    db_tables = connector.get_multi_db_tables_info(names)
    if datasource_id:
        from ..utils.datasource_store import get_datasource_store
        store = get_datasource_store()
        filtered: list = []
        for t in db_tables:
            scope = store.get_table_scope(tid, datasource_id, t.db_name)
            if scope is None or t.name in scope:
                filtered.append(t)
        db_tables = filtered
    db_names = frozenset(t.qualified_name for t in db_tables)

    async with _SCHEMA_INDEX_LOCK:
        if _schema_fresh_hit(ds_key, db_names):
            return retriever

        try:
            indexed = retriever.get_indexed_table_names()
        except Exception as e:
            logger.warning(f"[{ds_key}] 读取已索引表清单失败，将重建: {e}")
            indexed = None

        if not db_tables:
            # 无表：清掉陈旧索引，避免污染
            if indexed:
                logger.warning(f"[{ds_key}] 多库无表但索引残留 {len(indexed)} 张，清空索引")
                retriever.clear_index()
            _schema_mark(ds_key, frozenset())
            return retriever

        if ds_key not in _SCHEMA_INDEXED or indexed != db_names:
            logger.info(f"[{ds_key}] 多库 Schema 索引与库不一致（索引 {len(indexed or set())} 张 vs 库 {len(db_names)} 张），重建")
            await retriever.rebuild_index(db_tables)
        _schema_mark(ds_key, db_names)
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

"""
Schema 检索器 —— 基于用户问题，从向量库中检索最相关的表。

核心思路：
- 建表时将每张表的 DDL / prompt_text 做 embedding 存入 ChromaDB
- 查询时将用户问题 embedding，检索 Top-K 相关表
- 只把相关表送入 LLM prompt，减少 token 消耗
- Reranker 精排通过独立 HTTP 服务完成（进程隔离）
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import TYPE_CHECKING

import chromadb
import httpx

from ..chroma import get_chroma_client
from ..config import settings
from ..db.connector import TableInfo, split_qualified
from ..embedding import EmbeddingProvider, create_embedding_provider
from ..embedding.marker import collection_model_mismatch, stamp_collection

if TYPE_CHECKING:
    pass


#: 本体补齐最多新增几张表（召回结果本身不收窄，只补不被向量检索看见的表）。
#: 不设上限时，一条带多个 JOIN 的术语片段可能把整库表都拖进提示词。
_PREFERENCE_MAX_EXTRA = 5


def _bare_table_name(name: str) -> str:
    """`db.orders` / `` `orders` `` ⇒ `orders`（小写）。"""
    return (name or "").strip().strip("`\"[]").rsplit(".", 1)[-1].strip("`\"[]").lower()


def apply_table_preferences(
    tables: list[TableInfo],
    preferred: list[str] | None,
    lookup=None,
    *,
    max_extra: int = _PREFERENCE_MAX_EXTRA,
) -> tuple[list[TableInfo], list[TableInfo]]:
    """本体增强（实验）：语义命中的表**提前**，没被召回的表**补齐**。

    - `preferred` 为空 / `None` ⇒ 原样返回（关闭模式逐字节不变，⛔ 连顺序都不动）。
    - 只重排 + 补充，⛔ **不删除**任何已召回的表：召回面仍由向量检索决定。
    - `lookup(bare_name) -> list[TableInfo]` 返回**同名候选**：0 个 = 库里没有；
      >1 个 = 跨库同名、无法确定是哪张 ⇒ 放弃补齐（⛔ 别赌第一个，补错表比不补更糟）。

    Returns: `(ordered, extra)`，`extra` 是本次**补齐**的表（调用方据此标注来源）。
    """
    if not preferred:
        return list(tables), []

    wanted: list[str] = []
    for p in preferred:
        b = _bare_table_name(p)
        if b and b not in wanted:
            wanted.append(b)

    by_name: dict[str, list[TableInfo]] = {}
    for t in tables:
        by_name.setdefault(_bare_table_name(t.name), []).append(t)

    head: list[TableInfo] = []
    used: set[int] = set()
    for b in wanted:
        for t in by_name.get(b, []):
            if id(t) not in used:
                head.append(t)
                used.add(id(t))
    ordered = head + [t for t in tables if id(t) not in used]

    extra: list[TableInfo] = []
    if lookup is not None:
        existing = {_bare_table_name(t.name) for t in ordered}
        for b in wanted:
            if len(extra) >= max_extra:
                break
            if b in existing:
                continue
            try:
                found = list(lookup(b) or [])
            except Exception:  # noqa: BLE001  补表失败不拖垮检索
                found = []
            if len(found) != 1:
                continue
            t = found[0]
            if _bare_table_name(t.name) in existing:
                continue
            extra.append(t)
            existing.add(_bare_table_name(t.name))
    return ordered + extra, extra


# ---------------------------------------------------------------------------
# Reranker HTTP 客户端
# ---------------------------------------------------------------------------

class RerankerClient:
    """通过 HTTP 调用独立 Reranker 服务进行精排。

    失败时自动降级回退到余弦距离排序，不阻塞查询。
    """

    def __init__(self, base_url: str | None = None):
        self._base_url = (base_url or settings.reranker_service_url).rstrip("/")
        self._client: httpx.Client | None = None
        self._aclient: httpx.AsyncClient | None = None

    @property
    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=httpx.Timeout(30))
        return self._client

    @property
    def _ahttp(self) -> httpx.AsyncClient:
        # AsyncClient 绑定事件循环：检索都发生在主循环（请求处理器），实例级懒加载复用即可。
        if self._aclient is None or self._aclient.is_closed:
            self._aclient = httpx.AsyncClient(timeout=httpx.Timeout(30))
        return self._aclient

    def _rerank_payload(self, question: str, docs: list[str], model: str | None) -> dict:
        payload: dict = {"pairs": [(question, doc) for doc in docs]}
        if model:
            payload["model"] = model
        return payload

    def models(self) -> dict:
        """查询 reranker 服务已部署的模型列表（{deployed: [...], default: "..."}）。

        服务不可用时返回空列表（前端按仅默认模型处理，不阻塞配置页）。
        """
        try:
            resp = self._http.get(f"{self._base_url}/models", timeout=httpx.Timeout(5))
            if resp.status_code != 200:
                return {"deployed": [], "default": ""}
            return resp.json()
        except Exception:
            return {"deployed": [], "default": ""}

    def rerank(self, question: str, docs: list[str], model: str | None = None) -> list[float]:
        """对 (question, doc) 对打分，返回 sigmoid 归一化分数（0~1，高分 = 更相关）。

        model 可选：指定重排模型名（未部署/加载失败时服务端回退默认模型）。
        同步版本：仅供线程池（asyncio.to_thread）等非事件循环上下文使用。
        """
        try:
            resp = self._http.post(
                f"{self._base_url}/rerank",
                json=self._rerank_payload(question, docs, model),
            )
            if resp.status_code != 200:
                raise RuntimeError(f"Reranker 返回 {resp.status_code}: {resp.text[:200]}")
            return resp.json()["scores"]
        except Exception:
            raise  # 交给调用方处理

    async def aretank(self, question: str, docs: list[str], model: str | None = None) -> list[float]:
        """异步精排：await 版本，事件循环内直接调用，不再被 30s 同步 IO 阻塞。

        与 rerank 同语义（失败 raise，由调用方回退余弦排序）。用 httpx.AsyncClient 走真正的
        async IO——共享客户端实例在线程池里跑同步版会因 httpx 线程不安全而竞争。
        """
        try:
            resp = await self._ahttp.post(
                f"{self._base_url}/rerank",
                json=self._rerank_payload(question, docs, model),
            )
            if resp.status_code != 200:
                raise RuntimeError(f"Reranker 返回 {resp.status_code}: {resp.text[:200]}")
            return resp.json()["scores"]
        except Exception:
            raise  # 交给调用方处理


# ---------------------------------------------------------------------------
# SchemaRetriever
# ---------------------------------------------------------------------------

class SchemaRetriever:
    """管理 schema embedding 的存储与检索。"""

    COLLECTION_NAME = "table_schemas"

    def __init__(
        self,
        provider: EmbeddingProvider | None = None,
        persist_dir: str | None = None,
        tenant_id: str = "default",
        datasource_id: str = "",
        db_name: str = "",
        db_names: list[str] | None = None,
        enable_rerank: bool = True,
    ):
        self._provider = provider or create_embedding_provider()
        self._client = get_chroma_client(persist_dir)
        self._tenant_id = tenant_id
        self._datasource_id = datasource_id
        self._db_name = db_name
        self._db_names = db_names
        self._enable_rerank = enable_rerank
        self._reranker = RerankerClient() if enable_rerank else None
        if db_names:
            from ..db.tenant_connector import _multi_db_key
            scope = f"_m{_multi_db_key(db_names)}"
        else:
            scope = f"_{db_name or 'default'}"
        self._collection_name = f"{tenant_id}_{datasource_id or 'default'}{scope}_{self.COLLECTION_NAME}"
        self._collection = None
        self._open_collection()  # 打开（模型变更时自动重建）并打 embed_model 标记

    @property
    def provider(self) -> EmbeddingProvider:
        return self._provider

    @staticmethod
    def _table_hash(table: TableInfo) -> str:
        """为表生成唯一 ID（基于 DDL）。"""
        ddl = table.to_ddl()
        return hashlib.md5(ddl.encode()).hexdigest()[:12]

    @staticmethod
    def _is_rebuild_trigger(e: Exception) -> bool:
        """是否为需要重建集合的错误：维度不匹配，或句柄指向已被删库重建的集合。"""
        err = str(e).lower()
        return "dimension" in err or "expecting" in err or "does not exist" in err

    def _open_collection(self) -> None:
        """打开 schema 集合，确保与当前 embedding 模型一致（缓存自愈）。

        - 已存 embed_model/embed_dim 标记与当前模型不一致（换模型/维度变化）→
          旧向量数据不可用，删除重建空集合，由 ensure_schema_indexed 的一致性
          比对触发重新索引。
        - 无标记（旧集合）不主动删：维度错位由运行时被动自愈兜底。
        打开后统一打上当前 embed_model/embed_dim 标记。
        """
        self._collection = self._client.get_or_create_collection(
            name=self._collection_name,
            metadata={"hnsw:space": "cosine"},
        )
        if collection_model_mismatch(self._collection, self._provider):
            logger = logging.getLogger(__name__)
            logger.warning(
                "Schema 集合 embedding 模型已变更（现 %s / %d 维），删除重建待重新索引: %s",
                self._provider.model_name, self._provider.dimension, self._collection_name,
            )
            try:
                self._client.delete_collection(self._collection_name)
            except Exception:  # noqa: BLE001,S110  集合可能已被外部删除
                pass
            self._collection = self._client.get_or_create_collection(
                name=self._collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        stamp_collection(self._collection, self._provider)

    def _refresh_collection_if_stale(self, exc: Exception) -> bool:
        """孤儿句柄自愈：旧 Collection 句柄指向已删除的集合（外部删库重建后）。

        重新获取同名集合并替换句柄，返回 True 表示已刷新（调用方应重试一次）。
        注意：重建后的集合可能是空库，重试查询会命中空结果而非旧数据。
        """
        if "does not exist" not in str(exc).lower():
            return False
        try:
            self._open_collection()
            return True
        except Exception:
            return False

    # ---- 建索引 ----

    async def index_tables(self, tables: list[TableInfo]) -> None:
        """将所有表信息向量化存入 ChromaDB（批量编码）。"""
        if not tables:
            return

        # 批量编码：一次 embed() 调用处理所有表
        docs = [table.to_ddl() for table in tables]
        logger = logging.getLogger(__name__)
        logger.info(f"Embedding {len(docs)} tables...")
        t0 = time.perf_counter()
        embeddings = await self._provider.embed(docs)
        logger.info(f"Embedding done in {time.perf_counter()-t0:.1f}s")

        ids: list[str] = []
        metadatas: list[dict] = []

        for table in tables:
            ids.append(self._table_hash(table))
            metadatas.append({
                # 多库模式存 `db.table` 限定名（Chroma 元数据 + 一致性比对对象）；
                # 单库 db_name 为空 → qualified_name 即裸表名，行为不变。
                "table_name": table.qualified_name,
                "column_count": len(table.columns),
                "columns_json": json.dumps(table.columns),
                "fks_json": json.dumps(table.foreign_keys),
            })

        # Upsert：重复表自动更新（维度不匹配 / 集合失效时自动重建）
        try:
            self._collection.upsert(
                ids=ids, embeddings=embeddings,
                documents=docs, metadatas=metadatas,
            )
        except Exception as e:
            if self._is_rebuild_trigger(e):
                logging.getLogger(__name__).warning(f"ChromaDB 集合失效/维度不匹配，自动重建: {e}")
                self._open_collection()  # 删旧重建（含 embed_model 标记）
                self._collection.upsert(
                    ids=ids, embeddings=embeddings,
                    documents=docs, metadatas=metadatas,
                )
            else:
                raise

    def clear_index(self) -> None:
        """清空索引。"""
        self._client.delete_collection(self._collection_name)
        self._open_collection()  # 重建 + 打 embed_model 标记

    async def rebuild_index(self, tables: list[TableInfo]) -> None:
        """清空并重建索引。

        与「upsert 增量写入」不同：先清空再写入，确保索引与当前库表
        精确一致，不残留已删除/过期/演示表（陈旧记录会污染检索结果）。
        """
        self.clear_index()
        await self.index_tables(tables)

    def get_indexed_table_names(self) -> set[str]:
        """返回当前索引中已存在的表名集合（含孤儿句柄自愈）。

        供 ensure_schema_indexed 做「索引 vs 库表」一致性比对。
        """
        try:
            metas = self._collection.get(include=["metadatas"]).get("metadatas", [])
        except Exception as e:
            if not self._refresh_collection_if_stale(e):
                raise
            metas = self._collection.get(include=["metadatas"]).get("metadatas", [])
        return {m["table_name"] for m in metas if m and m.get("table_name")}

    # ---- 检索 ----

    def _visible_tables(self, tables: list[TableInfo], role: str) -> list[TableInfo]:
        """按角色裁列（检索面）。整表列全被裁 ⇒ 这张表对该角色不存在。

        🔴 必须在**精排之前**裁：精排的输入是 `to_ddl()`，不裁就等于让模型/精排
        读到隐藏列的列名与注释。策略损坏时 `load_policy` 抛 503（fail-closed）。
        """
        from ..utils.column_acl import filter_table_info_with_policy, load_policy

        policy = load_policy(self._tenant_id)
        out: list[TableInfo] = []
        for t in tables:
            visible, _keep = filter_table_info_with_policy(
                t, policy=policy, role=role,
                datasource_id=self._datasource_id or "",
                db_name=getattr(t, "db_name", "") or self._db_name or "",
            )
            if visible is not None:
                out.append(visible)
        return out

    def _preference_lookup(self, role: str | None):
        """本体补齐的查表器：小写裸表名 → 候选 `TableInfo`（已过表范围 + 列级 ACL）。

        🔴 **范围与 ACL 必须在这里裁**：补齐路径和向量召回一样会进提示词，
        漏裁等于给本体开一条绕过表白名单/列权限的后门。
        """
        from ..db.tenant_connector import get_connector
        from ..utils.datasource_store import get_datasource_store

        if self._db_names:
            connector = get_connector(self._tenant_id, self._datasource_id, None, self._db_names)
            pool = connector.get_multi_db_tables_info(self._db_names)
        else:
            connector = get_connector(self._tenant_id, self._datasource_id, self._db_name)
            pool = connector.get_all_tables_info()
        if role is not None:
            pool = self._visible_tables(pool, role)

        scope_store = get_datasource_store() if self._datasource_id else None
        scopes: dict[str, set[str] | None] = {}
        by_name: dict[str, list[TableInfo]] = {}
        for t in pool:
            dbn = getattr(t, "db_name", "") or self._db_name or ""
            if scope_store is not None:
                if dbn not in scopes:
                    scopes[dbn] = scope_store.get_table_scope(
                        self._tenant_id, self._datasource_id, dbn)
                scope = scopes[dbn]
                if scope is not None and t.name not in scope:
                    continue
            by_name.setdefault(_bare_table_name(t.name), []).append(t)
        return lambda b: by_name.get(b, [])

    async def retrieve(self, question: str, top_k: int = 5,
                       expand_fk: bool = True, role: str | None = None, *,
                       trace: dict | None = None,
                       prefer_tables: list[str] | None = None) -> list[TableInfo]:
        """根据用户问题检索最相关的表（含外键扩展）。

        Args:
            question: 用户问题
            top_k: 向量检索返回的表数量
            expand_fk: 是否自动扩展外键关联表（默认开）
            role: 列级权限角色。`None` = **不裁**（无身份上下文，行为与旧版一致）；
                  传 `""` = 最严（没传角色的调用点宁可少给一列）。
            trace: 传一个 dict 进来 ⇒ 本函数把本次召回**选了什么**填进 `trace["tables"]`
                   （表名 / 得分 / 来源 vector|fk|ontology）。⛔ **列名一律不进** ——
                   列级 ACL 的「模型看不见」是同一条纪律，日志面同样适用。
            prefer_tables: 本体增强（实验）。本次语义命中的表（小写裸名）：命中的
                   **提前**，未被召回的**补齐**（经表范围 + 列级 ACL）。`None` = 关闭，
                   行为与历史逐字节一致。

        ⚠️ 残余边界（v1 有意接受）：Chroma 里的向量是**全量列**建的，档位无法按角色
        重建 ⇒ 隐藏列仍可能把一张表**召回**进 top_k；本函数保证的是「精排与后续提示词
        只看可见列」。要做到连召回都不受影响需要逐角色索引，成本不成比例。
        """
        t0 = time.perf_counter()
        logger = logging.getLogger(__name__)
        logger.info(f"Retrieve: embedding question '{question[:30]}...'")
        query_emb = await self._provider.embed_single(question)
        logger.info(f"Retrieve: embed took {time.perf_counter()-t0:.1f}s, querying ChromaDB...")

        # count 与 query 一起放入保护块：孤儿句柄在 count 阶段就会抛 NotFound
        try:
            count = self._collection.count()
            results = self._collection.query(
                query_embeddings=[query_emb],
                n_results=top_k,
                include=["metadatas", "documents", "distances"],
            )
        except Exception as e:
            # 孤儿句柄自愈：旧句柄指向已删除的集合 → 刷新后重试一次
            if not self._refresh_collection_if_stale(e):
                raise
            count = self._collection.count()
            results = self._collection.query(
                query_embeddings=[query_emb],
                n_results=top_k,
                include=["metadatas", "documents", "distances"],
            )
        logger.info(f"Retrieve: ChromaDB query done in {time.perf_counter()-t0:.1f}s, count={count}, got {len(results.get('metadatas',[[]])[0])} results")

        # O-11：把每张表的余弦相似度留一份（集合是 `hnsw:space=cosine` ⇒ sim = 1 - distance）。
        # 只用于观测，**不参与排序**（排序仍走下面的精排 / Chroma 原序）。
        _sim_by_name: dict[str, float] = {}
        _metas = (results.get("metadatas") or [[]])[0] or []
        _dists = (results.get("distances") or [[]])[0] or []
        for _m, _d in zip(_metas, _dists):
            if _m and _m.get("table_name") is not None:
                _sim_by_name.setdefault(_m["table_name"], max(0.0, min(1.0, 1.0 - float(_d))))

        tables: list[TableInfo] = []
        seen: set[str] = set()

        for meta_list in results.get("metadatas", [[]]):
            for meta in meta_list:
                if meta is None:
                    continue
                name = meta["table_name"]
                if name in seen:
                    continue
                seen.add(name)

                columns = json.loads(meta.get("columns_json", "[]"))
                foreign_keys = json.loads(meta.get("fks_json", "[]"))
                # 限定名 `db.table` → 还原 db_name；单库裸名拆分后 db_name 为空，行为不变
                _db, _tbl = split_qualified(name)
                tables.append(TableInfo(name=_tbl, columns=columns, foreign_keys=foreign_keys, db_name=_db))

        # 🔴 检索面裁列：精排之前。隐藏列不得进入精排输入（也就能进入提示词）
        if role is not None:
            tables = self._visible_tables(tables, role)

        # Cross-Encoder Rerank：向量粗排 → 精排服务重打分
        # 候选集较小（< rerank_min_count）时跳过 HTTP 精排，直接余弦排序（省 1~3s 延迟）
        if self._reranker is not None and len(tables) >= settings.rerank_min_count:
            try:
                t_rerank = time.perf_counter()
                docs = [t.to_ddl() for t in tables]
                # 异步精排：同步 httpx 版本曾阻塞事件循环（30s 超时窗口内所有查询排队）
                scores = await self._reranker.aretank(question, docs)
                # 精排分覆盖余弦相似度（两者都是「越高越相关」，同量纲不必换算）
                _sim_by_name.update({t.qualified_name: float(s) for s, t in zip(scores, tables)})
                tables = [t for _, t in sorted(zip(scores, tables), key=lambda x: -x[0])]
                # 只保留高分表（至少保留 3 张，最多保留 top_k）
                keep = max(3, top_k * 2 // 3)
                tables = tables[:keep]
                logger.info(f"Retrieve: Rerank done in {time.perf_counter()-t_rerank:.1f}s, kept {len(tables)}/{len(docs)} tables")
            except Exception as e:
                logger.warning(f"Rerank failed, fallback to cosine: {e}")

        # O-11：外键扩展之后再取一次集合，用来区分「向量召回」与「FK 补进来的」
        _vector_names = {t.qualified_name for t in tables}

        # 外键扩展：顺藤摸瓜补上关联表，让 LLM 知道 JOIN 关系
        if expand_fk and tables:
            from ..db.tenant_connector import get_connector
            if self._db_names:
                # 跨库：连接服务器级，all_tables 按 `db.table` 限定名索引，
                # 未限定的参照表补当前表所属库前缀后在选中集内解析。
                connector = get_connector(self._tenant_id, self._datasource_id, None, self._db_names)
                all_tables = {t.qualified_name: t for t in connector.get_multi_db_tables_info(self._db_names)}
            else:
                connector = get_connector(self._tenant_id, self._datasource_id, self._db_name)
                all_tables = {t.name: t for t in connector.get_all_tables_info()}
            fk_tables: list[TableInfo] = []
            for t in tables:
                for fk in t.foreign_keys:
                    ref = fk.get("referred_table", "")
                    if ref and "." not in ref and t.db_name:
                        ref = f"{t.db_name}.{ref}"
                    if ref and ref not in seen:
                        seen.add(ref)
                        if ref in all_tables:
                            fk_tables.append(all_tables[ref])
                            logger.debug(f"🔗 FK 扩展: {t.qualified_name}.{fk['column']} → {ref}")
            # 外键表来自连接器（全量列）⇒ 同样要在进入提示词前裁
            if fk_tables and role is not None:
                fk_tables = self._visible_tables(fk_tables, role)
            if fk_tables:
                tables.extend(fk_tables)
                logger.info(f"Retrieve: FK 扩展 +{len(fk_tables)} 表 → 共 {len(tables)} 表")

        # 本体增强（实验）：语义命中表优先 + 补齐没被召回的表。
        # 关闭时（prefer_tables=None）整块不执行 ⇒ 顺序与内容逐字节不变。
        _ontology_names: set[str] = set()
        if prefer_tables:
            _hints = list(dict.fromkeys(
                _bare_table_name(p) for p in prefer_tables if _bare_table_name(p)))
            _present = {_bare_table_name(t.name) for t in tables}
            _hit = [h for h in _hints if h in _present]
            _missing = [h for h in _hints if h not in _present]
            tables, _extra = apply_table_preferences(
                tables, prefer_tables,
                self._preference_lookup(role) if _missing else None)
            _ontology_names = {t.qualified_name for t in _extra}
            # 重排本身不改表集合，只能靠顺序看出来 ⇒ 必须留一行（否则「开关没生效」不可判）
            logger.info(f"Retrieve: 本体优先 {len(_hit)} 表（未召回 {len(_missing)} 张）")
            if _extra:
                logger.info(f"Retrieve: 本体补齐 +{len(_extra)} 表 → 共 {len(tables)} 表")

        # P2 诊断：完整召回表名落日志——排查「字段幻觉」是召回未命中还是模型没忠实用 schema
        logger.info(f"Retrieve: 最终召回表 ({len(tables)}): {', '.join(t.name for t in tables)}")
        if trace is not None:
            out: list[dict] = []
            for t in tables:
                s = _sim_by_name.get(t.qualified_name, _sim_by_name.get(t.name))
                out.append({
                    "table": t.qualified_name,
                    # 精排没跑（候选少）时得分来自余弦相似度；FK/本体补的表都没有 ⇒ None（未知≠0）
                    "score": round(s, 4) if s is not None else None,
                    "via": ("ontology" if t.qualified_name in _ontology_names
                            else "vector" if t.qualified_name in _vector_names else "fk"),
                })
            trace["tables"] = out
        return tables

    async def retrieve_prompt(self, question: str, top_k: int = 8, role: str = "",
                              *, with_sources: bool = False,
                              prefer_tables: list[str] | None = None) -> str | tuple[str, dict]:
        """检索相关表并直接生成 prompt 文本（含样例数据）。

        `with_sources=True` ⇒ 返回 `(prompt, sources)`，`sources` 是
        `{"tables": [{table, score, via}], "columns_before": n, "columns_after": n}`。
        🔴 缺省仍是**纯字符串**（老调用点与测试替身不必改）；`sources` 只含表名 / 数量，
        ⛔ 不含列名。

        🔴 **有 RLS 策略的空间不带样例**（批 1-5，`docs/archive/preview-sample-governance-design.md` §6）：
        本函数拿不到用户身份，没法逐角色注入；而掩码后的样例对模型没有教学价值。
        ⛔ 不要在这里「补一个默认角色」绕过 —— 那会让某个角色的数据进别人的提示词。

        🔴 **列级权限（批 1-6）在这里裁，不是出口才裁**：模型看得见的列就是它能写的列。
        `role=""` 表示**最严**（没传角色的调用点宁可少给一列）。逐角色裁会让 LLM
        前缀缓存按角色劈开 —— 这是列权限的固有代价（安全面，与样例的取舍方向相反）。
        样例必须用**同一组下标**裁：`to_prompt_text` 按位置把列和值配对。
        """
        # 🔴 检索面就把列裁掉（不是等生成提示词时才裁）：精排与 FK 扩展也看不到隐藏列
        _trace: dict = {}
        tables = await self.retrieve(question, top_k=top_k, role=role, trace=_trace,
                                     prefer_tables=prefer_tables)
        from ..db.tenant_connector import get_connector
        from ..utils.column_acl import filter_table_info, trim_samples
        from ..utils.sample_rows import rls_restricts_samples
        if self._db_names:
            connector = get_connector(self._tenant_id, self._datasource_id, None, self._db_names)
        else:
            connector = get_connector(self._tenant_id, self._datasource_id, self._db_name)
        allow_samples = settings.schema_sample_rows > 0
        if allow_samples and rls_restricts_samples(self._tenant_id, self._datasource_id):
            allow_samples = False
        # O-11 观测：列数只记**数量**（⛔ 列名不进事件），用来回答「schema 被裁掉多少」
        cols_before = sum(len(t.columns) for t in tables)
        cols_after = 0
        sources: list[dict] = []
        _src_by_name = {e["table"]: e for e in (_trace.get("tables") or [])}

        lines: list[str] = []
        for t in tables:
            visible, keep = filter_table_info(
                t, tenant_id=self._tenant_id, role=role,
                datasource_id=self._datasource_id or "",
                db_name=self._db_name or "",
            )
            if visible is None:
                # 整表列全被裁 ⇒ 这张表对该角色不存在，连表名都不该出现
                continue
            sample = None
            if allow_samples:
                if self._db_names:
                    sample = connector.get_table_sample_qualified(t.db_name, t.name, limit=settings.schema_sample_rows)
                else:
                    sample = connector.get_table_sample(t.name, limit=settings.schema_sample_rows)
            cols_after += len(keep)
            sources.append(_src_by_name.get(t.qualified_name)
                           or {"table": t.qualified_name, "score": None, "via": "vector"})
            lines.append(visible.to_prompt_text(sample_rows=trim_samples(sample, keep)))
        prompt_text = "\n".join(lines)
        if not with_sources:
            return prompt_text
        return prompt_text, {
            "tables": sources,
            "columns_before": cols_before,
            "columns_after": cols_after,
        }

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
from ..db.connector import TableInfo
from ..embedding import EmbeddingProvider, create_embedding_provider

if TYPE_CHECKING:
    pass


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

    @property
    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=httpx.Timeout(30))
        return self._client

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
        """
        try:
            pairs = [(question, doc) for doc in docs]
            payload: dict = {"pairs": pairs}
            if model:
                payload["model"] = model
            resp = self._http.post(
                f"{self._base_url}/rerank",
                json=payload,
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
        enable_rerank: bool = True,
    ):
        self._provider = provider or create_embedding_provider()
        self._client = get_chroma_client(persist_dir)
        self._tenant_id = tenant_id
        self._enable_rerank = enable_rerank
        self._reranker = RerankerClient() if enable_rerank else None
        self._collection = self._client.get_or_create_collection(
            name=f"{tenant_id}_{self.COLLECTION_NAME}",
            metadata={"hnsw:space": "cosine"},
        )

    @property
    def provider(self) -> EmbeddingProvider:
        return self._provider

    @staticmethod
    def _table_hash(table: TableInfo) -> str:
        """为表生成唯一 ID（基于 DDL）。"""
        ddl = table.to_ddl()
        return hashlib.md5(ddl.encode()).hexdigest()[:12]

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
                "table_name": table.name,
                "column_count": len(table.columns),
                "columns_json": json.dumps(table.columns),
                "fks_json": json.dumps(table.foreign_keys),
            })

        # Upsert：重复表自动更新（维度不匹配时自动重建）
        try:
            self._collection.upsert(
                ids=ids, embeddings=embeddings,
                documents=docs, metadatas=metadatas,
            )
        except Exception as e:
            if "dimension" in str(e).lower() or "expecting" in str(e).lower():
                logging.getLogger(__name__).warning(f"ChromaDB 维度不匹配，自动重建: {e}")
                name = f"{self._tenant_id}_{self.COLLECTION_NAME}"
                self._client.delete_collection(name)
                self._collection = self._client.get_or_create_collection(
                    name=name, metadata={"hnsw:space": "cosine"}
                )
                self._collection.upsert(
                    ids=ids, embeddings=embeddings,
                    documents=docs, metadatas=metadatas,
                )
            else:
                raise

    def clear_index(self) -> None:
        """清空索引。"""
        name = f"{self._tenant_id}_{self.COLLECTION_NAME}"
        self._client.delete_collection(name)
        self._collection = self._client.get_or_create_collection(
            name=name,
            metadata={"hnsw:space": "cosine"},
        )

    # ---- 检索 ----

    async def retrieve(self, question: str, top_k: int = 5,
                       expand_fk: bool = True) -> list[TableInfo]:
        """根据用户问题检索最相关的表（含外键扩展）。

        Args:
            question: 用户问题
            top_k: 向量检索返回的表数量
            expand_fk: 是否自动扩展外键关联表（默认开）
        """
        t0 = time.perf_counter()
        logger = logging.getLogger(__name__)
        logger.info(f"Retrieve: embedding question '{question[:30]}...'")
        query_emb = await self._provider.embed_single(question)
        logger.info(f"Retrieve: embed took {time.perf_counter()-t0:.1f}s, querying ChromaDB (count={self._collection.count()})...")

        results = self._collection.query(
            query_embeddings=[query_emb],
            n_results=top_k,
            include=["metadatas", "documents", "distances"],
        )
        logger.info(f"Retrieve: ChromaDB query done in {time.perf_counter()-t0:.1f}s, got {len(results.get('metadatas',[[]])[0])} results")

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
                tables.append(TableInfo(name=name, columns=columns, foreign_keys=foreign_keys))

        # Cross-Encoder Rerank：向量粗排 → 精排服务重打分
        if self._reranker is not None and len(tables) > 3:
            try:
                t_rerank = time.perf_counter()
                docs = [t.to_ddl() for t in tables]
                scores = self._reranker.rerank(question, docs)
                tables = [t for _, t in sorted(zip(scores, tables), key=lambda x: -x[0])]
                # 只保留高分表（至少保留 3 张，最多保留 top_k）
                keep = max(3, top_k * 2 // 3)
                tables = tables[:keep]
                logger.info(f"Retrieve: Rerank done in {time.perf_counter()-t_rerank:.1f}s, kept {len(tables)}/{len(docs)} tables")
            except Exception as e:
                logger.warning(f"Rerank failed, fallback to cosine: {e}")

        # 外键扩展：顺藤摸瓜补上关联表，让 LLM 知道 JOIN 关系
        if expand_fk and tables:
            from ..db.tenant_connector import get_connector
            connector = get_connector(self._tenant_id)
            all_tables = {t.name: t for t in connector.get_all_tables_info()}
            fk_tables: list[TableInfo] = []
            for t in tables:
                for fk in t.foreign_keys:
                    ref = fk.get("referred_table", "")
                    if ref and ref not in seen:
                        seen.add(ref)
                        if ref in all_tables:
                            fk_tables.append(all_tables[ref])
                            logger.debug(f"🔗 FK 扩展: {t.name}.{fk['column']} → {ref}")
            if fk_tables:
                tables.extend(fk_tables)
                logger.info(f"Retrieve: FK 扩展 +{len(fk_tables)} 表 → 共 {len(tables)} 表")

        return tables

    async def retrieve_prompt(self, question: str, top_k: int = 8) -> str:
        """检索相关表并直接生成 prompt 文本（含样例数据）。"""
        tables = await self.retrieve(question, top_k=top_k)
        from ..db.tenant_connector import get_connector
        connector = get_connector(self._tenant_id)
        lines: list[str] = []
        for t in tables:
            sample = connector.get_table_sample(t.name)
            lines.append(t.to_prompt_text(sample_rows=sample))
        return "\n".join(lines)

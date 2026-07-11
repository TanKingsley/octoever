"""
Schema 检索器 —— 基于用户问题，从向量库中检索最相关的表。

核心思路：
- 建表时将每张表的 DDL / prompt_text 做 embedding 存入 ChromaDB
- 查询时将用户问题 embedding，检索 Top-K 相关表
- 只把相关表送入 LLM prompt，减少 token 消耗
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import TYPE_CHECKING

import chromadb

from ..chroma import get_chroma_client
from ..config import settings
from ..db.connector import TableInfo
from ..embedding import EmbeddingProvider, create_embedding_provider

if TYPE_CHECKING:
    pass


class SchemaRetriever:
    """管理 schema embedding 的存储与检索。"""

    COLLECTION_NAME = "table_schemas"

    # 类级 reranker 单例（所有实例共享，只加载一次）
    _reranker: "CrossEncoder | None" = None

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
        self._collection = self._client.get_or_create_collection(
            name=f"{tenant_id}_{self.COLLECTION_NAME}",
            metadata={"hnsw:space": "cosine"},
        )

    @classmethod
    def _load_reranker(cls) -> "CrossEncoder | None":
        """懒加载 reranker 模型（类级单例）。"""
        if cls._reranker is not None:
            return cls._reranker
        try:
            from sentence_transformers import CrossEncoder
            from pathlib import Path
            # 优先本地模型
            local_path = Path(__file__).resolve().parent.parent.parent.parent / "data" / "models" / "bge-reranker"
            if local_path.exists():
                cls._reranker = CrossEncoder(str(local_path))
            else:
                import os
                endpoint = os.environ.get("HF_ENDPOINT", "https://hf-mirror.com")
                cls._reranker = CrossEncoder("BAAI/bge-reranker-v2-m3")
            logging.getLogger(__name__).info("✅ Reranker 模型加载成功")
            return cls._reranker
        except ImportError:
            logging.getLogger(__name__).warning("⚠️ sentence-transformers 未安装，Rerank 不可用")
            return None
        except Exception as e:
            logging.getLogger(__name__).warning(f"⚠️ Reranker 加载失败: {e}")
            return None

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

        # Cross-Encoder Rerank：向量粗排 → 精排模型重打分
        if self._enable_rerank and len(tables) > 3:
            reranker = self._load_reranker()
            if reranker is not None:
                try:
                    t_rerank = time.perf_counter()
                    pairs = [(question, t.to_ddl()) for t in tables]
                    scores = reranker.predict(pairs)
                    tables = [t for _, t in sorted(zip(scores, tables), key=lambda x: -x[0])]
                    # 只保留高分表（至少保留 3 张，最多保留 top_k）
                    keep = max(3, top_k * 2 // 3)
                    tables = tables[:keep]
                    logger.info(f"Retrieve: Rerank done in {time.perf_counter()-t_rerank:.1f}s, kept {len(tables)}/{len(pairs)} tables")
                except Exception as e:
                    logger.warning(f"Rerank failed, fallback to cosine: {e}")

        # 外键扩展：顺藤摸瓜补上关联表，让 LLM 知道 JOIN 关系
        if expand_fk and tables:
            from ..db.connector import DatabaseConnector
            connector = DatabaseConnector()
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
        from ..db.connector import DatabaseConnector
        connector = DatabaseConnector()
        lines: list[str] = []
        for t in tables:
            sample = connector.get_table_sample(t.name)
            lines.append(t.to_prompt_text(sample_rows=sample))
        return "\n".join(lines)

"""
Few-shot 检索器 —— 向量化问答对，按语义相似度检索最相关的示例。
"""

from __future__ import annotations

import logging

from ..chroma import get_chroma_client
from ..embedding import EmbeddingProvider, create_embedding_provider
from ..embedding.marker import collection_model_mismatch, stamp_collection
from .store import FewShotExample, FewShotStore

logger = logging.getLogger(__name__)


class FewShotRetriever:
    """管理 few-shot 示例的向量索引与检索。"""

    COLLECTION_NAME = "fewshot_examples"

    def __init__(
        self,
        store: FewShotStore | None = None,
        provider: EmbeddingProvider | None = None,
        persist_dir: str | None = None,
        tenant_id: str = "default",
    ):
        self.store = store or FewShotStore()
        self._provider = provider  # 允许延迟注入，不在此处创建
        self._client = None  # ChromaDB 延迟初始化
        self._persist_dir = persist_dir
        self._tenant_id = tenant_id
        self._collection = None

    def _ensure_init(self):
        """延迟初始化 ChromaDB（避免阻塞事件循环）。"""
        if self._collection is None:
            if self._provider is None:
                self._provider = create_embedding_provider()
            if self._client is None:
                self._client = get_chroma_client(self._persist_dir)
            self._open_collection()

    def _open_collection(self) -> None:
        """打开 few-shot 集合并打 embed_model 标记（换模型时删旧重建自愈）。

        schema/cache 同款语义：已存标记与当前模型不一致 → 旧向量不可用，删库重建
        （下次 build_index 按新模型重新入库）；无标记的旧集合不主动删。
        """
        self._collection = self._client.get_or_create_collection(
            name=f"{self._tenant_id}_{self.COLLECTION_NAME}",
            metadata={"hnsw:space": "cosine"},
        )
        if collection_model_mismatch(self._collection, self._provider):
            logger.warning(
                "Few-shot 集合 embedding 模型已变更（现 %s / %d 维），删除重建待重新 build_index",
                self._provider.model_name, self._provider.dimension,
            )
            try:
                self._client.delete_collection(f"{self._tenant_id}_{self.COLLECTION_NAME}")
            except Exception:  # noqa: BLE001,S110  集合可能已被外部删除
                pass
            self._collection = self._client.get_or_create_collection(
                name=f"{self._tenant_id}_{self.COLLECTION_NAME}",
                metadata={"hnsw:space": "cosine"},
            )
        stamp_collection(self._collection, self._provider)

    @property
    def provider(self) -> EmbeddingProvider:
        return self._provider

    def _refresh_collection_if_stale(self, exc: Exception) -> bool:
        """孤儿句柄自愈：集合被外部删库重建后，旧句柄查询/写入抛 NotFound。

        重新获取同名集合并替换句柄，返回 True 表示已刷新（调用方应重试一次）。
        """
        if "does not exist" not in str(exc).lower():
            return False
        try:
            self._open_collection()
            return True
        except Exception:
            return False

    # ---- 建索引 ----

    async def build_index(self, examples: list[FewShotExample] | None = None) -> None:
        """将所有示例向量化存入 ChromaDB（批量编码）。"""
        self._ensure_init()
        if examples is None:
            examples = self.store.list_all()

        if not examples:
            return

        ids = [ex.id for ex in examples]
        docs = [ex.question for ex in examples]
        embeddings = await self._provider.embed(docs)

        metadatas = [
            {"sql": ex.sql, "tables": ",".join(ex.tables), "tags": ",".join(ex.tags)}
            for ex in examples
        ]

        try:
            self._collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=docs,
                metadatas=metadatas,
            )
        except Exception as e:
            if not self._refresh_collection_if_stale(e):
                raise
            self._collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=docs,
                metadatas=metadatas,
            )

    async def add_example(self, example: FewShotExample) -> None:
        """增量添加单条示例到向量库。"""
        emb = await self._provider.embed_single(example.question)
        meta = {
            "sql": example.sql,
            "tables": ",".join(example.tables),
            "tags": ",".join(example.tags),
        }
        try:
            self._collection.upsert(
                ids=[example.id],
                embeddings=[emb],
                documents=[example.question],
                metadatas=[meta],
            )
        except Exception as e:
            if not self._refresh_collection_if_stale(e):
                raise
            self._collection.upsert(
                ids=[example.id],
                embeddings=[emb],
                documents=[example.question],
                metadatas=[meta],
            )

    # ---- 检索 ----

    async def retrieve(self, question: str, top_k: int = 5) -> list[FewShotExample]:
        """检索最相似的 few-shot 示例。"""
        self._ensure_init()
        import logging, time
        logger = logging.getLogger(__name__)
        logger.info(f"FewShot: embedding question...")
        t0 = time.perf_counter()
        query_emb = await self._provider.embed_single(question)
        logger.info(f"FewShot: embed done in {time.perf_counter()-t0:.1f}s, querying ChromaDB...")

        try:
            results = self._collection.query(
                query_embeddings=[query_emb],
                n_results=top_k,
                include=["metadatas", "documents", "distances"],
            )
        except Exception as e:
            # 孤儿句柄自愈：旧句柄指向已删除的集合 → 刷新后重试一次
            if not self._refresh_collection_if_stale(e):
                raise
            results = self._collection.query(
                query_embeddings=[query_emb],
                n_results=top_k,
                include=["metadatas", "documents", "distances"],
            )

        examples: list[FewShotExample] = []
        ids = results.get("ids", [[]])[0]
        docs = results.get("documents", [[]])[0]
        metas = results.get("metadatas", [[]])[0]

        for ex_id, question_text, meta in zip(ids, docs, metas):
            if meta is None:
                continue
            examples.append(FewShotExample(
                id=ex_id,
                question=question_text,
                sql=meta.get("sql", ""),
                tables=meta.get("tables", "").split(",") if meta.get("tables") else [],
                tags=meta.get("tags", "").split(",") if meta.get("tags") else [],
            ))

        return examples

    async def retrieve_prompt(self, question: str, top_k: int = 5) -> str:
        """检索并直接生成 prompt 文本。"""
        examples = await self.retrieve(question, top_k=top_k)
        if not examples:
            return ""
        lines = ["-- 以下是一些参考示例："]
        for i, ex in enumerate(examples, 1):
            lines.append(f"-- 示例 {i}:")
            lines.append(f"-- Q: {ex.question}")
            lines.append(f"-- SQL: {ex.sql}")
        return "\n".join(lines)

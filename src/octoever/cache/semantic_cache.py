"""
语义缓存 —— 基于向量相似度 + 变量掩码，命中则返回缓存 SQL，跳过 LLM 调用。

策略:
  Layer 1: 纯正则变量替换（0 token）
  Layer 2: 掩码结构匹配 + 安全替换（0 token）
  Layer 3: 掩码匹配 + 轻量 LLM 填值（~200 token, 需外部调用）
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from ..chroma import get_chroma_client
from ..config import settings
from ..embedding import EmbeddingProvider
from .variable_masker import VariableMasker

logger = logging.getLogger(__name__)


@dataclass
class CacheResult:
    """缓存查询结果。"""
    sql: str | None = None
    from_cache: bool = False
    source: str = "miss"  # "miss" | "cache_direct" | "cache_substituted" | "cache_llm_fill_needed"
    masked_question: str = ""
    var_map: dict[str, str] | None = None
    cached_sql_template: str | None = None
    cached_original_q: str | None = None


class SemanticCache:
    """语义级 SQL 缓存（带变量掩码）。

    原理:
    1. 问题掩码 → embedding → ChromaDB 检索最近掩码问题
    2. 命中后尝试 Layer 1-2 零 token 变量替换
    3. 替换失败返回 Layer 3 上下文供调用方用 LLM 填值
    4. 未命中走正常流程，校验通过后写入缓存
    """

    COLLECTION_NAME = "sql_cache"

    def __init__(
        self,
        provider: EmbeddingProvider,
        threshold: float | None = None,
        persist_dir: str | None = None,
        masker: VariableMasker | None = None,
        tenant_id: str = "default",
    ):
        self._provider = provider
        self._threshold = threshold if threshold is not None else settings.cache_similarity_threshold
        self._masker = masker or VariableMasker()
        self._client = get_chroma_client(persist_dir)
        self._collection_name = f"{tenant_id}_{self.COLLECTION_NAME}"
        self._collection = self._client.get_or_create_collection(
            name=self._collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    @property
    def masker(self) -> VariableMasker:
        return self._masker

    # ── 查询 ──

    async def lookup(self, question: str) -> CacheResult:
        """查找缓存，尝试变量替换。

        Returns:
            CacheResult with source indicating the hit type.
        """
        try:
            # 1. 掩码问题
            masked_q, new_var_map = self._masker.mask(question)

            # 2. 向量检索
            query_emb = await self._provider.embed_single(masked_q)
            results = self._collection.query(
                query_embeddings=[query_emb],
                n_results=1,
                include=["metadatas", "documents", "distances"],
            )

            distances = results.get("distances", [[]])[0]
            if not distances:
                return CacheResult()

            distance = distances[0]
            if distance > self._threshold:
                logger.debug(f"缓存未命中: distance={distance:.4f} > threshold={self._threshold}")
                return CacheResult()

            # 3. 命中 — 提取缓存数据
            metas = results.get("metadatas", [[]])[0]
            docs = results.get("documents", [[]])[0]
            if not metas:
                return CacheResult()

            meta = metas[0]
            cached_sql = meta.get("sql", "")
            cached_masked_q = docs[0] if docs else ""
            cached_var_map_json = meta.get("var_map_json", "{}")

            if not cached_sql:
                return CacheResult()

            # 更新命中计数
            cache_id = meta.get("id", "")
            hit_count = meta.get("hits", 0) + 1
            self._update_hits(cache_id, meta, hit_count)

            # 4. 尝试变量替换
            try:
                cached_var_map = json.loads(cached_var_map_json)
            except json.JSONDecodeError:
                cached_var_map = {}

            # 4a. 无变量缓存 → 直接返回
            if not cached_var_map and not new_var_map:
                logger.info(f"缓存直接命中 (无变量): distance={distance:.4f}")
                return CacheResult(
                    sql=cached_sql, from_cache=True, source="cache_direct",
                    masked_question=masked_q,
                )

            # 4b. 有变量 → 尝试 Layer 1-2 零 token 替换
            if cached_var_map and new_var_map:
                if self._masker.is_compatible(cached_var_map, new_var_map):
                    substituted = self._masker.substitute(
                        cached_sql, cached_var_map, new_var_map,
                    )
                    if substituted is not None:
                        logger.info(
                            f"缓存命中+变量替换: distance={distance:.4f}, "
                            f"vars={len(cached_var_map)}"
                        )
                        return CacheResult(
                            sql=substituted, from_cache=True,
                            source="cache_substituted",
                            masked_question=masked_q, var_map=new_var_map,
                        )
                    else:
                        # 替换失败 → Layer 3: 返回模板给调用方用 LLM 填值
                        logger.info(
                            f"缓存命中需 LLM 填值: distance={distance:.4f}, "
                            f"vars={len(cached_var_map)}"
                        )
                        return CacheResult(
                            from_cache=True, source="cache_llm_fill_needed",
                            masked_question=masked_q,
                            cached_sql_template=cached_sql,
                            cached_original_q=meta.get("original_q", ""),
                            var_map=cached_var_map,
                        )

            # 4c. 一边有变量一边没有 → 不匹配
            logger.debug("缓存变量结构不匹配（一方无变量）")
            return CacheResult()

        except Exception as e:
            logger.warning(f"缓存查询异常: {e}")
            return CacheResult()

    # ── 写入 ──

    async def store(self, question: str, sql: str) -> None:
        """掩码后存入缓存。"""
        if not question or not sql:
            return

        try:
            masked_q, var_map = self._masker.mask(question)
            cache_id = _hash_question(masked_q)
            emb = await self._provider.embed_single(masked_q)

            meta = {
                "id": cache_id,
                "sql": sql,
                "masked_q": masked_q,
                "original_q": question,
                "var_map_json": json.dumps(var_map, ensure_ascii=False),
                "created_at": datetime.now(timezone.utc).isoformat(),
                "hits": 1,
            }

            self._collection.upsert(
                ids=[cache_id],
                embeddings=[emb],
                documents=[masked_q],  # 用掩码文本做 document
                metadatas=[meta],
            )
            logger.debug(
                f"缓存已写入: id={cache_id}, masked_q={masked_q[:60]}..."
                + (f", vars={len(var_map)}" if var_map else "")
            )

        except Exception as e:
            logger.warning(f"缓存写入失败: {e}")

    # ── 管理 ──

    def stats(self) -> dict:
        try:
            count = self._collection.count()
            return {"total_entries": count, "threshold": self._threshold}
        except Exception as e:
            return {"error": str(e)}

    def clear(self) -> int:
        try:
            count = self._collection.count()
            self._client.delete_collection(self._collection_name)
            self._collection = self._client.get_or_create_collection(
                name=self._collection_name,
                metadata={"hnsw:space": "cosine"},
            )
            return count
        except Exception as e:
            logger.warning(f"清空缓存失败: {e}")
            return 0

    # ── 内部 ──

    def _update_hits(self, cache_id: str, meta: dict, hit_count: int) -> None:
        """更新缓存命中计数（非关键路径，异常忽略）。"""
        try:
            if cache_id:
                update_meta = {
                    k: meta.get(k) for k in ("sql", "masked_q", "original_q",
                                              "var_map_json", "created_at", "id")
                    if k in meta
                }
                update_meta["hits"] = hit_count
                self._collection.update(ids=[cache_id], metadatas=[update_meta])
        except Exception:
            pass  # 命中计数失败不影响主流程


def _hash_question(question: str) -> str:
    return hashlib.md5(question.strip().lower().encode()).hexdigest()[:12]

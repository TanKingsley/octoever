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
        """查找缓存，尝试变量替换（检索 top-3，逐一尝试兼容性）。

        Returns:
            CacheResult with source indicating the hit type.
        """
        try:
            # 1. 掩码问题
            masked_q, new_var_map = self._masker.mask(question)

            # 2. 向量检索（取 top-3，避免第一条结构不兼容就放弃）
            query_emb = await self._provider.embed_single(masked_q)
            results = self._collection.query(
                query_embeddings=[query_emb],
                n_results=3,
                include=["metadatas", "documents", "distances"],
            )

            distances = results.get("distances", [[]])[0]
            if not distances:
                return CacheResult()

            metas_list = results.get("metadatas", [[]])[0]
            docs_list = results.get("documents", [[]])[0]

            # 3. 遍历 top-3，找第一个兼容的
            for idx, meta in enumerate(metas_list):
                if meta is None:
                    continue
                distance = distances[idx] if idx < len(distances) else 1.0
                if distance > self._threshold:
                    continue

                cached_sql = meta.get("sql", "")
                cached_masked_q = docs_list[idx] if idx < len(docs_list) else ""
                cached_var_map_json = meta.get("var_map_json", "{}")

                if not cached_sql:
                    continue

                try:
                    cached_var_map = json.loads(cached_var_map_json)
                except json.JSONDecodeError:
                    cached_var_map = {}

                # 3a. 无变量缓存 → 直接返回
                if not cached_var_map and not new_var_map:
                    logger.info(f"缓存直接命中: distance={distance:.4f} (idx={idx})")
                    return CacheResult(sql=cached_sql, from_cache=True,
                        source="cache_direct", masked_question=masked_q)

                # 3b. 有变量 → 检查结构兼容
                if cached_var_map and new_var_map:
                    if not self._masker.is_compatible(cached_var_map, new_var_map):
                        logger.debug(f"缓存变量结构不兼容 (idx={idx}), 尝试下一条")
                        continue

                    substituted = self._masker.substitute(
                        cached_sql, cached_var_map, new_var_map)
                    if substituted is not None:
                        logger.info(f"缓存命中+变量替换: distance={distance:.4f} (idx={idx})")
                        return CacheResult(
                            sql=substituted, from_cache=True,
                            source="cache_substituted",
                            masked_question=masked_q, var_map=new_var_map)
                    else:
                        logger.info(f"缓存命中需 LLM 填值: distance={distance:.4f} (idx={idx})")
                        return CacheResult(
                            from_cache=True, source="cache_llm_fill_needed",
                            masked_question=masked_q,
                            cached_sql_template=cached_sql,
                            cached_original_q=meta.get("original_q", ""),
                            var_map=cached_var_map)

                # 一边有变量一边没有 → 看下一条
                logger.debug(f"缓存变量结构不对称 (idx={idx})")

            logger.debug(f"缓存未命中: top-3 均不兼容, threshold={self._threshold}")
            return CacheResult()

        except Exception as e:
            logger.warning(f"缓存查询异常: {e}")
            return CacheResult()

    # ── 写入 ──

    _MAX_CACHE_ENTRIES = 1000  # 缓存大小上限
    _CACHE_TTL_DAYS = 30       # 超过 30 天自动视为过期（埋入 metadata 用于清理）

    async def store(self, question: str, sql: str) -> None:
        """掩码后存入缓存（ID 含 SQL 结构 hash，防止不同模板互相覆盖）。"""
        if not question or not sql:
            return

        try:
            masked_q, var_map = self._masker.mask(question)
            # 缓存 ID = 掩码问题 + SQL 结构特征（避免 "前天 X" 和 "昨天 X" 覆盖）
            sql_sig = hashlib.md5(_sql_skeleton(sql).encode()).hexdigest()[:8]
            cache_id = f"{_hash_question(masked_q)}_{sql_sig}"
            emb = await self._provider.embed_single(masked_q)

            meta = {
                "id": cache_id,
                "sql": sql,
                "masked_q": masked_q,
                "original_q": question,
                "var_map_json": json.dumps(var_map, ensure_ascii=False),
                "created_at": datetime.now(timezone.utc).isoformat(),
            }

            # 写入前检查容量，超过上限清理最旧的条目
            try:
                count = self._collection.count()
                if count >= self._MAX_CACHE_ENTRIES:
                    self._evict_oldest(count - self._MAX_CACHE_ENTRIES + 50)
            except Exception:
                pass

            self._collection.upsert(
                ids=[cache_id],
                embeddings=[emb],
                documents=[masked_q],
                metadatas=[meta],
            )
            logger.debug(
                f"缓存已写入: id={cache_id}, masked_q={masked_q[:60]}..."
                + (f", vars={len(var_map)}" if var_map else "")
            )

        except Exception as e:
            logger.warning(f"缓存写入失败: {e}")

    def _evict_oldest(self, n: int) -> None:
        """清理最旧的 n 条缓存（基于 created_at）。"""
        try:
            # ChromaDB 不支持按时间排序删除，用 get 拉全部 ID 再批量删
            all_data = self._collection.get(include=["metadatas"])
            if not all_data or not all_data.get("ids"):
                return
            ids = all_data["ids"]
            metas = all_data.get("metadatas") or []
            # 按创建时间排序，取最旧的 n 条
            indexed = []
            for i, mid in enumerate(ids):
                created = ""
                if i < len(metas) and metas[i]:
                    created = metas[i].get("created_at", "")
                indexed.append((created, mid))
            indexed.sort(key=lambda x: x[0])
            to_delete = [mid for _, mid in indexed[:n] if mid]
            if to_delete:
                self._collection.delete(ids=to_delete)
                logger.info(f"缓存清理: 删除 {len(to_delete)} 条最旧记录")
        except Exception as e:
            logger.debug(f"缓存清理跳过: {e}")

    # ── 管理 ──

    # 命中统计（类级计数器）
    _hits: int = 0
    _misses: int = 0

    @classmethod
    def record_hit(cls) -> None: cls._hits += 1
    @classmethod
    def record_miss(cls) -> None: cls._misses += 1

    def stats(self) -> dict:
        try:
            count = self._collection.count()
            total = self._hits + self._misses
            rate = round(self._hits / total * 100, 1) if total > 0 else 0
            return {
                "total_entries": count, "threshold": self._threshold,
                "hits": self._hits, "misses": self._misses,
                "total_queries": total, "hit_rate": rate,
            }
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

def _hash_question(question: str) -> str:
    return hashlib.md5(question.strip().lower().encode()).hexdigest()[:12]


def _sql_skeleton(sql: str) -> str:
    """提取 SQL 骨架（去掉值，保留结构），用于区分不同 SQL 模板。"""
    import re as _re
    skel = sql.upper().strip()
    # 去掉字符串字面量
    skel = _re.sub(r"'[^']*'", "'?'", skel)
    # 去掉数字
    skel = _re.sub(r'\b\d+(?:\.\d+)?\b', '?', skel)
    # 归一化空白
    skel = _re.sub(r'\s+', ' ', skel)
    return skel

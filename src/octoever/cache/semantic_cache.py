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
from ..embedding.marker import collection_model_mismatch, stamp_collection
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
        datasource_id: str = "",
        db_name: str = "",
        db_names: list[str] | None = None,
        ontology: bool = False,
    ):
        self._provider = provider
        self._threshold = threshold if threshold is not None else settings.cache_similarity_threshold
        self._masker = masker or VariableMasker()
        self._client = get_chroma_client(persist_dir)
        if db_names:
            from ..db.tenant_connector import _multi_db_key
            scope = f"_m{_multi_db_key(db_names)}"
        else:
            scope = f"_{db_name or 'default'}"
        # 本体增强（实验）用**独立集合**：提示词里的关联子图不同 ⇒ 生成的 SQL 可能不同。
        # 🔴 关闭模式保持原集合名逐字节不变（⛔ 不能一改就清空全员既有缓存）。
        self._collection_name = f"{tenant_id}_{datasource_id or 'default'}{scope}_{self.COLLECTION_NAME}"
        if ontology:
            self._collection_name += "_onto"
        self._collection = None
        self._open_collection()  # 打开（换模型时自动清空重建）并打 embed_model 标记

    @property
    def masker(self) -> VariableMasker:
        return self._masker

    def _open_collection(self) -> None:
        """打开缓存集合，确保与当前 embedding 模型一致（缓存自愈）。

        - 已存 embed_model/embed_dim 标记与当前模型不一致（换模型/维度变化）→
          旧缓存向量不可用，删库重建空集合（清空缓存可接受，会按当前模型重新积累）。
        - 无标记（旧集合）不主动删：维度错位由运行时被动自愈兜底。
        打开后统一打上当前 embed_model/embed_dim 标记。
        """
        self._collection = self._client.get_or_create_collection(
            name=self._collection_name,
            metadata={"hnsw:space": "cosine"},
        )
        if collection_model_mismatch(self._collection, self._provider):
            logger.warning(
                "缓存集合 embedding 模型已变更（现 %s / %d 维），清空缓存重建: %s",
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
        """孤儿句柄自愈 + 维度错位自愈：
        - 集合被外部删库重建 → 旧句柄查询/写入抛 NotFound → 重新获取同名集合。
        - embedding 模型维度变更（如 64→512）→ ChromaDB 锁定集合创建时的维度，
          查询/写入抛「expecting dimension of X, got Y」→ 删除重建空集合。
        返回 True 表示已修复（调用方应重试一次）。
        """
        msg = str(exc).lower()
        try:
            if "does not exist" in msg:
                # 集合被外部删库重建 → 重取同名集合（含 embed_model 标记）
                self._open_collection()
                return True
            if "dimension" in msg:
                # 维度错位：集合以旧模型维度创建，当前模型维度不同 → 缓存数据本就不可用，
                # 删库重建（清空缓存可接受），让下次读写按当前维度重新积累。
                logger.warning(
                    f"缓存集合维度与当前 embedding 模型不一致，重建集合 {self._collection_name}: "
                    f"{str(exc)[:120]}"
                )
                try:
                    self._client.delete_collection(self._collection_name)
                except Exception:
                    pass
                self._open_collection()
                return True
        except Exception:
            return False
        return False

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
            try:
                results = self._collection.query(
                    query_embeddings=[query_emb],
                    n_results=3,
                    include=["metadatas", "documents", "distances"],
                )
            except Exception as e:
                # 孤儿句柄自愈：旧句柄指向已删除的集合 → 刷新后重试一次
                if not self._refresh_collection_if_stale(e):
                    raise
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

            try:
                self._collection.upsert(
                    ids=[cache_id],
                    embeddings=[emb],
                    documents=[masked_q],
                    metadatas=[meta],
                )
            except Exception as e:
                # 孤儿句柄自愈：旧句柄指向已删除的集合 → 刷新后重试一次
                if not self._refresh_collection_if_stale(e):
                    raise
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

    def remove(self, question: str, sql: str) -> None:
        """按 store() 同款 id 规则定位并删除单条缓存。

        管线在缓存命中但 SQL 校验不过时调用（脏缓存自愈）：与其下次再命中
        同样失败的旧 SQL，不如直接删掉，走重新生成。
        """
        try:
            masked_q, _ = self._masker.mask(question)
            sql_sig = hashlib.md5(_sql_skeleton(sql).encode()).hexdigest()[:8]
            cache_id = f"{_hash_question(masked_q)}_{sql_sig}"
            self._collection.delete(ids=[cache_id])
            logger.info(f"缓存删除: id={cache_id}")
        except Exception as e:
            logger.warning(f"缓存删除失败: {e}")

    def prune_invalid(self, validator, schema_table_names, schema_columns,
                      dry_run: bool = False) -> int:
        """全量扫描缓存，删除校验不过（语法/表/字段非法）的脏条目，返回删除条数。

        用于清理 demo 时代残留的脏缓存（如 FROM users 而真实库只有 case_* 表），
        以及变量掩码导致结构异常的条目。`validator` 为 octoever.validator.SQLValidator。
        `dry_run=True` 只统计不删除。
        """
        removed = 0
        try:
            all_data = self._collection.get(include=["metadatas"])
            if not all_data or not all_data.get("ids"):
                return 0
            ids = all_data["ids"]
            metas = all_data.get("metadatas") or []
            to_delete: list[str] = []
            for mid, meta in zip(ids, metas):
                if meta is None:
                    continue
                sql = meta.get("sql", "")
                if not sql:
                    to_delete.append(mid)  # 无 SQL 的条目无意义
                    continue
                try:
                    result = validator.validate(sql, schema_table_names, schema_columns)
                    if not result.is_valid:
                        to_delete.append(mid)
                except Exception:
                    to_delete.append(mid)  # 校验异常也视为脏条目
            if to_delete:
                if dry_run:
                    removed = len(to_delete)
                    logger.info(f"缓存脏条目清理(dry-run): 将删除 {removed} 条（校验不过）")
                else:
                    self._collection.delete(ids=to_delete)
                    removed = len(to_delete)
                    logger.info(f"缓存脏条目清理: 删除 {removed} 条（校验不过）")
        except Exception as e:
            logger.warning(f"缓存脏条目清理失败: {e}")
        return removed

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
            self._open_collection()  # 重建 + 打 embed_model 标记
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

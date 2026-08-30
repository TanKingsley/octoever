"""
embedding 集合模型标记 —— 换 embedding 模型后 Chroma 集合自动重建（自愈）。

schema 检索 / 语义缓存 / few-shot 三个集合在打开时把当前 embedding 模型名和维度写进
集合 metadata（embed_model / embed_dim）。打开时若发现已存标记与当前模型不一致
（维度变化，或同维度换模型）→ 集合里的旧向量数据已不可用，判为陈旧集合，由调用方
删库重建（空集合可接受：schema 会被 ensure_schema_indexed 重新索引、缓存重新积累）。

旧集合（首次打标记前，无 embed_model / embed_dim）不主动删除：大概率仍是当前模型的
数据，真正的维度错位由运行时被动自愈兜底（写/查抛 dimension 错 → 删库重建）。
"""

from __future__ import annotations

from typing import Any

from .base import EmbeddingProvider

# 标记键：与 collection metadata 里已有的 hnsw:space 等键共存
MODEL_KEY = "embed_model"
DIM_KEY = "embed_dim"


def stamp_collection(collection: Any, provider: EmbeddingProvider) -> None:
    """把当前模型名/维度写进集合 metadata（不覆盖已有键）。

    桩客户端 / ChromaDB 不可达时静默跳过，不影响主流程。
    """
    try:
        meta = dict(getattr(collection, "metadata", None) or {})
        # chroma 保留 `hnsw:*` 建库配置，modify 再传会被 _validate_modify_request 拒绝
        # （"Changing the distance function ... not supported"）→ 剥掉只留普通 metadata 键
        meta = {k: v for k, v in meta.items() if not k.startswith("hnsw:")}
        meta[MODEL_KEY] = provider.model_name
        meta[DIM_KEY] = int(provider.dimension)
        collection.modify(metadata=meta)
    except Exception:  # noqa: BLE001,S110  桩集合/外部已删集合/chroma 不可达，跳过标记
        pass


def collection_model_mismatch(collection: Any, provider: EmbeddingProvider) -> bool:
    """集合已存标记且与当前模型不一致（维度不同或同维度换模型）→ 需重建。

    无标记（旧集合）返回 False：不主动删，交由运行时维度自愈兜底。
    桩集合 / 读 metadata 异常一律按「无标记」处理（返回 False），不做破坏性删除。
    """
    try:
        meta = getattr(collection, "metadata", None) or {}
    except Exception:  # noqa: BLE001  读 metadata 异常按无标记处理（不做破坏性删除）
        return False
    stored_dim = meta.get(DIM_KEY)
    stored_model = meta.get(MODEL_KEY)
    dim_mismatch = stored_dim is not None and int(stored_dim) != provider.dimension
    model_mismatch = stored_model is not None and stored_model != provider.model_name
    return dim_mismatch or model_mismatch

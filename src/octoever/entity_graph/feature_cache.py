"""动作/隐性特征统一缓存：Redis 优先，进程内 LRU 兜底。

键由调用方拼好（含租户/数据源/模型/prompt/schema/文本哈希）；值只存
动作码与枚举特征，⛔ 不存原文/evidence。

Redis 不可用（`redis_client` no-op）⇒ 只用进程内缓存；重启会丢，但不会报错。
磁盘兜底不在这里做：Redis 是共享缓存的主路径，避免再维护第三份 JSON。
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from typing import Any

from ..config import settings
from ..utils import redis_client

__all__ = ["clear_cache", "get", "put", "ttl"]

logger = logging.getLogger(__name__)

CACHE_MAX = 2048
DEFAULT_TTL = 30 * 86400

_CACHE: OrderedDict[str, dict] = OrderedDict()


def ttl() -> int:
    try:
        return max(60, int(getattr(
            settings, "entity_graph_similarity_feature_cache_ttl", DEFAULT_TTL)))
    except (TypeError, ValueError):
        return DEFAULT_TTL


_ttl = ttl


def clear_cache() -> None:
    _CACHE.clear()


def get(key: str) -> dict | None:
    hit = _CACHE.get(key)
    if hit is not None:
        _CACHE.move_to_end(key)
        return hit
    remote = redis_client.cache_get(key)
    if isinstance(remote, dict):
        _CACHE[key] = remote
        _CACHE.move_to_end(key)
        while len(_CACHE) > CACHE_MAX:
            _CACHE.popitem(last=False)
        return remote
    return None


def put(key: str, value: dict) -> None:
    if not isinstance(value, dict):
        return
    _CACHE[key] = value
    _CACHE.move_to_end(key)
    while len(_CACHE) > CACHE_MAX:
        _CACHE.popitem(last=False)
    redis_client.cache_set(key, value, ttl=_ttl())

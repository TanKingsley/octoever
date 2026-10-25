"""
Redis 客户端封装 —— 试抓预览快照缓存等复用（P2/P3 消费方接入点）。

设计契约：
- **零硬依赖**：redis-py 未安装 / settings.redis_url 为空 / 连接失败 → 全部降级为 no-op，
  任何消费方都不因缓存不可用而报错（缓存是优化，不是正确性）。
- **降级安静**：连接失败仅记一次 WARN，并冷却 30s 再探测，避免每请求刷日志。
- 面向「URL + 规则 → 页面/解析快照」型键值：`cache_get` / `cache_set` / `cache_delete`
  存取 JSON 值并带 TTL（默认取 settings.redis_snapshot_cache_ttl，即 PRD 5min）。
"""
import json
import logging
import time
from typing import Any

try:
    import redis
except Exception:  # pragma: no cover - redis-py 未安装时兜底
    redis = None

logger = logging.getLogger(__name__)

_conn: Any = None
_ok = False
_probed = False
_disabled_until = 0.0


def redis_url() -> str:
    from ..config import settings  # 惰性导入，避免 utils 被广泛 import 时连锁加载 config
    return (settings.redis_url or "").strip()


def _ensure() -> Any:
    """返回可用连接；不可用返回 None（含冷却期直接短路，不反复尝试）。"""
    global _conn, _ok, _probed, _disabled_until
    if _ok:
        return _conn
    if redis is None or not redis_url():
        return None
    if time.time() < _disabled_until:
        return None
    try:
        c = redis.Redis.from_url(
            redis_url(), socket_connect_timeout=1, socket_timeout=2, decode_responses=True
        )
        c.ping()
        _conn, _ok = c, True
        return c
    except Exception as e:  # noqa: BLE001 - 缓存降级，任何连接异常都吞掉
        _disabled_until = time.time() + 30
        if not _probed:
            logger.warning("Redis 不可用（%s），缓存自动降级为 no-op；30s 后再探测。REDIS_URL=%s", e, redis_url())
            _probed = True
        return None


def reset_client() -> None:
    """丢掉缓存的连接（`redis_url` 热改后调用）。

    🔴 **不 close 旧连接**：并发的缓存读写可能还握着它，close 会把一次配置变更
    变成别人的异常（与 `chroma.reset_client()` 同一理由，交 GC）。
    `_probed` 也归零：换了地址还沿用"上次已告警过"就等于新地址不可达时**一句日志都没有**。
    """
    global _conn, _ok, _probed, _disabled_until
    _conn = None
    _ok = False
    _probed = False
    _disabled_until = 0.0


def cache_get(key: str) -> Any | None:
    c = _ensure()
    if c is None:
        return None
    try:
        raw = c.get(key)
        return json.loads(raw) if raw is not None else None
    except Exception:  # noqa: BLE001
        return None


def cache_set(key: str, value: Any, ttl: int | None = None) -> bool:
    c = _ensure()
    if c is None:
        return False
    try:
        from ..config import settings
        c.set(key, json.dumps(value, ensure_ascii=False), ex=ttl if ttl is not None else settings.redis_snapshot_cache_ttl)
        return True
    except Exception:  # noqa: BLE001
        return False


def cache_delete(key: str) -> None:
    c = _ensure()
    if c is None:
        return
    try:
        c.delete(key)
    except Exception:  # noqa: BLE001
        pass

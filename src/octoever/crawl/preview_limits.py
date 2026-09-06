"""试抓预览 —— 每用户进程内限流（P3 护栏之一）。

按 `(tenant, username)` 内存滑动窗口计数：轻量静态 10 次/分钟、浏览器渲染 3 次/分钟；
超限抛 `RateLimitedError`，由路由层转 HTTP 429 + Retry-After。

**仅进程内、重启清零、不接 Redis**（跨 worker 一致留给未来）。async 单事件循环下
无 await 夹在读写之间 → 无需加锁；若将来被线程池 handler 调用需自行加锁。

force_render=playwright（浏览器渲染）的请求**同时占静态 + 渲染两个桶**——它是一次更重的
抓取，两个预算都消耗。容量检查先行、全通过才落记：任一桶满即 429，不消耗另一个桶的额度。
"""

from __future__ import annotations

import logging
import time

from .metrics import preview_rate_limited

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 60.0
STATIC_BUCKET = 10
RENDER_BUCKET = 3
_MAX_KEYS = 4096  # (tenant,user,bucket) 键数上限；超限丢最旧，防多用户长跑无界增长

_hits: dict[tuple[str, str, str], list[float]] = {}


class RateLimitedError(Exception):
    """请求超限。`message` 给用户中文文案，`retry_after` 秒数（路由层写 Retry-After 头）。"""

    def __init__(self, message: str, retry_after: float) -> None:
        super().__init__(message)
        self.message = message
        self.retry_after = retry_after


def _now() -> float:
    """monotonic 时钟（测试 monkeypatch 点）。"""
    return time.monotonic()


def reset() -> None:
    """清空全部计数（测试钩子；生产不调用）。"""
    _hits.clear()


def _retry_after(now: float, stamps: list[float]) -> float:
    """窗口内最早一次请求还差多久滑出窗口（stamps 非空且升序，stamps[0] 最旧）。"""
    oldest = stamps[0]
    return max(1.0, WINDOW_SECONDS - (now - oldest))


def allow_preview(tenant_id: str, username: str, *, uses_render: bool) -> None:
    """校验并记一次试抓预览；超限抛 `RateLimitedError`（429 语义）。

    - 轻量静态请求只走 static 桶；`uses_render=True`（浏览器渲染）请求同时走 static + render 两桶。
    - 桶满判定后**不落记**直接抛错（失败的请求不消耗另一桶额度）；全通过才两桶各落一次 now。
    """
    now = _now()
    base = (tenant_id, username)
    targets = [("static", STATIC_BUCKET)] + ([("render", RENDER_BUCKET)] if uses_render else [])
    # 容量预检（顺手剪掉本 key 过期戳，防同 key 列表无界增长）
    for bucket, capacity in targets:
        key = (*base, bucket)
        stamps = [t for t in _hits.get(key, ()) if now - t < WINDOW_SECONDS]
        _hits[key] = stamps
        if len(stamps) >= capacity:
            retry_after = _retry_after(now, stamps)
            label = "浏览器渲染" if bucket == "render" else "轻量静态"
            cap = RENDER_BUCKET if bucket == "render" else STATIC_BUCKET
            logger.warning(
                "[crawl] 试抓预览限流拒绝(429): tenant=%s user=%s bucket=%s 已达 %d/%d 次/分钟, retry_after=%ds",
                tenant_id, username, bucket, len(stamps), cap, int(retry_after) + 1,
            )
            preview_rate_limited(tenant_id, bucket)
            raise RateLimitedError(
                f"试抓预览过于频繁（{label}每分钟最多 {cap} 次），请 {int(retry_after) + 1} 秒后重试",
                retry_after,
            )
    # 全通过才落记
    for bucket, _cap in targets:
        _hits.setdefault((*base, bucket), []).append(now)
    _prune()


def _prune() -> None:
    """键数超上限兜底：先丢窗口内已空的键，仍超则按插入序丢最旧（LRU 近似）。"""
    if len(_hits) <= _MAX_KEYS:
        return
    for key in [k for k, v in _hits.items() if not v]:
        del _hits[key]
    while len(_hits) > _MAX_KEYS:
        _hits.pop(next(iter(_hits)))

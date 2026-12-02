"""指标结果缓存（批 1-4 延后的那一项：`docs/pending-worklist.md`「仍延后一项 ① 结果缓存」）。

## 为什么键里必须有**策略指纹**

`_sample_cache` 踩过的那个坑（`db/connector.py:150`，键只有表名）在这里会变成
「A 的行喂给 B」：连接器与 `get_masker` / 分级库都是**空间级单例**，而取数结果取决于
「谁在问」—— 行级权限按 `username + role + 策略` 解析、出口脱敏按 `role_level + 分级 +
脱敏规则` 走。⇒ 键 = **租户 × 用户 × 角色 × 数据源 × 将要执行的 SQL × 四份策略的内容指纹**。

## 两条失效路径（缺一条就会在屏幕上撒谎）

1. **策略或口径变了**：RLS 策略 / 列级权限 / 脱敏规则 / 分级（含分级策略），以及指标本身
   的口径（它体现在 `sql` 文本里）—— 任一变化 ⇒ 指纹或 SQL 变 ⇒ **换一个键**，旧值不再被读到。
   ⛔ 别把指纹做成"进程启动时算一次"：那四个文件都是热改的（`RlsPolicyStore` 自己按
   `(mtime,size,inode)` 判过期，这里只是把**内容**也带进键）。
2. **TTL**：指纹没变，数据本身也会变（今天又卖了几单）。默认 60s，过期即重取。
   ⇒ 这是「缓存最旧能有多旧」的**唯一**界，页面上那句「已缓存」的语义就是它。

## 两条不做

* ⛔ **不缓存失败**（`executed=False` / 403 / 任何异常）：成本防护刚拦下的查询，下一秒
  再拦一次才是对的；把拒绝缓存 60s 等于给"改小查询"的人一条假死路。
* ⛔ **不跨进程共享**：多副本各留一份只是多取几次数，**不会错**；而共享一层要另配
  Redis 与租户隔离，那是另一个设计（`utils/redis_client.py` 是给抓取快照用的）。

## 一处必须记住的取舍

指纹算不出来（策略文件读失败等）⇒ **返回一个每次都不同的串** ⇒ 本请求等价于
「禁用缓存」。方向是**多执行一次**，⛔ 不是「拿旧结果凑」—— 后者会把策略损坏
静默成一个"查询成功"。
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)

#: 缓存存活秒数。⚠️ 改它要同时想清楚「页面上那句『已缓存』承诺了多久的旧数据」。
TTL_SECONDS = 60.0

#: 条目上限（超过就淘汰**最先过期**的那条）。防止有人按日期维度拉满 10k 行还长期驻留。
MAX_ENTRIES = 256

#: 单次结果超过这么多行就不进缓存 —— 命中一次省下的执行时间抵不过内存。
MAX_ROWS_TO_CACHE = 5_000

_lock = threading.Lock()
_cache: dict[tuple, tuple[float, dict]] = {}


# ---------------------------------------------------------------- 指纹


def _hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def policy_fingerprint(tenant_id: str) -> str:
    """四份策略的**内容**指纹：RLS / 列级权限 / 脱敏规则 / 分级（含分级策略）。

    🔴 任何一份读不出来 ⇒ 返回带时间戳的串（每次不同）⇒ 这一跳永不命中。
    ⛔ 别改成「读不出来就只算其他三份」：那等于让策略损坏期间继续复用旧结果。
    """
    try:
        from .column_acl import get_acl_store
        from .data_levels import get_levels_store, get_policy_store
        from .data_masking import get_masker
        from .rls_policy import get_rls_store

        parts = [
            get_rls_store(tenant_id).load().to_dict(),
            get_acl_store(tenant_id).load().to_dict(),
            get_masker(tenant_id).get_config(),
            get_levels_store(tenant_id).get_levels(),
            get_policy_store(tenant_id).get_policy(),
        ]
        return _hash(parts)
    except Exception as e:  # noqa: BLE001 - 指纹算不出来 ⇒ 禁用缓存（见模块头）
        logger.warning("指标结果缓存：策略指纹算不出来，本轮不缓存（%s: %s）",
                       type(e).__name__, e)
        return f"unavailable:{time.time_ns()}"


def make_key(*, tenant_id: str, username: str, role: str, datasource_id: str = "",
             db_name: str = "", db_names: Any = None, sql: str = "",
             extra: str = "") -> tuple:
    """缓存键。🔴 `sql` 是**过 RLS 之前**的原始 SQL：策略指纹负责表达"注入什么"，
    SQL 负责表达"取什么"（指标口径 / 维度 / 过滤 / 时间范围 / limit 全在里面）。"""
    return (
        "metric-result",
        tenant_id or "",
        username or "",
        role or "",
        datasource_id or "",
        db_name or "",
        tuple(db_names or ()),
        sql or "",
        extra or "",
        policy_fingerprint(tenant_id),
    )


# ---------------------------------------------------------------- 存取


def get(key: tuple) -> dict | None:
    """命中返回**深拷贝**（调用方会往里加字段，⛔ 别让它改到缓存里那份）。"""
    now = time.time()
    with _lock:
        item = _cache.get(key)
        if item is None:
            return None
        expires, value = item
        if expires <= now:
            _cache.pop(key, None)
            return None
        return copy.deepcopy(value)


def put(key: tuple, value: dict) -> None:
    """写一条。⚠️ 行数超限 / 值不可深拷贝 ⇒ 静默不缓存（缓存是优化，⛔ 不许影响取数）。"""
    if not isinstance(value, dict):
        return
    try:
        if int(value.get("row_count") or 0) > MAX_ROWS_TO_CACHE:
            return
        stored = copy.deepcopy(value)
    except Exception as e:  # noqa: BLE001
        logger.warning("指标结果缓存：值不可拷贝，本轮不缓存（%s: %s）", type(e).__name__, e)
        return
    now = time.time()
    with _lock:
        if len(_cache) >= MAX_ENTRIES and key not in _cache:
            # 淘汰最先过期的那条（数据都短命，按过期时间排就是按"最没用"排）
            oldest = min(_cache, key=lambda k: _cache[k][0])
            _cache.pop(oldest, None)
        _cache[key] = (now + TTL_SECONDS, stored)


def clear(tenant_id: str = "") -> None:
    """清空（测试与「策略刚改完、等不起 60s」的场景用）。

    `tenant_id` 给了就只清这个租户的键（键的第 2 位）。
    """
    with _lock:
        if not tenant_id:
            _cache.clear()
            return
        for k in [k for k in _cache if len(k) > 1 and k[1] == tenant_id]:
            _cache.pop(k, None)


def stats() -> dict:
    """`{entries, earliest_expiry}` —— 观测用（⛔ 不含任何键内容：键里有用户名）。"""
    now = time.time()
    with _lock:
        live = [v[0] for v in _cache.values() if v[0] > now]
        return {"entries": len(live),
                "earliest_expiry": round(min(live) - now, 1) if live else None}

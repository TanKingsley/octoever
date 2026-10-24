"""数据源心跳探测（P1-3）—— **只连一下、只跑 `SELECT 1`**。

## 🔴 为什么不复用查询执行链路

账本原话：「⛔ 不要复用查询执行（会污染慢查询口径）」。两层的理由：

1. **口径污染**：`utils/query_perf.py` 的样本是「一次真正执行过的 SQL」。心跳每 15 分钟对每个
   数据源各打一条 `SELECT 1`（毫秒级），会把 P50 往下拉、`max` 看不见真慢查询 —— 而这块板子
   存在的目的就是看慢查询。
2. **语义不同**：查询链路带 RLS 注入、脱敏、成本防护、缓存 —— 心跳要回答的只有一个问题：
   **这台库现在连不连得上**。

⇒ 这里用**独立短连接 + 原生 `SELECT 1`**，用完 `dispose()`。⛔ 不碰 `get_executor`/`get_connector`
（那两个是按租户常驻的缓存，心跳去改它们的生命周期会把正常查询的连接池搅乱）。

## 探测本身不抛

`probe()` **永远返回 dict**（`ok=False` + `error`），不向外抛 —— 调用方是后台循环，一条坏数据源
不该让其余数据源这一轮都不体检。⚠️ 超时不是这里的责任：调用方用 `asyncio.wait_for` 兜住，
本函数只设置驱动侧的 connect timeout（能设的方言才设）。
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

#: 驱动侧连接超时（秒）。⚠️ 心跳是「连得上吗」，不是「跑得快吗」—— 5 秒足够区分。
CONNECT_TIMEOUT_S = 5.0


def _connect_args(db_type: str) -> dict:
    """按方言给 `create_engine` 挂连接超时。

    ⚠️ 键名各方言不同，塞错了 `create_engine` **直接抛 TypeError**（会在 probe 里被兜住，
    表现为永远 `ok=False`）⇒ 这里只对**确认支持**的两种给，其余留空走驱动默认。
    """
    if db_type in ("mysql", "postgresql"):
        return {"connect_timeout": int(CONNECT_TIMEOUT_S)}
    if db_type == "sqlite":
        return {"timeout": CONNECT_TIMEOUT_S}
    return {}


def probe(item: dict) -> dict:
    """连一次数据源并执行 `SELECT 1`。返回 health 形状：`ok / checked_at / latency_ms / error`。"""
    from .db_url import compose_db_url

    started = time.perf_counter()
    ok, err = False, ""
    engine = None
    try:
        # 🔴 先看**原始字段**再拼 URL：`compose_db_url({})` 会兜底成 `sqlite:///data/dev.db`，
        #    拿拼好的串判空永远不会空 —— 那样一条缺类型/缺库名的坏记录会去探本机开发库，
        #    然后报「连接正常」。缺字段就是坏记录，如实说缺什么。
        db_type = (item.get("db_type") or "").strip().lower()
        if not db_type or not (item.get("db_name") or "").strip():
            err = "连接串不完整（缺类型或库名）"
        else:
            from sqlalchemy import create_engine, text

            url = compose_db_url(item)
            engine = create_engine(
                url, pool_pre_ping=True, connect_args=_connect_args(db_type),
            )
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            ok = True
    except Exception as e:  # noqa: BLE001 —— 探测失败就是「库坏了」，不是本函数的异常
        err = f"{type(e).__name__}: {e}"
    finally:
        if engine is not None:
            try:
                engine.dispose()
            except Exception:  # noqa: BLE001
                pass
    return {
        "ok": ok,
        # ⚠️ UTC 带时区：前端/运维跨时区看同一份数据，别用本地裸时间
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "error": "" if ok else err[:200],
    }

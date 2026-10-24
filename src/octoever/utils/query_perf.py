"""查询执行耗时采样 —— 给**运维大盘**用的进程内有界缓冲（P1-4）。

## 为什么是内存，不是落库

耗时今天只进 Prometheus Histogram（`api/pipeline.py` 的 `_bm_stage_duration`），
**大盘读不到**。而 `query_history` 是「每问一行」的高频表，为一块看板给它加列要走
三腿同构（列 + 迁移 + `models/utilities.py` 的 DDL leg）—— 收益不值这个代价。

⇒ 这里用**有界环形缓冲**（`maxlen=500`）：重启清零、单进程有效、多副本各算各的。
这是**已知边界**，与 `AlertStore` 常驻内存同一条纪律 —— ⛔ 别把它当成「历史慢查询台账」，
要复盘历史请查审计/`query_history`。

## 口径（三条，⛔ 改之前先想清楚）

1. **样本 = 一次真正执行过的 SQL**（`execution` 阶段墙钟，含驱动往返，不含模型与校验）。
   缓存命中的轮次没有执行阶段 ⇒ 不进样本（否则 p95 会被缓存命中拉低，慢查询反而看不出来）。
2. **`slow_ms` 是判定线**：`elapsed_ms >= slow_ms` 记一条慢查询。默认 3000ms。
3. **SQL 只留前 300 字**：这里的数据会出现在大盘上，长 SQL 既没人看也会把响应撑大。
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Any

# 有界：⚠️ 改大之前先算内存（一条样本约 = SQL 300 字 + 元数据 ≈ 0.5KB）
MAX_SAMPLES = 500
# 慢查询判定线（毫秒）。⛔ 不是「告警阈值」—— 它只决定大盘上那条「慢查询 N 次」怎么算
SLOW_MS = 3000
SQL_PREVIEW = 300

_samples: deque[dict[str, Any]] = deque(maxlen=MAX_SAMPLES)
_lock = threading.Lock()


def record(tenant_id: str | None, elapsed_ms: float, *, sql: str = "",
           datasource: str = "", question: str = "") -> None:
    """记一次**已执行**的 SQL 耗时。失败绝不拖累查询本身。"""
    try:
        item = {
            "ts": time.time(),
            "tenant": tenant_id or "",
            "elapsed_ms": round(float(elapsed_ms or 0), 1),
            "sql": (sql or "")[:SQL_PREVIEW],
            "datasource": datasource or "",
            "question": (question or "")[:120],
        }
        with _lock:
            _samples.append(item)
    except Exception:  # noqa: BLE001 —— 看板数据绝不拖累查询
        pass


def _pct(sorted_vals: list[float], q: float) -> float:
    """最近秩法（nearest-rank）取分位。

    ⚠️ 不要写成 `round(q * (n-1))`：4 个样本取 P50 时它会落到**第 3 个**（Python 的
    `round(1.5)` 是银行家舍入 ⇒ 2），中位数被抬高一档。`ceil(q*n)-1` 才是标准最近秩。
    ⛔ 也不插值：样本少时插值会造出一次都没发生过的耗时。
    """
    if not sorted_vals:
        return 0.0
    idx = max(0, min(len(sorted_vals) - 1, math.ceil(q * len(sorted_vals)) - 1))
    return sorted_vals[idx]


def snapshot(tenant_id: str | None = None, *, slow_ms: int = SLOW_MS) -> dict[str, Any]:
    """大盘口径的耗时快照。

    `tenant_id` 为空 = 全平台（超管看）；非空 = 只算该空间。
    """
    with _lock:
        items = list(_samples)
    if tenant_id:
        items = [i for i in items if i["tenant"] == tenant_id]

    vals = sorted(i["elapsed_ms"] for i in items)
    slow = sorted((i for i in items if i["elapsed_ms"] >= slow_ms),
                  key=lambda i: i["elapsed_ms"], reverse=True)
    return {
        "samples": len(vals),
        "capacity": MAX_SAMPLES,
        "slow_ms": slow_ms,
        "slow_count": len(slow),
        "p50_ms": round(_pct(vals, 0.50), 1),
        "p95_ms": round(_pct(vals, 0.95), 1),
        "max_ms": round(vals[-1], 1) if vals else 0.0,
        # 只回前 10 条最慢的：大盘是「看一眼」的地方，不是查询台
        "slow": [
            {k: i[k] for k in ("ts", "elapsed_ms", "datasource", "sql", "question")}
            for i in slow[:10]
        ],
        # ⚠️ 进程内样本，重启清零 —— 必须让看板把这句话显示出来
        "scope": "进程内（重启清零）",
    }


def reset_for_tests() -> None:
    """仅测试用：清空样本。"""
    with _lock:
        _samples.clear()

"""取数结果的 JSON 兜底编码器（SSE 帧与证据包导出**共用一份**）。

🔴 取数结果里**本来就有** `Decimal`（MySQL `DECIMAL`）、`date/datetime`（日期列）、
`timedelta`（`TIME` 列）与 `bytes` —— 它们会同时出现在 `step_result.rows` 和
`done.graph` 的节点/边属性里。stdlib `json.dumps` 一个都编不了，**整条流会在这里断**
（实测：`TypeError: Object of type Decimal is not JSON serializable`，前端只看到
一个 `model_error`，像是模型挂了）。

转换口径与 NL2SQL 结果出口（`api/pipeline.py:1584-1594`）**逐档一致**，别另立一套：
`Decimal → float`、日期 → ISO、`bytes → utf-8`。`timedelta` 走 `str()`（"0:01:23"
比总秒数更像人话；它只用于展示，不参与计算）。

⚠️ 为什么放在 `entity_graph/` 而不是 `api/`：`evidence.py` 要打包同一批值，
而 `entity_graph` 不该反向 import `api`。两边都从这里取，就不会各写一套。
"""

from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

__all__ = ["dumps", "json_default"]


def json_default(o: Any) -> Any:
    """`json.dumps` 的 `default=`。认不出的类型**照常抛**（别静默变成字符串）。"""
    if isinstance(o, (bytes, bytearray)):
        return o.decode("utf-8", errors="replace")
    if isinstance(o, (datetime, date, time)):
        return o.isoformat()
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, timedelta):
        return str(o)
    raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")


def dumps(obj: Any, **kw: Any) -> str:
    """`json.dumps` + 上面那个兜底（`ensure_ascii=False` 是本仓统一口径）。"""
    kw.setdefault("ensure_ascii", False)
    return json.dumps(obj, default=json_default, **kw)

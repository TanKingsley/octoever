"""串并案 S7：球面距离与坐标解析（纯函数，不依赖 GIS 库）。

⚠️ 只有 `case_info` 真的带 `longitude/latitude` 时才走这里；缺列/缺值一律由
`similarity.eligible()` 降级回区县硬门。⛔ 别用「区县中心」冒充真实坐标——
演示库的坐标是 seed 脚本按区县/街道确定性合成的，只为验证机制。
"""

from __future__ import annotations

import math
from typing import Any

__all__ = ["MAX_KM", "haversine_km", "parse_coord"]

MAX_KM = 20015.0  # 地球半周长，超过它一定是坏值
_EARTH_KM = 6371.0088


def parse_coord(value: Any, *, limit: float) -> float | None:
    """`str/Decimal/None` ⇒ `float`；非数字或越界 ⇒ `None`（降级，不抛）。"""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(out) or abs(out) > limit:
        return None
    return out


def haversine_km(lat_a: float, lon_a: float, lat_b: float, lon_b: float) -> float:
    """两点球面距离（km）。输入已由调用方校验过范围。"""
    p1, p2 = math.radians(lat_a), math.radians(lat_b)
    dp = p2 - p1
    dl = math.radians(lon_b - lon_a)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * _EARTH_KM * math.asin(min(1.0, math.sqrt(h)))

"""限速默认值唯一解析 —— 所有默认档（新建源/站点访问/模板/引擎兜底）共用。

call-time 读 settings（非 import 缓存），便于测试 monkeypatch 与热配置；
只 import `config`（leaf），不会与 store/access 形成环。
0 = 不限速（合法值，返回方不得再用 `x or 30` 吞 0）。
"""

from __future__ import annotations

from ..config import settings

_FALLBACK = 120.0


def rate_default() -> float:
    """`settings.crawl_rate_per_min_default`（默认 120），非法配置回退 120；0 原样保留。"""
    v = getattr(settings, "crawl_rate_per_min_default", None)
    try:
        return max(0.0, float(v))
    except (TypeError, ValueError):
        return _FALLBACK

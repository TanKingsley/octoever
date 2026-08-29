"""标准 5 字段 cron 匹配工具。

抽取调度（extraction.scheduler）与爬虫调度（crawl.scheduler / crawl.cronviz）共用同一实现，
避免「同语义双实现漂移」，也让 crawl 模块不依赖 extraction 即可独立加载。
"""

from __future__ import annotations

import time as _time


def cron_match(cron: str, now: _time.struct_time) -> bool:
    """检查当前时间是否匹配 cron 表达式（5字段: min hour dom month dow）。

    返回 True 表示此刻应该触发。
    """
    try:
        parts = cron.strip().split()
        if len(parts) != 5:
            return False
        minute, hour, dom, month, dow = parts

        def _match(field: str, value: int) -> bool:
            if field == "*":
                return True
            for item in field.split(","):
                if "/" in item:
                    base, step = item.split("/")
                    step = int(step)
                    if base == "*":
                        if value % step == 0:
                            return True
                    else:
                        rng = base.split("-")
                        lo = int(rng[0])
                        hi = int(rng[1]) if len(rng) > 1 else 59
                        if lo <= value <= hi and (value - lo) % step == 0:
                            return True
                elif "-" in item:
                    lo, hi = item.split("-")
                    if int(lo) <= value <= int(hi):
                        return True
                elif item.isdigit() and int(item) == value:
                    return True
            return False

        return (
            _match(minute, now.tm_min) and
            _match(hour, now.tm_hour) and
            _match(dom, now.tm_mday) and
            _match(month, now.tm_mon) and
            _match(dow, now.tm_wday + 1)  # tm_wday: 0=Mon → cron: 1=Mon
        )
    except Exception:
        return False

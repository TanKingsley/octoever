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


#: 五字段各自的取值范围（含端点）。
_CRON_BOUNDS = ((0, 59), (0, 23), (1, 31), (1, 12), (1, 7))


def is_valid_cron(cron: str) -> bool:
    """5 字段 cron 能否被 `cron_match` 理解（格式 + 值域）。

    只回答「写得对不对」，⛔ 不回答「将来会不会触发」（例如 `0 0 30 2 *` 永不存在）。

    🔴 有一处必须挡：星期字段的 **0（周日）在本仓的匹配器里永远不匹配**
    （`cron_match` 用 `tm_wday + 1` 给 1..7），放行 0 = 给用户一条**永不触发的
    计划且不报错**。⇒ 0 判非法，要周日就写 7。
    """
    fields = str(cron or "").strip().split()
    if len(fields) != 5:
        return False
    try:
        for field, (lo, hi) in zip(fields, _CRON_BOUNDS):
            if field == "*":
                continue
            if not field or field.startswith(",") or field.endswith(","):
                return False
            for item in field.split(","):
                if not item:
                    return False
                if "/" in item:
                    if item.count("/") != 1:
                        return False
                    base, step = item.split("/")
                    if not step.isdigit() or not 1 <= int(step) <= hi:
                        return False
                    if base == "*":
                        continue
                    item = base
                if "-" in item:
                    parts = item.split("-")
                    if len(parts) != 2 or not all(p.isdigit() for p in parts):
                        return False
                    a, b = int(parts[0]), int(parts[1])
                    if not (lo <= a <= b <= hi):
                        return False
                else:
                    if not item.isdigit() or not lo <= int(item) <= hi:
                        return False
        return True
    except Exception:  # noqa: BLE001 —— 任何解析异常都按"写得不对"
        return False

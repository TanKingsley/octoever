"""cron 表达式可视化 —— 人话描述 + 未来 N 次执行时间（供前端表单实时预览）。

复用 extraction.scheduler._cron_match 的匹配语义（5 字段: min hour dom month dow），
保证「前端预览」与「后端调度实际触发」同构，不引入 JS/Python 双实现漂移。
"""

from __future__ import annotations

import time as _time

from ..extraction.scheduler import _cron_match

_WEEKDAY_CN = {1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五", 6: "周六", 7: "周日"}


def describe_cron(cron: str) -> str:
    """cron 表达式 → 人话描述。非法/无法识别 → 返回「自定义表达式」类文案（不抛错）。"""
    parts = (cron or "").strip().split()
    if len(parts) != 5:
        return "无效 cron（需 5 个字段）"
    minute, hour, dom, month, dow = parts

    def _step(field: str, what: str) -> str | None:
        # 形如 */5 或 0-30/10 → 「每 N{what}」
        if "/" in field:
            base, step = field.split("/", 1)
            if base == "*" and step.isdigit():
                return f"每 {step}{what}"
        return None

    # 每分钟
    if parts == ["*"] * 5:
        return "每分钟"
    # 每 N 分钟（分字段步长，其余全 *）
    if hour == "*" and dom == "*" and month == "*" and dow == "*":
        m = _step(minute, " 分钟")
        if m:
            return m
    # 每 N 小时（时字段步长，整点）
    if minute == "0" and dom == "*" and month == "*" and dow == "*":
        h = _step(hour, " 小时（整点）")
        if h:
            return h
    # 每周 W H:00
    if minute == "0" and dom == "*" and month == "*" and dow.isdigit() and 1 <= int(dow) <= 7:
        return f"每周 {_WEEKDAY_CN[int(dow)]} {hour}:00"
    # 每天 H:00
    if minute == "0" and dom == "*" and month == "*" and dow == "*":
        return f"每天 {hour}:00"
    # 每月 D 日 H:00
    if minute == "0" and hour.isdigit() and dom.isdigit() and month == "*" and dow == "*":
        return f"每月 {dom} 日 {hour}:00"
    # 每年 M 月 D 日 H:00
    if minute == "0" and hour.isdigit() and dom.isdigit() and month.isdigit() and dow == "*":
        return f"每年 {month} 月 {dom} 日 {hour}:00"
    return "自定义 cron 表达式"


def next_cron_times(cron: str, n: int = 3) -> list[str]:
    """未来 n 次执行时间（每次 +1 分钟扫描，最多 366 天）。非法表达式 → []。"""
    if len((cron or "").strip().split()) != 5:
        return []
    out: list[str] = []
    now = _time.time()
    for offset in range(1, 366 * 24 * 60 + 1):
        t = _time.localtime(now + offset * 60)
        if _cron_match(cron, t):
            out.append(_time.strftime("%Y-%m-%d %H:%M", t))
            if len(out) >= n:
                break
    return out


def preview_cron(cron: str, n: int = 3) -> dict:
    """组合预览：描述 + 未来 n 次。非法 → ok=False。"""
    if len((cron or "").strip().split()) != 5:
        return {"ok": False, "description": describe_cron(cron), "next": []}
    return {"ok": True, "description": describe_cron(cron), "next": next_cron_times(cron, n)}

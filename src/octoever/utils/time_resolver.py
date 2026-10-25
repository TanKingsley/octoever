"""
时间智能 —— 规则初筛（0 token）+ 轻量 LLM 解析（~150 token）。

将自然语言中的时间表达转为具体日期范围，注入 Schema prompt 帮助 LLM 生成准确 SQL。
"""

from __future__ import annotations

import calendar
import logging
import re
from datetime import date, datetime, timedelta

logger = logging.getLogger(__name__)

# ── 规则初筛：是否有时间表达 ──

_TIME_PATTERNS: list[str] = [
    # 相对时间
    r"(上上个?|上|下下个?|下|[本这])\s*(个?\s*)?(周|星期|月|季度?|年)",
    # ⚠️ 「近七天」是同等常见的写法：只认阿拉伯数字会让这类问句**完全不被识别**，
    # 时间上下文不注入提示词，模型只能自己猜区间（A3 的 parse_range 也一并支持汉字数字）。
    r"(最近|近|过去|未来|接下来|往后)\s*(\d+|[一二两三四五六七八九十])\s*个?\s*(天|周|月|年|小时|分钟)",
    r"(昨天|前天|今天|明天|后天|大前天|大后天)",
    r"(去年|今年|明年|前年|后年)",
    r"(上|本|这|下)\s*(半年)",
    r"(上半年|下半年|Q[1-4]|第[一二三四]季度)",
    r"(同比|环比|YOY|QOQ|YTD|MTD|QTD)",
    r"最近\s*(一|两|三|四|五|六|七|八|九|十)?\s*(周|月|年|季度)",
    # 绝对时间
    r"(20\d{2})\s*年\s*(\d{1,2})?\s*月?",
    r"(\d{1,2})\s*月\s*(\d{1,2})?\s*日?",
    r"(20\d{2}-\d{2}-\d{2})",
    r"(元旦|春节|清明|劳动|端午|中秋|国庆|圣诞|新年)",
    # 范围
    r"(从|自|由|自从|from).*(到|至|直到|to)",
    r"(之间|以来|以内|之后|之前|之后)",
]


def has_time_expression(question: str) -> bool:
    """规则初筛：问题是否包含时间表达。0 token。"""
    q = question.strip()
    for pat in _TIME_PATTERNS:
        if re.search(pat, q):
            return True
    return False


# ── 结构化区间（A3）：给「指标优先」用的确定性解析 ──
#
# 与上面的 LLM 解析**刻意分开**：LLM 那份产出的是**给人/给模型看的自然语言**，
# 而且每次结果可能不同。指标口径要在两次相同的提问之间产出**逐字相同**的 SQL，
# 所以这里只做**闭集规则解析**：
#
# ✅ 认识：今天/昨天/前天、本周/上周、本月/上月、本季度/上季度、今年/去年/前年、
#         最近 N 天|周|月|年（N 支持阿拉伯数字与一~十）、YYYY-MM-DD 单日、
#         `A 到 B`（ISO 或 `YYYY年M月D日` 两端齐全）。
# ⛔ 不认识（⇒ `None` ⇒ 调用方回落自由 SQL）：同比/环比、上半年/下半年、Q1/Q2…、
#         第 X 季度、只给一端的范围（"3月以来"）、跨年歧义的 `M月D日`、任何模糊表达。
#
# ⚠️ 「不知道就返回 None」是这条函数的**正确行为**，⛔ 别为了少回落而猜
# —— 猜出来的区间会让指标算在错的时间窗上，且没有任何红灯能查出来。

_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
           "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

#: 一旦出现，任何区间都**不认**（这些问法要的是对比/分期/排名，不是单一时间窗）。
#: ⚠️ 未来时（下个月/明年…）与「上上个月」也一并挡住：前者算出来必然是空集，
#: 后者会被「上月」误命中而算成错的时间窗（**静默算错**比回落危险得多）。
_UNSUPPORTED_TIME_RE = re.compile(
    r"(同比|环比|上半年|下半年|Q[1-4]|第[一二三四]季度|YOY|QOQ|YTD|MTD|QTD"
    r"|下个?月|下季度|下周|下个?星期|明年|后年|上上个?)", re.I)

_ISO_RANGE_RE = re.compile(
    r"(20\d{2}-\d{2}-\d{2})\s*(?:到|至|~|～|—|--)\s*(20\d{2}-\d{2}-\d{2})")
_CN_RANGE_RE = re.compile(
    r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?\s*(?:到|至|~|～|—)\s*"
    r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?")
_ISO_DAY_RE = re.compile(r"(20\d{2}-\d{2}-\d{2})")
_RECENT_RE = re.compile(
    r"(?:最近|近|过去)\s*(\d{1,3}|[一二两三四五六七八九十])\s*个?\s*(天|日|周|星期|月|年)")


def _to_int(raw: str) -> int | None:
    raw = (raw or "").strip()
    if raw.isdigit():
        return int(raw) or None
    return _CN_NUM.get(raw)


def _month_bounds(d: date) -> tuple[date, date]:
    first = d.replace(day=1)
    nxt = (first.replace(year=first.year + 1, month=1) if first.month == 12
           else first.replace(month=first.month + 1))
    return first, nxt - timedelta(days=1)


def _add_months(d: date, n: int) -> date:
    y = d.year + (d.month - 1 + n) // 12
    m = (d.month - 1 + n) % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _quarter_bounds(d: date, back: int = 0) -> tuple[date, date]:
    q_start_month = (d.month - 1) // 3 * 3 + 1
    start = date(d.year, q_start_month, 1)
    if back:
        start = _add_months(start, -3 * back)
    end_month = start.month + 2
    end = date(start.year, end_month, calendar.monthrange(start.year, end_month)[1])
    return start, end


def _iso(a: date, b: date) -> tuple[str, str] | None:
    return (a.isoformat(), b.isoformat()) if a <= b else None


def parse_range(question: str, today: date | None = None) -> tuple[str, str] | None:
    """把问句里的时间表达解析成**闭区间** `(start, end)`（ISO 日期）；解析不出 ⇒ None。

    Args:
        question: 用户问句（改写前后的时间词一致，用哪份都行）。
        today: 注入「今天」，**测试必须传**（否则用例会随日历漂移）。

    Returns:
        `("YYYY-MM-DD", "YYYY-MM-DD")`，两端**都含**（执行器生成 `BETWEEN`）。
    """
    q = (question or "").strip()
    if not q or _UNSUPPORTED_TIME_RE.search(q):
        return None
    today = today or date.today()

    m = _ISO_RANGE_RE.search(q)
    if m:
        return _iso(date.fromisoformat(m.group(1)), date.fromisoformat(m.group(2)))

    m = _CN_RANGE_RE.search(q)
    if m:
        try:
            a = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            b = date(int(m.group(4)), int(m.group(5)), int(m.group(6)))
        except ValueError:
            return None
        return _iso(a, b)

    m = _RECENT_RE.search(q)
    if m:
        n = _to_int(m.group(1))
        if not n or n > 3650:
            return None
        unit = m.group(2)
        if unit in ("天", "日"):
            return (today - timedelta(days=n - 1)).isoformat(), today.isoformat()
        if unit in ("周", "星期"):
            return (today - timedelta(days=7 * n - 1)).isoformat(), today.isoformat()
        # 月/年都用 `_add_months` 的日期夹取：`date(2024,2,29)` 减一年会抛 ValueError
        return ((_add_months(today, -n if unit == "月" else -12 * n) + timedelta(days=1))
                .isoformat(), today.isoformat())

    m = _ISO_DAY_RE.search(q)
    if m:
        try:
            d = date.fromisoformat(m.group(1))
        except ValueError:
            return None
        return d.isoformat(), d.isoformat()

    if "今天" in q:
        return today.isoformat(), today.isoformat()
    if "前天" in q:
        d = today - timedelta(days=2)
        return d.isoformat(), d.isoformat()
    if "昨天" in q:
        d = today - timedelta(days=1)
        return d.isoformat(), d.isoformat()

    if re.search(r"(本周|这周|这个?星期)", q):
        start = today - timedelta(days=today.weekday())
        return start.isoformat(), (start + timedelta(days=6)).isoformat()
    if re.search(r"(上周|上个?星期)", q):
        start = today - timedelta(days=today.weekday() + 7)
        return start.isoformat(), (start + timedelta(days=6)).isoformat()

    if re.search(r"(本月|这个月|这月)", q):
        return _iso(*_month_bounds(today))
    if re.search(r"(上月|上个月)", q):
        return _iso(*_month_bounds(_add_months(today.replace(day=1), -1)))

    if re.search(r"(本季度|这个?季度)", q):
        return _iso(*_quarter_bounds(today))
    if re.search(r"(上季度|上个季度)", q):
        return _iso(*_quarter_bounds(today, back=1))

    if re.search(r"(今年|本年)", q):
        return _iso(date(today.year, 1, 1), date(today.year, 12, 31))
    if "去年" in q:
        return _iso(date(today.year - 1, 1, 1), date(today.year - 1, 12, 31))
    if "前年" in q:
        return _iso(date(today.year - 2, 1, 1), date(today.year - 2, 12, 31))

    return None


# ── LLM 时间解析 ──

_TIME_PARSE_PROMPT = """你是一个时间解析器。当前日期是 {today}。

请把以下问题中的时间表达解析为具体的日期范围或具体日期。

问题: {question}

要求:
1. 输出格式: 具体日期说明（不需要 JSON，直接自然语言写清楚）
2. 如果时间表达是相对的（"上个月"、"最近7天"），请基于当前日期 {today} 计算
3. 如果包含多个时间段，分别列出
4. 如果有模糊表达无法确定具体日期，给出最可能的解读
5. 60 字以内
6. 如果是同比/环比，标明对比的两个时间段
7. 如果是 YTD/MTD/QTD，解释含义并计算

示例:
- "上个月的案件" → 2026-06-01 到 2026-06-30
- "最近7天" → 2026-07-03 到 2026-07-09
- "今年Q1同比" → 2026-01-01~2026-03-31 对比 2025-01-01~2025-03-31
- "本周" → 本周一(7月6日)到周日(7月12日)
"""


async def resolve(question: str) -> str:
    """LLM 解析时间表达，返回具体时间描述。~150 token，0.5s。"""
    try:
        from ..interpreter import _get_light_llm
        from langchain_core.messages import HumanMessage

        llm = _get_light_llm("timeresolve")
        today = date.today().strftime("%Y-%m-%d (%A)")
        prompt = _TIME_PARSE_PROMPT.format(today=today, question=question)
        response = await llm.ainvoke([HumanMessage(content=prompt)])
        text = (response.content if hasattr(response, "content")
                else str(response)).strip()
        logger.info(f"⏰ 时间解析: '{question[:50]}...' → {text[:80]}")
        return text
    except Exception as e:
        logger.warning(f"时间解析失败: {e}")

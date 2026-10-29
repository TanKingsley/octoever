"""叙述**数值核对**（S3 ②）—— 🔴 只告警，⛔ 不阻断导出。

## 它补的是哪条红线

`narrative.REDLINE` 第 2 条写着「⛔ 不许自己计算任何数字，只能复述表里出现过的数」。
那是一句**提示词**，模型完全可以不听（G2：规则只有提示词、没有代码闸）。
本模块就是那道闸 —— 但它只做**核对**：把叙述里出现、而在该章数据里**找不到**的
数字列出来，追加在报告末尾。

⛔ 绝不因此失败 / 删段 / 重写：叙述是可选面，报告本身仍然有用；
   而"模型可能算了数"这件事，读者有权知道，但**不该由平台替他删掉**。

## 为什么先算窄、宁漏不误

白名单比"聪明地对上"更重要 —— 误报会让读者逐渐忽略这条提示（那比没有还糟）：

* **小整数 0–12**：`三个辖区`、`前两类`、`第 2 章` 这类计数/序数，不是数据。
* **年份 1900–2100**：期次、标题里的「2026 年」。
* **期次那一行里的数字**：模型复述报告期是**对的**，不该被当成编造。
* **单位换算**：`12.3 万` ⇒ 123000、`35%` ⇒ 0.35（数据里存的是比率时）。
* **衍生指标**：`0–1` 之间的数据值允许被写成百分数（`0.35` ⇒ `35%`）。

⚠️ 反过来说：`12` 与 `1200` 是两个不同的数，**不做**"乘 100 就算对得上"的宽容 ——
那正是模型算错时最常见的形状（把占比当千分数写）。

## 只在两遍式（`enable_two_pass_narrative`）下运行

单遍模式的 payload 含**全部**章节，模型在一章里引用另一章的数很常见，
逐章核对会大面积误报；而「存量模板关掉开关 ⇒ 旧行为逐字节不变」要求
这道闸不能改变旧模板的输出。⇒ 两遍式模式下**每章的 payload 互相隔离**，
"这一章的数只该来自这一章的数据"才成立（这也正是能核对的前提）。
"""

from __future__ import annotations

import re

#: 一条告警里最多列几个数字（再多就不是提示，是一份清单）。
MAX_REPORTED = 8

#: 数值比对的容差（相对 + 绝对）。数据侧多为 float/Decimal，各自舍入不同。
_REL_TOL = 1e-6
_ABS_TOL = 0.005

#: 小整数（计数 / 序数）与年份 —— 不是数据，⛔ 别当成"编造的数字"。
_WHITELIST_INTS = frozenset(range(13))
_WHITELIST_YEARS = range(1900, 2101)

#: 数字 token。⚠️ 前后都不允许紧贴数字或小数点，避免把 `1.2.3` 切成两段。
_NUM_RE = re.compile(r"(?<![\d.])[-+]?\d[\d,]*(?:\.\d+)?(?![\d])")

#: 数字后面紧跟的单位（决定要不要换算）。
_UNITS = {"万": 1e4, "亿": 1e8}


def _as_number(value) -> float | None:
    """单元格 / 字符串 → 数字；**认不出就返回 `None`**（⛔ 别把 `"暂无"` 当 0）。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return float(value)
    try:
        return float(str(value).strip().replace(",", ""))
    except (TypeError, ValueError):
        return None


def _round(v: float) -> float:
    # 12 位有效数字足够吃掉 float/Decimal 的舍入差，又不会把 1234 与 1234.0001 混成同一个。
    return float(f"{v:.12g}")


def allowed_values(results) -> set[float]:
    """本章数据里**出现过的**数值（含 `0–1` 比率换算成百分数的那一份）。"""
    out: set[float] = set()
    for res in results:
        for part in (getattr(res, "parts", ()) or (res,)):
            if not getattr(part, "ok", False):
                continue
            for row in getattr(part, "rows", ()) or ():
                for cell in row:
                    v = _as_number(cell)
                    if v is None:
                        continue
                    out.add(_round(v))
                    # 数据存 0.35、叙述写 35%：合法（同一条口径的两种写法）。
                    if -1.0 <= v <= 1.0:
                        out.add(_round(v * 100))
    return out


def _candidates(token: str, unit: str) -> set[float]:
    """一个 token 可能代表的数值。⚠️ **只做单位换算**，⛔ 不做四则运算。"""
    raw = token.replace(",", "").lstrip("+")
    try:
        num = float(raw)
    except ValueError:
        return set()
    out = {_round(num)}
    if unit in _UNITS:
        out.add(_round(num * _UNITS[unit]))
    return out


def _matches(value: float, allowed: set[float]) -> bool:
    if value in allowed:
        return True
    for a in allowed:
        if abs(value - a) <= max(_ABS_TOL, abs(a) * _REL_TOL):
            return True
    return False


def _whitelisted(value: float) -> bool:
    if value != int(value):
        return False
    n = int(value)
    return n in _WHITELIST_INTS or n in _WHITELIST_YEARS


def suspicious_numbers(text: str, values: set[float],
                       extra_text: str = "") -> list[str]:
    """叙述里**找不到出处**的数字（按出现顺序，去重，最多 `MAX_REPORTED` 个）。

    `extra_text` = 这次叙述**本来就能看见**的非表格文字（期次那一行）。
    ⚠️ 空 `values`（本章没有数据）⇒ **返回空**：没有基线就没法判，⛔ 别谎报。
    """
    if not values:
        return []
    allowed = set(values)
    for m in _NUM_RE.finditer(extra_text or ""):
        v = _as_number(m.group(0))
        if v is not None:
            allowed.add(_round(v))

    bad: list[str] = []
    for m in _NUM_RE.finditer(text or ""):
        token = m.group(0)
        # ⚠️ 中文里「12.3 万」带空格是常见写法 —— 先跳过空白再认单位，
        # 否则 12.3 会被拿去和 123000 比，报成"编造的数字"。
        unit = text[m.end():m.end() + 4].lstrip()[:1]
        cands = _candidates(token, unit)
        if not cands:
            continue
        if any(_whitelisted(c) for c in cands):
            continue
        if any(_matches(c, allowed) for c in cands):
            continue
        shown = token + (unit if unit in _UNITS else "")
        if shown not in bad:
            bad.append(shown)
        if len(bad) >= MAX_REPORTED:
            break
    return bad

"""
变量掩码器 —— 识别 NL 问题中的变量并归一化，支撑缓存精确匹配与安全替换。

三层策略:
  Layer 1: 同类型变量正则替换（0 token）
  Layer 2: 掩码结构匹配 + 正则填值（0 token）
  Layer 3: 掩码匹配 + LLM 填值（轻量 token）
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

# ── 掩码模式（顺序敏感：长模式优先，避免被短模式误匹配） ──

_MASK_PATTERNS: list[tuple[str, list[str]]] = [
    # 1. 引用字符串（必须在数字之前，避免 '2024-06-22' 被拆分）
    ("STR", [
        r"'[^']*'",                                # '张三'
        r'"[^"]*"',                                # "技术部"
    ]),

    # 2. ISO 日期（(?<!\d) 避免中文 Unicode \b 不匹配问题）
    ("DATE", [
        r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)",         # 2024-06-22
    ]),

    # 3. 中文时间表达
    ("TIME", [
        r"(?:最近|近|过去)\d+[天周月年]",            # 最近7天
        r"(?:上上个?|下下个?|[本这])\s*(?:星期|周|月|季度?|年)",  # 上个月
        r"(?:昨天|前天|今天|明天|后天|大前天|大后天)",
        r"(?:上半年|下半年|Q[1-4]|第[一二三四]季度)",
    ]),

    # 4. 数字（最后匹配，避免日期被拆分）
    #    前后守卫含字母/下划线：标识符内嵌数字（risk_level_2、category_3、v2）不掩码，
    #    否则同结构不同字段的提问会因掩码碰撞而错误命中缓存。
    ("NUM", [
        r"(?<![\dA-Za-z_-])\d+(?:\.\d+)?(?![\dA-Za-z_-])",  # 100, 99.9
    ]),
]


# ── 范围追踪辅助（防止占位符嵌套匹配） ──

def _is_overlapping(start: int, end: int, ranges: list[tuple[int, int]]) -> bool:
    """检查 [start, end) 是否与已有范围重叠。"""
    for r_start, r_end in ranges:
        if start < r_end and end > r_start:
            return True
    return False


def _adjust_ranges(ranges: list[tuple[int, int]], anchor: int, shift: int) -> list[tuple[int, int]]:
    """在 anchor 之后插入/删除文本后，调整范围偏移。"""
    if shift == 0:
        return ranges
    adjusted = []
    for r_start, r_end in ranges:
        if r_start >= anchor:
            adjusted.append((r_start + shift, r_end + shift))
        else:
            adjusted.append((r_start, r_end))
    return adjusted


class VariableMasker:
    """识别并掩码自然语言问题中的变量。

    使用方式:
        masker = VariableMasker()
        masked_q, var_map = masker.mask("查询2024-06-22金额>100的订单")
        # → "查询 <DATE_0> 金额> <NUM_0> 的订单"
        # var_map = {"<DATE_0>": "2024-06-22", "<NUM_0>": "100"}
    """

    def __init__(self, patterns: list[tuple[str, list[str]]] | None = None):
        self._patterns = patterns or _MASK_PATTERNS

    # ── 掩码 ──

    def mask(self, question: str) -> tuple[str, dict[str, str]]:
        """掩码问题中的变量，返回 (掩码后文本, 变量映射)。

        Args:
            question: 原始自然语言问题

        Returns:
            (masked_question, variable_map)
            - masked_question: 变量替换为占位符的文本
            - variable_map: {占位符: 原始值}
        """
        masked = question
        var_map: dict[str, str] = {}

        # 跟踪已替换位置，防止占位符内的数字被后续 NUM 模式再次匹配
        replaced_ranges: list[tuple[int, int]] = []

        for var_type, regex_list in self._patterns:
            counter = 0
            for regex in regex_list:
                compiled = re.compile(regex)
                # 收集所有匹配并过滤掉与已替换区域重叠的
                valid_matches = []
                for m in compiled.finditer(masked):
                    if not _is_overlapping(m.start(), m.end(), replaced_ranges):
                        valid_matches.append(m)

                # 从后往前替换，避免偏移问题
                for m in reversed(valid_matches):
                    placeholder = f"{var_type}_{counter}"
                    original = m.group(0)
                    new_start = m.start()
                    new_end = m.start() + len(placeholder)
                    masked = masked[:m.start()] + placeholder + masked[m.end():]
                    var_map[placeholder] = original
                    counter += 1

                    # 调整后续已替换范围的偏移
                    shift = len(placeholder) - len(original)
                    replaced_ranges = _adjust_ranges(replaced_ranges, m.start(), shift)
                    replaced_ranges.append((new_start, new_end))

        return masked, var_map

    # ── 变量提取（不掩码，仅提取值列表） ──

    def extract_variables(self, question: str) -> dict[str, list[str]]:
        """提取问题中所有变量值，按类型分组。

        Returns:
            {"DATE": ["2024-06-22"], "NUM": ["100", "50"], ...}
        """
        result: dict[str, list[str]] = {}
        for var_type, regex_list in self._patterns:
            values: list[str] = []
            for regex in regex_list:
                for m in re.finditer(regex, question):
                    values.append(m.group(0))
            if values:
                result[var_type] = values
        return result

    # ── 兼容性检查 ──

    def is_compatible(self, cached_vars: dict[str, str], new_vars: dict[str, str]) -> bool:
        """判断新旧变量映射是否结构兼容（同类型同数量）。

        兼容条件:
        - 变量占位符集合相同（类型和数量一致）
        - 不是空映射
        """
        if not cached_vars or not new_vars:
            return False
        return set(cached_vars.keys()) == set(new_vars.keys())

    # ── Layer 1+2: 零 token 替换 ──

    def substitute(self, sql: str, old_var_map: dict[str, str],
                   new_var_map: dict[str, str]) -> str | None:
        """尝试用新变量值替换 SQL 中的旧变量值（Layer 1+2）。

        替换策略:
        - <NUM_*>: 直接数字替换
        - <DATE_*>: ISO 日期替换
        - <STR_*>: 安全字符串替换（防 SQL 注入）
        - <TIME_*>: 尝试替换（可能失败，需要 LLM）

        Returns:
            替换后的 SQL，如果不安全或无法替换则返回 None（触发 Layer 3）。
        """
        if not self.is_compatible(old_var_map, new_var_map):
            logger.debug("变量结构不兼容，无法直接替换")
            return None

        # 单趟替换：把「旧值→新值」收集成一个交替正则，一次性 sub。
        # 关键：re.sub 从匹配末尾继续扫描，不会重扫替换产物，
        # 因此多值场景下（100↔200 交叉映射）不会出现
        # 「先替换出的新值被下一轮旧值再次匹配」的污染。
        sub_map: dict[str, str] = {}
        alternatives: list[str] = []

        for placeholder, old_val in old_var_map.items():
            new_val = new_var_map[placeholder]

            try:
                safe_val = self._safe_substitute(placeholder, old_val, new_val)
            except ValueError as e:
                logger.debug(f"变量替换不安全: {placeholder} {old_val!r}→{new_val!r}: {e}")
                return None

            if safe_val is None:
                return None

            # 数字/日期：用正则边界避免 100→500 误匹配 1000→5000，
            # 守卫与掩码 NUM/DATE 对齐（含字母/下划线，不碰标识符内嵌值）。
            var_type = placeholder.rsplit("_", 1)[0]
            if var_type in ("NUM", "DATE"):
                alternative = rf"(?<![\dA-Za-z_-]){re.escape(old_val)}(?![\dA-Za-z_-])"
            else:
                alternative = re.escape(old_val)

            alternatives.append(alternative)
            sub_map[old_val] = safe_val

        # 长值优先，避免短值是长值前缀时（100 vs 1000）在相同位置抢先匹配
        alternatives.sort(key=len, reverse=True)
        combined = re.compile("|".join(alternatives))
        result = combined.sub(lambda m: sub_map[m.group(0)], sql)

        # 替换后做基础 SQL 安全校验
        if not self._validate_substituted_sql(result):
            logger.warning("替换后 SQL 包含危险关键词，丢弃")
            return None

        return result

    def _safe_substitute(self, placeholder: str, old_val: str, new_val: str) -> str | None:
        """安全转换替换值。返回 None 表示无法安全处理。"""
        var_type = placeholder.rsplit("_", 1)[0]

        if var_type == "NUM":
            return self._safe_number(new_val)

        if var_type == "DATE":
            return self._safe_date(new_val)

        if var_type == "STR":
            return self._safe_sql_string(new_val)

        if var_type == "TIME":
            # 时间表达式可能在 SQL 中已转为具体日期，无法简单替换
            return None

        return None

    # ── 安全校验 ──

    @staticmethod
    def _safe_number(value: str) -> str:
        """验证并返回安全的数字值。"""
        try:
            float(value)
            return value
        except ValueError:
            raise ValueError(f"非数字值: {value!r}")

    @staticmethod
    def _safe_date(value: str) -> str:
        """验证 ISO 日期格式。"""
        if re.match(r"^\d{4}-\d{2}-\d{2}$", value):
            return value
        raise ValueError(f"非 ISO 日期格式: {value!r}")

    @staticmethod
    def _safe_sql_string(value: str) -> str:
        """安全化 SQL 字符串值（防注入）。"""
        # 去掉外层匹配的引号对
        stripped = value
        if (stripped.startswith("'") and stripped.endswith("'")) or \
           (stripped.startswith('"') and stripped.endswith('"')):
            stripped = stripped[1:-1]
        # 转义单引号（SQL 标准）
        safe = stripped.replace("'", "''")
        # 检测注入企图（仅检测值级别的攻击模式，无意义的 UNION/DROP 等关键字）
        dangerous_patterns = [
            r"'\s*;",           # 闭合引号 + 分号
            r"'\s*--",          # 闭合引号 + 注释
            r"/\*",             # 块注释开始
            r"\*/",             # 块注释结束
            r"\\x[0-9a-f]{2}", # 十六进制转义
        ]
        for pattern in dangerous_patterns:
            if re.search(pattern, safe, re.IGNORECASE):
                raise ValueError(f"检测到注入模式: {pattern}")
        return f"'{safe}'"

    @staticmethod
    def _validate_substituted_sql(sql: str) -> bool:
        """快速检查替换后的 SQL 不含明显问题。"""
        # 不允许的 DDL/DML 关键字
        dangerous = [r"\bDROP\b", r"\bDELETE\b", r"\bINSERT\b",
                     r"\bUPDATE\b", r"\bALTER\b", r"\bEXEC\b"]
        sql_upper = sql.upper()
        for pattern in dangerous:
            if re.search(pattern, sql_upper):
                return False
        return True

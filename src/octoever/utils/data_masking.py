"""
数据脱敏引擎 —— 自动检测 + 规则匹配 + 打码。
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)

# 预定义脱敏规则
MASK_RULES = [
    # (名称, 列名关键词, 值正则, 脱敏函数)
    ("手机号", ["phone", "mobile", "手机", "电话", "tel"], r"^1[3-9]\d{9}$", lambda v: v[:3] + "****" + v[-4:]),
    ("身份证", ["id_card", "idcard", "身份证", "id_no"], r"^\d{17}[\dXx]$", lambda v: v[:6] + "********" + v[-4:]),
    ("邮箱", ["email", "mail", "邮箱", "e_mail"], r"^[^@]+@[^@]+$", lambda v: v[0] + "****@" + v.split("@")[1] if "@" in v else v[:2] + "***"),
    ("银行卡", ["bank_card", "bankcard", "银行卡", "card_no"], r"^\d{16,19}$", lambda v: v[:4] + "********" + v[-4:]),
    ("姓名", ["real_name", "name", "姓名", "owner"], r"^[一-龥]{2,4}$", lambda v: v[0] + "*" * (len(v) - 2) + v[-1] if len(v) > 2 else v[0] + "*"),
    ("地址", ["address", "addr", "地址", "住址"], r"^[一-龥].{4,}", lambda v: v[:3] + "****"),
]


@dataclass
class MaskReport:
    """一次脱敏的**命中报告**（P0-3 审计用）。

    🔴 **只描述「命中了哪些规则、真改了几列几行」，绝不保留脱敏前后的任何值** ——
    这份东西会进审计日志，而脱敏的全部意义就是那些值不该在第二个地方出现。
    因此这里刻意只有列名与规则名，⛔ 没有样本值、没有原值、没有打码后的形状。

    - `rules`：**对结果列生效的规则**（`{列: 规则名}`），含「配了规则但这批数据没匹配上」的；
    - `masked_columns`：**真的至少有一个值被替换过**的列 —— 它才是「敏感命中」的判据，
      两者刻意分开：有规则 ≠ 命中（自动检测靠正则，空值/非本格式就不改）。
    """

    rules: dict[str, str] = field(default_factory=dict)
    masked_columns: list[str] = field(default_factory=list)
    masked_rows: int = 0

    @property
    def hit(self) -> bool:
        """真的有值被改写。⛔ 别用 `bool(self.rules)` 代替 —— 那会把「配了没命中」记成命中。"""
        return bool(self.masked_columns)


class DataMasker:
    """数据脱敏器。"""

    def __init__(self, tenant_id: str = "default"):
        base = settings.project_root / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._path = base / "masking.json"
        self._lock = threading.Lock()
        self._config: dict[str, dict[str, str]] = {}  # {table: {column: rule_name}}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            if self._path.exists():
                try:
                    self._config = json.loads(self._path.read_text(encoding="utf-8"))
                    total_rules = sum(len(rules) for rules in self._config.values())
                    logger.debug(f"🔒 脱敏配置加载: {len(self._config)} 表, {total_rules} 规则, path={self._path}")
                except (json.JSONDecodeError, KeyError) as e:
                    logger.warning(f"⚠️ 脱敏配置文件解析失败: {self._path}, error={e}")
                    self._config = {}
            self._loaded = True

    def _save(self) -> None:
        from .atomic_write import atomic_write_json
        atomic_write_json(self._path, self._config)

    def auto_detect(self, columns: list[str], rows: list[list]) -> dict[str, str]:
        """自动检测需要脱敏的列。返回 {column_name: rule_name}。"""
        detected: dict[str, str] = {}
        if not rows or not columns:
            return detected

        for ci, col_name in enumerate(columns):
            col_lower = col_name.lower().replace("_", "")
            # 1. 列名关键词匹配
            for rule_name, keywords, pattern, _ in MASK_RULES:
                if any(kw in col_lower for kw in keywords):
                    detected[col_name] = rule_name
                    break
            # 2. 数据值正则匹配（取样前20行）
            if col_name not in detected:
                for rule_name, keywords, pattern, _ in MASK_RULES:
                    sample_count = 0
                    match_count = 0
                    for row in rows[:20]:
                        val = str(row[ci]) if ci < len(row) and row[ci] is not None else ""
                        if val:
                            sample_count += 1
                            if re.match(pattern, val):
                                match_count += 1
                    if sample_count >= 3 and match_count >= sample_count * 0.6:
                        detected[col_name] = rule_name
                        break

        return detected

    def apply(self, columns: list[str], rows: list[list],
              config_override: dict[str, str] | None = None) -> list[list]:
        """对数据进行脱敏。返回新列表，不修改原数据。"""
        return self.apply_with_report(columns, rows, config_override)[0]

    def apply_with_report(self, columns: list[str], rows: list[list],
                          config_override: dict[str, str] | None = None,
                          ) -> tuple[list[list], MaskReport]:
        """同 `apply()`，额外返回 `MaskReport`（P0-3：审计要记「命中了什么」）。

        `apply()` 保持原签名、原返回值 —— 5 处既有调用点与 3 份用例一个字不用改。
        """
        if not rows or not columns:
            return rows, MaskReport()

        self._ensure_loaded()
        # 合并所有手动配置（跨表）为 {column: rule} 映射
        manual_rules: dict[str, str] = {}
        for table_rules in self._config.values():
            for col, rule in table_rules.items():
                manual_rules[col] = rule
        # 额外传入的 override
        if config_override:
            manual_rules.update(config_override)
        # 自动检测的列（正则匹配，不覆盖手动）
        auto_rules = {}
        for col_name, rule_name in self.auto_detect(columns, rows).items():
            if col_name not in manual_rules:
                auto_rules[col_name] = rule_name

        total_rules = {**auto_rules, **manual_rules}
        if total_rules:
            logger.info(f"🔒 脱敏规则应用: {len(total_rules)} 列, "
                        f"手动={list(manual_rules.keys())}, 自动={list(auto_rules.keys())}")

        masked_rows = []
        # 只记录**真被改过**的列；同一列改了很多行也只记一次。
        masked_cols: set[str] = set()
        for row in rows:
            new_row = list(row)
            for ci, col_name in enumerate(columns):
                val = str(new_row[ci]) if new_row[ci] is not None else ""
                if not val:
                    continue
                # 手动指定列：强制脱敏
                if col_name in manual_rules:
                    for rn, _, _, mask_fn in MASK_RULES:
                        if rn == manual_rules[col_name]:
                            before = new_row[ci]
                            new_row[ci] = mask_fn(val)
                            if new_row[ci] != before:
                                masked_cols.add(col_name)
                            break
                # 自动检测列：正则匹配
                elif col_name in auto_rules:
                    for rn, _, pattern, mask_fn in MASK_RULES:
                        if rn == auto_rules[col_name] and re.match(pattern, val):
                            before = new_row[ci]
                            new_row[ci] = mask_fn(val)
                            if new_row[ci] != before:
                                masked_cols.add(col_name)
                            break
            masked_rows.append(new_row)

        report = MaskReport(
            # 只留**结果里真有的列**：配置是按表全局存的，别的表的列不该进这次审计。
            rules={c: total_rules[c] for c in columns if c in total_rules},
            masked_columns=[c for c in columns if c in masked_cols],
            masked_rows=sum(1 for old, new in zip(rows, masked_rows) if list(old) != new),
        )
        return masked_rows, report

    def get_config(self) -> dict:
        """获取手动脱敏配置。"""
        self._ensure_loaded()
        with self._lock:
            return dict(self._config)

    def set_config(self, table: str, column: str, rule: str) -> None:
        """设置手动脱敏配置。rule 为空则取消。"""
        self._ensure_loaded()
        with self._lock:
            if table not in self._config:
                self._config[table] = {}
            if rule:
                self._config[table][column] = rule
                logger.info(f"🔒 脱敏规则设置: {table}.{column} -> {rule}")
            else:
                self._config[table].pop(column, None)
                logger.info(f"🔒 脱敏规则取消: {table}.{column}")
                if not self._config[table]:
                    del self._config[table]
            self._save()


# 全局单例（per-tenant：脱敏规则按租户落盘 data/{tenant_id}/masking.json）
_maskers: dict[str, DataMasker] = {}
_maskers_lock = threading.Lock()


def get_masker(tenant_id: str = "default") -> DataMasker:
    with _maskers_lock:
        if tenant_id not in _maskers:
            _maskers[tenant_id] = DataMasker(tenant_id=tenant_id)
        return _maskers[tenant_id]

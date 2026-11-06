"""
数据脱敏引擎 —— 自动检测 + 规则匹配 + 打码。
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)

#: 分级强制脱敏在审计报告里的规则名前缀（`MaskReport.rules` 直接进审计详情）
LEVEL_RULE_PREFIX = "分级-"
#: 分级命中但列名匹配不上任何现有规则时的兜底掩码。
#: 刻意是**定长**的：不泄露原值长度（分级命中必须真的看不见）。
LEVEL_GENERIC_MASK = "***"

#: 🆕 手动规则里的「不脱敏」值（列级豁免）。
#: 🔴 只跳过**自动检测**，⛔ 不跳过分级闸门：分级是管理员显式定级 + 策略，
#: 比按值猜的正则强；豁免一个已定级的列仍会被分级脱敏（见 `_level_forced` 的过滤）。
MASK_NONE = "none"

#: 🆕 允许**只按值**自动检测的规则 —— 共同点是格式**强可判定**（手机号/身份证/邮箱/银行卡）。
#: 🔴 「姓名」「地址」刻意**不在这里**：它们只有列名才能判定（`^[一-龥]{2,4}$` 会把
#: 「盗窃」「西湖区」判成人名，`^[一-龥].{4,}` 会把任何长一点的中文分类值判成地址）。
#: 2026-11-06 用户实测：`region` 列（值「杭州市滨江区长河街」）被当成地址整列掩码，
#: 报告里的地图因此拿不到区域名。
VALUE_ONLY_RULES = frozenset({"手机号", "身份证", "邮箱", "银行卡"})

#: 因分级策略被强制展示脱敏的列次数。🔴 必须有计数 —— 否则「到底拦没拦」只能翻代码。
try:  # pragma: no cover —— 依赖缺失降级 no-op
    from prometheus_client import Counter

    _MASK_BY_LEVEL = Counter(
        "mask_by_level_total",
        "因分级策略被强制展示脱敏的列数（按级别）",
        ["level"],
    )
except Exception:  # pragma: no cover
    _MASK_BY_LEVEL = None


def _count_by_level(level: str) -> None:
    if _MASK_BY_LEVEL is not None:
        try:
            _MASK_BY_LEVEL.labels(level=level).inc()
        except Exception:  # pragma: no cover
            pass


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

_FN_BY_RULE = {name: fn for name, _, _, fn in MASK_RULES}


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
        self._tenant_id = tenant_id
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
            # 🔴 只有**强格式**规则允许纯值判定（见 `VALUE_ONLY_RULES` 的说明）。
            if col_name not in detected:
                for rule_name, keywords, pattern, _ in MASK_RULES:
                    if rule_name not in VALUE_ONLY_RULES:
                        continue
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

    def _level_forced(self, columns: list[str], role_level: int) -> dict[str, tuple[str, Callable[[str], str]]]:
        """分级策略命中的列 → `{column: (level, mask_fn)}`。

        🔴 **策略为空 ⇒ 连分级文件都不读**（出口热路径上零额外 IO，行为逐字节不变）。
        优先级：显式规则 > 分级 > 自动检测（调用方负责把显式规则排除掉）。

        列名命中现有规则关键词 ⇒ 复用那条规则的打码函数；否则用定长兜底掩码。
        """
        from .data_levels import get_levels_store, get_policy_store

        tenant = getattr(self, "_tenant_id", "default")
        policy = get_policy_store(tenant).get_policy()
        if not policy:
            return {}
        levels = get_levels_store(tenant).column_levels()
        out: dict[str, tuple[str, Callable[[str], str]]] = {}
        for col in columns:
            level = levels.get(col, "")
            need = policy.get(level)
            if need is None or role_level >= need:
                continue
            col_lower = col.lower().replace("_", "")
            fn = next((f for _, kws, _, f in MASK_RULES if any(k in col_lower for k in kws)),
                      lambda _v: LEVEL_GENERIC_MASK)
            out[col] = (level, fn)
        return out

    def _detect_auto(self, columns: list[str], rows: list[list],
                     taken: set[str]) -> dict[str, str]:
        return {col: rule for col, rule in self.auto_detect(columns, rows).items()
                if col not in taken}

    def apply(self, columns: list[str], rows: list[list],
              config_override: dict[str, str] | None = None,
              *, role_level: int | None = None) -> list[list]:
        """对数据进行脱敏。返回新列表，不修改原数据。

        `role_level` 缺省（None）= **不做分级联动**，与改动前逐字节相同。
        """
        return self.apply_with_report(columns, rows, config_override,
                                      role_level=role_level)[0]

    def apply_with_report(self, columns: list[str], rows: list[list],
                          config_override: dict[str, str] | None = None,
                          *, role_level: int | None = None,
                          ) -> tuple[list[list], MaskReport]:
        """同 `apply()`，额外返回 `MaskReport`（P0-3：审计要记「命中了什么」）。

        `apply()` 保持原签名、原返回值 —— 5 处既有调用点与 3 份用例一个字不用改。

        `role_level`：调用方角色等级。给了才**查分级策略**；不给 = 老行为。
        分级只作用于**展示出口**，⛔ 不改 SQL、⛔ 不参与 RLS / 成本防护 / 缓存键。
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
        # 🆕 列级豁免（`rule: "none"`）：⛔ 只跳过自动检测，**分级闸门照旧**生效 ——
        # 分级是管理员显式定的，不能靠一句「不脱敏」把它绕过。
        exempt = {c for c, r in manual_rules.items() if r == MASK_NONE}
        # 分级强制脱敏（显式规则已覆盖的列跳过：二次打码的幂等性没有保证）
        level_rules: dict[str, tuple[str, Callable[[str], str]]] = {}
        if role_level is not None:
            level_rules = {c: v for c, v in self._level_forced(columns, role_level).items()
                           if c not in manual_rules or c in exempt}
        # 自动检测的列（正则匹配，不覆盖手动/分级）
        auto_rules = self._detect_auto(columns, rows, set(manual_rules) | set(level_rules))

        from .data_levels import LEVELS

        # 豁免列不进 `rules`：它不是一条脱敏规则，混进去会让审计读成「这条规则生效了」
        total_rules = {**auto_rules,
                       **{c: f"{LEVEL_RULE_PREFIX}{LEVELS.get(lv, lv)}"
                          for c, (lv, _) in level_rules.items()},
                       **{c: r for c, r in manual_rules.items() if c not in exempt}}
        if total_rules or exempt:
            logger.info(f"🔒 脱敏规则应用: {len(total_rules)} 列, "
                        f"手动={[c for c in manual_rules if c not in exempt]}, "
                        f"豁免={sorted(exempt)}, "
                        f"分级={list(level_rules.keys())}, 自动={list(auto_rules.keys())}")

        masked_rows = []
        # 只记录**真被改过**的列；同一列改了很多行也只记一次。
        masked_cols: set[str] = set()
        for row in rows:
            new_row = list(row)
            for ci, col_name in enumerate(columns):
                val = str(new_row[ci]) if new_row[ci] is not None else ""
                if not val:
                    continue
                # 分级强制列：无条件脱敏（⛔ 不按正则放行 —— 级别承诺必须成立）。
                # 🔴 排在豁免**前面**：`none` 只豁免自动检测，⛔ 不豁免分级。
                if col_name in level_rules:
                    before = new_row[ci]
                    new_row[ci] = level_rules[col_name][1](val)
                    if new_row[ci] != before:
                        masked_cols.add(col_name)
                # 🔴 豁免列：一个字节都不动（自动检测在上面已被排除）
                elif col_name in exempt:
                    continue
                # 手动指定列：强制脱敏
                elif col_name in manual_rules:
                    mask_fn = _FN_BY_RULE.get(manual_rules[col_name])
                    if mask_fn is not None:
                        before = new_row[ci]
                        new_row[ci] = mask_fn(val)
                        if new_row[ci] != before:
                            masked_cols.add(col_name)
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

        # 🔴 按**真被改过的列**计数（配了策略但整列为空 ⇒ 没拦到任何值，不进计数）
        for col, (level, _) in level_rules.items():
            if col in masked_cols:
                _count_by_level(level)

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

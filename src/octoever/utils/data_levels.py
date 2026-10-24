"""数据分级标签（P2a）—— `data/{tenant}/data_levels.json`。

🔴🔴 **刻意不与 `masking.json` 共文件**：脱敏规则在查询出口热路径上
（`api/pipeline.py` 每次查询都读 `DataMasker.apply()`），分级只在配置屏读；
混存会逼着改 `apply()` 的解析或让 GET 接口对前端变形。

🔴🔴 **未分级是独立状态（空串），⛔ 不是 `public`**：一个默认公开的分级体系
比没有分级更危险。级别也 ≠ 脱敏 —— 「敏感但明文」（待整改）与「公开但仍脱敏」
都是合法组合。
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime

from ..config import settings

logger = logging.getLogger(__name__)

# level → 显示名（空串 = 未分级，刻意不在表里）
LEVELS: dict[str, str] = {
    "public": "公开",
    "internal": "内部",
    "sensitive": "敏感",
    "core": "核心",
}


class DataLevelStore:
    """按租户读写列级分级标签。形状：{table: {column: {level, updated_at, by}}}。"""

    def __init__(self, tenant_id: str = "default"):
        base = settings.project_root / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._path = base / "data_levels.json"
        self._lock = threading.Lock()
        self._config: dict[str, dict[str, dict]] = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            if self._path.exists():
                try:
                    data = json.loads(self._path.read_text(encoding="utf-8"))
                    self._config = data if isinstance(data, dict) else {}
                except (json.JSONDecodeError, OSError) as e:
                    # 解析失败按「全部未分级」处理：⛔ 绝不回落成 public
                    logger.warning(f"⚠️ 分级配置文件解析失败: {self._path}, error={e}")
                    self._config = {}
            self._loaded = True

    def _save(self) -> None:
        from .atomic_write import atomic_write_json

        atomic_write_json(self._path, self._config)

    def column_levels(self) -> dict[str, str]:
        """`{column: level}` —— **跨表合并**，同名取最严级别。

        ⚠️ 查询出口只有列名、没有表名（`api/pipeline.py` 的 `apply_with_report`），
        所以同名跨表只能按最严处理：方向是**多脱敏**，⛔ 不会漏。
        """
        rank = {lvl: i for i, lvl in enumerate(LEVELS)}
        out: dict[str, str] = {}
        for cols in self.get_levels().values():
            for col, lvl in cols.items():
                if rank.get(lvl, -1) > rank.get(out.get(col, ""), -1):
                    out[col] = lvl
        return out

    def get_levels(self) -> dict[str, dict[str, str]]:
        """`{table: {column: level}}` —— 与 `/masking/config` 同形状，前端好对齐。"""
        self._ensure_loaded()
        with self._lock:
            out: dict[str, dict[str, str]] = {}
            for table, cols in self._config.items():
                if not isinstance(cols, dict):
                    continue
                levels = {c: (rec.get("level", "") if isinstance(rec, dict) else "")
                          for c, rec in cols.items()}
                levels = {c: lv for c, lv in levels.items() if lv}
                if levels:
                    out[table] = levels
            return out

    def get_level(self, table: str, column: str) -> str:
        self._ensure_loaded()
        with self._lock:
            cols = self._config.get(table)
            rec = cols.get(column) if isinstance(cols, dict) else None
            return rec.get("level", "") if isinstance(rec, dict) else ""

    def set_level(self, table: str, column: str, level: str, by: str = "") -> str:
        """设置/清除分级。level 为空串 = 清除（回到未分级）。

        ⛔ 只接受 `LEVELS` 里的值或空串 —— 未知级别静默落盘会让统计失真。
        """
        level = (level or "").strip()
        if level and level not in LEVELS:
            raise ValueError(f"不支持的分级: {level}（可选: {', '.join(LEVELS)}，或空串=未分级）")
        self._ensure_loaded()
        with self._lock:
            cols = self._config.setdefault(table, {})
            if level:
                cols[column] = {
                    "level": level,
                    "updated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                    "by": by or "",
                }
                logger.info(f"🏷️ 数据分级设置: {table}.{column} -> {level}")
            else:
                cols.pop(column, None)
                if not cols:
                    self._config.pop(table, None)
                logger.info(f"🏷️ 数据分级清除: {table}.{column}")
            self._save()
        return level


_level_stores: dict[str, DataLevelStore] = {}
_level_stores_lock = threading.Lock()


def get_levels_store(tenant_id: str = "default") -> DataLevelStore:
    with _level_stores_lock:
        if tenant_id not in _level_stores:
            _level_stores[tenant_id] = DataLevelStore(tenant_id=tenant_id)
        return _level_stores[tenant_id]


class LevelPolicyStore:
    """分级 → 展示脱敏 的阈值 —— `data/{tenant}/level_policy.json`。

    🔴🔴 **缺文件 / 缺键 / 值不合法 ⇒ 空策略 ⇒ 出口行为与没有这个功能时逐字节相同。**
    ⚠️ 方向与「租户能力门控缺键必须=开」**相反**：那里缺键要放行用户，这里缺键不能
    改变任何人看到的查询结果。两条默认值规则别互相套用。

    形状：`{"sensitive": {"min_role_level": 40}, "core": {"min_role_level": 100}}`
    —— 角色等级**低于**阈值时，该级别的列在查询出口被强制展示脱敏。

    🔴 **独立文件**（⛔ 不塞进 `masking.json`）：后者在出口热路径上、GET 直接把整个
    `{table: {column: rule}}` 吐给前端，多一层键会同时改解析与界面形状。
    """

    def __init__(self, tenant_id: str = "default"):
        base = settings.project_root / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._path = base / "level_policy.json"
        self._lock = threading.Lock()
        self._policy: dict[str, int] = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            self._policy = {}
            if self._path.exists():
                try:
                    raw = json.loads(self._path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError) as e:
                    # 坏文件 = 没有策略：⛔ 绝不猜一个阈值出来（那会静默改变所有人的查询输出）
                    logger.warning(f"⚠️ 分级策略解析失败（按未配置处理）: {self._path}, error={e}")
                    raw = {}
                if isinstance(raw, dict):
                    for level, rec in raw.items():
                        lvl = (rec.get("min_role_level") if isinstance(rec, dict) else None)
                        # ⚠️ `isinstance(True, int)` 为真 ⇒ 显式挡掉 bool，否则 `true` 会被当成 1
                        if level not in LEVELS or isinstance(lvl, bool) or not isinstance(lvl, int):
                            continue
                        if 0 <= lvl <= 200:
                            self._policy[level] = lvl
            self._loaded = True

    def get_policy(self) -> dict[str, int]:
        """`{level: min_role_level}`；空 dict = 不启用（出口必须原样返回）。"""
        self._ensure_loaded()
        with self._lock:
            return dict(self._policy)

    def set_policy(self, level: str, min_role_level: int | None) -> dict[str, int]:
        """设置/清除某个级别的阈值。`min_role_level` 为 None / 空串 / 0 ⇒ 该级别不启用。

        ⛔ 未知级别、非整数、越界一律 `ValueError` —— 静默落盘会让「到底拦没拦」失真。
        """
        level = (level or "").strip()
        if level not in LEVELS:
            raise ValueError(f"不支持的分级: {level}（可选: {', '.join(LEVELS)}）")
        if isinstance(min_role_level, bool):
            raise ValueError("min_role_level 必须是整数")
        if min_role_level in (None, ""):
            threshold = 0
        else:
            try:
                threshold = int(min_role_level)
            except (TypeError, ValueError) as e:
                raise ValueError("min_role_level 必须是整数") from e
        if not 0 <= threshold <= 200:
            raise ValueError("min_role_level 必须在 0~200 之间")

        self._ensure_loaded()
        with self._lock:
            if threshold:
                self._policy[level] = threshold
                logger.info(f"🏷️ 分级策略设置: {level} 需角色等级 ≥ {threshold}")
            else:
                self._policy.pop(level, None)
                logger.info(f"🏷️ 分级策略清除: {level}")
            self._policy = dict(sorted(self._policy.items(), key=lambda kv: kv[1]))
            self._save()
            return dict(self._policy)

    def _save(self) -> None:
        from .atomic_write import atomic_write_json

        atomic_write_json(self._path, {
            level: {"min_role_level": v} for level, v in self._policy.items()
        })


_policy_stores: dict[str, LevelPolicyStore] = {}
_policy_stores_lock = threading.Lock()


def get_policy_store(tenant_id: str = "default") -> LevelPolicyStore:
    with _policy_stores_lock:
        if tenant_id not in _policy_stores:
            _policy_stores[tenant_id] = LevelPolicyStore(tenant_id=tenant_id)
        return _policy_stores[tenant_id]

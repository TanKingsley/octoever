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

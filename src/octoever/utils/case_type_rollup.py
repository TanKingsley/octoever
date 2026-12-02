"""警情类型 roll-up：按 taxonomy 路径前缀累计案件数（只读纯函数）。

## 口径

- 一个案件映射到叶节点 ⇒ 它在 L1/L2/L3/L4 的**每个祖先前缀**都计 1 次；
  `level_cases[L]` 是「落在该层及以下」的案件数，⛔ 不是“恰好该层”。
- 未映射（无 taxonomy_path）⇒ 只进 `unmapped_cases`，⛔ 塞进「其他」冒充。
- `buckets` 给出各前缀节点自身的案件数（父节点含子节点），用于 Top N 展示。
"""

from __future__ import annotations

from collections import Counter
from typing import Any

__all__ = ["rollup_rows"]

_MAX_LEVEL = 4


def _value(row: Any, key: str, default: Any = "") -> Any:
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def rollup_rows(rows: list[Any], *, total_cases: int | None = None,
                bucket_limit: int = 20) -> dict:
    """`rows` 需含 `taxonomy_path` 与 `case_count`；返回层级/前缀聚合。"""
    level_cases = {str(level): 0 for level in range(1, _MAX_LEVEL + 1)}
    counters: dict[int, Counter[str]] = {
        level: Counter() for level in range(1, _MAX_LEVEL + 1)}
    mapped_cases = 0
    for row in rows:
        path = str(_value(row, "taxonomy_path", "") or "").strip()
        parts = [part for part in path.split("/") if part]
        if not parts:
            continue
        cases = int(_value(row, "case_count", 0) or 0)
        mapped_cases += cases
        for level in range(1, min(_MAX_LEVEL, len(parts)) + 1):
            prefix = "/".join(parts[:level])
            counters[level][prefix] += cases
            level_cases[str(level)] += cases
    total = int(total_cases if total_cases is not None else mapped_cases)
    buckets = [
        {"level": level, "path": path, "cases": cases,
         "share": round(cases / total, 4) if total else 0.0}
        for level in range(1, _MAX_LEVEL + 1)
        for path, cases in counters[level].items()
    ]
    buckets.sort(key=lambda item: (-item["cases"], item["level"], item["path"]))
    return {
        "level_cases": level_cases,
        "mapped_cases": mapped_cases,
        "unmapped_cases": max(0, total - mapped_cases),
        "buckets": buckets[:max(1, int(bucket_limit or 1))],
    }

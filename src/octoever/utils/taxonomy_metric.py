"""指标查询的 taxonomy 虚拟维度：把 `case_type` 结果 roll-up 到 L1~L4。

## 为什么在应用层聚合

taxonomy 映射在**元库**（`case_type_governance`），业务库只有 `case_type` 码，
SQL 里没法 JOIN。所以执行器先按 `case_type` 分组取数，再由本模块按已批准映射
折到层级节点。⛔ 不改业务库、⛔ 不把映射复制进指标 SQL。

## 口径

- 只支持**单维度** `taxonomy_l1..l4`；
- 指标必须可加（COUNT/SUM）；AVG/比率会在调用方拒绝；
- 未映射的码进「未映射」桶，不假装属于某个类；
- 映射指纹进缓存键：治理改了，结果不会拿到旧桶。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

__all__ = ["LEVELS", "aggregate", "mapping", "split_dimensions"]

LEVELS: dict[str, int] = {
    "taxonomy_l1": 1,
    "taxonomy_l2": 2,
    "taxonomy_l3": 3,
    "taxonomy_l4": 4,
}
UNMAPPED = "未映射"


def split_dimensions(dimensions: list[str] | tuple[str, ...]) -> tuple[int, str]:
    """返回 `(level, dim_name)`；不是单维度 taxonomy ⇒ `(0, "")`。"""
    dims = [str(d or "").strip() for d in (dimensions or [])]
    if len(dims) == 1 and dims[0] in LEVELS:
        return LEVELS[dims[0]], dims[0]
    return 0, ""


def mapping(tenant_id: str, datasource_id: str) -> dict[str, str]:
    """已批准 `raw_code → taxonomy_path`；治理库读不到 ⇒ 空表（全进未映射）。"""
    try:
        from .case_type_governance_store import approved_rows

        rows = approved_rows(tenant_id, datasource_id)
    except Exception:  # noqa: BLE001 —— 指标查询不该因治理表不可用而 500
        return {}
    out: dict[str, str] = {}
    for row in rows:
        raw = str(row.get("raw_code") or "").strip()
        path = str(row.get("taxonomy_path") or "").strip()
        if raw and path:
            out[raw] = path
    return out


def fingerprint(table: dict[str, str]) -> str:
    body = json.dumps(sorted(table.items()), ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def aggregate(columns: list[str], rows: list[list[Any]], *, level: int,
              table: dict[str, str], dim_name: str) -> tuple[list[str], list[list[Any]], dict]:
    """`[case_type, value]` → `[节点路径, value]`。"""
    buckets: dict[str, float] = {}
    mapped_rows = 0
    unmapped_rows = 0
    for row in rows:
        if len(row) < 2:
            continue
        raw = str(row[0] if row[0] is not None else "").strip()
        path = table.get(raw, "")
        parts = [part for part in path.split("/") if part]
        bucket = ("/".join(parts[:level]) if len(parts) >= level else UNMAPPED)
        try:
            value = float(row[1] or 0)
        except (TypeError, ValueError):
            value = 0.0
        buckets[bucket] = buckets.get(bucket, 0.0) + value
        if bucket == UNMAPPED:
            unmapped_rows += 1
        else:
            mapped_rows += 1
    out_rows = []
    for bucket, value in sorted(buckets.items(),
                                key=lambda item: (-item[1], item[0])):
        out_rows.append([bucket, int(value) if value.is_integer() else value])
    return [dim_name, columns[1] if len(columns) > 1 else "metric_value"], out_rows, {
        "level": level,
        "mapped_rows": mapped_rows,
        "unmapped_rows": unmapped_rows,
        "mapping_fingerprint": fingerprint(table),
    }

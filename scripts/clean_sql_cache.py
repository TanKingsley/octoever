#!/usr/bin/env python3
"""
One-shot: 清理 SQL 语义缓存中的脏条目（校验不过的 SQL）。

背景：demo 时代曾把含幻觉表/列的 SQL 写进缓存（如 `SELECT id, name, email FROM users`，
而真实库只有 case_* 表）。这类条目命中后必然校验失败，浪费一次重生成往返。
本脚本用真实 schema 全量校验缓存，删除不过的条目。

用法：
    python scripts/clean_sql_cache.py [tenant_id]
    python scripts/clean_sql_cache.py --dry-run   # 只统计不删除
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from octoever.cache.semantic_cache import SemanticCache
from octoever.api.deps import get_connector, get_schema_retriever, get_validator


def main() -> int:
    parser = argparse.ArgumentParser(description="清理 SQL 语义缓存中的脏条目")
    parser.add_argument("tenant_id", nargs="?", default="default")
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = parser.parse_args()

    tid = args.tenant_id

    # 真实 schema：表名 + 表→字段白名单（与管线 Step 6 同源）
    connector = get_connector(tid)
    table_names: set[str] = set()
    schema_columns: dict[str, set[str]] = {}
    for t in connector.get_all_tables_info():
        table_names.add(t.name)
        schema_columns.setdefault(t.name.lower(), set()).update(
            (c.get("name") or "").lower() for c in t.columns
        )
    print(f"[schema] {len(table_names)} 张表: {', '.join(sorted(table_names))}")

    validator = get_validator()
    cache = SemanticCache(provider=get_schema_retriever(tid).provider, tenant_id=tid)
    before = cache.stats().get("total_entries", 0)
    print(f"[cache] 清理前 {before} 条")

    removed = cache.prune_invalid(validator, table_names, schema_columns,
                                  dry_run=args.dry_run)
    if args.dry_run:
        print("[dry-run] 只统计未删除，本次不修改缓存")

    after = cache.stats().get("total_entries", 0)
    print(f"[cache] 删除 {removed} 条脏条目；清理后 {after} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""
One-shot: 把「反诈」预设包导入语义层存储（MySQL octoever_meta）。

等价于管理员界面 POST /api/v1/semantic/presets/反诈，但无需登录，
直接在库中写入 terms / metrics / relations（均幂等，重复执行安全）。

用法：
    python scripts/seed_semantic_presets.py [preset_name] [tenant_id]
    默认 preset_name=反诈, tenant_id=default
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from octoever.semantic.presets import INDUSTRY_PRESETS
from octoever.semantic.store import get_semantic_store


def main() -> int:
    parser = argparse.ArgumentParser(description="导入行业预设包到语义层存储")
    parser.add_argument("preset_name", nargs="?", default="反诈")
    parser.add_argument("tenant_id", nargs="?", default="default")
    args = parser.parse_args()

    if args.preset_name not in INDUSTRY_PRESETS:
        print(f"预设包不存在: {args.preset_name}（可用: {', '.join(INDUSTRY_PRESETS)}）")
        return 1

    preset = INDUSTRY_PRESETS[args.preset_name]
    store = get_semantic_store(args.tenant_id)
    # 先触发懒加载：否则第一次 add_* 会把「加载 0→N 条」误计入「新增 N 条」
    store.ensure_loaded()

    added_terms = added_metrics = added_rels = 0
    for t in preset["terms"]:
        before = len(store.terms)
        store.add_term(t["name"], aliases=t.get("aliases", ""),
                       definition=t.get("definition", ""),
                       sql_fragment=t.get("sql_fragment", ""),
                       category=t.get("category", ""), tags=t.get("tags", ""))
        if len(store.terms) > before:
            added_terms += 1

    for m in preset["metrics"]:
        before = len(store.metrics)
        store.add_metric(m["name"], aliases=m.get("aliases", ""), expr=m.get("expr", ""),
                         default_table=m.get("default_table", ""),
                         default_filter=m.get("default_filter", ""),
                         format=m.get("format", ""), target=m.get("target", ""),
                         category=m.get("category", ""))
        if len(store.metrics) > before:
            added_metrics += 1

    existing_rels = {(r.from_col, r.to_col) for r in store.relations}
    for r in preset.get("relations", []):
        key = (r.get("from_col", ""), r.get("to_col", ""))
        if key in existing_rels:
            continue
        store.add_relation(key[0], key[1],
                           join_type=r.get("join_type", "LEFT JOIN"),
                           description=r.get("description", ""))
        existing_rels.add(key)
        added_rels += 1

    print(f"[{args.preset_name}] 新增: 术语 {added_terms}, 指标 {added_metrics}, 关联 {added_rels}")
    print(f"[{args.preset_name}] 当前库中: 术语 {len(store.terms)}, 指标 {len(store.metrics)}, 关联 {len(store.relations)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

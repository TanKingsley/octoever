"""3.14 回归：演示库「警情明细概要」重复率检查（只读）。

判据（用户实测问题）：
- 同类型不同案件，概要不能大面积为同一句；
- `text_source=case_summary`（类型模板）时概要必须为空 ⇒ 计入 `template_skipped`，
  ⛔ 把类型模板当案件概要参与去重；
- 空原文不计入重复率分母。

用法：
    .venv/bin/python scripts/check_case_summary_dedup.py
    .venv/bin/python scripts/check_case_summary_dedup.py --json
    .venv/bin/python scripts/check_case_summary_dedup.py --max-dup-rate 0.35

退出码：重复率高于阈值 ⇒ 1（可直接当回归闸门）。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

TENANT = "default"
DATASOURCE_ID = "ds_4708fa373345"


def measure_rows(rows: list[dict], *, limit: int = 120) -> dict:
    """纯函数：按案件类型统计概要重复率；`rows` 至少含 case_type/text 四列。"""
    from octoever.entity_graph.similarity_candidates import _case_summary

    by_type: dict[str, list[str]] = {}
    template_skipped = 0
    empty = 0
    for row in rows:
        report = str(row.get("report_content") or "").strip()
        victim = str(row.get("victim_desc") or "").strip()
        text = report or victim
        if not text:
            # 只剩 `case_info.case_summary` = 同类型模板 ⇒ 摘要必须是「—」。
            template_skipped += 1
            continue
        summary = _case_summary(text, limit=limit)
        if not summary:
            empty += 1
            continue
        key = str(row.get("case_type") or "")
        by_type.setdefault(key, []).append(summary)

    per_type = {}
    total = unique = 0
    for key, items in sorted(by_type.items()):
        counter = Counter(items)
        u = len(counter)
        total += len(items)
        unique += u
        per_type[key] = {
            "total": len(items),
            "unique": u,
            "dup_rate": round(1 - u / len(items), 3) if items else 0.0,
            "top": [[text, count] for text, count in counter.most_common(3)],
        }
    return {
        "total": total,
        "unique": unique,
        "dup_rate": round(1 - unique / total, 3) if total else 0.0,
        "empty": empty,
        "template_skipped": template_skipped,
        "by_type": per_type,
    }


def load_rows(tenant: str, datasource_id: str) -> list[dict]:
    from sqlalchemy import create_engine, text

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    init_meta_db()
    ds = get_datasource_store().get(tenant, datasource_id)
    if not ds:
        raise SystemExit(f"数据源不存在：{tenant}/{datasource_id}")
    engine = create_engine(compose_db_url(ds))
    sql = text("""
        SELECT c.case_id AS case_id, c.case_type AS case_type,
               (SELECT r.report_content FROM case_report r
                 WHERE r.case_id = c.case_id AND r.delete_mark = 0
                 ORDER BY r.report_id LIMIT 1) AS report_content,
               (SELECT v.victim_desc FROM case_victim v
                 WHERE v.case_id = c.case_id AND v.delete_mark = 0
                 ORDER BY v.victim_id LIMIT 1) AS victim_desc
          FROM case_info c
         WHERE c.delete_mark = 0
    """)
    with engine.connect() as conn:
        return [dict(row._mapping) for row in conn.execute(sql)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default=TENANT)
    ap.add_argument("--datasource-id", default=DATASOURCE_ID)
    ap.add_argument("--limit", type=int, default=120)
    ap.add_argument("--max-dup-rate", type=float, default=0.5)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    out = measure_rows(load_rows(args.tenant, args.datasource_id),
                       limit=args.limit)
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"概要总数 {out['total']}，唯一 {out['unique']}，"
              f"重复率 {out['dup_rate']:.1%}，空 {out['empty']}，"
              f"类型模板跳过 {out['template_skipped']}")
        for key, info in out["by_type"].items():
            print(f"  类型 {key}: {info['total']} 条，重复率 {info['dup_rate']:.1%}")
            for text, count in info["top"]:
                print(f"    ×{count} {text[:50]}")
    return 0 if out["dup_rate"] <= args.max_dup_rate else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""检查最近一次串并快照里**簇内**警情明细概要的重复率（只读）。

为什么单独有这个脚本：全库按类型重复率低，不代表簇内低 —— 同一簇本来就
同类型/同辖区/同手法，只有银行/笔数/金额这类案件独有事实能区分。

用法：
    .venv/bin/python scripts/check_cluster_summary_dupes.py
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="default")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    from octoever.models.base import init_meta_db
    from octoever.utils.similarity_snapshot_store import latest_with_payload

    init_meta_db()
    snap = latest_with_payload(args.tenant)
    if not snap:
        print("还没有带候选簇的挖掘快照。")
        return 1
    payload = snap.get("payload") or {}
    rows = []
    total = unique = 0
    for cluster in payload.get("clusters") or []:
        summaries = [str(m.get("summary") or "").strip()
                     for m in (cluster.get("member_briefs") or [])
                     if isinstance(m, dict)]
        summaries = [s for s in summaries if s]
        if not summaries:
            continue
        counter = Counter(summaries)
        u = len(counter)
        total += len(summaries)
        unique += u
        rows.append({
            "id": str(cluster.get("id") or ""),
            "members": len(summaries),
            "unique": u,
            "dup_rate": round(1 - u / len(summaries), 3),
            "top": counter.most_common(2),
        })
    rows.sort(key=lambda r: (-r["dup_rate"], -r["members"]))
    out = {
        "snapshot_at": str(snap.get("created_at") or ""),
        "spec_version": str((payload.get("params") or {}).get("spec_version") or ""),
        "clusters_with_summaries": len(rows),
        "total": total,
        "unique": unique,
        "dup_rate": round(1 - unique / total, 3) if total else 0.0,
        "worst": rows[:10],
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"快照 {out['snapshot_at']} · spec={out['spec_version']}")
        print(f"簇内概要 {out['total']} 条，唯一 {out['unique']}，"
              f"重复率 {out['dup_rate']:.1%}")
        for row in out["worst"]:
            print(f"  簇 {row['id']}: {row['members']} 人，"
                  f"重复率 {row['dup_rate']:.1%}")
            for text, count in row["top"]:
                print(f"    ×{count} {text[:60]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

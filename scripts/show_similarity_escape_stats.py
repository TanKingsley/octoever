"""打印最近一次全库串并快照的逃生通道/规模统计（只读）。

用法：
    .venv/bin/python scripts/show_similarity_escape_stats.py
    .venv/bin/python scripts/show_similarity_escape_stats.py --tenant default --json

对比方法：关开关跑一次记下输出；打开 `entity_graph_similarity_escape` 再跑一次，
看 `edge_count` / `clusters` / `escape.escaped_edges` 的差值。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

TENANT = "default"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default=TENANT)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    from octoever.models.base import init_meta_db
    from octoever.utils.similarity_snapshot_store import latest_any, latest_with_payload

    init_meta_db()
    latest = latest_any(args.tenant)
    with_payload = latest_with_payload(args.tenant)
    if not with_payload:
        print(f"租户 {args.tenant} 还没有带候选簇的挖掘快照。")
        return 1
    payload = with_payload.get("payload") or {}
    params = payload.get("params") or {}
    escape = payload.get("escape") or {}
    identifiers = payload.get("identifiers") or {}
    out = {
        "snapshot_at": str(with_payload.get("created_at") or ""),
        "latest_evaluated": (latest or {}).get("evaluated"),
        "case_count": int(payload.get("case_count") or 0),
        "clusters": len(payload.get("clusters") or []),
        "edge_count": int(payload.get("edge_count") or 0),
        "text_mode": str(payload.get("text_mode") or ""),
        "eps": params.get("eps"),
        "dimensions": params.get("dimensions") or [],
        "weights": params.get("weights") or {},
        "action": payload.get("action"),
        "summary": payload.get("summary"),
        "profile_mode": payload.get("profile_mode"),
        "degraded": payload.get("degraded"),
        "escape_enabled": bool(escape.get("enabled")),
        "escaped_edges": int(escape.get("escaped_edges") or 0),
        "escape_kinds": escape.get("kinds") or {},
        "identifiers_attached": int(identifiers.get("attached") or 0),
        "identifier_status": identifiers.get("kinds") or {},
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"快照 {out['snapshot_at']}（evaluated={out['latest_evaluated']}）")
        print(f"案件 {out['case_count']} · 簇 {out['clusters']} · 边 {out['edge_count']}")
        print(f"文本模式 {out['text_mode'] or '—'} · eps {out['eps']}")
        print(f"维度 {out['dimensions']}")
        print(f"权重 {out['weights']}")
        print(f"action={out['action']}")
        print(f"概要={out['summary']} · 画像={out['profile_mode']} · 降级={out['degraded']}")
        print(f"逃生开关={out['escape_enabled']} · 逃生边 {out['escaped_edges']}"
              f" · 标识 {out['escape_kinds']}")
        print(f"标识挂载案件 {out['identifiers_attached']}"
              f" · 取数状态 {out['identifier_status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

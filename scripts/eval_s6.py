#!/usr/bin/env python3
"""S6a 离线回测：用「已确认/已排除」的簇做权重与阈值网格搜索。

用途：人工在串并案屏上确认/排除一批簇后，把它们（含成员）导出，离线看
「换一组权重/阈值是否在**历史判决**上更好」。⛔ 不回写配置、⛔ 在线学习。

两种数据来源：

1. `--dataset similarity|evolution [--truth path]`：拿真值桶当判决（演示用），
   从演示库取案件特征 + BGE 向量（与 S2/S4 评测同一条取数路径）。
2. `--decisions path.json`：真实导出，形状
   `{"cases": [特征字典...], "decisions": [{"decision": "confirmed|excluded",
     "members": [case_id, ...]}]}`。导出的特征若没有 `text_vector`，会自动走
   bigram 文本口径（结果里标明）。

跑完只打印/落 JSON；是否调参由人决定。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import eval_case_clusters as E

from octoever.entity_graph import feedback as F
from octoever.entity_graph.similarity_features import extract_features

TRUTHS = {
    "similarity": ROOT / "scripts" / "demo_similarity_truth.json",
    "evolution": ROOT / "scripts" / "demo_evolution_truth.json",
    "evolution-v2": ROOT / "scripts" / "demo_evolution_v2_truth.json",
}


def _decisions_from_truth(truth: dict) -> list[dict]:
    out = []
    for bucket in truth.get("buckets", []):
        kind = bucket.get("kind")
        members = list(bucket.get("case_ids") or [])
        if len(members) < 2:
            continue
        out.append({
            "cluster_id": f"truth:{bucket.get('id', '')}",
            "decision": "confirmed" if kind in E.POSITIVE_KINDS else "excluded",
            "members": members,
        })
    return out


async def _load_truth_cases(dataset: str, truth_path: Path | None,
                            tenant: str | None, datasource_id: str | None,
                            text: str) -> tuple[dict, list[dict]]:
    truth = E.load_truth(truth_path or TRUTHS[dataset])
    ids = [int(cid) for cid in truth["case_ids"]]

    from seed_demo_case_db import DATASOURCE_ID, TENANT

    row_map = E._fetch_cases(ids, tenant or TENANT, datasource_id or DATASOURCE_ID)
    missing = sorted(set(ids) - set(row_map))
    if missing:
        raise SystemExit(f"❌ 缺 {len(missing)} 起案件，先跑 seed：{missing[:5]}")
    cases = [extract_features(row_map[cid], text=row_map[cid].get("text"))
             for cid in sorted(row_map)]

    if text == "embedding":
        from octoever.embedding import create_embedding_provider

        provider = create_embedding_provider()
        try:
            vectors = await provider.embed([case["text"] for case in cases])
        finally:
            provider.close()
        for case, vector in zip(cases, vectors):
            case["text_vector"] = vector
    return truth, cases


def _load_decisions(path: Path) -> tuple[list[dict], list[dict]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    decisions = raw.get("decisions")
    cases = raw.get("cases")
    if not isinstance(decisions, list) or not isinstance(cases, list):
        raise SystemExit("❌ --decisions 文件需要 cases / decisions 两个数组")
    return decisions, cases


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", choices=tuple(TRUTHS), default="similarity")
    ap.add_argument("--truth", type=Path, default=None)
    ap.add_argument("--decisions", type=Path, default=None,
                    help="真实导出：cases + decisions；给了它就不用 --dataset 取数")
    ap.add_argument("--text", choices=("embedding", "bigram"), default="embedding")
    ap.add_argument("--tenant", default=None)
    ap.add_argument("--datasource-id", default=None)
    ap.add_argument("--max-days", type=int, default=None)
    ap.add_argument("--max-space-km", type=float, default=None)
    ap.add_argument("--eps-grid", default=None,
                    help="逗号分隔，缺省=基线 ±0.05/±0.10")
    ap.add_argument("--full-grid", action="store_true",
                    help="每维 0.15/0.25/0.35 的笛卡尔积（更慢）")
    ap.add_argument("--json-out", type=Path, default=None)
    args = ap.parse_args()

    if args.decisions:
        decisions, cases = _load_decisions(args.decisions)
        source = str(args.decisions)
        text_mode = "in-file"
    else:
        truth, cases = asyncio.run(_load_truth_cases(
            args.dataset, args.truth, args.tenant, args.datasource_id, args.text))
        decisions = _decisions_from_truth(truth)
        source = str(args.truth or TRUTHS[args.dataset])
        text_mode = args.text

    labels = F.labels_from_decisions(decisions)
    from octoever.entity_graph.domain_pack import SimilaritySpec

    spec = SimilaritySpec()
    max_days = args.max_days if args.max_days is not None else spec.max_days
    max_space_km = (args.max_space_km if args.max_space_km is not None
                    else spec.max_space_km)
    eps_grid = ([float(x) for x in args.eps_grid.split(",") if x.strip()]
                if args.eps_grid else None)

    report = F.grid_search(
        cases, labels,
        weight_grid=F.default_weight_grid(full=args.full_grid),
        eps_grid=eps_grid,
        max_days=max_days, max_space_km=max_space_km)
    summary = {
        "source": source,
        "case_count": len(cases),
        "text_mode": text_mode,
        "decision_clusters": len(decisions),
        "labeled_positive": len(labels["positive_pairs"]),
        "labeled_negative": len(labels["negative_pairs"]),
        "max_days": max_days,
        "max_space_km": max_space_km,
        "verdict": report["verdict"],
        "applied": report["applied"],
        "baseline": report["baseline"],
        "best": report["best"],
        "top": report["rows"][:10],
        "note": report["note"],
    }
    text_out = json.dumps(summary, ensure_ascii=False, indent=2, default=str)
    print(text_out)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text_out + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

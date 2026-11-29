"""S4 评测闭环：高召回候选边 → 精判 → 只把 `same` 拿去聚簇 → 与 S2 同口径对比。

## 两条路线

- `--judge oracle`：**只验装置**。正样本对判 `same`、其余判 `different`，用来证明
  「候选覆盖 + 判边 → 重新聚簇 → 指标」这条管道能把真值捞回来。
  ⛔ 这不是 S4 的效果，⛔ 对外报成 LLM 增量。
- `--judge live`：真调模型（`similarity_llm.judge_candidates`），**有费用**，
  需要显式给 `--budget`；失败/超预算一律 `uncertain`（不参与聚簇，单独计数）。

## 候选口径（与 S2 解耦）

候选用 `candidate_edges()`：**不套聚簇 eps**，每案取分数最高的 `--top-n` 对。
原因：v2 的跨阶段对 0.63~0.67 < 0.70，若候选用同一阈值，LLM 永远看不到它们。

`uncertain` 边⛔ 当负样本丢弃：不参与自动聚簇，单独报数，留给人审。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import eval_case_clusters as E

from octoever.entity_graph.domain_pack import SimilaritySpec, get_pack
from octoever.entity_graph.similarity import weights_from_pack
from octoever.entity_graph.similarity_candidates import (
    candidate_edges,
    cluster_from_edges,
)
from octoever.entity_graph.similarity_features import extract_features
from octoever.entity_graph.similarity_llm import judge_candidates


def _pair_key(a, b) -> tuple:
    return tuple(sorted((a, b)))


def _oracle_judgements(edges: list[dict], truth: dict) -> list[dict]:
    labels = E.truth_labels(truth)
    positive = labels["positive_pairs"]
    out = []
    for edge in edges:
        key = _pair_key(edge["from"], edge["to"])
        same = key in positive
        out.append({"status": "ok", "judgement": "same" if same else "different",
                    "confidence": 1.0, "shared_features": [], "conflicts": [],
                    "evidence": [], "reason": "", "cache_hit": False,
                    "case_ids": list(key)})
    return out


def _kept_edges(candidates: list[dict], judgements: list[dict]) -> list[dict]:
    by_pair = {_pair_key(e["from"], e["to"]): e for e in candidates}
    kept = []
    for verdict in judgements:
        if verdict["judgement"] != "same":
            continue
        edge = by_pair.get(_pair_key(*verdict["case_ids"]))
        if edge is None:
            continue
        kept.append({**edge, "judge_confidence": verdict.get("confidence"),
                     "judge_reason": verdict.get("reason", "")})
    return kept


async def _run(args) -> int:
    truth_path = (Path(args.truth) if args.truth else
                  E.EVOLUTION_TRUTH if args.dataset == "evolution" else E.DEFAULT_TRUTH)
    truth = E.load_truth(truth_path)
    ids = [int(cid) for cid in truth["case_ids"]]

    from seed_demo_case_db import DATASOURCE_ID, TENANT

    tenant = args.tenant or TENANT
    datasource = args.datasource_id or DATASOURCE_ID
    row_map = E._fetch_cases(ids, tenant, datasource)
    missing = sorted(set(ids) - set(row_map))
    if missing:
        raise SystemExit(f"❌ 缺 {len(missing)} 起案件，先跑 seed：{missing[:5]}")
    cases = [extract_features(row_map[cid], text=row_map[cid].get("text"))
             for cid in sorted(row_map)]

    if args.text == "embedding":
        from octoever.embedding import create_embedding_provider

        provider = create_embedding_provider()
        try:
            vectors = await provider.embed([case["text"] for case in cases])
        finally:
            provider.close()
        for case, vector in zip(cases, vectors):
            case["text_vector"] = vector

    pack = get_pack(args.pack)
    spec = pack.similarity or SimilaritySpec()
    weights = weights_from_pack(pack)
    selected = {c["case_id"] for c in cases}

    t0 = time.perf_counter()
    dims = tuple(spec.dimensions)
    candidate = candidate_edges(cases, top_n=args.top_n, weights=weights,
                                dimensions=dims, max_days=spec.max_days,
                                max_space_km=spec.max_space_km)

    if args.judge == "oracle":
        judgements = _oracle_judgements(candidate["edges"], truth)
        stats = {"llm_calls": 0, "cache_hits": 0, "budget_exhausted": False}
    else:
        if not args.budget:
            raise SystemExit("❌ --judge live 必须显式给 --budget（有费用）")
        from octoever.llm.langchain_agent import _build_llm

        llm = _build_llm(temperature=0.0, cost_label="investigation",
                         cost_username=args.username)
        result = await judge_candidates(
            cases, candidate["edges"], tenant_id=tenant, datasource_id=datasource,
            llm=llm, username=args.username, max_pairs_per_case=args.top_n,
            budget=args.budget, timeout=args.timeout)
        judgements = result["judgements"]
        stats = {k: result[k] for k in ("llm_calls", "cache_hits",
                                        "budget_exhausted")}
        stats["skipped_pairs"] = result["skipped_pairs"]
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

    kept = _kept_edges(candidate["edges"], judgements)
    clustered = cluster_from_edges(cases, kept, weights=weights,
                                   dimensions=dims, min_pts=spec.min_pts)
    counts = {name: sum(1 for j in judgements if j["judgement"] == name)
              for name in ("same", "different", "uncertain")}

    out = {
        "dataset": args.dataset,
        "truth_path": str(truth_path),
        "judge": args.judge,
        "text": args.text,
        "params": {
            "candidate_top_n": args.top_n, "max_days": spec.max_days,
            "max_space_km": spec.max_space_km,
            "cluster_min_pts": spec.min_pts, "weights": weights,
            "cluster_eps": spec.eps,
            "note": "候选生成不看 eps；eps 只用于 S2 对照组",
        },
        "candidates": {"edges": candidate["edge_count"], "cases": candidate["case_count"]},
        "judgements": {**counts, **stats},
        "kept_edges": len(kept),
        "pairwise": E.pairwise_metrics(kept, truth, selected),
        "pairwise_all": E.pairwise_all_metrics(kept, truth, selected),
        "cluster": E.cluster_metrics(clustered["clusters"], truth, selected),
        "clusters": [{"id": c["id"], "size": c["size"],
                      "cases": [m["case_id"] for m in c["members"]]}
                     for c in clustered["clusters"]],
        "noise": clustered["noise"],
        "uncertain_pairs": [list(_pair_key(*j["case_ids"])) for j in judgements
                            if j["judgement"] == "uncertain"],
        "elapsed_ms": elapsed_ms,
        "reproducible": None,
    }
    if args.judge == "live":
        out["reproducible"] = "unknown（真实模型；重跑需同缓存/同模型）"

    text_out = json.dumps(out, ensure_ascii=False, indent=2)
    print(text_out)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text_out + "\n", encoding="utf-8")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", choices=("similarity", "evolution"), default="similarity")
    ap.add_argument("--truth", type=Path, default=None)
    ap.add_argument("--judge", choices=("oracle", "live"), default="oracle")
    ap.add_argument("--text", choices=("embedding", "bigram"), default="embedding")
    ap.add_argument("--top-n", type=int, default=5)
    ap.add_argument("--pack", default="public-security")
    ap.add_argument("--tenant", default=None)
    ap.add_argument("--datasource-id", default=None)
    ap.add_argument("--budget", type=int, default=None, help="live 模式的 LLM 调用上限")
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--username", default="",
                    help="成本记账用；live 模式建议填（否则成本记不到人）")
    ap.add_argument("--json-out", type=Path, default=None)
    return asyncio.run(_run(ap.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())

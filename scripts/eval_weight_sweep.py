#!/usr/bin/env python3
"""串并相似度权重扫描（零 LLM，只走 BGE / bigram）。

用途：硬负例 __/tmp/hard_cov.json__ 已证明「同 script/channel/tool、只有动作不同」
的 copycat 在任何 eps 下都分不开；`method` 是唯一有正负差的维（+.322），
`text` 只有 +.031。本脚本只改 **method 权重**（其余维按原比例缩放），看
「把方法/动作提到主维」能不能把硬集 AUC / 簇纯度拉起来。

用法：

    .venv/bin/python scripts/eval_weight_sweep.py \
      --truth scripts/demo_similarity_hard_truth.json --text embedding

    .venv/bin/python scripts/eval_weight_sweep.py \
      --truth scripts/demo_similarity_truth.json --text embedding

判据：
- AUC 随 method 权重上升、混合簇下降 ⇒ 值得做「方法/动作主维」的子类型包或 v5 权重；
- AUC 不动 ⇒ 权重不是杠杆，必须新增 action/指令动作维。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from statistics import fmean

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
for _p in (ROOT, SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import eval_case_clusters as E  # noqa: E402

from octoever.entity_graph.domain_pack import get_pack  # noqa: E402
from octoever.entity_graph.similarity import pair_score, weights_from_pack  # noqa: E402
from octoever.entity_graph.similarity_features import extract_features  # noqa: E402

METHOD_WEIGHTS = (0.18, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60)


def _auc(pos: list[float], hard: list[float]) -> float | None:
    if not pos or not hard:
        return None
    wins = 0.0
    for p in pos:
        for h in hard:
            if p > h:
                wins += 1.0
            elif p == h:
                wins += 0.5
    return round(wins / (len(pos) * len(hard)), 4)


def _at_eps(pos: list[float], hard: list[float], eps: float) -> dict:
    tp = sum(1 for v in pos if v >= eps)
    fp = sum(1 for v in hard if v >= eps)
    fn = len(pos) - tp
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / len(pos) if pos else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None
          and (precision + recall) else None)
    return {"eps": eps, "tp": tp, "fp": fp, "fn": fn,
            "precision": precision, "recall": recall, "f1": f1}


def _best_eps(pos: list[float], hard: list[float]) -> dict | None:
    best = None
    for step in range(50, 96):
        row = _at_eps(pos, hard, step / 100)
        if row["f1"] is not None and (best is None or row["f1"] > best["f1"]):
            best = row
    return best


def _rescale(base: dict[str, float], method_weight: float) -> dict[str, float]:
    others = {k: v for k, v in base.items() if k != "method"}
    total = sum(others.values())
    if total <= 0:
        return {"method": 1.0}
    rest = max(0.0, 1.0 - method_weight)
    out = {k: v / total * rest for k, v in others.items()}
    out["method"] = method_weight
    return out


def _cluster_row(metrics: dict) -> dict:
    c = metrics["cluster"]
    return {
        "P": metrics["pairwise"]["precision"],
        "R": metrics["pairwise"]["recall"],
        "F1": metrics["pairwise"]["f1"],
        "mixed": c["mixed_clusters"],
        "precision_exact": c["precision_exact"],
        "recall_complete": c["recall_complete"],
        "purity": c["purity_weighted"],
        "clusters": c["predicted_clusters"],
    }


async def _run(args) -> int:
    truth = E.load_truth(Path(args.truth))
    ids = [int(cid) for cid in truth["case_ids"]]
    from seed_demo_case_db import DATASOURCE_ID, TENANT

    row_map = E._fetch_cases(ids, TENANT, DATASOURCE_ID)
    cases = [extract_features(row_map[cid], text=row_map[cid].get("text"))
             for cid in sorted(row_map)]
    text_mode = args.text
    if args.text == "embedding":
        from octoever.embedding import create_embedding_provider

        provider = create_embedding_provider()
        try:
            vectors = await provider.embed([c["text"] for c in cases])
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ embedding 失败，降级 bigram：{exc}")
            text_mode = "bigram"
        else:
            for case, vector in zip(cases, vectors):
                case["text_vector"] = vector
        finally:
            provider.close()

    pack = get_pack("public-security")
    spec = pack.similarity
    # 🔴 v5 产品包已含 action；本脚本只扫 method，从 base 剔除 action 避免串味。
    base = {k: v for k, v in weights_from_pack(pack).items() if k != "action"}
    dims = tuple(d for d in spec.dimensions if d != "action")
    by_id = {c["case_id"]: c for c in cases}
    labels = E.truth_labels(truth)
    positive = {E._pair(*p) for p in labels["positive_pairs"]}
    hard = {E._pair(*p) for p in labels["hard_negative_pairs"]}
    selected = set(ids)

    rows = []
    for method_w in METHOD_WEIGHTS:
        weights = _rescale(base, method_w)
        pos_scores, hard_scores = [], []
        for pair in positive | hard:
            out = pair_score(by_id[pair[0]], by_id[pair[1]],
                             weights=weights, dimensions=dims)
            (pos_scores if pair in positive else hard_scores).append(out["score"])
        best = _best_eps(pos_scores, hard_scores)
        params = {
            "dimensions": dims, "weights": weights,
            "eps": spec.eps_for(text_mode), "min_pts": spec.min_pts,
            "max_days": spec.max_days, "max_space_km": spec.max_space_km,
            "max_pairs_per_case": spec.max_pairs_per_case,
        }
        at_default = _cluster_row(E.evaluate(cases, truth, selected, params))
        at_best = (None if not best else _cluster_row(
            E.evaluate(cases, truth, selected,
                       {**params, "eps": best["eps"]})))
        rows.append({
            "method_weight": method_w,
            "other_weights": {k: round(v, 4) for k, v in weights.items()
                              if k != "method"},
            "auc": _auc(pos_scores, hard_scores),
            "positive_mean": round(fmean(pos_scores), 4) if pos_scores else None,
            "hard_mean": round(fmean(hard_scores), 4) if hard_scores else None,
            "at_default_eps": {"eps": params["eps"], **at_default},
            "best_eps": best,
            "at_best_eps": at_best,
        })

    result = {
        "truth": str(args.truth),
        "text_mode": text_mode,
        "case_count": len(cases),
        "base_method_weight": base.get("method"),
        "rows": rows,
        "note": "合成演示库；只改 method 权重，其余维按原比例缩放。",
    }
    out = json.dumps(result, ensure_ascii=False, indent=2, default=str)
    print(out)
    if args.json_out:
        path = Path(args.json_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(out + "\n", encoding="utf-8")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--truth", type=Path,
                    default=ROOT / "scripts" / "demo_similarity_hard_truth.json")
    ap.add_argument("--text", choices=("embedding", "bigram"), default="embedding")
    ap.add_argument("--json-out", type=Path, default=None)
    args = ap.parse_args()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())

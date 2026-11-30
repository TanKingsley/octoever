#!/usr/bin/env python3
"""结构化「人/物/事」指纹 v0 · 离线对照（零模型调用，只走本地 BGE）。

## 它回答什么

用户口径：话术指纹不是「整段报案文本直接 embedding」，而是**先抽摘要**
（人 / 物 / 事，几十到一百多字），再 embedding。这个脚本用现有 S3 的七类
隐性特征（script / channel / tool / pressure / escape / target / rhythm）
拼出两种指纹文本，和「整段原文」做同一条相似度链路的对照：

1. `full`：整段种子叙述（当前产品口径）；
2. `s3_sentence`：自然语言摘要，例：
   「作案人自称冒充客服；通过电话接触；使用屏幕共享；以保密恐吓施压；
     目标企业财务；手法客服、理赔、转账。」
3. `s3_fields`：字段化指纹，例：
   `话术:冒充客服；渠道:电话；工具:屏幕共享；施压:保密恐吓；目标:企业财务`

对每种模式算两套指标：

- **text-only**：只保留 `text` 一维（weight=1），看纯文本能不能分开正/硬负；
- **full-model**：用当前 v3 七维，看指纹替换 text 后的成对 P/R 与簇纯度。

判定：如果 `s3_sentence` 的 text-only AUC 明显高于 `full`，且 full-model 的
混合簇减少 ⇒ 「先摘要再 embedding」成立；否则需要更细的指令动作/话术特征句。

## 不做什么

- ⛔ 不调 LLM（S3 特征读 `data/s3_eval_last.json`）；
- ⛔ 不改产品代码；只产 JSON/表。

用法：

    .venv/bin/python scripts/eval_script_fingerprint.py
    .venv/bin/python scripts/eval_script_fingerprint.py --json-out /tmp/fp.json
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

from seed_demo_case_db import DATASOURCE_ID, TENANT  # noqa: E402
from seed_demo_similarity_cases import build_plan  # noqa: E402

from octoever.entity_graph.domain_pack import SimilaritySpec, get_pack  # noqa: E402
from octoever.entity_graph.similarity import (  # noqa: E402
    _cosine,
    weights_from_pack,
)
from octoever.entity_graph.similarity_features import extract_features  # noqa: E402

S3_PATH = ROOT / "data" / "s3_eval_last.json"
TRUTH_PATH = ROOT / "scripts" / "demo_similarity_truth.json"
FIELDS = (("script", "话术"), ("channel", "渠道"), ("tool", "工具"),
          ("pressure", "施压"), ("target", "目标"), ("rhythm", "节奏"),
          ("escape", "脱身"))
MODES = ("full", "s3_sentence", "s3_fields")


def _load_s3(path: Path) -> dict[int, dict[str, str]]:
    raw = json.loads(path.read_text("utf-8"))
    out: dict[int, dict[str, str]] = {}
    for item in raw.get("results", []):
        feats = {f["key"]: str(f.get("value") or "")
                 for f in item.get("features", []) if f.get("value")}
        out[int(item["case_id"])] = feats
    return out


def _fingerprint_sentence(feats: dict[str, str],
                          method_tokens: tuple[str, ...] | list[str]) -> str:
    lead = {
        "script": "作案人自称", "channel": "通过", "tool": "使用",
        "pressure": "以", "target": "目标", "rhythm": "节奏",
        "escape": "脱身",
    }
    parts = [f"{lead[k]}{feats[k]}" for k, _label in FIELDS
             if feats.get(k) and k in lead]
    if method_tokens:
        parts.append("手法" + "、".join(str(t) for t in method_tokens[:6]))
    return "；".join(parts) + "。" if parts else ""


def _fingerprint_fields(feats: dict[str, str],
                        method_tokens: tuple[str, ...] | list[str]) -> str:
    parts = [f"{label}:{feats[key]}" for key, label in FIELDS if feats.get(key)]
    if method_tokens:
        parts.append("手法:" + "、".join(str(t) for t in method_tokens[:6]))
    return "；".join(parts)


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


def _text_only_auc(vectors: dict[int, list[float]], truth: dict) -> dict:
    labels = E.truth_labels(truth)
    positive = {E._pair(*p) for p in labels["positive_pairs"]}
    hard = {E._pair(*p) for p in labels["hard_negative_pairs"]}
    pos_scores, hard_scores = [], []
    for pair in sorted(positive | hard):
        a, b = vectors.get(pair[0]), vectors.get(pair[1])
        if a is None or b is None:
            continue
        score = round(_cosine(a, b), 4)
        (pos_scores if pair in positive else hard_scores).append(score)
    return {
        "positive_mean": round(fmean(pos_scores), 4) if pos_scores else None,
        "hard_mean": round(fmean(hard_scores), 4) if hard_scores else None,
        "auc": _auc(pos_scores, hard_scores),
        "positive_pairs": len(pos_scores),
        "hard_pairs": len(hard_scores),
    }


def _params(spec: SimilaritySpec, *, text_only: bool) -> dict:
    if text_only:
        return {
            "dimensions": ("text",), "weights": {"text": 1.0},
            "eps": spec.eps_for("embedding"), "min_pts": spec.min_pts,
            "max_days": spec.max_days, "max_space_km": spec.max_space_km,
            "max_pairs_per_case": spec.max_pairs_per_case,
        }
    return {
        "dimensions": tuple(spec.dimensions),
        "weights": weights_from_pack(get_pack("public-security")),
        "eps": spec.eps_for("embedding"), "min_pts": spec.min_pts,
        "max_days": spec.max_days, "max_space_km": spec.max_space_km,
        "max_pairs_per_case": spec.max_pairs_per_case,
    }


def _cluster_summary(metrics: dict) -> dict:
    c = metrics["cluster"]
    return {
        "clusters": c["predicted_clusters"],
        "precision_exact": c["precision_exact"],
        "recall_complete": c["recall_complete"],
        "mixed_clusters": c["mixed_clusters"],
        "negative_only_clusters": c["negative_only_clusters"],
        "purity_weighted": c["purity_weighted"],
    }


async def _run(args) -> int:
    truth = E.load_truth(TRUTH_PATH)
    ids = [int(cid) for cid in truth["case_ids"]]
    row_map = E._fetch_cases(ids, TENANT, DATASOURCE_ID)
    seed_text = {c["case_id"]: c["narrative"] for c in build_plan()["cases"]}
    s3 = _load_s3(Path(args.s3))
    missing_s3 = sorted(set(ids) - set(s3))
    if missing_s3:
        print(f"⚠️ S3 缺 {len(missing_s3)} 起：{missing_s3[:5]}…")

    base_cases = []
    mode_texts: dict[str, list[str]] = {mode: [] for mode in MODES}
    for cid in ids:
        row = dict(row_map[cid])
        row["text"] = seed_text.get(cid, row.get("text"))
        case = extract_features(row, text=row["text"])
        feats = s3.get(cid, {})
        sentence = _fingerprint_sentence(feats, case.get("method_tokens") or ())
        fields = _fingerprint_fields(feats, case.get("method_tokens") or ())
        base_cases.append(case)
        mode_texts["full"].append(case["text"])
        mode_texts["s3_sentence"].append(sentence or case["text"])
        mode_texts["s3_fields"].append(fields or case["text"])

    if args.dry_run:
        # 先看「人/物/事」摘要长什么样，⛔ 不加载 BGE。
        samples = []
        for idx, cid in enumerate(ids[:8]):
            samples.append({
                "case_id": cid,
                "full": mode_texts["full"][idx],
                "s3_sentence": mode_texts["s3_sentence"][idx],
                "s3_fields": mode_texts["s3_fields"][idx],
            })
        print(json.dumps({
            "case_count": len(ids),
            "missing_s3": missing_s3,
            "len_mean": {mode: round(fmean(len(t) for t in texts), 1)
                         for mode, texts in mode_texts.items()},
            "samples": samples,
        }, ensure_ascii=False, indent=2))
        return 0

    from octoever.embedding import create_embedding_provider

    provider = create_embedding_provider()
    try:
        vectors_by_mode = {
            mode: await provider.embed(texts) for mode, texts in mode_texts.items()
        }
    finally:
        provider.close()

    selected_ids = set(ids)
    spec = get_pack("public-security").similarity or SimilaritySpec()
    result = {
        "case_count": len(ids),
        "s3_path": str(args.s3),
        "missing_s3": missing_s3,
        "modes": {},
        "note": "合成演示库；指纹 v0 用 S3 七类字段拼装，零 LLM。",
    }
    for mode in MODES:
        cases = [dict(case) for case in base_cases]
        for case, vector in zip(cases, vectors_by_mode[mode]):
            case["text_vector"] = vector
        vectors = {case["case_id"]: case["text_vector"] for case in cases}
        text_only = E.evaluate(cases, truth, selected_ids,
                               _params(spec, text_only=True))
        full = E.evaluate(cases, truth, selected_ids,
                          _params(spec, text_only=False))
        result["modes"][mode] = {
            "text_len_mean": round(fmean(
                len(t) for t in mode_texts[mode]), 1),
            "text_only_auc": _text_only_auc(vectors, truth),
            "text_only": {
                "pairwise": text_only["pairwise"],
                "cluster": _cluster_summary(text_only),
            },
            "full_model": {
                "pairwise": full["pairwise"],
                "cluster": _cluster_summary(full),
            },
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
    ap.add_argument("--s3", type=Path, default=S3_PATH)
    ap.add_argument("--dry-run", action="store_true",
                    help="只打印前 8 起的「人/物/事」摘要，不加载 BGE")
    ap.add_argument("--json-out", type=Path, default=None)
    args = ap.parse_args()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())

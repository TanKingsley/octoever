"""S3 隐性特征 · 聚簇 A/B（同一批案件、同一套阈值，只差「有没有并入隐性特征」）。

数据两条来源，都不新花钱：
- 案件与真值：走 S2 离线评估的同一台机器（`eval_case_clusters` 的取数与指标）；
- 模型输出：`eval_s3_implicit.py --save` 落下的那份 JSON（⛔ 这里不调模型）。

判据看**成对指标**（`pairwise`），不是簇数：并入隐性特征后，
- 正样本对 recall 应不降；
- 负样本被误连（precision 下降）要能解释 —— 已知两类混淆：
  「点赞返利→刷单返利」「赌博平台→投资理财」。

用法：

    .venv/bin/python scripts/eval_s3_implicit.py          # 先跑模型，落 JSON
    .venv/bin/python scripts/eval_s3_implicit_ab.py       # 再跑 A/B（零模型调用）
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
for _p in (ROOT, SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from eval_case_clusters import _fetch_cases, evaluate, load_truth  # noqa: E402
from seed_demo_case_db import DATASOURCE_ID, TENANT  # noqa: E402
from seed_demo_similarity_cases import build_plan  # noqa: E402

from octoever.entity_graph import implicit_features as IM  # noqa: E402
from octoever.entity_graph.domain_pack import SimilaritySpec, get_pack  # noqa: E402
from octoever.entity_graph.similarity import weights_from_pack  # noqa: E402
from octoever.entity_graph.similarity_features import extract_features  # noqa: E402


def _params(pack) -> dict:
    spec = pack.similarity or SimilaritySpec()
    return {
        # 🔴 维度跟 spec 走：v2 起五项权重，缺这个键会按四维校验报「多」。
        "dimensions": tuple(spec.dimensions),
        "weights": weights_from_pack(pack), "eps": spec.eps, "min_pts": spec.min_pts,
        "max_days": spec.max_days, "max_space_km": spec.max_space_km,
        "max_pairs_per_case": spec.max_pairs_per_case,
    }


def _fmt(tag: str, m: dict) -> str:
    p, c = m["pairwise"], m["cluster"]
    return (f"{tag:<6} 成对 P {p.get('precision', 0):.3f} R {p.get('recall', 0):.3f} "
            f"F1 {p.get('f1', 0):.3f} · 簇 P {c.get('precision', 0):.3f} "
            f"R {c.get('recall', 0):.3f} F1 {c.get('f1', 0):.3f} · "
            f"边 {m['edge_count']} 簇 {len(m['clusters'])} 噪声 {len(m['noise'])}")


def main() -> int:
    truth = load_truth(ROOT / "scripts" / "demo_similarity_truth.json")
    ids = [int(c) for c in truth["case_ids"]]
    row_map = _fetch_cases(ids, TENANT, DATASOURCE_ID)
    missing = sorted(set(ids) - set(row_map))
    if missing:
        print(f"⚠️ 演示库缺 {len(missing)} 起案件：{missing[:5]}…（先跑 seed_demo_similarity_cases）")

    cases = [extract_features(row_map[cid], text=row_map[cid].get("text"))
             for cid in sorted(row_map)]
    # 每条案件还带着种子给的文本（模型抽的就是它）；DB 里报告表可能比摘要长，
    # 所以把种子叙述按 case_id 对齐塞回 `text`，保证与落库那份 JSON 同源。
    seed_text = {c["case_id"]: c["narrative"] for c in build_plan()["cases"]}
    for case in cases:
        case["text"] = seed_text.get(case["case_id"], case.get("text"))

    pack = get_pack("police")
    params = _params(pack)
    base = evaluate(cases, truth, set(case["case_id"] for case in cases), params)

    saved = json.loads(Path(ROOT / "data/s3_eval_last.json").read_text("utf-8"))
    results = {r["case_id"]: r for r in saved["results"]}
    ordered = [results[c["case_id"]] for c in cases if c["case_id"] in results]
    if len(ordered) != len(cases):
        print(f"⚠️ 模型输出只覆盖 {len(ordered)}/{len(cases)} 起 ⇒ 全量一致才合并，本次不合并")
        merged = False
    else:
        merged = IM.merge_method_tokens(cases, ordered)
    with_implicit = evaluate(cases, truth, set(case["case_id"] for case in cases), params)

    print(f"案件 {len(cases)} 起 · 模型 {saved.get('model')} · 合并 {merged}")
    print(_fmt("关闭", base))
    print(_fmt("并入", with_implicit))
    print("\n差异（并入 − 关闭）：")
    for key in ("precision", "recall", "f1"):
        d = with_implicit["pairwise"].get(key, 0) - base["pairwise"].get(key, 0)
        print(f"  成对 {key:<9} {d:+.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

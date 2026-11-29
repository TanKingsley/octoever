"""S1b-v2 语义改写版：不变概念换说法、不共享手法词，传统相似度应当连不上。

纯函数，不连库、不加载 BGE。判据：
- actor 叙述里 **一个手法词表词都不出现**（否则 v2 又退化成 v1）；
- 每个阶段都带自己的 4 个不变概念措辞，且不泄漏到兄弟阶段；
- 硬负样本保留手法词（自己成簇），但缺 ≥2 个不变概念；
- 跨阶段**文本+手法**相似度低于领域包默认 eps（0.70），而负样本组内高于它。
"""
from __future__ import annotations

import importlib.util
import json
from itertools import combinations
from pathlib import Path

from octoever.entity_graph.domain_pack import SimilaritySpec
from octoever.entity_graph.similarity import pair_score
from octoever.entity_graph.similarity_features import METHOD_TERMS, method_tokens

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "seed_demo_evolution_cases.py"
TRUTH_PATH = ROOT / "scripts" / "demo_evolution_v2_truth.json"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MOD = _load("seed_demo_evolution_cases_v2", SCRIPT)
PLAN = MOD.build_plan("v2")
TRUTH = MOD.build_truth(PLAN)
CASES = {c["case_id"]: c for c in PLAN["cases"]}
SPEC = SimilaritySpec()


def _features(case: dict) -> dict:
    return {
        "case_id": case["case_id"], "case_type": case["case_type"],
        "district": case["district"], "city": "杭州市", "street": case["street"],
        "happen_time": case["happen"], "amount": case["amount"],
        "method_tokens": method_tokens(case["narrative"]),
        "text": case["narrative"],
    }


def _score(a: int, b: int) -> dict:
    return pair_score(_features(CASES[a]), _features(CASES[b]))


def test_case_ids_are_in_960200_band_and_disjoint() -> None:
    ids = PLAN["case_ids"]
    assert ids == list(range(960200, 960210))
    assert len(set(ids)) == len(ids)
    assert not (set(ids) & set(range(950100, 950158)))   # S1
    assert not (set(ids) & set(range(960100, 960110)))   # S1b-v1
    assert TRUTH["case_id_range"] == [960200, 960209]


def test_identity_prefixes_are_isolated_from_s1_and_v1() -> None:
    rows = MOD.build_rows(PLAN)
    victims, suspects = rows["case_victim"], rows["case_suspect"]
    assert all(r["phone"].startswith("195") and len(r["phone"]) == 11 for r in victims)
    assert all(r["id_card"].startswith("3304") and len(r["id_card"]) == 14
               for r in victims)
    assert all(r["phone"].startswith("193") and len(r["phone"]) == 11 for r in suspects)
    assert len({r["phone"] for r in victims + suspects}) == len(victims + suspects)
    assert not any(r["phone"].startswith(("197", "196", "199", "198", "139"))
                   for r in victims + suspects)


def test_actor_narratives_contain_no_literal_method_terms() -> None:
    """v2 的核心：actor 侧不能出现手法词表里的任何字面词。"""
    for a in PLAN["actors"]:
        for cid in a["case_ids"]:
            text = CASES[cid]["narrative"]
            hits = [t for t in METHOD_TERMS if t in text]
            assert not hits, f"{cid} 仍是 v1 式字面复用：{hits}"


def test_each_stage_keeps_its_own_paraphrased_invariants() -> None:
    concept_sets = set()
    for a in PLAN["actors"]:
        assert len({s["channel"] for s in a["stages"]}) == 3
        assert len({s["app"] for s in a["stages"]}) == 3
        texts = [CASES[cid]["narrative"] for cid in a["case_ids"]]
        assert len(set(texts)) == 3
        for stage in a["stages"]:
            cid = stage["case_id"]
            text = CASES[cid]["narrative"]
            assert set(stage["invariants"]) == set(a["invariant_features"])
            for concept, phrase in stage["invariants"].items():
                assert phrase in text, (cid, concept, phrase)
                for sibling in a["stages"]:
                    if sibling["case_id"] == cid:
                        continue
                    assert phrase not in CASES[sibling["case_id"]]["narrative"], (
                        f"{phrase} 同时出现在两个阶段 ⇒ 又变成逐字复用了")
        concept_sets.add(frozenset(a["invariant_features"]))
    assert len(concept_sets) == 2


def test_hard_negatives_keep_surface_terms_but_miss_concepts() -> None:
    actor_phrases = {p for a in PLAN["actors"] for s in a["stages"]
                     for p in s["invariants"].values()}
    for n in PLAN["negatives"]:
        target = next(c for c in PLAN["cases"]
                      if c["actor_id"] == n["against"]
                      and c["stage"] == n["against_stage"])
        assert n["case_type"] == target["case_type"]
        assert len(n["missing_invariants"]) >= 2
        assert all(CASES[cid]["district"] == target["district"]
                   for cid in n["case_ids"])
        for cid in n["case_ids"]:
            text = CASES[cid]["narrative"]
            # 负样本也不能沾到 actor 的不变概念措辞。
            assert not [p for p in actor_phrases if p in text]
        # 组内必须共享手法词，否则它们自己聚不起来、测不到「纯负簇」。
        token_sets = [set(method_tokens(CASES[cid]["narrative"]))
                      for cid in n["case_ids"]]
        assert all(token_sets), n["id"]
        assert set.intersection(*token_sets), n["id"]


def test_cross_stage_is_below_eps_but_negative_group_is_above() -> None:
    """设计判据：不加载 BGE 时，跨阶段任何一对都进不了 eps 邻域。"""
    cross = [_score(x, y)["score"] for a in PLAN["actors"]
             for x, y in combinations(a["case_ids"], 2)]
    assert max(cross) < SPEC.eps, (SPEC.eps, cross)
    neg = []
    for n in PLAN["negatives"]:
        x, y = n["case_ids"]
        neg.append(_score(x, y)["score"])
    assert min(neg) > SPEC.eps, (SPEC.eps, neg)
    assert min(neg) > max(cross)


def test_truth_shape_and_default_v1_unchanged() -> None:
    assert len(TRUTH["evolution_pairs"]) == 6
    assert len(TRUTH["evolution_expected_edges"]) == 4
    assert len(TRUTH["evolution_hard_negative_pairs"]) == 4
    assert TRUTH["version"] == "evolution_v2"
    seen = [cid for b in TRUTH["buckets"] for cid in b["case_ids"]]
    assert sorted(seen) == sorted(TRUTH["case_ids"])
    assert len(seen) == len(set(seen))

    v1 = MOD.build_plan()
    assert v1["case_ids"] == list(range(960100, 960110))
    assert MOD.build_truth(v1)["version"] == "evolution_v1"


def test_truth_file_is_not_stale() -> None:
    disk = json.loads(TRUTH_PATH.read_text(encoding="utf-8"))
    assert disk == TRUTH


def test_plan_and_truth_are_deterministic() -> None:
    assert MOD.build_plan("v2") == PLAN
    assert MOD.build_truth(MOD.build_plan("v2")) == TRUTH

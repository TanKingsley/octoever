"""S4 接缝：重聚类与 S2 共用一条路径；候选生成不套聚簇 eps。纯函数，不连库。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from octoever.entity_graph.domain_pack import SimilaritySpec
from octoever.entity_graph.similarity_candidates import (
    build_candidates,
    candidate_edges,
    cluster_from_edges,
)
from octoever.entity_graph.similarity_features import method_tokens

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SEED = _load("seed_demo_evolution_v2_cand", ROOT / "scripts" / "seed_demo_evolution_cases.py")
PLAN = SEED.build_plan("v2")


def _features(case: dict) -> dict:
    return {
        "case_id": case["case_id"], "case_type": case["case_type"],
        "district": case["district"], "city": "杭州市", "street": case["street"],
        "happen_time": case["happen"], "amount": case["amount"],
        "method_tokens": method_tokens(case["narrative"]),
        "text": case["narrative"],
    }


CASES = [_features(c) for c in PLAN["cases"]]


def test_cluster_from_edges_reuses_build_candidates_path() -> None:
    base = build_candidates(CASES, eps=0.0, max_pairs_per_case=None)
    again = cluster_from_edges(CASES, base["edges"])
    assert [c["id"] for c in again["clusters"]] == [c["id"] for c in base["clusters"]]
    assert [c["size"] for c in again["clusters"]] == [c["size"] for c in base["clusters"]]
    assert again["noise"] == base["noise"]


def test_cluster_from_edges_only_uses_given_edges() -> None:
    edge = next(e for e in build_candidates(CASES, eps=0.0, max_pairs_per_case=None)["edges"]
                if {e["from"], e["to"]} == {960200, 960201})
    out = cluster_from_edges(CASES, [edge])
    assert [c["size"] for c in out["clusters"]] == [2]
    assert {m["case_id"] for m in out["clusters"][0]["members"]} == {960200, 960201}
    assert 960202 in out["noise"]  # 同组但没给边 ⇒ 不许自己连上去
    assert 960206 in out["noise"]


def test_candidate_edges_include_cross_stage_pairs_below_eps() -> None:
    """v2 的跨阶段对 < 0.70；候选必须看得见它们，否则 S4 的增量恒为 0。"""
    spec = SimilaritySpec()
    baseline = build_candidates(CASES)
    baseline_pairs = {frozenset((e["from"], e["to"])) for e in baseline["edges"]}
    assert frozenset((960200, 960201)) not in baseline_pairs  # S2 在 0.70 下漏掉

    cand = candidate_edges(CASES, top_n=5)
    cand_pairs = {frozenset((e["from"], e["to"])) for e in cand["edges"]}
    for actor in PLAN["actors"]:
        for i, a in enumerate(actor["case_ids"]):
            for b in actor["case_ids"][i + 1:]:
                assert frozenset((a, b)) in cand_pairs, (a, b)
    assert spec.eps == 0.70


def test_candidate_edges_honours_top_n_and_validates() -> None:
    edges_1 = candidate_edges(CASES, top_n=1)["edges"]
    edges_5 = candidate_edges(CASES, top_n=5)["edges"]
    assert len(edges_1) < len(edges_5)  # N 小 ⇒ 候选更窄
    with pytest.raises(ValueError):
        candidate_edges(CASES, top_n=0)

"""S1 演示数据：串并案正/负样本的形状与判别力。纯函数，不连库。"""
from __future__ import annotations

import importlib.util
import json
import re
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "seed_demo_similarity_cases.py"
TRUTH_PATH = ROOT / "scripts" / "demo_similarity_truth.json"

_spec = importlib.util.spec_from_file_location("seed_demo_similarity_cases", SCRIPT)
MOD = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(MOD)

PLAN = MOD.build_plan()
TRUTH = MOD.build_truth(PLAN)
CASES = {c["case_id"]: c for c in PLAN["cases"]}


def _grams(text: str) -> set[str]:
    cleaned = re.sub(r"[^一-鿿A-Za-z0-9]", "", text)
    return {cleaned[i:i + 2] for i in range(len(cleaned) - 1)}


def _jaccard(a: str, b: str) -> float:
    ga, gb = _grams(a), _grams(b)
    return len(ga & gb) / len(ga | gb) if ga | gb else 0.0


def _group_by_id(gid: str) -> dict:
    return next(g for g in PLAN["groups"] + PLAN["negatives"] if g["id"] == gid)


def test_case_and_child_ids_are_in_free_bands() -> None:
    ids = PLAN["case_ids"]
    assert ids == list(range(950100, 950158))
    assert not (set(ids) & set(range(1, 1001)))          # 存量 1000 起
    assert not (set(ids) & set(range(900100, 900108)))   # 团伙样例行
    assert not (set(ids) & set(range(900100, 900103)))   # 关联样例行
    for c in PLAN["cases"]:
        assert 952000 <= MOD.VICTIM_BASE + c["idx"] <= 952057
        assert 951000 <= MOD.SUSPECT_BASE + c["idx"] <= 951057


def test_new_phones_use_reserved_prefixes_and_only_bridges_reuse_base() -> None:
    rows = MOD.build_rows(PLAN, {1: "13900000001", 2: "13900000002"})
    assert all(r["phone"].startswith("199") and len(r["phone"]) == 11
               for r in rows["case_victim"])
    # 存量 seed 的身份证是 14 位；新批次保持同长度，避免列宽不一致。
    assert all(len(r["id_card"]) == 14 and r["id_card"].startswith("3302")
               for r in rows["case_victim"])
    assert len({r["id_card"] for r in rows["case_victim"]}) == len(rows["case_victim"])
    assert all(r["phone"].startswith("198") for r in rows["case_suspect"]
               if not r["phone"].startswith("139"))
    shared = [r for r in rows["case_suspect"] if r["phone"].startswith("139")]
    assert len(shared) == 2
    assert {r["phone"] for r in shared} == {"13900000001", "13900000002"}
    assert {r["suspect_id"] for r in shared} == set(
        TRUTH["identity_isolation"]["bridge_suspect_ids"])


def test_truth_buckets_cover_every_case_exactly_once() -> None:
    kinds = [b["kind"] for b in TRUTH["buckets"]]
    assert kinds.count("behavior") == 6
    assert kinds.count("bridge") == 2
    assert kinds.count("negative") == 8
    seen = [cid for b in TRUTH["buckets"] for cid in b["case_ids"]]
    assert sorted(seen) == sorted(TRUTH["case_ids"])
    assert len(seen) == len(set(seen))


def test_truth_pairs_partition_and_are_counted() -> None:
    pos = {tuple(p) for p in TRUTH["positive_pairs"]}
    neg = {tuple(p) for p in TRUTH["hard_negative_pairs"]}
    assert len(pos) == 42
    assert len(neg) == 108
    assert pos.isdisjoint(neg)
    assert all(a < b for a, b in pos | neg)
    assert {i for pair in pos | neg for i in pair} <= set(TRUTH["case_ids"])

    group_of = {cid: g["id"] for g in PLAN["groups"] + PLAN["negatives"]
                for cid in g["case_ids"]}
    for a, b in pos:
        assert group_of[a] == group_of[b]
    for a, b in neg:
        assert CASES[a]["case_type"] == CASES[b]["case_type"]
        assert group_of[a] != group_of[b]


def test_positive_groups_share_core_and_negatives_are_distinct() -> None:
    for g in PLAN["groups"]:
        narratives = [CASES[cid]["narrative"] for cid in g["case_ids"]]
        for text in narratives:
            missing = [t for t in g["core_terms"] if t not in text]
            assert not missing, f"{g['id']} {text} 缺 {missing}"

    for n in PLAN["negatives"]:
        pos = _group_by_id(n["against"])
        pos_terms, neg_terms = set(pos["core_terms"]), set(n["core_terms"])
        assert len(pos_terms - neg_terms) >= 3
        assert len(neg_terms - pos_terms) >= 3

        pos_texts = [CASES[cid]["narrative"] for cid in pos["case_ids"]]
        neg_texts = [CASES[cid]["narrative"] for cid in n["case_ids"]]
        within = sum(_jaccard(a, b) for a, b in combinations(pos_texts, 2)) / \
            len(list(combinations(pos_texts, 2)))
        cross = sum(_jaccard(a, b) for a in pos_texts for b in neg_texts) / \
            (len(pos_texts) * len(neg_texts))
        assert within - cross >= 0.1, (pos["id"], n["id"], within, cross)


def test_type_district_time_and_amount_are_shared_within_a_type() -> None:
    for g in PLAN["groups"]:
        matched = [n for n in PLAN["negatives"] if n["against"] == g["id"]]
        if not matched:
            continue
        n = matched[0]
        pos_cases = [CASES[cid] for cid in g["case_ids"]]
        neg_cases = [CASES[cid] for cid in n["case_ids"]]
        assert {c["case_type"] for c in pos_cases + neg_cases} == {g["case_type"]}
        assert {c["district"] for c in pos_cases + neg_cases} == {pos_cases[0]["district"]}
        assert {c["happen"].hour for c in pos_cases + neg_cases} == {10}
        assert {c["happen"] for c in neg_cases} <= {c["happen"] for c in pos_cases}
        assert {c["amount"] for c in neg_cases} <= {c["amount"] for c in pos_cases}
        assert {c["amount"] for c in pos_cases} <= set(MOD.TYPE_AMOUNTS[g["case_type"]])


def test_bridge_group_has_exactly_one_base_suspect() -> None:
    bridges = [g for g in PLAN["groups"] if g["kind"] == "bridge"]
    assert len(bridges) == 2
    assert {g["base_suspect_id"] for g in bridges} == {1, 2}
    for g in bridges:
        linked = [c for c in PLAN["cases"] if c["group_id"] == g["id"]
                  and c["bridge_base_suspect_id"]]
        assert len(linked) == 1
        assert linked[0]["case_id"] == g["case_ids"][0]
        assert g["new_suspect_id"] == MOD.SUSPECT_BASE + linked[0]["idx"]


def test_truth_file_is_not_stale() -> None:
    disk = json.loads(TRUTH_PATH.read_text(encoding="utf-8"))
    assert disk == TRUTH


def test_plan_and_truth_are_deterministic() -> None:
    assert MOD.build_plan() == PLAN
    assert MOD.build_truth(MOD.build_plan()) == TRUTH

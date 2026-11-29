"""S1b 演化样本：同 actor 跨阶段换入口/APP，但不变特征要留得住。纯函数，不连库。"""
from __future__ import annotations

import importlib.util
import json
import re
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "seed_demo_evolution_cases.py"
TRUTH_PATH = ROOT / "scripts" / "demo_evolution_truth.json"
S1_SCRIPT = ROOT / "scripts" / "seed_demo_similarity_cases.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MOD = _load("seed_demo_evolution_cases", SCRIPT)
S1 = _load("seed_demo_similarity_cases_s1b_ref", S1_SCRIPT)
PLAN = MOD.build_plan()
TRUTH = MOD.build_truth(PLAN)
CASES = {c["case_id"]: c for c in PLAN["cases"]}


def _grams(text: str) -> set[str]:
    cleaned = re.sub(r"[^一-鿿A-Za-z0-9]", "", text)
    return {cleaned[i:i + 2] for i in range(len(cleaned) - 1)}


def _jaccard(a: str, b: str) -> float:
    ga, gb = _grams(a), _grams(b)
    return len(ga & gb) / len(ga | gb) if ga | gb else 0.0


def _avg(values) -> float:
    values = list(values)
    return sum(values) / len(values)


def test_case_ids_are_in_960100_band_and_unique() -> None:
    ids = PLAN["case_ids"]
    assert ids == list(range(960100, 960110))
    assert len(set(ids)) == len(ids)
    assert not (set(ids) & set(range(1, 1001)))          # 存量 1000 起
    assert not (set(ids) & set(range(900100, 900200)))   # 旧样例段
    assert not (set(ids) & set(range(950100, 950158)))   # S1 段
    for c in PLAN["cases"]:
        assert MOD.VICTIM_BASE + c["idx"] == 962000 + c["idx"]
        assert MOD.SUSPECT_BASE + c["idx"] == 961000 + c["idx"]


def test_identity_prefixes_lengths_and_no_bridge() -> None:
    rows = MOD.build_rows(PLAN)
    victims = rows["case_victim"]
    suspects = rows["case_suspect"]
    assert all(r["phone"].startswith("197") and len(r["phone"]) == 11 for r in victims)
    assert len({r["phone"] for r in victims}) == len(victims)
    # 存量 seed 的身份证是 14 位；S1 用 3302，这里用 3303。
    assert all(r["id_card"].startswith("3303") and len(r["id_card"]) == 14 for r in victims)
    assert len({r["id_card"] for r in victims}) == len(victims)
    assert all(r["phone"].startswith("196") and len(r["phone"]) == 11 for r in suspects)
    assert len({r["phone"] for r in suspects}) == len(suspects)
    # 本批刻意不做桥接：⛔ 不允许出现存量 139 号。
    assert not any(r["phone"].startswith("139") for r in suspects)


def test_actor_stages_share_invariants_but_change_surface() -> None:
    assert len(PLAN["actors"]) == 2
    for a in PLAN["actors"]:
        assert len(a["case_ids"]) == 3
        assert len(a["stages"]) == 3
        for cid in a["case_ids"]:
            text = CASES[cid]["narrative"]
            missing = [t for t in a["invariant_features"] if t not in text]
            assert not missing, f"{a['id']} {cid} 缺不变特征 {missing}"
        # 入口/APP 必须三阶段都不重样，否则「演化」没发生。
        assert len({s["channel"] for s in a["stages"]}) == 3
        assert len({s["app"] for s in a["stages"]}) == 3
        # 同 actor 跨阶段文本不能逐字一样。
        texts = [CASES[cid]["narrative"] for cid in a["case_ids"]]
        assert len(set(texts)) == 3


def test_evolution_pairs_and_expected_edges() -> None:
    pairs = {tuple(p) for p in TRUTH["evolution_pairs"]}
    edges = {tuple(p) for p in TRUTH["evolution_expected_edges"]}
    assert len(pairs) == 6          # 2 个 actor × C(3,2)
    assert len(edges) == 4          # 2 个 actor × 2 条相邻边
    assert edges <= pairs
    for a, b in pairs:
        assert a < b
        assert CASES[a]["actor_id"] is not None
        assert CASES[a]["actor_id"] == CASES[b]["actor_id"]
    for a, b in edges:
        assert CASES[a]["stage"] + 1 == CASES[b]["stage"]


def test_hard_negatives_are_same_type_but_lack_invariants() -> None:
    hard = {tuple(p) for p in TRUTH["evolution_hard_negative_pairs"]}
    assert len(hard) == 4
    assert hard.isdisjoint({tuple(p) for p in TRUTH["evolution_pairs"]})
    for a, b in hard:
        assert CASES[a]["case_type"] == CASES[b]["case_type"]
        assert CASES[a]["actor_id"] != CASES[b]["actor_id"]

    for n in PLAN["negatives"]:
        target = next(c for c in PLAN["cases"]
                      if c["actor_id"] == n["against"] and c["stage"] == n["against_stage"])
        assert n["case_type"] == target["case_type"]
        assert all(CASES[cid]["district"] == target["district"] for cid in n["case_ids"])
        assert {CASES[cid]["happen"].month for cid in n["case_ids"]} == {target["happen"].month}
        assert len(n["missing_invariants"]) >= 2
        for cid in n["case_ids"]:
            text = CASES[cid]["narrative"]
            present = [t for t in n["missing_invariants"] if t in text]
            assert len(present) <= len(n["missing_invariants"]) - 2, (n["id"], cid, present)
        # 表面词至少要出现 2 个，才算「硬」负样本；全不沾就是简单负样本。
        shared = [t for t in n["shared_surface"]
                  if any(t in CASES[cid]["narrative"] for cid in n["case_ids"])]
        assert len(shared) >= 2, (n["id"], shared)


def test_truth_buckets_cover_every_case_exactly_once() -> None:
    kinds = [b["kind"] for b in TRUTH["buckets"]]
    assert kinds.count("evolution") == 2
    assert kinds.count("negative") == 2
    seen = [cid for b in TRUTH["buckets"] for cid in b["case_ids"]]
    assert sorted(seen) == sorted(TRUTH["case_ids"])
    assert len(seen) == len(set(seen))


def test_cross_stage_text_is_less_similar_than_s1_same_stage_positive() -> None:
    """判据：跨阶段换了入口/APP ⇒ 文本相似度应低于 S1 同阶段正样本。

    如果这条不成立，说明「演化」只是同一段话换了个开头，LLM 连不连得上没有意义。
    """
    s1_plan = S1.build_plan()
    s1_cases = {c["case_id"]: c for c in s1_plan["cases"]}
    s1_positive = [g for g in s1_plan["groups"] if g["kind"] == "behavior"]
    s1_avg = _avg(
        _jaccard(s1_cases[a]["narrative"], s1_cases[b]["narrative"])
        for g in s1_positive for a, b in combinations(g["case_ids"], 2)
    )

    evo_avgs = []
    for a in PLAN["actors"]:
        evo_avgs.append(_avg(
            _jaccard(CASES[x]["narrative"], CASES[y]["narrative"])
            for x, y in combinations(a["case_ids"], 2)
        ))
    assert max(evo_avgs) < s1_avg, (s1_avg, evo_avgs)


def test_truth_file_is_not_stale() -> None:
    disk = json.loads(TRUTH_PATH.read_text(encoding="utf-8"))
    assert disk == TRUTH


def test_plan_and_truth_are_deterministic() -> None:
    assert MOD.build_plan() == PLAN
    assert MOD.build_truth(MOD.build_plan()) == TRUTH

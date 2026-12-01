"""S2 候选簇：契约 / 稳定 id / 截断 / 顺序无关 + 离线评估口径。纯函数，不连库。"""
from __future__ import annotations

import importlib.util
from datetime import datetime
from pathlib import Path

from octoever.entity_graph.cluster import cluster_id
from octoever.entity_graph.similarity_candidates import build_candidates

ROOT = Path(__file__).resolve().parents[1]
EVAL_SCRIPT = ROOT / "scripts" / "eval_case_clusters.py"
_spec = importlib.util.spec_from_file_location("eval_case_clusters", EVAL_SCRIPT)
EVAL = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(EVAL)


def _case(cid: int, *, case_type: int = 1, district: str = "西湖区",
          day: int = 1, when: datetime | None = None,
          vector=None, terms=("刷单", "垫付")) -> dict:
    return {
        "case_id": cid, "case_type": case_type, "district": district,
        "city": "杭州市", "street": "文一西路",
        "happen_time": when or datetime(2026, 3, day, 22, 0),  # noqa: DTZ001
        "amount": 28000, "amount_bucket": "1-5万",
        "method_tokens": tuple(terms),
        "text": "刷单垫付" if terms == ("刷单", "垫付") else "客服理赔",
        "text_vector": vector or [1.0, 0.0, 0.0],
    }


def _cases() -> list[dict]:
    return [
        _case(101), _case(102, day=2),
        _case(201, day=1, vector=[0.0, 1.0, 0.0], terms=("客服", "理赔")),
        _case(202, day=2, vector=[0.0, 1.0, 0.0], terms=("客服", "理赔")),
        _case(301, case_type=2),                       # 类型不同
        _case(401, district="上城区"),                  # 区县不同
        # 与 101 同特征，但时间差 184 天 ⇒ 时间硬门应当排除。
        _case(501, when=datetime(2026, 9, 1, 22, 0)),  # noqa: DTZ001
    ]


def test_two_expected_clusters_and_noise() -> None:
    out = build_candidates(_cases(), eps=0.55, min_pts=2, max_days=180)
    got = {frozenset(m["case_id"] for m in c["members"]) for c in out["clusters"]}
    assert got == {frozenset({101, 102}), frozenset({201, 202})}
    assert out["noise"] == [301, 401, 501]
    assert out["case_count"] == 7
    assert out["truncated"] == 0


def test_cluster_contract_fields() -> None:
    out = build_candidates(_cases(), eps=0.55, min_pts=2, max_days=180)
    for cluster in out["clusters"]:
        assert cluster["type"] == "feature_similar"
        assert cluster["id"].startswith("cluster:") and len(cluster["id"]) == 16
        assert cluster["id"] == cluster_id(cluster["nodes"])
        assert cluster["cases"] == cluster["nodes"]
        assert cluster["size"] == cluster["member_count"] == 2
        assert cluster["label"] == "手法相似 · 2 起案件"
        assert cluster["verdict_coverage"] == 0.0
        assert 0.0 < cluster["confidence"] <= 1.0
        assert 0.0 < cluster["min_edge"] <= cluster["confidence"]
        assert 0.0 <= cluster["cohesion"] <= 1.0
        assert {e["key"] for e in cluster["evidence"]} == {
            "time", "space", "method", "text"}
        assert all(0.0 <= e["score"] <= 1.0 for e in cluster["evidence"])
        assert len(cluster["members"]) == 2
        assert cluster["center"] in {m["case_id"] for m in cluster["members"]}


def test_default_params_come_from_similarity_spec() -> None:
    # 🔴 缺省阈值只能有**一个**真值：`SimilaritySpec`。以前这里另写了 eps=0.55，
    # 领域包改成 0.70 后两条路径就会静默不同（评测按包、运行时按函数）。
    from octoever.entity_graph.domain_pack import SimilaritySpec

    spec = SimilaritySpec()
    params = build_candidates(_cases())["params"]
    assert params["eps"] == spec.eps
    assert params["min_pts"] == spec.min_pts
    assert params["max_days"] == spec.max_days
    assert params["max_pairs_per_case"] == spec.max_pairs_per_case


def test_cluster_id_changes_when_members_change() -> None:
    out = build_candidates(_cases(), eps=0.55, min_pts=2, max_days=180)
    first = out["clusters"][0]["id"]
    nodes = list(out["clusters"][0]["nodes"]) + ["case:999"]
    assert cluster_id(nodes) != first


def test_results_are_order_independent() -> None:
    a = build_candidates(_cases(), eps=0.55, min_pts=2, max_days=180)
    b = build_candidates(list(reversed(_cases())), eps=0.55, min_pts=2, max_days=180)
    assert a["clusters"] == b["clusters"]
    assert a["noise"] == b["noise"]
    assert a["edges"] == b["edges"]


def test_max_clusters_truncates_but_keeps_noise_meaning() -> None:
    out = build_candidates(_cases(), eps=0.55, min_pts=2, max_days=180,
                           max_clusters=1)
    assert len(out["clusters"]) == 1
    assert out["truncated"] == 1
    # 被截掉的簇成员仍算「已聚类」，不能混进噪声。
    assert out["noise"] == [301, 401, 501]


def test_zero_max_clusters_means_unlimited() -> None:
    base = build_candidates(_cases(), eps=0.55, min_pts=2, max_days=180)
    out = build_candidates(_cases(), eps=0.55, min_pts=2, max_days=180,
                           max_clusters=0)
    assert len(out["clusters"]) == len(base["clusters"])
    assert out["truncated"] == 0


def test_low_eps_merges_by_time_and_space_only() -> None:
    # 阈值降到 0.3，A/B 两组的四维里有时间+空间两条腿，会被并成一个簇；
    # 这不是 bug，是「阈值越低越容易误并」的可解释演示。
    out = build_candidates(_cases(), eps=0.3, min_pts=2, max_days=180)
    biggest = out["clusters"][0]
    assert biggest["size"] >= 4


# ---------------------------------------------------------------- 评估口径


def _truth() -> dict:
    return {
        "buckets": [
            {"id": "g1", "kind": "behavior", "case_ids": [1, 2]},
            {"id": "g2", "kind": "behavior", "case_ids": [3, 4]},
            {"id": "n1", "kind": "negative", "case_ids": [5, 6]},
        ],
        "positive_pairs": [[1, 2], [3, 4]],
        "hard_negative_pairs": [[1, 3], [2, 4]],
    }


def test_pairwise_metrics_on_labeled_pairs() -> None:
    pred = [{"from": 1, "to": 2}, {"from": 1, "to": 3}]
    out = EVAL.pairwise_metrics(pred, _truth(), {1, 2, 3, 4})
    assert out["true_positive"] == 1
    assert out["false_positive"] == 1
    assert out["false_negative"] == 1
    assert out["precision"] == 0.5
    assert out["recall"] == 0.5
    assert out["f1"] == 0.5
    assert out["predicted_unlabeled"] == 0


def test_pairwise_all_counts_unlabeled_as_negative() -> None:
    truth = {
        "buckets": [{"id": "g1", "kind": "behavior", "case_ids": [1, 2]}],
        "positive_pairs": [[1, 2]],
        "hard_negative_pairs": [],
    }
    pred = [{"from": 1, "to": 2}, {"from": 1, "to": 3}]
    loose = EVAL.pairwise_metrics(pred, truth, {1, 2, 3, 4})
    assert loose["precision"] == 1.0            # 只看标注过的对 ⇒ 假绿
    assert loose["predicted_unlabeled"] == 1
    closed = EVAL.pairwise_all_metrics(pred, truth, {1, 2, 3, 4})
    assert closed["total_pairs"] == 6
    assert closed["positive_pairs"] == 1
    assert closed["negative_pairs"] == 5
    assert closed["true_positive"] == 1
    assert closed["false_positive"] == 1
    assert closed["false_negative"] == 0
    assert closed["precision"] == 0.5
    assert closed["recall"] == 1.0
    assert closed["f1"] == 2 / 3


def test_pairwise_all_ignores_pairs_outside_selection() -> None:
    truth = {"buckets": [], "positive_pairs": [[1, 2]],
             "hard_negative_pairs": []}
    pred = [{"from": 1, "to": 2}, {"from": 1, "to": 9}]
    out = EVAL.pairwise_all_metrics(pred, truth, {1, 2})
    assert out["total_pairs"] == 1
    assert out["predicted"] == 1
    assert out["precision"] == 1.0


def test_negative_only_cluster_is_not_impure() -> None:
    truth = {
        "buckets": [
            {"id": "g1", "kind": "behavior", "case_ids": [1, 2]},
            {"id": "n1", "kind": "negative", "case_ids": [5, 6]},
        ],
        "positive_pairs": [[1, 2]],
        "hard_negative_pairs": [],
    }
    pred = [
        {"id": "c1", "members": [{"case_id": 1}, {"case_id": 2}]},
        {"id": "c2", "members": [{"case_id": 5}, {"case_id": 6}]},
    ]
    out = EVAL.cluster_metrics(pred, truth, {1, 2, 5, 6})
    assert out["truth_buckets"] == 1
    assert out["truth_buckets_all"] == 2
    # 纯负簇不进 precision_exact 分母，也不扣纯度。
    assert out["precision_exact"] == 1.0
    assert out["bucket_precision_exact"] == 1.0
    assert out["purity_weighted"] == 1.0
    assert out["negative_only_clusters"] == 1
    assert out["mixed_clusters"] == 0
    assert out["unknown_clustered_members"] == 0
    assert out["noise"] == 0


def test_cluster_metrics_exact_and_complete() -> None:
    pred = [
        {"id": "c1", "members": [{"case_id": 1}, {"case_id": 2}]},
        {"id": "c2", "members": [{"case_id": 3}, {"case_id": 4}]},
    ]
    out = EVAL.cluster_metrics(pred, _truth(), {1, 2, 3, 4})
    assert out["truth_buckets"] == 2
    assert out["predicted_clusters"] == 2
    assert out["precision_exact"] == 1.0
    assert out["bucket_precision_exact"] == 1.0
    assert out["recall_complete"] == 1.0
    assert out["purity_weighted"] == 1.0
    assert out["coverage"] == 1.0
    assert out["negative_only_clusters"] == 0
    assert out["mixed_clusters"] == 0
    assert out["noise"] == 0


def test_cluster_metrics_penalizes_mixed_cluster() -> None:
    pred = [{"id": "c1", "members": [{"case_id": 1}, {"case_id": 2},
                                     {"case_id": 5}]}]
    out = EVAL.cluster_metrics(pred, _truth(), {1, 2, 5})
    assert out["precision_exact"] == 0.0
    assert out["purity_weighted"] == 2 / 3
    assert out["recall_complete"] == 1.0       # 1/2 这一组确实被同一个簇装下了
    assert out["unknown_clustered_members"] == 1
    assert out["mixed_clusters"] == 1
    assert out["negative_only_clusters"] == 0


def test_metrics_return_none_on_empty_denominator() -> None:
    empty_truth = {"buckets": [], "positive_pairs": [], "hard_negative_pairs": []}
    pair = EVAL.pairwise_metrics([], empty_truth, set())
    assert pair["precision"] is None
    assert pair["recall"] is None
    closed = EVAL.pairwise_all_metrics([], empty_truth, set())
    assert closed["total_pairs"] == 0
    assert closed["precision"] is None
    assert closed["recall"] is None
    cluster = EVAL.cluster_metrics([], empty_truth, set())
    assert cluster["precision_exact"] is None
    assert cluster["recall_complete"] is None
    assert cluster["purity_weighted"] is None


def test_profile_truth_loader_builds_positive_and_hard_pairs() -> None:
    """B1b 画像真值 → 与 S1 同形的评估真值；身份组只当负样本。"""
    truth = EVAL.load_profile_truth(ROOT / "scripts" / "demo_case_profile_truth.json")
    assert len(truth["case_ids"]) == 44
    assert len(truth["positive_pairs"]) == 84      # 3 组 × C(8,2)
    assert len(truth["hard_negative_pairs"]) == 28  # 8 条硬负例 × C(8,2)
    assert {b["kind"] for b in truth["buckets"]} == {"behavior", "negative"}
    # 🔴 同证件号（身份组）不是相似度正样本：正样本只来自三个画像组。
    positive_ids = {cid for pair in truth["positive_pairs"] for cid in pair}
    assert len(positive_ids) == 24


def test_actor_truth_loader_and_pair_probe() -> None:
    """团伙结构真值 + 组内/组外分布装置（`--dataset actor`）。"""
    truth = EVAL.load_actor_truth(ROOT / "scripts" / "demo_case_profile_truth.json")
    assert len(truth["case_ids"]) == 12
    assert [g["id"] for g in truth["groups"]] == [
        "crew_full", "crew_small", "crew_driver"]
    assert truth["groups"][0]["roles"] == (1, 2, 3, 4)
    assert truth["groups"][0]["role_labels"] == ("组织者", "引流", "客服", "卡农")

    def case(cid, *, roles, count, day, district, amount, text):
        return {"case_id": cid, "case_type": 4, "method_tokens": (),
                "text": text, "happen_time": datetime(2026, 5, day, 10),
                "amount": amount, "district": district, "city": "杭州市",
                "victim_age": 30, "victim_gender": 1, "victim_count": 1,
                "suspect_count": count, "suspect_roles": roles}

    groups = [
        {"id": "g1", "label": "g1", "case_ids": [1, 2],
         "roles": (1, 2, 3, 4), "role_labels": (), "suspect_count": 4},
        {"id": "g2", "label": "g2", "case_ids": [3, 4],
         "roles": (5, 6), "role_labels": (), "suspect_count": 2},
    ]
    cases = [
        case(1, roles=("1", "2", "3", "4"), count=4, day=1,
             district="西湖区", amount=10_000, text="刷单"),
        case(2, roles=("1", "2", "3", "4"), count=5, day=2,
             district="西湖区", amount=12_000, text="刷单"),
        case(3, roles=("5", "6"), count=2, day=20,
             district="上城区", amount=200_000, text="贷款"),
        case(4, roles=("5", "6"), count=3, day=21,
             district="上城区", amount=220_000, text="贷款"),
    ]
    params = {
        "dimensions": ("time", "space", "method", "text", "amount",
                       "target", "actor"),
        "weights": {"time": 0.18, "space": 0.108, "method": 0.18, "text": 0.252,
                    "amount": 0.08, "target": 0.12, "actor": 0.08},
        "eps": 0.70,
    }
    probe = EVAL.actor_pair_probe(cases, groups, params)
    assert probe["within"]["pairs"] == 2
    assert probe["within"]["actor_mean"] == 1.0       # 角色集合 + 人数档相同
    assert probe["cross"]["pairs"] == 4
    # 角色不相交且人数档不同 ⇒ actor = 0（不是缺数据，是真不同）
    assert probe["cross_role_disjoint"]["pairs"] == 4
    assert probe["cross_role_disjoint"]["actor_mean"] == 0.0
    assert probe["cross_role_disjoint"]["actor_absent"] == 0


def test_evolution_truth_shape_is_supported() -> None:
    truth = {
        "buckets": [{"id": "e1", "kind": "evolution", "case_ids": [7, 8]}],
        "evolution_pairs": [[7, 8]],
        "evolution_hard_negative_pairs": [[7, 9]],
    }
    labels = EVAL.truth_labels(truth)
    assert labels["evolution"] is True
    assert labels["positive_pairs"] == {(7, 8)}
    assert labels["hard_negative_pairs"] == {(7, 9)}
    pair = EVAL.pairwise_metrics([{"from": 7, "to": 8}], truth, {7, 8, 9})
    assert pair["precision"] == 1.0
    assert pair["recall"] == 1.0

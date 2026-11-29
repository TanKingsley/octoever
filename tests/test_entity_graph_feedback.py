"""S6a 离线回测：决策→标注对、打分、阈值指标、网格搜索（纯函数）。"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import eval_case_clusters as E

from octoever.entity_graph import feedback as F
from octoever.entity_graph.similarity import normalize_weights


def _case(cid: int, *, district="西湖区", case_type=1, text="刷单 返利 垫付",
          happen=datetime(2026, 5, 1, 10, 0), **extra):  # noqa: DTZ001
    case = {
        "case_id": cid, "case_type": case_type, "district": district,
        "city": "杭州市", "happen_time": happen, "text": text,
        "method_tokens": text.split(),
    }
    case.update(extra)
    return case


# ---- 决策 → 标注对 ----


def test_labels_from_decisions_pairs_within_clusters():
    labels = F.labels_from_decisions([
        {"decision": "confirmed", "members": [1, 2, 3]},
        {"decision": "excluded", "members": [4, 5]},
    ])
    assert labels["positive_pairs"] == {(1, 2), (1, 3), (2, 3)}
    assert labels["negative_pairs"] == {(4, 5)}
    assert labels["case_ids"] == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("decisions,fragment", [
    ([{"decision": "pending", "members": [1, 2]}], "decision"),
    ([{"decision": "confirmed", "members": [1]}], "不足 2"),
    ([{"decision": "confirmed", "members": [1, 1]}], "重复"),
    ([{"decision": "confirmed", "members": [1, 2]},
      {"decision": "excluded", "members": [1, 2]}], "既确认又排除"),
])
def test_labels_from_decisions_rejects_bad_input(decisions, fragment):
    with pytest.raises(ValueError, match=fragment):
        F.labels_from_decisions(decisions)


# ---- 打分 / 指标 ----


def test_score_labeled_marks_hard_gate_as_none():
    cases = [_case(1), _case(2), _case(3, case_type=2)]
    scores = F.score_labeled(cases, [1, 2, 3])
    assert scores[(1, 2)] is not None
    assert scores[(1, 3)] is None  # 类型不同 ⇒ 没资格比
    assert scores[(2, 3)] is None


def test_score_labeled_requires_all_cases():
    with pytest.raises(ValueError, match="缺 1 起"):
        F.score_labeled([_case(1)], [1, 2])


def test_metrics_at_eps_counts_confusion():
    scores = {(1, 2): 0.9, (1, 3): 0.8, (2, 3): 0.4, (4, 5): 0.75}
    labels = {"positive_pairs": {(1, 2), (1, 3)},
              "negative_pairs": {(2, 3), (4, 5)}}
    m = F.metrics_at_eps(scores, labels, 0.7)
    assert (m["true_positive"], m["false_positive"], m["false_negative"]) == (2, 1, 0)
    assert m["precision"] == pytest.approx(2 / 3)
    assert m["recall"] == pytest.approx(1.0)
    assert m["predicted"] == 3


def test_metrics_denominators_none_not_zero():
    m = F.metrics_at_eps({}, {"positive_pairs": set(), "negative_pairs": set()}, 0.7)
    assert m["precision"] is None and m["recall"] is None and m["f1"] is None


def test_metrics_match_eval_case_clusters_formula():
    """S6 与离线评测必须同一套 P/R 口径；公式漂移由这条钉住。"""
    cases = [_case(1), _case(2), _case(3), _case(4)]
    labels = {"positive_pairs": {(1, 2), (1, 3), (2, 3)},
              "negative_pairs": {(4, 1), (4, 2)}}
    scores = F.score_labeled(cases, [1, 2, 3, 4])
    mine = F.metrics_at_eps(scores, labels, 0.5)

    predicted = [{"from": a, "to": b} for (a, b), score in scores.items()
                 if score is not None and score >= 0.5]
    truth_like = {"positive_pairs": [list(p) for p in labels["positive_pairs"]],
                  "hard_negative_pairs": [list(p) for p in labels["negative_pairs"]]}
    theirs = E.pairwise_metrics(predicted, truth_like, {1, 2, 3, 4})
    for key in ("true_positive", "false_positive", "false_negative",
                "precision", "recall", "f1"):
        assert mine[key] == pytest.approx(theirs[key])


# ---- 网格 ----


def test_default_weight_grid_starts_at_baseline_and_normalizes():
    grid = F.default_weight_grid()
    assert grid[0] == normalize_weights(None)
    for weights in grid:
        assert sum(weights.values()) == pytest.approx(1.0)


def test_grid_search_never_applies_and_reports_baseline():
    cases = [_case(1), _case(2), _case(3), _case(4, district="上城区")]
    labels = F.labels_from_decisions([
        {"decision": "confirmed", "members": [1, 2, 3]},
        {"decision": "excluded", "members": [1, 4]},
    ])
    report = F.grid_search(cases, labels, eps_grid=[0.5, 0.7])
    assert report["applied"] is False
    # 基线已满分 ⇒ 平局不能判成「有收益」（候选要 F1 严格更好）。
    assert report["verdict"] in {"no_gain", "baseline_is_best"}
    assert report["baseline"]["params"]["eps"] == pytest.approx(0.7)
    assert report["rows"]


def test_zero_skill_is_no_gain_not_insufficient():
    """P/R 同时为 0 ⇒ F1 是 None，但标注存在 ⇒ 必须说「没收益」，⛔ 说「标签不够」。"""
    cases = [_case(1), _case(2, district="上城区"),
             _case(3, district="上城区"), _case(4, district="上城区")]
    labels = F.labels_from_decisions([
        {"decision": "confirmed", "members": [1, 2]},   # 硬门挡掉 ⇒ TP=0
        {"decision": "excluded", "members": [3, 4]},    # 被并 ⇒ FP=1
    ])
    report = F.grid_search(cases, labels,
                           weight_grid=[F.default_weight_grid()[1]], eps_grid=[0.7])
    assert report["baseline"]["f1"] is None
    assert report["verdict"] == "no_gain"


def test_grid_search_insufficient_labels_when_one_side_empty():
    labels = F.labels_from_decisions([{"decision": "confirmed", "members": [1, 2]}])
    report = F.grid_search([_case(1), _case(2)], labels, eps_grid=[0.7])
    assert report["verdict"] == "insufficient_labels"


def test_grid_search_rejects_out_of_range_eps():
    labels = F.labels_from_decisions([
        {"decision": "confirmed", "members": [1, 2]},
        {"decision": "excluded", "members": [3, 4]},
    ])
    with pytest.raises(ValueError, match="eps"):
        F.grid_search([_case(1), _case(2), _case(3), _case(4)], labels,
                      eps_grid=[1.5])

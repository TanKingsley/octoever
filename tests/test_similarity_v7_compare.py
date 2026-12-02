"""v6/v7 对照装置：冷启动阶段先钉「不劣化」，⛔ 冒充已标定。

真值对是小规模合成夹具，只验证装置与映射口径；真实 500+ 复核案对接进来后
直接用同一个 `compare_v6_v7()` 出报表。
"""
from __future__ import annotations

from datetime import datetime

import pytest

from octoever.entity_graph.domain_pack import SimilaritySpec
from octoever.entity_graph.similarity_compare import (
    compare_v6_v7,
    pair_metrics,
    v6_to_v7_weights,
)


def _case(cid: int, *, district: str = "西湖区",
          tokens: tuple[str, ...] = ("刷单", "垫付"),
          action: tuple[str, ...] = ("download_app", "transfer"),
          text: str = "刷单垫付", vector: list[float] | None = None,
          day: int = 1) -> dict:
    return {
        "case_id": cid, "case_type": 1, "district": district,
        "city": "杭州市", "street": "文一西路",
        "happen_time": datetime(2026, 3, day, 22, 0),  # noqa: DTZ001
        "amount": 28000, "method_tokens": tokens, "action_codes": action,
        "text": text, "text_vector": vector or [1.0, 0.0, 0.0],
    }


def _fixture() -> tuple[list[dict], list[tuple[int, int]], list[tuple[int, int]]]:
    cases = [
        _case(1), _case(2, day=2),
        _case(3), _case(4, day=2),
        _case(5, district="上城区", tokens=("贷款",),
              action=("apply_loan",), text="贷款解冻费", vector=[0.0, 1.0, 0.0]),
    ]
    return cases, [(1, 2), (3, 4)], [(1, 5), (2, 5)]


def test_v6_to_v7_weights_folds_slots_and_drops_text() -> None:
    spec = SimilaritySpec(
        dimensions=("time", "space", "method", "text"),
        weights={"time": 0.2, "space": 0.2, "method": 0.3, "text": 0.3})
    mapping = v6_to_v7_weights(spec)
    assert mapping["dimensions"] == ("method", "spacetime")
    assert mapping["weights"]["method"] == pytest.approx(0.3 / 0.7)
    assert mapping["weights"]["spacetime"] == pytest.approx(0.4 / 0.7)
    assert mapping["dropped"] == {"text": 0.3}


def test_v7_spec_converts_scenarios_and_reports_dropped() -> None:
    from octoever.entity_graph.domain_pack import ScenarioSpec
    from octoever.entity_graph.similarity_compare import v7_spec

    spec = SimilaritySpec(
        version="v6", dimensions=("time", "space", "method", "text"),
        weights={"time": 0.2, "space": 0.2, "method": 0.3, "text": 0.3},
        scenarios=(
            ScenarioSpec(id="copycat", label="同家族", action_weight=0.2),
            ScenarioSpec(id="weighted", label="权重",
                         weights={"time": 0.5, "space": 0.5}),
        ))
    out, info = v7_spec(spec)
    assert out.version == "v6-v7.2"
    assert out.dimensions == ("method", "spacetime")
    assert "text" not in out.weights and out.enforce_min_coverage is True
    by_id = {s.id: s for s in out.scenarios}
    assert by_id["copycat"].action_weight is None
    assert by_id["weighted"].weights == {"spacetime": 1.0}
    assert info["dropped"]["text"] == 0.3
    assert info["dropped"]["scenario:copycat:action_weight"] == 0.2
    # 已经是 v7 ⇒ 原样返回，⛔ 再折一次把槽位当旧维丢掉。
    same, info2 = v7_spec(out)
    assert same is out and info2["already"] is True


def test_unknown_profile_falls_back_to_v6_and_v7_converts() -> None:
    from octoever.entity_graph.similarity_run import _apply_similarity_profile

    spec = SimilaritySpec(version="v6")
    same, info = _apply_similarity_profile(spec, "bogus")
    assert same is spec and info == {"profile": "v6"}
    v7, info7 = _apply_similarity_profile(spec, "v7")
    assert info7["profile"] == "v7" and v7.version == "v6-v7.2"


def test_compare_v6_v7_does_not_degrade_on_curated_pairs() -> None:
    cases, positive, negative = _fixture()
    spec = SimilaritySpec(
        dimensions=("time", "space", "method", "text"),
        weights={"time": 0.2, "space": 0.2, "method": 0.3, "text": 0.3},
        eps_bigram=0.70)
    out = compare_v6_v7(cases, positive, negative, spec)
    assert out["v6"]["positive_hit"] == 2 and out["v6"]["false_positive"] == 0
    assert out["v7"]["positive_hit"] >= out["v6"]["positive_hit"]
    assert out["v7"]["false_positive"] <= out["v6"]["false_positive"]
    assert out["delta"]["positive_hit"] >= 0
    assert out["v7_dropped_weights"] == {"text": 0.3}


def test_pair_metrics_uses_none_for_undefined_recall() -> None:
    cases, _positive, negative = _fixture()
    out = pair_metrics(cases, [], negative,
                       weights={"time": 0.5, "space": 0.5},
                       dimensions=("time", "space"), eps=0.7)
    assert out["positive_total"] == 0 and out["recall"] is None
    # 完全不存在的案件号：该对子不计入分母（⛔ 当成漏并）。
    out2 = pair_metrics(cases, [(1, 999)], [],
                        weights={"time": 0.5, "space": 0.5},
                        dimensions=("time", "space"), eps=0.7)
    assert out2["positive_total"] == 0 and out2["missed"] == []

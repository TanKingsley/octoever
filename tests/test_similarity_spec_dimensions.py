"""B0.5：相似度维度由 **spec 声明**，`v1` 四维逐字节不变。

🔴 为什么值得测：以前维度写死在 `similarity.DIMENSIONS` 常量里，加一维要同时动
权重校验、聚簇、载荷、前端四块条与三个包 —— 任何一处漏改都是**静默按旧口径算**。
改成 spec 声明后，「哪些维参与打分」只有一个真值：`SimilaritySpec.dimensions`。
这条用例钉的就是这个真值，以及「声明了但没实现打分函数 ⇒ 当场报错」。
"""
from __future__ import annotations

from datetime import datetime

import pytest

from octoever.entity_graph.domain_pack import SimilaritySpec
from octoever.entity_graph.similarity import (
    DIMENSIONS,
    dimensions_of,
    normalize_weights,
    pair_score,
)
from octoever.entity_graph.similarity_candidates import build_candidates


def _case(cid: int, *, day: int = 1, case_type: int = 1,
          district: str = "西湖区") -> dict:
    return {
        "case_id": cid, "case_type": case_type, "district": district,
        "city": "杭州市", "street": "文一西路",
        "happen_time": datetime(2026, 3, day, 22, 0),  # noqa: DTZ001
        "amount": 28000, "amount_bucket": "1-5万",
        "method_tokens": ("刷单", "垫付"),
        "text": "刷单垫付", "text_vector": [1.0, 0.0, 0.0],
    }


def _cases() -> list[dict]:
    # 两对正样本 + 一个类型不同（硬门排除）。
    return [_case(101), _case(102, day=2), _case(201, day=1, case_type=2)]


def test_v1_spec_declares_exactly_the_legacy_four_dimensions() -> None:
    spec = SimilaritySpec()
    assert spec.version == "v1"
    assert spec.dimensions == DIMENSIONS
    assert set(spec.weights) == set(spec.dimensions)
    assert dimensions_of(spec) == DIMENSIONS


def test_weights_are_validated_against_the_spec_not_a_constant() -> None:
    # 两维 spec：两键合法。
    assert normalize_weights({"time": 1.0, "space": 1.0},
                             dimensions=("time", "space")) == {
        "time": 0.5, "space": 0.5}
    # 同一个权重表放进四维 spec ⇒ 缺键立刻报错（⛔ 静默补默认）。
    with pytest.raises(ValueError, match="缺"):
        normalize_weights({"time": 1.0, "space": 1.0})
    # 多出来的键同样报错。
    with pytest.raises(ValueError, match="多"):
        normalize_weights({"time": 1.0, "space": 1.0, "x": 1.0},
                          dimensions=("time", "space"))


def test_dimension_without_a_scorer_is_rejected_at_validation() -> None:
    """声明了 `profile` 但还没写打分函数 ⇒ 当场 ValueError。

    ⛔ 让它在 `pair_score` 里变成 0 分：那一维会永远拖低所有相似度且不报错。
    （`amount` 在 B1a 已有打分函数，这里用计划中的画像维当反例。）
    """
    spec = SimilaritySpec(dimensions=("time", "profile"),
                          weights={"time": 0.5, "profile": 0.5})
    with pytest.raises(ValueError, match="未知的相似度维度"):
        normalize_weights(spec.weights, dimensions=spec.dimensions)
    with pytest.raises(ValueError, match="未知的相似度维度"):
        dimensions_of(spec)


def test_pair_score_only_computes_declared_dimensions() -> None:
    a, b = _case(101), _case(102, day=2)
    out = pair_score(a, b, weights={"time": 0.5, "space": 0.5},
                     dimensions=("time", "space"))
    assert set(out["dims"]) == {"time", "space"}
    assert set(out["contribution"]) == {"time", "space"}
    assert out["score"] == pytest.approx(
        0.5 * out["dims"]["time"] + 0.5 * out["dims"]["space"])
    # 缺省仍是四维（v1 逐字节不变）。
    assert set(pair_score(a, b)["dims"]) == set(DIMENSIONS)


def test_build_candidates_carries_dimensions_into_payload_and_evidence() -> None:
    out = build_candidates(_cases(), weights={"time": 0.5, "space": 0.5},
                           dimensions=("time", "space"),
                           eps=0.55, min_pts=2, max_days=180)
    assert out["params"]["dimensions"] == ["time", "space"]
    assert [(c["case_type"], c["size"]) for c in out["clusters"]] == [(1, 2)]
    ev = out["clusters"][0]["evidence"]
    assert [e["key"] for e in ev] == ["time", "space"]
    assert all(e["label"] for e in ev)      # 未知维度的 label 回落成维度名
    assert out["noise"] == [201]


def test_v1_payload_dimension_list_is_unchanged() -> None:
    out = build_candidates(_cases(), eps=0.55, min_pts=2, max_days=180)
    assert out["params"]["dimensions"] == list(DIMENSIONS)


MUTATIONS = [
    ("X1 聚簇忽略 spec 声明的维度（永远按四维算）",
     "src/octoever/entity_graph/similarity_candidates.py",
     "    dims = dimensions_of(dimensions) if dimensions else DIMENSIONS",
     "    dims = DIMENSIONS",
     ("tests/test_similarity_spec_dimensions.py::"
      "test_build_candidates_carries_dimensions_into_payload_and_evidence")),

    ("X2 已声明但没实现打分函数的维度被静默放过",
     "src/octoever/entity_graph/similarity.py",
     "    unknown = [d for d in dims if d not in _DIM_SCORERS]\n"
     "    if unknown:\n"
     '        raise ValueError(f"未知的相似度维度：{unknown}（已实现：{tuple(_DIM_SCORERS)}）")',
     "    unknown = []",
     ("tests/test_similarity_spec_dimensions.py::"
      "test_dimension_without_a_scorer_is_rejected_at_validation")),
]

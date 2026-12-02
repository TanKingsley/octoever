"""v6/v7 口径对照（冷启动装置，**不替代真实标定**）。

## 用途

同一批案件、同一组人工真值对，分别按 v6 维度集合与 v7 五槽位打分，输出
漏并 / 误并计数与 P/R。它是「改口径前后不许劣化」的**门禁**，也是以后接
真实 500+ 复核案对时的固定报表入口。

## 三条纪律

1. **只比打分口径**：不跑硬门、不聚簇；真值对由调用方给。做聚簇对比另接
   `build_candidates`，⛔ 把两件事混成一个数。
2. **text 权重只报告、⛔ 偷偷补到别的槽**：v7 暂不把整段文本当维。若 v6 的
   `text` 权重被丢弃，如实写进 `dropped`，让对照者知道召回差异从哪来。
3. **分母为 0 ⇒ `None`**：没有正样本时召回是「未定义」，⛔ 写 0 冒充「全漏」。
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Iterable

from .domain_pack import ScenarioSpec, SimilaritySpec
from .similarity import (
    V7_DIMENSIONS,
    normalize_weights,
    pair_score,
)

__all__ = ["compare_v6_v7", "pair_metrics", "v6_to_v7_weights", "v7_spec"]

#: v6 维 → v7 槽位。`text` 不在映射里：它是特征来源，⛔ 不是输出轴。
_V6_TO_V7: dict[str, str] = {
    "method": "method",
    "action": "method",
    "time": "spacetime",
    "space": "spacetime",
    "target": "target",
    "actor": "actor",
    "amount": "property",
}


def v6_weights_to_v7(weights: dict[str, float]) -> dict[str, Any]:
    """任意 v6 权重表 → 五槽位权重（同槽相加），丢弃 `text` 并如实报告。"""
    raw = {dim: 0.0 for dim in V7_DIMENSIONS}
    dropped: dict[str, float] = {}
    for dim, weight in weights.items():
        slot = _V6_TO_V7.get(str(dim))
        if slot is None:
            dropped[str(dim)] = float(weight)
            continue
        raw[slot] += float(weight)
    dims = tuple(dim for dim in V7_DIMENSIONS if raw[dim] > 0)
    if not dims:
        raise ValueError("v6 权重里没有任何可映射到 v7 槽位的维")
    # 🔴 只把**实际启用**的槽位传进归一：多带零权重键会被判为「多」。
    return {"dimensions": dims,
            "weights": normalize_weights(
                {dim: raw[dim] for dim in dims}, dimensions=dims),
            "dropped": dropped}


def v6_to_v7_weights(spec: SimilaritySpec) -> dict[str, Any]:
    """把 v6 spec 的整组权重折进五槽位（同槽相加），丢弃 `text` 并如实报告。"""
    return v6_weights_to_v7(spec.weights)


def v7_spec(spec: SimilaritySpec) -> tuple[SimilaritySpec, dict[str, Any]]:
    """v6 spec → 可运行的 v7 五槽位 spec（**实验档，默认不启用**）。

    - `version` 加 `-v7.2` 后缀 ⇒ 快照不会把两套口径当同一件事
      （v7.1 人员槽改个体特征；v7.2 手法槽改短语/隐性/动作权重 +
      S4 兜底与凝聚闸门，旧 v7 结果不可混算）；
    - 场景包整组权重同步折槽；`action_weight` 在 v7 没有独立 action 维，
      丢弃并写进报告（⛔ 偷偷当无事发生）；
    - 已经是 v7 口径 ⇒ 原样返回。
    """
    if "spacetime" in spec.dimensions or "property" in spec.dimensions:
        return spec, {"profile": "v7", "already": True, "dropped": {}}
    mapping = v6_to_v7_weights(spec)
    dropped: dict[str, Any] = dict(mapping["dropped"])
    scenarios: list[ScenarioSpec] = []
    for scenario in spec.scenarios:
        weights = scenario.weights
        if weights:
            converted = v6_weights_to_v7(weights)
            dropped[f"scenario:{scenario.id}"] = converted["dropped"]
            weights = converted["weights"]
        if scenario.action_weight is not None:
            dropped[f"scenario:{scenario.id}:action_weight"] = scenario.action_weight
        scenarios.append(replace(scenario, weights=weights, action_weight=None))
    out = replace(spec,
                  version=f"{spec.version}-v7.2",
                  dimensions=mapping["dimensions"],
                  weights=mapping["weights"],
                  scenarios=tuple(scenarios),
                  enforce_min_coverage=True)
    return out, {"profile": "v7", "already": False, "dropped": dropped,
                 "dimensions": list(mapping["dimensions"])}


def _pairs(pairs: Iterable[Iterable[Any]]) -> list[tuple[Any, Any]]:
    out: list[tuple[Any, Any]] = []
    for pair in pairs or ():
        items = tuple(pair)
        if len(items) == 2 and items[0] != items[1]:
            out.append((items[0], items[1]))
    return out


def pair_metrics(cases: list[dict], positive_pairs: Iterable[Iterable[Any]],
                 negative_pairs: Iterable[Iterable[Any]], *,
                 weights: dict[str, float], dimensions: tuple[str, ...],
                 eps: float, enforce_min_coverage: bool = False) -> dict:
    """按给定口径给真值对打分；`score >= eps` 且可比 ⇒ 判为同一串并案。"""
    by_id = {case.get("case_id"): case for case in cases}

    def hit(lo: Any, hi: Any) -> bool | None:
        a, b = by_id.get(lo), by_id.get(hi)
        if a is None or b is None:
            return None
        out = pair_score(a, b, weights=weights, dimensions=dimensions,
                         enforce_min_coverage=enforce_min_coverage)
        return bool(out["comparable"] and out["score"] >= eps)

    def collect(pairs: list[tuple[Any, Any]]) -> list[tuple[tuple[Any, Any], bool]]:
        out = []
        for pair in pairs:
            result = hit(*pair)
            if result is not None:
                out.append((pair, result))
        return out

    known_positive = collect(_pairs(positive_pairs))
    known_negative = collect(_pairs(negative_pairs))
    pos_hit = [pair for pair, called in known_positive if called]
    neg_hit = [pair for pair, called in known_negative if called]
    tp, fn = len(pos_hit), len(known_positive) - len(pos_hit)
    fp = len(neg_hit)
    precision = (tp / (tp + fp)) if (tp + fp) else None
    recall = (tp / (tp + fn)) if (tp + fn) else None
    return {
        "dimensions": list(dimensions),
        "eps": float(eps),
        "positive_total": len(known_positive),
        "positive_hit": tp,
        "missed": [list(pair) for pair, called in known_positive if not called],
        "negative_total": len(known_negative),
        "false_positive": fp,
        "false_pairs": [list(pair) for pair in neg_hit],
        "precision": precision,
        "recall": recall,
    }


def compare_v6_v7(cases: list[dict],
                  positive_pairs: Iterable[Iterable[Any]],
                  negative_pairs: Iterable[Iterable[Any]],
                  spec: SimilaritySpec, *, eps: float | None = None,
                  enforce_min_coverage: bool = True) -> dict:
    """同一批真值对分别按 v6 spec 与 v7 五槽位打分。

    v7 阈值默认沿用 `spec.eps_for("bigram")`；调用方显式给 `eps` 时两边同值，
    避免「换口径同时换阈值」把差异混在一起。
    """
    v6_dims = tuple(spec.dimensions)
    v6_weights = normalize_weights(spec.weights, dimensions=v6_dims)
    mapping = v6_to_v7_weights(spec)
    threshold = float(eps if eps is not None else spec.eps_for("bigram"))
    v6 = pair_metrics(cases, positive_pairs, negative_pairs,
                      weights=v6_weights, dimensions=v6_dims,
                      eps=threshold)
    v7 = pair_metrics(cases, positive_pairs, negative_pairs,
                      weights=mapping["weights"],
                      dimensions=mapping["dimensions"], eps=threshold,
                      enforce_min_coverage=enforce_min_coverage)
    return {
        "eps": threshold,
        "v6": v6,
        "v7": v7,
        "v7_dropped_weights": mapping["dropped"],
        "delta": {
            "positive_hit": v7["positive_hit"] - v6["positive_hit"],
            "false_positive": v7["false_positive"] - v6["false_positive"],
        },
    }

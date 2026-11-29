"""串并案 S6a：用人工确认/排除过的簇做**离线**权重与阈值回测（纯函数）。

## 数据口径

- 正样本对 = 每个 `confirmed` 簇内**所有**成员对；
- 负样本对 = 每个 `excluded` 簇内**所有**成员对（用户否掉了这次合并）；
- 同一对既正又负 / 簇成员重复 / 成员不足 2 ⇒ `ValueError`
  （真值冲突必须当场炸，⛔ 静默择一）。
- 回测只看**决策覆盖到的案件**；缺少任何一起案件的特征 ⇒ `ValueError`
  （⛔ 静默缩小分母）。

## 不做的事

- ⛔ 不改 `Tenant.config` / `DomainPack`，⛔ 在线学习：结果只打印/落 JSON，
  上线必须人审后改代码或租户配置；
- ⛔ 不调 LLM：规则草稿是 S6b，本模块不碰模型；
- ⛔ 不用聚类指标冒充调参收益：这里只回答「在历史决策对上，这组权重/阈值
  是否更好」。演示数据基线已满分 ⇒ 只能验证装置，不能证明调参有收益。
"""

from __future__ import annotations

from itertools import combinations, product
from typing import Any

from .domain_pack import SimilaritySpec
from .similarity import eligible, normalize_weights, pair_score

__all__ = [
    "DECISION_KINDS",
    "default_eps_grid",
    "default_weight_grid",
    "evaluate_params",
    "grid_search",
    "labels_from_decisions",
    "metrics_at_eps",
    "score_labeled",
]

DECISION_KINDS = ("confirmed", "excluded")
_SPEC = SimilaritySpec()

#: 一维微调幅度：默认只在基线附近做「单维 ±0.05」，避免在 58 起演示数据上
#: 搜出一个漂亮但不可外推的组合。
_SHIFT = 0.05
#: `full_grid=True` 时每维候选（归一化后求和为 1）。
_FULL_STEPS = (0.15, 0.25, 0.35)


def _sort_key(value: Any):
    return (type(value).__name__, value)


def _pair(a: Any, b: Any) -> tuple:
    return tuple(sorted((a, b), key=_sort_key))


def labels_from_decisions(decisions: list[dict]) -> dict:
    """簇级决策 → 标注对。返回 `positive_pairs / negative_pairs / case_ids`。"""
    positives: set[tuple] = set()
    negatives: set[tuple] = set()
    ids: set[Any] = set()
    for index, item in enumerate(decisions or []):
        if not isinstance(item, dict):
            raise TypeError(f"第 {index} 条决策不是对象")
        kind = str(item.get("decision") or "")
        if kind not in DECISION_KINDS:
            raise ValueError(
                f"第 {index} 条决策的 decision 只能是 {DECISION_KINDS}，收到 {kind!r}")
        members = list(item.get("members") or [])
        if len(members) < 2:
            raise ValueError(f"第 {index} 条决策的簇成员不足 2 个：{members}")
        if len({str(m) for m in members}) != len(members):
            raise ValueError(f"第 {index} 条决策的簇成员重复：{members}")
        ids.update(members)
        target = positives if kind == "confirmed" else negatives
        target.update(_pair(a, b) for a, b in combinations(members, 2))
    overlap = positives & negatives
    if overlap:
        head = sorted(overlap, key=lambda p: (_sort_key(p[0]), _sort_key(p[1])))[:3]
        raise ValueError(f"同一对被既确认又排除：{head}")
    return {
        "positive_pairs": positives,
        "negative_pairs": negatives,
        "case_ids": sorted(ids, key=_sort_key),
    }


def _case_index(cases: list[dict]) -> dict:
    by_id = {}
    for case in cases:
        cid = case.get("case_id")
        if cid is None:
            raise ValueError("每起案件都需要 case_id")
        if cid in by_id:
            raise ValueError(f"重复 case_id：{cid}")
        by_id[cid] = case
    return by_id


def score_labeled(cases: list[dict], case_ids: list[Any], *,
                  weights: dict[str, float] | None = None,
                  max_days: int = _SPEC.max_days,
                  max_space_km: float | None = _SPEC.max_space_km) -> dict:
    """决策覆盖案件两两打分；硬门不过 ⇒ `None`（不是 0，⛔ 混淆「没资格比」）。"""
    by_id = _case_index(cases)
    missing = [cid for cid in case_ids if cid not in by_id]
    if missing:
        raise ValueError(f"缺 {len(missing)} 起案件特征：{missing[:5]}")
    w = normalize_weights(weights or _SPEC.weights)
    ordered = sorted(set(case_ids), key=_sort_key)
    scores: dict[tuple, float | None] = {}
    for a, b in combinations(ordered, 2):
        ca, cb = by_id[a], by_id[b]
        if not eligible(ca, cb, max_days=max_days, max_space_km=max_space_km):
            scores[(a, b)] = None
            continue
        scores[(a, b)] = pair_score(ca, cb, weights=w)["score"]
    return scores


def metrics_at_eps(scores: dict, labels: dict, eps: float) -> dict:
    """给定分数表与阈值，算标注对上的 P/R/F1（分母 0 ⇒ `None`，⛔ 报 0）。"""
    # 标注对可能来自外部导出（顺序不保证）⇒ 统一成 `_pair` 的排序键。
    positive = {_pair(*p) for p in labels["positive_pairs"]}
    negative = {_pair(*p) for p in labels["negative_pairs"]}
    predicted = {pair for pair, score in scores.items()
                 if score is not None and score >= eps}
    tp = len(predicted & positive)
    fp = len(predicted & negative)
    fn = len(positive - predicted)
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None and (precision + recall)
          else None)
    evaluated = len(positive | negative)
    return {
        "labeled_positive": len(positive),
        "labeled_negative": len(negative),
        "evaluated_pairs": evaluated,
        "unlabeled_pairs": len(scores) - evaluated,
        "predicted": len(predicted),
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def evaluate_params(cases: list[dict], labels: dict, *,
                    weights: dict[str, float],
                    eps: float = _SPEC.eps,
                    max_days: int = _SPEC.max_days,
                    max_space_km: float | None = _SPEC.max_space_km) -> dict:
    w = normalize_weights(weights)
    scores = score_labeled(cases, labels["case_ids"], weights=w,
                           max_days=max_days, max_space_km=max_space_km)
    out = metrics_at_eps(scores, labels, eps)
    out["params"] = {"weights": w, "eps": eps, "max_days": max_days,
                     "max_space_km": max_space_km}
    return out


def default_weight_grid(*, full: bool = False) -> list[dict]:
    """基线 + 单维 ±0.05；`full=True` 时每维 `_FULL_STEPS` 做笛卡尔积。"""
    base = dict(_SPEC.weights)
    grid: list[dict] = [normalize_weights(base)]
    if full:
        for combo in product(_FULL_STEPS, repeat=len(base)):
            weights = dict(zip(base, combo))
            if sum(weights.values()) <= 0:
                continue
            grid.append(normalize_weights(weights))
    else:
        for dim in base:
            for delta in (-_SHIFT, _SHIFT):
                weights = dict(base)
                weights[dim] = round(weights[dim] + delta, 6)
                if weights[dim] <= 0:
                    continue
                grid.append(normalize_weights(weights))
    seen: set[tuple] = set()
    out: list[dict] = []
    for weights in grid:
        key = tuple(round(weights[d], 6) for d in ("time", "space", "method", "text"))
        if key in seen:
            continue
        seen.add(key)
        out.append(weights)
    return out


def default_eps_grid(base: float = _SPEC.eps) -> list[float]:
    return sorted({round(max(0.0, min(1.0, base + d)), 4)
                   for d in (-0.10, -0.05, 0.0, 0.05, 0.10)})


def _rank_key(row: dict):
    def score(value):
        return -1.0 if value is None else value
    # F1 相同 ⇒ 先要**更少的预测边**（多出来的只会是未标注对），再要阈值贴近基线。
    return (score(row["f1"]), score(row["recall"]), score(row["precision"]),
            row["predicted"], abs(float(row["params"]["eps"]) - _SPEC.eps),
            tuple(round(row["params"]["weights"][d], 6)
                  for d in ("time", "space", "method", "text")))


def grid_search(cases: list[dict], labels: dict, *,
                weight_grid: list[dict] | None = None,
                eps_grid: list[float] | None = None,
                max_days: int = _SPEC.max_days,
                max_space_km: float | None = _SPEC.max_space_km) -> dict:
    """网格回测。返回基线、全部候选与一个**仅作提示**的 verdict。"""
    weight_grid = weight_grid or default_weight_grid()
    eps_grid = eps_grid or default_eps_grid()
    for eps in eps_grid:
        if not (0.0 <= float(eps) <= 1.0):
            raise ValueError(f"eps 必须在 [0,1]：{eps}")
    baseline_params = {"weights": normalize_weights(_SPEC.weights),
                       "eps": _SPEC.eps, "max_days": max_days,
                       "max_space_km": max_space_km}

    rows: list[dict] = []
    for weights in weight_grid:
        scores = score_labeled(cases, labels["case_ids"], weights=weights,
                               max_days=max_days, max_space_km=max_space_km)
        for eps in eps_grid:
            metrics = metrics_at_eps(scores, labels, eps)
            metrics["params"] = {"weights": weights, "eps": eps,
                                 "max_days": max_days,
                                 "max_space_km": max_space_km}
            rows.append(metrics)

    baseline = evaluate_params(cases, labels, weights=_SPEC.weights,
                               eps=_SPEC.eps, max_days=max_days,
                               max_space_km=max_space_km)
    ranked = sorted(rows, key=_rank_key)
    best = ranked[0] if ranked else None

    if not labels["positive_pairs"] or not labels["negative_pairs"] or best is None:
        verdict = "insufficient_labels"
    elif _same_params(best["params"], baseline_params):
        verdict = "baseline_is_best"
    elif (best["f1"] is not None and baseline["f1"] is not None
          and best["f1"] > baseline["f1"] + 1e-9
          and (best["precision"] or 0) >= (baseline["precision"] or 0)
          and (best["recall"] or 0) >= (baseline["recall"] or 0)):
        # 只有 F1 严格更好、且 P/R 都不掉，才值得人看；⛔ 平局也算「有收益」。
        verdict = "candidate"
    else:
        # F1 为 None（P/R 同时为 0）≠「没有标注」，仍要如实说「没有收益」。
        verdict = "no_gain"

    return {
        "baseline": baseline,
        "best": best,
        "rows": ranked,
        "verdict": verdict,
        # 🔴 回测结果**永不自动生效**：上线要人审后改代码/租户配置。
        "applied": False,
        "note": "离线回测，只回答历史决策对上哪组参数更好；⛔ 不改配置、⛔ 在线学习。",
    }


def _same_params(a: dict, b: dict) -> bool:
    if abs(float(a["eps"]) - float(b["eps"])) > 1e-9:
        return False
    return all(abs(float(a["weights"][d]) - float(b["weights"][d])) <= 1e-9
               for d in ("time", "space", "method", "text"))

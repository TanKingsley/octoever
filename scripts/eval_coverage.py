#!/usr/bin/env python3
"""Batch 0 测量：串并相似度的「证据覆盖」与「输出侧簇结构」。

## 这份脚本回答什么

不改进产品代码，只把下面几件事量出来，供 `docs/case-similarity-model-layers.md`
的下一批（min_coverage / 簇凝聚校验 / 逃生通道）拍板：

1. **证据覆盖率**：每一对通过硬门的案件，**真正有数据可算**的维数 / 声明维数。
   - 🔴 不能只看 `dims[d] is not None`：当前 time / space / method / text 在缺数据时
     返回的是 `0.0`，不是 `None`。`absent` 只覆盖 amount / target / actor。
     所以脚本同时报两套：
     - `scored`：`dims[d] is not None`（当前 absent 语义）；
     - `data`：两侧都真的有这一维的原料（时间/区县/手法词/正文/金额/画像/角色）。
   - 分母报三种：`declared`（spec 全部维）、`active_any`（数据源至少一例有数据）、
     `active_50`（数据可用率 ≥ 50%）。这是为了回答「客户库缺画像表时 0.6 会不会全拒」。
2. **min_coverage 模拟**：阈值 0.5 / 0.6，在 `data` 覆盖率的三种分母下，
   对 P/R、簇数、被拒正样本数的影响。基线 = 不加覆盖闸门。
3. **低证据高分对**：只有 1~2 维有数据、却 ≥ `eps` 的对子；按维与标签计数。
   同时报 **分数集中度**：高分对里「只有一维 ≥0.60」的有多少、单维贡献占比
   ≥0.60 的有多少。🔴 覆盖率闸门挡不住「各维都有数据、但只有文本在撑分」——
   这一节就是为它准备的。
4. **逃生通道候选**：共享手机号 / 银行卡 / IMEI / MAC 的对子中，
   有多少被当前硬门挡掉、挡在类型/时间/空间哪一道。
5. **簇最长链**：每个预测簇的图直径（最长最短路径），以及
   「平均边分 < 0.60」「直径 > 3 跳」各有多少簇。

## 不做什么

- ⛔ 不改 `entity_graph/*`、⛔ 不写库、⛔ 不调模型（`--text embedding` 除外）。
- ⛔ 不把结果写成「已生效」；这里只出数字。

## 用法

    .venv/bin/python scripts/eval_coverage.py --scope truth --text bigram
    .venv/bin/python scripts/eval_coverage.py --scope all --recent-days 180 --text bigram
    .venv/bin/python scripts/eval_coverage.py --scope both --text embedding --json-out /tmp/coverage.json

⚠️ 合成演示库；数字只用于相对比较，⛔ 当真实效果对外报。
⚠️ `--text embedding` 下同体裁硬负例余弦仍可能 0.8+，结论必须写明文本模式。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from statistics import fmean

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
for _path in (ROOT, SCRIPTS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import eval_case_clusters as E  # noqa: E402  （scripts/ 已在 sys.path）

from octoever.entity_graph.domain_pack import SimilaritySpec, get_pack  # noqa: E402
from octoever.entity_graph.similarity import (  # noqa: E402
    distance_km,
    eligible,
    pair_score,
    weights_from_pack,
)
from octoever.entity_graph.similarity_candidates import build_candidates  # noqa: E402
from octoever.entity_graph.similarity_features import extract_features  # noqa: E402

COVERAGE_THRESHOLDS = (0.5, 0.6)
MAX_EXAMPLES = 10
CHAIN_WARN_HOPS = 3
COHESION_MIN_AVG = 0.60
#: 「这一维真的有强证据」的下限；用于识别「覆盖率高，但只有一维在撑分」。
STRONG_DIM_SCORE = 0.60
#: 单个维度贡献占总贡献的比例达到它 ⇒ 视为「一维主导」。
TOP_SHARE_WARN = 0.60
#: 一个标识符被超过这么多起案件共用 ⇒ 视为公共号码/占位值，跳过（防 O(n²) 爆炸）。
MAX_CASES_PER_IDENTIFIER = 50
SIM_DENOMS = ("cov_data_declared", "cov_data_active_any",
              "cov_data_active_50", "cov_scored_declared")


# ---------------------------------------------------------------- 取数


def _load_truth(args) -> dict:
    if args.dataset == "profile":
        path = Path(args.truth) if args.truth else E.PROFILE_TRUTH
        return E.load_profile_truth(path)
    if args.dataset == "evolution":
        path = Path(args.truth) if args.truth else E.EVOLUTION_TRUTH
        return E.load_truth(path)
    path = Path(args.truth) if args.truth else E.DEFAULT_TRUTH
    return E.load_truth(path)


def _truth_labels(truth: dict) -> tuple[set[tuple], set[tuple]]:
    labels = E.truth_labels(truth) if truth else {
        "positive_pairs": set(), "hard_negative_pairs": set()}
    return labels["positive_pairs"], labels["hard_negative_pairs"]


def _all_case_ids(tenant: str, datasource_id: str,
                  recent_days: int | None) -> list[int]:
    """从业务库取案件 id；取不到就返回空（调用方只跑 truth 范围）。"""
    from sqlalchemy import create_engine, inspect, text
    from sqlalchemy.exc import SQLAlchemyError

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    init_meta_db()
    ds = get_datasource_store().get(tenant, datasource_id)
    if not ds:
        raise SystemExit(f"❌ 数据源不存在: {datasource_id}")
    engine = create_engine(compose_db_url(ds))
    try:
        cols = {c["name"] for c in inspect(engine).get_columns("case_info")}
    except SQLAlchemyError:
        return []
    sql = "SELECT case_id FROM case_info"
    where: list[str] = []
    params: dict = {}
    if "delete_mark" in cols:
        where.append("delete_mark = 0")
    if recent_days and recent_days > 0 and "happen_time" in cols:
        where.append("happen_time >= :since")
        params["since"] = datetime.now() - timedelta(days=int(recent_days))  # noqa: DTZ005
    if where:
        sql += " WHERE " + " AND ".join(where)
    with engine.connect() as conn:
        ids = [int(row[0]) for row in conn.execute(text(sql), params)]
    engine.dispose()
    return sorted(ids)


async def _build_cases(row_map: dict[int, dict], *,
                       text_mode: str) -> tuple[dict[int, dict], str | None]:
    cases: dict[int, dict] = {}
    for cid in sorted(row_map):
        row = row_map[cid]
        cases[cid] = extract_features(row, text=row.get("text"))
    if text_mode != "embedding" or not cases:
        return cases, None
    from octoever.embedding import create_embedding_provider

    provider = create_embedding_provider()
    try:
        vectors = await provider.embed([c["text"] for c in cases.values()])
    except Exception as exc:  # noqa: BLE001 —— 失败就如实降级，⛔ 假称 embedding
        return cases, f"{type(exc).__name__}: {exc}"
    finally:
        provider.close()
    for case, vector in zip(cases.values(), vectors):
        case["text_vector"] = vector
    return cases, None


# ---------------------------------------------------------------- 覆盖率


def _dim_available(case: dict, dim: str) -> bool:
    """数据集级可用性：这一维在**这个案件**上有没有原料。"""
    if dim == "time":
        return case.get("happen_time") is not None
    if dim == "space":
        return bool(case.get("district"))
    if dim == "method":
        return bool(case.get("method_tokens"))
    if dim == "text":
        return bool(str(case.get("text") or "").strip())
    if dim == "amount":
        try:
            return float(case.get("amount")) > 0
        except (TypeError, ValueError):
            return False
    if dim == "target":
        # 与 target_score 的 _feature_mean 同口径：age .5 单独即可，
        # gender .3 + count .2 也可以；只有 gender 或只有 count ⇒ 不可比。
        weights = {"age": 0.5, "gender": 0.3, "count": 0.2}
        present = {
            "age": case.get("victim_age") is not None,
            "gender": case.get("victim_gender") is not None,
            "count": case.get("victim_count") is not None,
        }
        return sum(w for k, w in weights.items() if present[k]) >= 0.5
    if dim == "actor":
        # actor_score：角色权重 .6，人数 .4；角色取不到 ⇒ 整维 absent。
        return bool(case.get("suspect_roles"))
    return False


def _active_dims(cases: list[dict], dims: tuple[str, ...],
                 min_rate: float) -> dict:
    total = len(cases) or 1
    availability = {
        dim: round(sum(1 for case in cases if _dim_available(case, dim)) / total, 4)
        for dim in dims
    }
    return {
        "availability": availability,
        "total": len(cases),
        "active_any": [d for d in dims if availability[d] > 0],
        "active_min": [d for d in dims if availability[d] >= min_rate],
    }


def _pair_data_dims(a: dict, b: dict, out: dict,
                    dims: tuple[str, ...]) -> list[str]:
    """一对案件里，**两侧都真的有原料**的维。

    🔴 不能直接用 `out["dims"][d] is not None`：time / space / method / text
    在缺数据时返回 0.0（不是 None），会把「没数据」伪装成「有分」。
    """
    present: list[str] = []
    for dim in dims:
        if dim == "time":
            ok = a.get("happen_time") is not None and b.get("happen_time") is not None
        elif dim == "space":
            ok = bool(a.get("district")) and bool(b.get("district"))
        elif dim == "method":
            ok = bool(a.get("method_tokens")) and bool(b.get("method_tokens"))
        elif dim == "text":
            ok = (bool(str(a.get("text") or "").strip())
                  and bool(str(b.get("text") or "").strip()))
        else:  # amount / target / actor：打分函数返回 None 就是 absent
            ok = out["dims"].get(dim) is not None
        if ok:
            present.append(dim)
    return present


def _cov(present: list[str], denom: list[str]) -> float:
    if not denom:
        return 0.0
    return round(len(set(present) & set(denom)) / len(denom), 4)


def _bucket(value: float) -> str:
    if value >= 1.0:
        return "1.0"
    low = int(value * 5) / 5
    return f"{low:.1f}-{min(1.0, low + 0.2):.1f}"


def _quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 4)
    pos = (len(ordered) - 1) * q
    low = int(pos)
    high = min(low + 1, len(ordered) - 1)
    frac = pos - low
    return round(ordered[low] * (1 - frac) + ordered[high] * frac, 4)


def _score_stats(values: list[float]) -> dict:
    if not values:
        return {"pairs": 0, "mean": None, "min": None, "p25": None,
                "p50": None, "p75": None, "max": None}
    return {
        "pairs": len(values),
        "mean": round(fmean(values), 4),
        "min": round(min(values), 4),
        "p25": _quantile(values, 0.25),
        "p50": _quantile(values, 0.50),
        "p75": _quantile(values, 0.75),
        "max": round(max(values), 4),
    }


def _auc(positive: list[float], hard: list[float]) -> float | None:
    """正样本分数高于硬负例的概率；0.5 = 完全不可分。"""
    if not positive or not hard:
        return None
    wins = 0.0
    for p in positive:
        for h in hard:
            if p > h:
                wins += 1.0
            elif p == h:
                wins += 0.5
    return round(wins / (len(positive) * len(hard)), 4)


def _at_eps(positive: list[float], hard: list[float], eps: float) -> dict:
    tp = sum(1 for value in positive if value >= eps)
    fp = sum(1 for value in hard if value >= eps)
    fn = len(positive) - tp
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / len(positive) if positive else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None
          and (precision + recall) else None)
    return {"eps": eps, "true_positive": tp, "false_positive": fp,
            "false_negative": fn, "precision": precision,
            "recall": recall, "f1": f1}


def _best_eps(positive: list[float], hard: list[float]) -> dict | None:
    best = None
    for step in range(50, 96):
        row = _at_eps(positive, hard, step / 100)
        if row["f1"] is not None and (best is None or row["f1"] > best["f1"]):
            best = row
    return best


def _edge(a_id, b_id, out: dict) -> dict:
    lo, hi = sorted((a_id, b_id), key=E._sort_key)
    return {
        "from": lo, "to": hi,
        "score": out["score"], "dims": out["dims"],
        "contribution": out["contribution"],
        "absent": out["absent"], "weight_used": out["weight_used"],
        "shared_terms": out["shared_terms"],
        "same_street": out["same_street"],
        "time_gap_days": out["time_gap_days"],
        "text_mode": out["text_mode"],
        "distance_km": out["distance_km"],
        "spatial_mode": out["spatial_mode"],
    }


def _scan(cases: list[dict], params: dict, positive: set[tuple],
          hard: set[tuple], active_any: list[str], active_min: list[str],
          eps: float) -> dict:
    dims = params["dimensions"]
    weights = params["weights"]
    max_days = params["max_days"]
    max_space_km = params["max_space_km"]
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for case in cases:
        key = ((case.get("case_type"),) if max_space_km is not None
               else (case.get("case_type"), case.get("district") or ""))
        groups[key].append(case)

    hist: dict[str, Counter] = {
        "positive": Counter(), "hard_negative": Counter(),
        "unlabeled": Counter()}
    data_dim_counts = {k: Counter() for k in hist}
    summaries = {k: [] for k in hist}
    edge_records: list[dict] = []
    labeled_records: list[dict] = []
    single_dim = {"by_dim": Counter(), "by_label": Counter(),
                  "examples": []}
    low_evidence = {"le1": 0, "le2": 0, "by_data_dim_count": Counter(),
                    "examples": []}
    strong_counts = {k: Counter() for k in hist}
    dim_scores = {k: defaultdict(list) for k in hist}
    score_by_label = {k: [] for k in hist}
    score_hist = {k: Counter() for k in hist}
    concentration = {
        "single_strong": Counter(), "dominant": 0,
        "top_share": [], "examples": [],
    }

    def label_of(pair: tuple) -> str:
        if pair in positive:
            return "positive"
        if pair in hard:
            return "hard_negative"
        return "unlabeled"

    for group_cases in groups.values():
        ordered = sorted(
            group_cases,
            key=lambda c: (c.get("happen_time") is None,
                           c.get("happen_time") or datetime.min,
                           E._sort_key(c.get("case_id"))))
        for i, left in enumerate(ordered):
            for right in ordered[i + 1:]:
                ha, hb = left.get("happen_time"), right.get("happen_time")
                if (ha is not None and hb is not None
                        and abs((hb - ha).total_seconds()) > max_days * 86400):
                    break
                if not eligible(left, right, max_days=max_days,
                                max_space_km=max_space_km):
                    continue
                out = pair_score(left, right, weights=weights, dimensions=dims)
                data_dims = _pair_data_dims(left, right, out, dims)
                scored_dims = [d for d in dims if out["dims"].get(d) is not None]
                label = label_of(E._pair(left["case_id"], right["case_id"]))
                score_by_label[label].append(out["score"])
                score_hist[label][_bucket(out["score"])] += 1
                for dim in dims:
                    value = out["dims"].get(dim)
                    if value is not None:
                        dim_scores[label][dim].append(float(value))
                cov = {
                    "cov_data_declared": _cov(data_dims, list(dims)),
                    "cov_data_active_any": _cov(data_dims, active_any),
                    "cov_data_active_50": _cov(data_dims, active_min),
                    "cov_scored_declared": _cov(scored_dims, list(dims)),
                }
                record = {
                    "a": left["case_id"], "b": right["case_id"],
                    "score": out["score"], "label": label,
                    "data_dims": data_dims, "scored_dims": scored_dims,
                    **cov,
                }
                for key, value in cov.items():
                    hist[label][(key, _bucket(value))] += 1
                data_dim_counts[label][len(data_dims)] += 1
                summaries[label].append(cov["cov_data_declared"])

                if label != "unlabeled":
                    labeled_records.append(record)

                strong = [d for d in dims
                          if out["dims"].get(d) is not None
                          and out["dims"][d] >= STRONG_DIM_SCORE]
                strong_counts[label][len(strong)] += 1

                if out["score"] >= eps:
                    contribution = out["contribution"]
                    total = sum(contribution.values()) or 0.0
                    top = max(contribution.values(), default=0.0)
                    share = (top / total) if total > 0 else 0.0
                    concentration["top_share"].append(share)
                    if share >= TOP_SHARE_WARN:
                        concentration["dominant"] += 1
                    if len(strong) <= 1:
                        dim = strong[0] if strong else "(none)"
                        concentration["single_strong"][dim] += 1
                        if len(concentration["examples"]) < MAX_EXAMPLES:
                            concentration["examples"].append({
                                "cases": [left["case_id"], right["case_id"]],
                                "score": out["score"],
                                "strong_dims": strong,
                                "top_share": round(share, 4),
                                "data_dims": data_dims,
                                "dims": out["dims"],
                                "label": label,
                            })
                    if len(data_dims) == 1:
                        single_dim["by_dim"][data_dims[0]] += 1
                        single_dim["by_label"][label] += 1
                        if len(single_dim["examples"]) < MAX_EXAMPLES:
                            single_dim["examples"].append({
                                "cases": [left["case_id"], right["case_id"]],
                                "data_dim": data_dims[0],
                                "score": out["score"],
                                "coverage_data": cov["cov_data_declared"],
                                "label": label,
                            })
                    if len(data_dims) <= 2:
                        low_evidence["le1" if len(data_dims) == 1 else "le2"] += 1
                        low_evidence["by_data_dim_count"][len(data_dims)] += 1
                        if len(low_evidence["examples"]) < MAX_EXAMPLES:
                            low_evidence["examples"].append({
                                "cases": [left["case_id"], right["case_id"]],
                                "data_dims": data_dims,
                                "score": out["score"],
                                "label": label,
                            })
                    edge_records.append({
                        **record,
                        "edge": _edge(left["case_id"], right["case_id"], out),
                    })

    return {
        "hist": hist, "data_dim_counts": data_dim_counts,
        "summaries": summaries, "edges": edge_records,
        "labeled": labeled_records, "single_dim": single_dim,
        "low_evidence": low_evidence, "strong_counts": strong_counts,
        "dim_scores": dim_scores, "concentration": concentration,
        "score_by_label": score_by_label, "score_hist": score_hist,
    }


# ---------------------------------------------------------------- 模拟


def _topk(records: list[dict], max_pairs: int | None) -> list[dict]:
    if not max_pairs or max_pairs < 1:
        return records
    per_node: dict = defaultdict(list)
    for rec in records:
        per_node[rec["edge"]["from"]].append(
            (rec["edge"]["to"], rec["score"]))
        per_node[rec["edge"]["to"]].append(
            (rec["edge"]["from"], rec["score"]))
    keep: set[tuple] = set()
    for node, nbrs in per_node.items():
        nbrs.sort(key=lambda item: (-item[1], E._sort_key(item[0])))
        for other, _score in nbrs[:max_pairs]:
            keep.add(tuple(sorted((node, other), key=E._sort_key)))
    return [rec for rec in records
            if (rec["edge"]["from"], rec["edge"]["to"]) in keep]


def _chain_stats(clusters: list[dict], edges: list[dict],
                 top_n: int = MAX_EXAMPLES) -> dict:
    hops_hist: Counter = Counter()
    details: list[dict] = []
    exceeds = 0
    low_avg = 0
    for cluster in clusters:
        members = [m["case_id"] for m in cluster.get("members", [])]
        member_set = set(members)
        internal = [(e["from"], e["to"], e["score"]) for e in edges
                    if e["from"] in member_set and e["to"] in member_set]
        adj: dict = defaultdict(set)
        for lo, hi, _score in internal:
            adj[lo].add(hi)
            adj[hi].add(lo)
        diameter = 0
        connected = True
        for start in members:
            dist = {start: 0}
            queue = [start]
            for node in queue:
                for nxt in sorted(adj.get(node, ()), key=E._sort_key):
                    if nxt not in dist:
                        dist[nxt] = dist[node] + 1
                        queue.append(nxt)
            if len(dist) < len(member_set):
                connected = False
            diameter = max([diameter, *dist.values()])
        scores = [s for _lo, _hi, s in internal]
        avg = fmean(scores) if scores else None
        if diameter > CHAIN_WARN_HOPS:
            exceeds += 1
        if avg is not None and avg < COHESION_MIN_AVG:
            low_avg += 1
        hops_hist[diameter] += 1
        details.append({
            "cluster": cluster.get("id"), "size": len(members),
            "diameter": diameter, "connected": connected,
            "avg_edge": round(avg, 4) if avg is not None else None,
            "min_edge": min(scores) if scores else None,
            "members": members[:top_n],
        })
    details.sort(key=lambda d: (-d["diameter"], -d["size"]))
    return {
        "clusters": len(clusters),
        "diameter_hist": {str(k): v for k, v in sorted(hops_hist.items())},
        "exceeds_max_hops": exceeds,
        "avg_below_cohesion_min": low_avg,
        "details": details[:top_n],
    }


def _simulate(cases: list[dict], scan: dict, params: dict, *,
              truth: dict | None, selected_ids: set | None,
              denom: str | None, threshold: float | None) -> dict:
    records = scan["edges"]
    if threshold is not None:
        records = [r for r in records if r[denom] >= threshold]
    records = _topk(records, params["max_pairs_per_case"])
    edges = [r["edge"] for r in records]
    pred = build_candidates(
        cases, weights=params["weights"], eps=params["eps"],
        min_pts=params["min_pts"], max_days=params["max_days"],
        max_space_km=params["max_space_km"],
        max_pairs_per_case=None, max_clusters=None,
        dimensions=params["dimensions"], edges_override=edges,
    )
    out = {
        "scope": "truth" if selected_ids is not None else "all",
        "denominator": denom, "threshold": threshold,
        "edge_count": len(edges),
        "cluster_count": len(pred["clusters"]),
        "noise": len(pred["noise"]),
        "chain": _chain_stats(pred["clusters"], edges),
    }
    if truth is not None and selected_ids is not None:
        out["pairwise"] = E.pairwise_metrics(
            pred["edges"], truth, selected_ids)
        out["pairwise_all"] = E.pairwise_all_metrics(
            pred["edges"], truth, selected_ids)
        out["cluster"] = E.cluster_metrics(
            pred["clusters"], truth, selected_ids)
    if threshold is not None:
        positive = (_truth_labels(truth)[0] if truth else set())
        out["rejected_positive_pairs"] = sum(
            1 for r in scan["labeled"]
            if E._pair(r["a"], r["b"]) in positive
            and r["score"] >= params["eps"] and r[denom] < threshold)
        out["rejected_positive_pairs_all"] = sum(
            1 for r in scan["labeled"]
            if E._pair(r["a"], r["b"]) in positive
            and r[denom] < threshold)
    return out


# ---------------------------------------------------------------- 共享标识符


def _table_cols(engine, table: str) -> set[str]:
    from sqlalchemy import inspect
    from sqlalchemy.exc import SQLAlchemyError
    try:
        return {c["name"] for c in inspect(engine).get_columns(table)}
    except SQLAlchemyError:
        return set()


def _norm_id(value) -> str:
    raw = re.sub(r"[\s\-:]", "", str(value or "")).strip().lower()
    if len(raw) < 6:
        return ""
    return raw


def _shared_identifiers(ids: list[int], tenant: str,
                        datasource_id: str) -> dict:
    """共享手机号 / 银行卡 / IMEI / MAC；只读业务库，缺表就跳过。"""
    from sqlalchemy import bindparam, create_engine, text
    from sqlalchemy.exc import SQLAlchemyError

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    if not ids:
        return {"available": False, "note": "没有案件 id"}
    init_meta_db()
    ds = get_datasource_store().get(tenant, datasource_id)
    if not ds:
        return {"available": False, "note": f"数据源不存在: {datasource_id}"}
    engine = create_engine(compose_db_url(ds))
    sources = (
        ("case_call_record", ("caller_phone", "callee_phone")),
        ("case_bank_card", ("card_no",)),
        ("case_device", ("imei", "mac_addr")),
        ("case_suspect", ("phone",)),
        ("case_victim", ("phone",)),
    )
    value_cases: dict[tuple[str, str], set[int]] = defaultdict(set)
    used: list[dict] = []
    errors: list[str] = []
    with engine.connect() as conn:
        for table, cols in sources:
            table_cols = _table_cols(engine, table)
            if not table_cols:
                continue
            for col in cols:
                if col not in table_cols:
                    continue
                sql = f"SELECT case_id, {col} FROM {table} WHERE case_id IN :ids"
                if "delete_mark" in table_cols:
                    sql += " AND delete_mark = 0"
                try:
                    rows = conn.execute(
                        text(sql).bindparams(bindparam("ids", expanding=True)),
                        {"ids": ids}).all()
                except SQLAlchemyError as exc:  # pragma: no cover - 演示库缺列
                    errors.append(f"{table}.{col}: {exc.__class__.__name__}")
                    continue
                n = 0
                for cid, value in rows:
                    norm = _norm_id(value)
                    if norm:
                        value_cases[(f"{table}.{col}", norm)].add(int(cid))
                        n += 1
                used.append({"table": table, "column": col, "values": n,
                             "shared_values": None})
    engine.dispose()
    for item in used:
        item["shared_values"] = sum(
            1 for (key, _v), cases in value_cases.items()
            if key == f"{item['table']}.{item['column']}" and len(cases) >= 2)

    pair_kinds: dict[tuple, set[str]] = defaultdict(set)
    skipped_hot = 0
    for (kind, _value), cases in value_cases.items():
        if len(cases) < 2:
            continue
        if len(cases) > MAX_CASES_PER_IDENTIFIER:
            skipped_hot += 1
            continue
        ordered = sorted(cases, key=E._sort_key)
        for i, left in enumerate(ordered):
            for right in ordered[i + 1:]:
                pair_kinds[E._pair(left, right)].add(kind)
    return {
        "available": True,
        "sources": used,
        "shared_pairs": len(pair_kinds),
        "skipped_hot_values": skipped_hot,
        "pair_kinds": pair_kinds,
        "errors": errors,
    }


def _gate_reason(a: dict, b: dict, params: dict) -> str | None:
    if a.get("case_id") == b.get("case_id"):
        return "same_case"
    ta, tb = a.get("case_type"), b.get("case_type")
    if ta is None or tb is None or ta != tb:
        return "case_type"
    ha, hb = a.get("happen_time"), b.get("happen_time")
    if ha is None or hb is None:
        return "time_missing"
    if abs((ha - hb).total_seconds()) > params["max_days"] * 86400:
        return "time_window"
    if params["max_space_km"] is not None:
        km = distance_km(a, b)
        if km is not None:
            return None if km <= params["max_space_km"] else "space_radius"
    da, db = a.get("district") or "", b.get("district") or ""
    if not da or da != db:
        return "district"
    return None


def _shared_analysis(cases_by_id: dict[int, dict], params: dict,
                     positive: set[tuple], hard: set[tuple]) -> dict:
    shared = dict(params.get("_shared") or {"available": False})
    if not shared.get("available"):
        return shared
    pair_kinds: dict[tuple, set[str]] = shared.pop("pair_kinds", {})
    reasons = Counter()
    eligible_pairs = 0
    cross_type = 0
    labels = Counter()
    examples = []
    score_values = []
    for pair, kinds in pair_kinds.items():
        a, b = cases_by_id.get(pair[0]), cases_by_id.get(pair[1])
        if a is None or b is None:
            continue
        label = ("positive" if pair in positive
                 else "hard_negative" if pair in hard else "unlabeled")
        labels[label] += 1
        if a.get("case_type") != b.get("case_type"):
            cross_type += 1
        reason = _gate_reason(a, b, params)
        reasons[reason or "eligible"] += 1
        if reason is None:
            eligible_pairs += 1
        out = pair_score(a, b, weights=params["weights"],
                         dimensions=params["dimensions"])
        score_values.append(out["score"])
        if len(examples) < MAX_EXAMPLES:
            examples.append({
                "cases": [pair[0], pair[1]], "kinds": sorted(kinds),
                "gate": reason or "eligible", "label": label,
                "score": out["score"],
                "data_coverage": _cov(
                    _pair_data_dims(a, b, out, params["dimensions"]),
                    list(params["dimensions"])),
            })
    return {
        **shared,
        "blocked_by_gate": sum(v for k, v in reasons.items()
                               if k != "eligible"),
        "eligible_pairs": eligible_pairs,
        "cross_type_pairs": cross_type,
        "gate_reasons": dict(reasons),
        "labels": dict(labels),
        "score_mean": round(fmean(score_values), 4) if score_values else None,
        "examples": examples,
    }


# ---------------------------------------------------------------- 主流程


def _analyze(cases: list[dict], truth: dict | None, *, params: dict,
             selected_ids: set | None, active_min_rate: float,
             scope_label: str) -> dict:
    dims = params["dimensions"]
    positive, hard = _truth_labels(truth or {})
    # 只保留本次分析范围里真的有两端案件的对子（all 范围可能缺老案件）。
    case_ids = {c["case_id"] for c in cases}
    positive = {p for p in positive if set(p) <= case_ids}
    hard = {p for p in hard if set(p) <= case_ids}
    dim_info = _active_dims(cases, dims, active_min_rate)
    scan = _scan(cases, params, positive, hard,
                 dim_info["active_any"], dim_info["active_min"],
                 params["eps"])

    coverage = {
        "scope": scope_label,
        "declared_dims": list(dims),
        "active_any_dims": dim_info["active_any"],
        "active_50_dims": dim_info["active_min"],
        "dim_availability": dim_info["availability"],
        "histograms": {
            label: {f"{denom}|{bucket}": count
                    for (denom, bucket), count in sorted(scan["hist"][label].items())}
            for label in ("positive", "hard_negative", "unlabeled")
        },
        "summaries": {},
        "data_dim_counts": {
            label: dict(sorted(scan["data_dim_counts"][label].items()))
            for label in ("positive", "hard_negative", "unlabeled")
        },
    }
    for label in ("positive", "hard_negative", "unlabeled"):
        values = scan["summaries"][label]
        coverage["summaries"][label] = {
            "pairs": len(values),
            "mean_data_coverage_declared": (round(fmean(values), 4)
                                            if values else None),
            "min": min(values) if values else None,
            "max": max(values) if values else None,
        }

    simulations = {"baseline": _simulate(
        cases, scan, params, truth=truth, selected_ids=selected_ids,
        denom=None, threshold=None)}
    for denom in SIM_DENOMS:
        for threshold in COVERAGE_THRESHOLDS:
            simulations[f"{denom}@{threshold}"] = _simulate(
                cases, scan, params, truth=truth, selected_ids=selected_ids,
                denom=denom, threshold=threshold)

    dim_stats = {}
    for label in ("positive", "hard_negative", "unlabeled"):
        dim_stats[label] = {}
        for dim in dims:
            values = scan["dim_scores"][label].get(dim) or []
            dim_stats[label][dim] = {
                "n": len(values),
                "mean": round(fmean(values), 4) if values else None,
                "min": round(min(values), 4) if values else None,
                "max": round(max(values), 4) if values else None,
            }
    pos_minus_hard = {}
    for dim in dims:
        pos_mean = dim_stats["positive"][dim]["mean"]
        hard_mean = dim_stats["hard_negative"][dim]["mean"]
        pos_minus_hard[dim] = (
            round(pos_mean - hard_mean, 4)
            if pos_mean is not None and hard_mean is not None else None)

    pos_scores = scan["score_by_label"]["positive"]
    hard_scores = scan["score_by_label"]["hard_negative"]
    separation = {
        "positive": _score_stats(pos_scores),
        "hard_negative": _score_stats(hard_scores),
        "auc": _auc(pos_scores, hard_scores),
        "at_eps_0_7": _at_eps(pos_scores, hard_scores, params["eps"]),
        "best_eps": _best_eps(pos_scores, hard_scores),
        "score_hist": {
            label: dict(sorted(scan["score_hist"][label].items()))
            for label in ("positive", "hard_negative", "unlabeled")
        },
    }

    return {
        "scope": scope_label,
        "case_count": len(cases),
        "labeled_positive": len(positive),
        "labeled_hard_negative": len(hard),
        "coverage": coverage,
        "dim_score_stats": dim_stats,
        "positive_minus_hard": pos_minus_hard,
        "separation": separation,
        "single_dim_high_score": {
            "total": sum(scan["single_dim"]["by_dim"].values()),
            "by_dim": dict(scan["single_dim"]["by_dim"]),
            "by_label": dict(scan["single_dim"]["by_label"]),
            "examples": scan["single_dim"]["examples"],
        },
        "low_evidence_high_score": {
            "le1": scan["low_evidence"]["le1"],
            "le2": scan["low_evidence"]["le2"],
            "by_data_dim_count": dict(scan["low_evidence"]["by_data_dim_count"]),
            "examples": scan["low_evidence"]["examples"],
        },
        "score_concentration": {
            "strong_threshold": STRONG_DIM_SCORE,
            "top_share_warn": TOP_SHARE_WARN,
            "high_score_pairs": len(scan["concentration"]["top_share"]),
            "top_share_mean": (round(fmean(scan["concentration"]["top_share"]), 4)
                               if scan["concentration"]["top_share"] else None),
            "single_strong_high_score": dict(
                scan["concentration"]["single_strong"]),
            "dominant_high_score": scan["concentration"]["dominant"],
            "strong_dim_counts": {
                label: dict(sorted(scan["strong_counts"][label].items()))
                for label in ("positive", "hard_negative", "unlabeled")
            },
            "examples": scan["concentration"]["examples"],
        },
        "simulations": simulations,
        "shared_identifiers": _shared_analysis(
            {c["case_id"]: c for c in cases}, params, positive, hard),
    }


async def _run(args) -> int:
    truth = _load_truth(args)
    truth_ids = [int(cid) for cid in truth.get("case_ids", [])]
    from seed_demo_case_db import DATASOURCE_ID, TENANT

    tenant = args.tenant or TENANT
    datasource_id = args.datasource_id or DATASOURCE_ID

    all_ids: list[int] = []
    if args.scope in ("all", "both"):
        all_ids = _all_case_ids(tenant, datasource_id, args.recent_days)
    scope_ids = sorted(set(truth_ids) | set(all_ids))
    if not scope_ids:
        raise SystemExit("❌ 没有可分析的案件 id")

    row_map = E._fetch_cases(scope_ids, tenant, datasource_id)
    missing = sorted(set(truth_ids) - set(row_map))
    cases_by_id, embed_error = await _build_cases(row_map, text_mode=args.text)
    actual_text = "bigram"
    if args.text == "embedding":
        actual_text = "bigram(fallback)" if embed_error else "embedding"

    pack = get_pack(args.pack)
    spec = pack.similarity or SimilaritySpec()
    dims = tuple(spec.dimensions)
    weights = weights_from_pack(pack)
    params = {
        "dimensions": dims, "weights": weights,
        # 🔴 v4：默认 eps 跟 `--text` 走；显式 `--eps` 仍优先。
        "eps": (args.eps if args.eps is not None
                else spec.eps_for(args.text)),
        "min_pts": args.min_pts if args.min_pts is not None else spec.min_pts,
        "max_days": (args.max_days if args.max_days is not None
                     else spec.max_days),
        "max_space_km": (args.max_space_km if args.max_space_km is not None
                         else spec.max_space_km),
        "max_pairs_per_case": (None if args.max_pairs_per_case == -1
                               else (args.max_pairs_per_case
                                     if args.max_pairs_per_case is not None
                                     else spec.max_pairs_per_case)),
    }
    params["_shared"] = _shared_identifiers(scope_ids, tenant, datasource_id)

    t0 = time.perf_counter()
    analyses = {}
    if args.scope in ("truth", "both"):
        truth_cases = [cases_by_id[cid] for cid in sorted(set(truth_ids))
                       if cid in cases_by_id]
        analyses["truth"] = _analyze(
            truth_cases, truth, params=params,
            selected_ids={c["case_id"] for c in truth_cases},
            active_min_rate=args.active_min_rate, scope_label="truth")
    if args.scope in ("all", "both"):
        all_cases = [cases_by_id[cid] for cid in scope_ids
                     if cid in cases_by_id]
        analyses["all"] = _analyze(
            all_cases, truth, params=params, selected_ids=None,
            active_min_rate=args.active_min_rate, scope_label="all")
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

    summary_params = {k: v for k, v in params.items() if k != "_shared"}
    summary = {
        "dataset": args.dataset,
        "truth_path": str(args.truth or ""),
        "pack": pack.pack_id,
        "spec_version": str(spec.version),
        "text_mode": actual_text,
        "embedding_error": embed_error,
        "case_count": len(cases_by_id),
        "missing_truth_case_ids": missing,
        "params": summary_params,
        "analyses": analyses,
        "elapsed_ms": elapsed_ms,
        "note": "合成演示库；数字只用于相对比较。文本模式必须与结论一起报。"
                "覆盖口径：data = 两侧都真的有原料；scored = dims 非 None（当前 absent 语义）。",
    }
    text_out = json.dumps(summary, ensure_ascii=False, indent=2, default=str)
    print(text_out)
    if args.json_out:
        path = Path(args.json_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text_out + "\n", encoding="utf-8")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", choices=("similarity", "profile", "evolution"),
                    default="similarity")
    ap.add_argument("--scope", choices=("truth", "all", "both"), default="truth",
                    help="truth=只看真值案件；all=全库（按 --recent-days）；both=两遍")
    ap.add_argument("--truth", type=Path, default=None)
    ap.add_argument("--tenant", default=None)
    ap.add_argument("--datasource-id", default=None)
    ap.add_argument("--pack", default="public-security")
    ap.add_argument("--text", choices=("bigram", "embedding"), default="bigram")
    ap.add_argument("--eps", type=float, default=None)
    ap.add_argument("--min-pts", type=int, default=None)
    ap.add_argument("--max-days", type=int, default=None)
    ap.add_argument("--max-space-km", type=float, default=None)
    ap.add_argument("--max-pairs-per-case", type=int, default=None,
                    help="-1 = 不裁；缺省 = 领域包默认")
    ap.add_argument("--recent-days", type=int, default=180,
                    help="all 范围的时间窗；0 = 全库")
    ap.add_argument("--active-min-rate", type=float, default=0.5,
                    help="active_50 分母的可用率下限")
    ap.add_argument("--json-out", type=Path, default=None)
    args = ap.parse_args()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())

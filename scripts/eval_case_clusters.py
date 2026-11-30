#!/usr/bin/env python3
"""S2 离线基线：读演示库 → 传统多维相似 → 约束 DBSCAN → 对真值算 P/R。

## 它是什么

**对照组**，不是产品路径。零 LLM、零随机性；同特征、同权重、同聚类，
用来回答「S4 的 LLM 精判到底带来多少增量」。

## 真值

- `--dataset similarity`（默认）：S1 的 58 起，`positive_pairs` / `hard_negative_pairs`；
- `--dataset evolution`：S1b 的 10 起，`evolution_pairs` / `evolution_hard_negative_pairs`。
  传统基线在跨阶段样本上应当**连不上**（这正是 S1b 要量的增量）。
- `--dataset profile`：B1b 画像组（`profile_groups` 组内为正、`same_profile_diff_method`
  为硬负例）。`--no-profile` 做消融（去掉 target/actor 后重新归一）。
- `--dataset actor`：团伙结构组（`actor_groups`）。**不是并簇评估**：只报 `actor`
  维在同组 / 跨组（含「角色不相交但人数档相同」）上的分布，以及完整分数有几对过 eps。

## 指标口径

- **pairwise**：只在真值**标注过**的对上算 P/R/F1；其余预测边计 `predicted_unlabeled`
  （宽松口径，见下条的对照）。
- **pairwise_all**：闭世界口径——选中集合内的所有对，没进 `positive_pairs` 的都算负。
  这才是真值 `negative_policy` 的语义。两个口径**必须一起报**：只看 labeled 会把
  「同负样本组内部互连」藏进 unlabeled，虚高精度。
- **cluster**：
  - `bucket_*` 用**全部真值桶**（正 + 负）：纯负样本簇本来就该被正确识别，
    不能因为「不含正样本」就判成不纯。`bucket_precision_exact` / `purity_weighted` 走它。
  - `precision_exact` 只在**含正样本的预测簇**上算，纯负簇不进分母；
    `negative_only_clusters` 单独计数，`mixed_clusters` 才是真脏。
  - `recall_complete` = 真值正样本组的所有成员被同一个预测簇完整装下。
  - 分母为 0 ⇒ `None`（未知 ≠ 0）。

## 可复现

同一批数据跑两遍，除 `elapsed_ms` 外逐题一致；不一致 ⇒ 退出码 2。

用法（仓库根目录）：

    .venv/bin/python scripts/eval_case_clusters.py
    .venv/bin/python scripts/eval_case_clusters.py --dataset evolution
    .venv/bin/python scripts/eval_case_clusters.py --dataset profile
    .venv/bin/python scripts/eval_case_clusters.py --dataset actor
    .venv/bin/python scripts/eval_case_clusters.py --case-type 1 --district 西湖区
    .venv/bin/python scripts/eval_case_clusters.py --text bigram   # 不加载 BGE

⚠️ 合成数据，数字只用于**相对比较**；⛔ 当真实效果对外报。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
for _path in (ROOT, SCRIPTS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from octoever.entity_graph.domain_pack import SimilaritySpec, get_pack
from octoever.entity_graph.similarity import pair_score, weights_from_pack
from octoever.entity_graph.similarity_candidates import build_candidates
from octoever.entity_graph.similarity_features import extract_features

DEFAULT_TRUTH = ROOT / "scripts" / "demo_similarity_truth.json"
EVOLUTION_TRUTH = ROOT / "scripts" / "demo_evolution_truth.json"
PROFILE_TRUTH = ROOT / "scripts" / "demo_case_profile_truth.json"
POSITIVE_KINDS = frozenset({"behavior", "bridge", "evolution"})


def _sort_key(value):
    return (type(value).__name__, value)


def _pair(a, b) -> tuple:
    return tuple(sorted((a, b), key=_sort_key))


def load_truth(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_profile_truth(path: Path) -> dict:
    """画像真值（`demo_case_profile_truth.json`）→ 与 S1 同形的 truth 字典。

    - 正样本 = 三个画像组**组内**的全部对子（组 C 企业财务等）；
    - 硬负例 = 「画像同·手法不同」组内对子；
    - 身份组 / 同名负例只进**闭世界负样本集合**（身份不是相似度维度，
      ⛔ 把「同证件号」当相似度正样本）。
    """
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    ids: set[int] = set()
    positive: set[tuple] = set()
    buckets: list[dict] = []
    for group in raw.get("profile_groups", []):
        members = [int(cid) for cid in group.get("case_ids", [])]
        ids.update(members)
        if len(members) < 2:
            continue
        buckets.append({"id": group["id"], "kind": "behavior",
                        "case_ids": members})
        for i, left in enumerate(members):
            for right in members[i + 1:]:
                positive.add(_pair(left, right))
    hard_raw = (raw.get("hard_negatives", {})
                .get("same_profile_diff_method", {}).get("case_ids", []))
    hard_ids = [int(cid) for cid in hard_raw]
    ids.update(hard_ids)
    hard: set[tuple] = set()
    if len(hard_ids) >= 2:
        buckets.append({"id": "hard_negative_profile", "kind": "negative",
                        "case_ids": hard_ids})
        for i, left in enumerate(hard_ids):
            for right in hard_ids[i + 1:]:
                hard.add(_pair(left, right))
    for group in raw.get("identity_groups", []):
        ids.update(int(cid) for cid in group.get("case_ids", []))
    ids.update(int(cid) for cid in (raw.get("hard_negatives", {})
                                    .get("same_name_diff_idcard", {})
                                    .get("case_ids", [])))
    return {
        "case_ids": sorted(ids),
        "positive_pairs": [list(pair) for pair in sorted(positive)],
        "hard_negative_pairs": [list(pair) for pair in sorted(hard)],
        "buckets": buckets,
    }


def load_actor_truth(path: Path) -> dict:
    """团伙结构真值（`actor_groups`）→ `case_ids` + 分组。

    每组**角色集合与人数档相同**；案件类型/叙事/辖区/时间/金额各不相同，
    ⇒ 其它维度没有系统性信号，组内相似只可能来自 `actor`。
    """
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    ids: set[int] = set()
    groups: list[dict] = []
    for group in raw.get("actor_groups", []):
        members = [int(cid) for cid in group.get("case_ids", [])]
        ids.update(members)
        groups.append({
            "id": group["id"],
            "label": group.get("label", group["id"]),
            "case_ids": members,
            "roles": tuple(int(r) for r in group.get("roles", [])),
            "role_labels": tuple(group.get("role_labels", ())),
            "suspect_count": group.get("suspect_count"),
        })
    if not groups:
        raise ValueError(f"{path} 里没有 actor_groups")
    return {"case_ids": sorted(ids), "groups": groups}


def _empty_bucket() -> dict:
    return {"pairs": 0, "actor_present": 0, "actor_absent": 0,
            "score_ge_eps": 0, "_actor": [], "_score": []}


def _add_pair(bucket: dict, out: dict, eps: float) -> None:
    bucket["pairs"] += 1
    actor = out["dims"].get("actor")
    if actor is None:
        bucket["actor_absent"] += 1
    else:
        bucket["actor_present"] += 1
        bucket["_actor"].append(actor)
    bucket["_score"].append(out["score"])
    if out["score"] >= eps:
        bucket["score_ge_eps"] += 1


def _finish_bucket(bucket: dict) -> dict:
    from statistics import fmean

    actor = bucket.pop("_actor")
    score = bucket.pop("_score")
    bucket["actor_mean"] = round(fmean(actor), 4) if actor else None
    bucket["actor_min"] = round(min(actor), 4) if actor else None
    bucket["actor_max"] = round(max(actor), 4) if actor else None
    bucket["score_mean"] = round(fmean(score), 4) if score else None
    bucket["score_max"] = round(max(score), 4) if score else None
    return bucket


def actor_pair_probe(cases: list[dict], groups: list[dict], params: dict) -> dict:
    """组内 vs 组外的 `actor` 维分布（纯函数，供离线评估与用例）。

    - `within`：同组（角色集合 + 人数档都相同）⇒ actor 应接近 1；
    - `cross`：不同组；其中 `cross_role_disjoint`（角色不相交、人数档相同）
      与 `cross_role_overlap` 分开报，用来验证**角色 Jaccard 真的在起作用**
      （只靠人数档不算团伙结构）。
    - `score_ge_eps` 用完整七维分数：如实报告「团伙结构单独能不能撑过阈值」。
    """
    owner = {cid: g["id"] for g in groups for cid in g["case_ids"]}
    roles = {g["id"]: frozenset(g.get("roles") or ()) for g in groups}
    buckets = {"within": _empty_bucket(), "cross": _empty_bucket(),
               "cross_role_disjoint": _empty_bucket(),
               "cross_role_overlap": _empty_bucket()}
    for i, left in enumerate(cases):
        for right in cases[i + 1:]:
            a, b = int(left["case_id"]), int(right["case_id"])
            if a not in owner or b not in owner:
                continue
            out = pair_score(left, right, weights=params["weights"],
                             dimensions=params["dimensions"])
            same = owner[a] == owner[b]
            _add_pair(buckets["within" if same else "cross"], out, params["eps"])
            if not same:
                overlap = bool(roles[owner[a]] & roles[owner[b]])
                _add_pair(buckets["cross_role_overlap" if overlap
                                  else "cross_role_disjoint"], out, params["eps"])
    return {
        "probe": "actor",
        "eps": params["eps"],
        "groups": [{"id": g["id"], "label": g["label"],
                    "members": len(g["case_ids"]),
                    "roles": list(g["roles"]),
                    "role_labels": list(g["role_labels"]),
                    "suspect_count": g["suspect_count"]} for g in groups],
        **{name: _finish_bucket(bucket) for name, bucket in buckets.items()},
    }


def truth_labels(truth: dict) -> dict:
    """把两套真值收成同一形状：正样本对 / 硬负样本对 / 正样本桶。"""
    evolution = "evolution_pairs" in truth
    positive = {_pair(*p) for p in truth.get(
        "evolution_pairs" if evolution else "positive_pairs", [])}
    hard = {_pair(*p) for p in truth.get(
        "evolution_hard_negative_pairs" if evolution else "hard_negative_pairs", [])}
    overlap = positive & hard
    if overlap:
        raise ValueError(f"真值里同一对既正又负：{sorted(overlap)[:3]}")
    buckets = [b for b in truth.get("buckets", []) if b.get("kind") in POSITIVE_KINDS]
    return {
        "evolution": evolution,
        "positive_pairs": positive,
        "hard_negative_pairs": hard,
        "positive_buckets": buckets,
    }


def pairwise_metrics(pred_edges: list[dict], truth: dict,
                     selected_ids: set) -> dict:
    labels = truth_labels(truth)
    positive = {p for p in labels["positive_pairs"]
                if p[0] in selected_ids and p[1] in selected_ids}
    hard = {p for p in labels["hard_negative_pairs"]
            if p[0] in selected_ids and p[1] in selected_ids}
    pred = {_pair(e["from"], e["to"]) for e in pred_edges
            if e["from"] in selected_ids and e["to"] in selected_ids}

    tp = len(pred & positive)
    fp = len(pred & hard)
    fn = len(positive - pred)
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None and (precision + recall) else None)
    return {
        "labeled_positive": len(positive),
        "labeled_hard_negative": len(hard),
        "predicted": len(pred),
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "predicted_unlabeled": len(pred - positive - hard),
    }


def pairwise_all_metrics(pred_edges: list[dict], truth: dict,
                         selected_ids: set) -> dict:
    """闭世界口径：选中集合内的**所有**未标注对都算负样本。

    真值的 `negative_policy` 就是这么说的——没进 `positive_pairs` 的对不是「不知道」，
    是「同一事件组内不是串并关系」。`pairwise_metrics` 只看标注过的硬负样本，
    会把这部分 FP 藏进 `predicted_unlabeled`（S1 有 38 对）。两个口径都要报，
    不能只报好看的那个。
    """
    labels = truth_labels(truth)
    ids = sorted(selected_ids, key=_sort_key)
    positive = {(a, b) for a, b in labels["positive_pairs"]
                if a in selected_ids and b in selected_ids}
    pred = {_pair(e["from"], e["to"]) for e in pred_edges
            if e["from"] in selected_ids and e["to"] in selected_ids}
    total = len(ids) * (len(ids) - 1) // 2
    tp = len(pred & positive)
    fp = len(pred - positive)
    fn = len(positive - pred)
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None and (precision + recall) else None)
    return {
        "total_pairs": total,
        "positive_pairs": len(positive),
        "negative_pairs": total - len(positive),
        "predicted": len(pred),
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def cluster_metrics(pred_clusters: list[dict], truth: dict,
                    selected_ids: set) -> dict:
    """簇级指标。

    🔴 两个容易写错的点：

    1. **纯负样本簇不是“不纯”**：负样本组本来就是一个真值桶。只看正样本桶会把
       16 个正确的纯簇判成 8 纯 + 8 脏。所以 `bucket_*` 用**全部真值桶**（正+负），
       `precision_exact` 只看“含正样本的预测簇”——纯负簇不进它的分母。
    2. **混入负样本才算 `unknown_clustered_members`**：纯负簇里的成员是已知负样本，
       不是 unknown。
    """
    labels = truth_labels(truth)
    all_buckets = [b for b in truth.get("buckets", []) if b.get("case_ids")]
    positive_ids = {b["id"] for b in labels["positive_buckets"]}
    bucket_members: dict[str, set] = {}
    for bucket in all_buckets:
        members = {cid for cid in bucket["case_ids"] if cid in selected_ids}
        if len(members) >= 2:
            bucket_members[bucket["id"]] = members
    positive_members = {bid: m for bid, m in bucket_members.items()
                        if bid in positive_ids}
    bucket_of = {cid: bid for bid, members in bucket_members.items() for cid in members}
    positive_of = {cid: bid for bid, members in positive_members.items() for cid in members}

    pred: list[tuple[str, list]] = []
    for cluster in pred_clusters:
        members = [m["case_id"] for m in cluster.get("members", [])
                   if m["case_id"] in selected_ids]
        if len(members) >= 2:
            pred.append((cluster["id"], members))

    bucket_exact = 0
    positive_exact = 0
    positive_clusters = 0
    negative_only = 0
    mixed = 0
    bucket_purity_mass = 0.0
    positive_purity_mass = 0.0
    member_total = 0
    clustered: set = set()
    unknown_members = 0
    pred_sets = [set(members) for _cid, members in pred]
    for _cid, members in pred:
        clustered.update(members)
        member_total += len(members)

        all_counts = Counter(bucket_of.get(cid) for cid in members)
        known_all = {key: n for key, n in all_counts.items() if key is not None}
        bucket_purity_mass += ((max(known_all.values()) / len(members))
                               if known_all else 0.0) * len(members)
        if len(known_all) == 1 and sum(known_all.values()) == len(members):
            bucket_exact += 1

        pos_counts = Counter(positive_of.get(cid) for cid in members)
        known_pos = {key: n for key, n in pos_counts.items() if key is not None}
        if not known_pos:
            negative_only += 1
            continue
        positive_clusters += 1
        positive_purity_mass += (max(known_pos.values()) / len(members)) * len(members)
        if len(known_pos) == 1 and sum(known_pos.values()) == len(members):
            positive_exact += 1
        else:
            mixed += 1
            unknown_members += sum(1 for cid in members if cid not in positive_of)

    complete = 0
    any_hit = 0
    for members in positive_members.values():
        if any(members <= hit for hit in pred_sets):
            complete += 1
        if any(len(members & hit) >= 2 for hit in pred_sets):
            any_hit += 1

    precision_exact = positive_exact / positive_clusters if positive_clusters else None
    bucket_precision = bucket_exact / len(pred) if pred else None
    recall_complete = complete / len(positive_members) if positive_members else None
    f1 = None
    if (precision_exact is not None and recall_complete is not None
            and precision_exact + recall_complete > 0):
        f1 = (2 * precision_exact * recall_complete
              / (precision_exact + recall_complete))
    positive_total = sum(len(m) for m in positive_members.values())
    return {
        "truth_buckets": len(positive_members),
        "truth_buckets_all": len(bucket_members),
        "predicted_clusters": len(pred),
        "predicted_members": member_total,
        "precision_exact": precision_exact,
        "bucket_precision_exact": bucket_precision,
        "purity_weighted": (bucket_purity_mass / member_total) if member_total else None,
        "positive_purity_weighted": (positive_purity_mass / member_total
                                     if member_total and positive_clusters else None),
        "recall_complete": recall_complete,
        "recall_any": (any_hit / len(positive_members)) if positive_members else None,
        "f1": f1,
        "coverage": (len(clustered & set(positive_of)) / positive_total
                     if positive_total else None),
        "unknown_clustered_members": unknown_members,
        "negative_only_clusters": negative_only,
        "mixed_clusters": mixed,
        "noise": len(selected_ids - clustered),
    }


def evaluate(cases: list[dict], truth: dict, selected_ids: set,
             params: dict) -> dict:
    pred = build_candidates(cases, **params)
    return {
        "pairwise": pairwise_metrics(pred["edges"], truth, selected_ids),
        "pairwise_all": pairwise_all_metrics(pred["edges"], truth, selected_ids),
        "cluster": cluster_metrics(pred["clusters"], truth, selected_ids),
        "clusters": [
            {
                "id": c["id"], "size": c["size"],
                "cases": [m["case_id"] for m in c["members"]],
                "confidence": c["confidence"], "min_edge": c["min_edge"],
                "cohesion": c["cohesion"],
            }
            for c in pred["clusters"]
        ],
        "noise": pred["noise"],
        "edge_count": pred["edge_count"],
    }


def _fetch_cases(truth_ids: list[int], tenant: str, datasource_id: str) -> dict:
    from sqlalchemy import bindparam, create_engine, inspect, text
    from sqlalchemy.exc import SQLAlchemyError

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    init_meta_db()
    ds = get_datasource_store().get(tenant, datasource_id)
    if not ds:
        raise SystemExit(f"❌ 数据源不存在: {datasource_id}")
    engine = create_engine(compose_db_url(ds))

    def table_cols(table: str) -> set[str]:
        try:
            return {col["name"] for col in inspect(engine).get_columns(table)}
        except SQLAlchemyError:
            return set()

    # 🔴 老库没有经纬度列 ⇒ 显式补 NULL，让 eligible() 降级回区县；
    # 缺列时报错会整批评估跑不起来，而降级是设计行为。
    cols = table_cols("case_info")
    geo = (", c.longitude AS longitude, c.latitude AS latitude"
           if {"longitude", "latitude"} <= cols
           else ", NULL AS longitude, NULL AS latitude")
    # 🆕 v3（B1b）画像取数：与产品路径（`SimilaritySpec.case_profile_sql`）同口径，
    # 缺列/缺表 ⇒ 不选该字段 ⇒ 对应特征 absent（⛔ 补默认值）。
    profile: list[str] = []
    if "victim_count" in cols:
        profile.append("c.victim_count AS victim_count")
    if "suspect_count" in cols:
        profile.append("c.suspect_count AS suspect_count")
    victim_cols = table_cols("case_victim")
    if {"age", "gender"} <= victim_cols:
        profile.append(
            "(SELECT MAX(v.age) FROM case_victim v"
            " WHERE v.case_id=c.case_id AND v.delete_mark=0) AS victim_age")
        profile.append(
            "(SELECT MAX(v.gender) FROM case_victim v"
            " WHERE v.case_id=c.case_id AND v.delete_mark=0) AS victim_gender")
    profile_sql = (", " + ", ".join(profile)) if profile else ""
    sql = text(f"""
        SELECT c.case_id, c.case_type, c.crime_address, c.happen_time,
               c.total_loss_money{geo}{profile_sql},
               COALESCE(
                 (SELECT r.report_content FROM case_report r
                   WHERE r.case_id=c.case_id AND r.delete_mark=0
                   ORDER BY r.report_id LIMIT 1),
                 (SELECT v.victim_desc FROM case_victim v
                   WHERE v.case_id=c.case_id AND v.delete_mark=0
                   ORDER BY v.victim_id LIMIT 1),
                 c.case_summary
               ) AS text
          FROM case_info c
         WHERE c.case_id IN :ids AND c.delete_mark=0
    """).bindparams(bindparam("ids", expanding=True))
    suspect_cols = table_cols("case_suspect")
    roles: dict[int, set[str]] = {}
    with engine.connect() as conn:
        rows = conn.execute(sql, {"ids": truth_ids}).mappings().all()
        if {"case_id", "suspect_role"} <= suspect_cols:
            role_sql = text(
                "SELECT case_id, suspect_role FROM case_suspect "
                "WHERE case_id IN :ids" +
                (" AND delete_mark=0" if "delete_mark" in suspect_cols else "")
            ).bindparams(bindparam("ids", expanding=True))
            for cid, role in conn.execute(role_sql, {"ids": truth_ids}):
                text_role = str(role or "").strip()
                if text_role:
                    roles.setdefault(int(cid), set()).add(text_role)
    out: dict[int, dict] = {}
    for row in rows:
        case = dict(row)
        known = roles.get(int(row["case_id"]))
        if known:
            case["suspect_roles"] = ",".join(sorted(known))
        out[int(row["case_id"])] = case
    return out


async def _run(args) -> int:
    if args.dataset == "profile":
        truth_path = Path(args.truth) if args.truth else PROFILE_TRUTH
        truth = load_profile_truth(truth_path)
    elif args.dataset == "actor":
        truth_path = Path(args.truth) if args.truth else PROFILE_TRUTH
        truth = load_actor_truth(truth_path)
    else:
        truth_path = (Path(args.truth) if args.truth else
                      EVOLUTION_TRUTH if args.dataset == "evolution" else DEFAULT_TRUTH)
        truth = load_truth(truth_path)
    truth_ids = [int(cid) for cid in truth["case_ids"]]

    from seed_demo_case_db import DATASOURCE_ID, TENANT  # scripts/ 已在 sys.path

    row_map = _fetch_cases(truth_ids, args.tenant or TENANT,
                           args.datasource_id or DATASOURCE_ID)
    missing = sorted(set(truth_ids) - set(row_map))
    if args.case_type is not None:
        row_map = {cid: row for cid, row in row_map.items()
                   if int(row["case_type"]) == args.case_type}
    if args.district:
        row_map = {cid: row for cid, row in row_map.items()
                   if args.district in str(row.get("crime_address") or "")}

    cases = []
    for cid in sorted(row_map):
        row = row_map[cid]
        features = extract_features(row, text=row.get("text"))
        if args.district and features["district"] != args.district:
            continue
        cases.append(features)
    if len(cases) < 2:
        raise SystemExit(f"❌ 选中的案件不足 2 起（实际 {len(cases)}）")

    if args.text == "embedding":
        from octoever.embedding import create_embedding_provider

        provider = create_embedding_provider()
        try:
            vectors = await provider.embed([case["text"] for case in cases])
        finally:
            provider.close()
        for case, vector in zip(cases, vectors):
            case["text_vector"] = vector

    pack = get_pack(args.pack)
    spec = pack.similarity or SimilaritySpec()
    dims = tuple(spec.dimensions)
    weights = weights_from_pack(pack)
    if args.no_profile:
        # 消融：把画像两子维拿掉，剩余维按各自权重重新归一（= v2 口径）。
        dims = tuple(d for d in dims if d not in ("target", "actor"))
        total = sum(weights[d] for d in dims)
        weights = {d: weights[d] / total for d in dims}
    params = {
        # 🔴 维度必须跟着 spec 走：v2 起权重是五项，缺这个键 ⇒ 按四维校验直接报「多」。
        "dimensions": dims,
        "weights": weights,
        # 🔴 v4：默认 eps 跟 `--text` 走；显式 `--eps` 仍优先（做阈值扫描用）。
        "eps": (args.eps if args.eps is not None
                else spec.eps_for(args.text)),
        "min_pts": args.min_pts if args.min_pts is not None else spec.min_pts,
        "max_days": args.max_days if args.max_days is not None else spec.max_days,
        "max_space_km": (args.max_space_km if args.max_space_km is not None
                         else spec.max_space_km),
        "max_pairs_per_case": (None if args.max_pairs_per_case == -1
                               else (args.max_pairs_per_case
                                     if args.max_pairs_per_case is not None
                                     else spec.max_pairs_per_case)),
    }
    selected_ids = {c["case_id"] for c in cases}

    t0 = time.perf_counter()
    if args.dataset == "actor":
        # 团伙结构不是「并簇」问题：看的是 `actor` 维在同一结构组内外的分布，
        # 所以不跑 build_candidates，也不出 precision/recall。
        first = actor_pair_probe(cases, truth["groups"], params)
        second = actor_pair_probe(cases, truth["groups"], params)
    else:
        first = evaluate(cases, truth, selected_ids, params)
        second = evaluate(cases, truth, selected_ids, params)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    reproducible = first == second

    summary = {
        "dataset": args.dataset,
        "truth_path": str(truth_path),
        "ablation": "no_profile" if args.no_profile else "full",
        "pack": pack.pack_id,
        "case_count": len(cases),
        "missing_case_ids": missing,
        "params": params,
        **first,
        "reproducible": reproducible,
        "elapsed_ms": elapsed_ms,
    }
    text_out = json.dumps(summary, ensure_ascii=False, indent=2, default=str)
    print(text_out)
    if args.json_out:
        path = Path(args.json_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text_out + "\n", encoding="utf-8")
    if not reproducible:
        print("❌ 两遍结果不一致", file=sys.stderr)
        return 2
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset",
                    choices=("similarity", "evolution", "profile", "actor"),
                    default="similarity")
    ap.add_argument("--no-profile", action="store_true",
                    help="消融：去掉 target/actor 两维（剩余维重新归一 —— 应与 v2 同分）")
    ap.add_argument("--truth", type=Path, default=None)
    ap.add_argument("--case-type", type=int, default=None)
    ap.add_argument("--district", default=None)
    ap.add_argument("--pack", default="public-security")
    ap.add_argument("--tenant", default=None)
    ap.add_argument("--datasource-id", default=None)
    ap.add_argument("--eps", type=float, default=None)
    ap.add_argument("--min-pts", type=int, default=None)
    ap.add_argument("--max-days", type=int, default=None)
    ap.add_argument("--max-space-km", type=float, default=None,
                    help="空间硬门半径；两侧无坐标时自动降级回同区县")
    ap.add_argument("--max-pairs-per-case", type=int, default=None,
                    help="-1 = 不裁；缺省 = 领域包默认")
    ap.add_argument("--text", choices=("embedding", "bigram"), default="embedding")
    ap.add_argument("--json-out", type=Path, default=None)
    args = ap.parse_args()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())

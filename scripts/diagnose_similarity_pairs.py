"""诊断：同类型案件的两两打分分布，解释“为什么只聚出很少簇”。

用法：
    .venv/bin/python scripts/diagnose_similarity_pairs.py --case-type 2 --limit 200

判读：
- `text_mode=bigram` 且 eps=.70 ⇒ 改过叙述后文本分数会明显下降；
- 多数对子卡在 `eligible`（时间/空间/类型门）还是卡在 `score < eps`；
- top 对子的 `absent` 维、各维分数、`weight_used` 是主要原因。
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


def load_cases(tenant: str, datasource_id: str, case_type: int,
               limit: int) -> list[dict]:
    from sqlalchemy import create_engine, text

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    init_meta_db()
    ds = get_datasource_store().get(tenant, datasource_id)
    if not ds:
        raise SystemExit(f"数据源不存在：{tenant}/{datasource_id}")
    engine = create_engine(compose_db_url(ds))
    sql = text("""
        SELECT c.case_id AS case_id, c.case_type AS case_type,
               c.crime_address AS crime_address, c.happen_time AS happen_time,
               c.total_loss_money AS total_loss_money,
               c.victim_count AS victim_count, c.suspect_count AS suspect_count,
               c.scene_type AS scene_type,
               (SELECT MAX(v.age) FROM case_victim v
                 WHERE v.case_id = c.case_id AND v.delete_mark = 0) AS victim_age,
               (SELECT MAX(v.gender) FROM case_victim v
                 WHERE v.case_id = c.case_id AND v.delete_mark = 0) AS victim_gender,
               (SELECT r.report_content FROM case_report r
                 WHERE r.case_id = c.case_id AND r.delete_mark = 0
                 ORDER BY r.report_id LIMIT 1) AS report_content,
               (SELECT v.victim_desc FROM case_victim v
                 WHERE v.case_id = c.case_id AND v.delete_mark = 0
                 ORDER BY v.victim_id LIMIT 1) AS victim_desc
          FROM case_info c
         WHERE c.delete_mark = 0 AND c.case_type = :ctype
         ORDER BY c.case_id LIMIT :limit
    """)
    with engine.connect() as conn:
        rows = [dict(row._mapping) for row in conn.execute(
            sql, {"ctype": case_type, "limit": max(1, int(limit))})]
        roles: dict[int, list[str]] = {}
        ids = [int(row["case_id"]) for row in rows]
        if ids:
            names = ", ".join(f":c{i}" for i in range(len(ids)))
            params = {f"c{i}": cid for i, cid in enumerate(ids)}
            try:
                for cid, role in conn.execute(text(
                        "SELECT case_id, suspect_role FROM case_suspect "
                        f"WHERE delete_mark = 0 AND case_id IN ({names})"),
                        params):
                    if str(role or "").strip():
                        roles.setdefault(int(cid), []).append(str(role))
            except Exception as e:  # noqa: BLE001 —— 角色表不可用不影响其余诊断
                print("角色查询失败（actor 将 absent）：", e)
    for row in rows:
        row["suspect_roles"] = ",".join(roles.get(int(row["case_id"]), []))
    print(f"角色覆盖：{len(roles)}/{len(rows)} 起")
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="default")
    ap.add_argument("--datasource-id", default="ds_4708fa373345")
    ap.add_argument("--case-type", type=int, default=2)
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--space-mode", default="",
                    help="模拟覆盖：radius/district/off（空=按包）")
    ap.add_argument("--max-days", type=int, default=None,
                    help="模拟覆盖时间窗（天）")
    ap.add_argument("--eps", type=float, default=None,
                    help="模拟覆盖 eps")
    ap.add_argument("--with-action", action="store_true",
                    help="同时跑动作指纹抽取（会调模型；有磁盘缓存）")
    ap.add_argument("--with-implicit", action="store_true",
                    help="同时跑隐性特征抽取（会调模型；整批成功才合并）")
    ap.add_argument("--text-source", choices=("raw", "summary"), default="raw",
                    help="文本向量用原文还是规则概要（A/B 用）")
    args = ap.parse_args()

    from octoever.entity_graph import domain_pack, similarity_run
    from octoever.entity_graph.similarity import eligible, pair_score
    from octoever.entity_graph.similarity_features import extract_features

    rows = load_cases(args.tenant, args.datasource_id,
                      args.case_type, args.limit)
    cases = [extract_features(row, text=row.get("report_content")
                              or row.get("victim_desc") or "") for row in rows]
    if args.with_action:
        from octoever.entity_graph import action_features

        batch = asyncio.run(action_features.extract_cases(
            cases, tenant_id=args.tenant, datasource_id=args.datasource_id,
            budget=action_features.action_max_cases() or None))
        action_features.attach_actions(cases, batch["results"])
        print(f"动作抽取：{batch['status']} · extracted={batch['extracted']} "
              f"failed={batch['failed']} cache_hits={batch['cache_hits']} "
              f"llm_calls={batch['llm_calls']}")
    if args.with_implicit:
        from octoever.entity_graph import implicit_features

        def _implicit_progress(done: int, total: int) -> None:
            if done == total or done % 10 == 0:
                print(f"隐性特征进度：{done}/{total}", flush=True)

        batch = asyncio.run(implicit_features.extract_cases(
            cases, tenant_id=args.tenant, datasource_id=args.datasource_id,
            budget=implicit_features.implicit_max_cases() or None,
            on_progress=_implicit_progress))
        merged = implicit_features.merge_method_tokens(cases, batch["results"])
        print(f"隐性特征：{batch['status']} · extracted={batch['extracted']} "
              f"failed={batch['failed']} retries={batch.get('retries')} "
              f"cache_hits={batch['cache_hits']} llm_calls={batch['llm_calls']} "
              f"merged={merged}")
    if args.text_source == "summary":
        from octoever.entity_graph.similarity_candidates import _case_summary

        empty = 0
        for case in cases:
            original = str(case.get("text") or "")
            summary = _case_summary(original)
            if not summary:
                empty += 1
                summary = original
            case["text"] = summary
        print(f"文本来源：规则概要（空 {empty}/{len(cases)} 起回退原文）")
    text_mode, note = asyncio.run(similarity_run._attach_vectors(cases))
    spec = domain_pack.get_pack("public-security").similarity
    sample = cases[0] if cases else {}
    scenario = spec.scenario_for(sample)
    weights = spec.weights_for(sample)
    default_eps = (scenario.eps_embedding if (scenario and text_mode == "embedding"
                                              and scenario.eps_embedding is not None)
                   else scenario.eps_bigram if (scenario and text_mode != "embedding"
                                                and scenario.eps_bigram is not None)
                   else spec.eps_for(text_mode))
    eps = args.eps if args.eps is not None else default_eps
    max_days = (args.max_days if args.max_days is not None
                else scenario.max_days if scenario and scenario.max_days is not None
                else spec.max_days)
    space_mode = (args.space_mode or scenario.space_mode
                  if scenario and scenario.space_mode else
                  args.space_mode or spec.space_mode)

    total = eligible_n = scored_n = 0
    scores = []
    dims_sum: dict[str, float] = {}
    dims_n: dict[str, int] = {}
    absent_count: dict[str, int] = {}
    top = []
    for i, a in enumerate(cases):
        for b in cases[i + 1:]:
            total += 1
            if not eligible(a, b, max_days=max_days,
                            max_space_km=spec.max_space_km,
                            space_mode=space_mode,
                            type_gate_mode=spec.type_gate_mode):
                continue
            eligible_n += 1
            out = pair_score(a, b, weights=weights,
                             dimensions=spec.dimensions,
                             enforce_min_coverage=spec.enforce_min_coverage)
            scores.append(out["score"])
            if out["score"] >= eps:
                scored_n += 1
            for key, value in (out["dims"] or {}).items():
                if value is None:
                    absent_count[key] = absent_count.get(key, 0) + 1
                    continue
                dims_sum[key] = dims_sum.get(key, 0.0) + float(value)
                dims_n[key] = dims_n.get(key, 0) + 1
            top.append((out["score"], a.get("case_id"), b.get("case_id"),
                        out["dims"], out["absent"], out["weight_used"]))
    top.sort(key=lambda item: -item[0])
    scores.sort()
    print(f"类型 {args.case_type}：{len(cases)} 起，scenario="
          f"{scenario.id if scenario else 'default'}，text_mode={text_mode}，"
          f"text_source={args.text_source}，"
          f"eps={eps}，max_days={max_days}，space_mode={space_mode}")
    print(f"权重 {weights}")
    print(f"对子 {total} · 过硬门 {eligible_n} · 过 eps {scored_n}")
    if scores:
        print(f"分数 min/median/max = {scores[0]:.3f} / "
              f"{scores[len(scores)//2]:.3f} / {scores[-1]:.3f}")
        print("分数分布（≥ 阈值 的对子数）：")
        for threshold in (0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.90):
            count = sum(1 for score in scores if score >= threshold)
            print(f"  ≥ {threshold:.2f}: {count}")
    print("各维均值（仅参与的对子）：")
    for key in (spec.dimensions or ()):
        mean = (dims_sum.get(key, 0.0) / dims_n[key]) if dims_n.get(key) else 0.0
        print(f"  {key}: 均值 {mean:.3f} · absent {absent_count.get(key, 0)}")
    print("Top 对子：")
    for score, a, b, dims, absent, weight_used in top[:max(1, args.top)]:
        print(f"  {score:.3f}  #{a} ~ #{b}  weight_used={weight_used:.3f} "
              f"absent={absent} dims={dims}")
    if note:
        print("文本降级说明：", note)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

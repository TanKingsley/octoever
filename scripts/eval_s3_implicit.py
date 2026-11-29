"""S3 隐性特征抽取 · 真实模型首跑评估（**付费调用**，需授权后手工跑）。

## 金标从哪来（也是它的边界）

金标 = `seed_demo_similarity_cases.py` 里各场景**设计意图**推出的七维取值，
⛔ 不是人工逐条标注。所以：

- 口径**偏严**：模型抽出「设计里没写但文本支持」的特征记为多余项，
  会低估精确率；漏抽记 misses，召回是硬指标。
- 只对**文本里明确支持**的维度立金标（如「任务APP」⇒ 虚假APP；
  只写「转账」不立 rhythm），避免把设计者的推断当成模型必须命中的真值。
- 每个维度给一组**可接受取值**（枚举里同样说得通的都算命中），
  如「婚恋交友→ 诱导投资」接受 `婚恋交友` / `投资理财`。

## 它回答什么

1. 抽成率与失败率（`status` 分布）；2. 七维各自召回；3. 多余项分布（看混淆）；
4. 耗时与调用次数（成本按 `wrap_llm` 落账）。

用法：

    .venv/bin/python scripts/eval_s3_implicit.py            # 全 58 起
    .venv/bin/python scripts/eval_s3_implicit.py --limit 12 # 先跑一小批
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from seed_demo_similarity_cases import build_plan  # noqa: E402

from octoever.entity_graph import implicit_features as IM  # noqa: E402

#: `profile → {维度: 可接受取值}`。缺的维度**不立金标**（既不计召回，也不判多余）。
GOLD: dict[str, dict[str, tuple[str, ...]]] = {
    # ── 行为正样本 ──────────────────────────────────────────────
    "pt_task_app": {
        "script": ("刷单返利",),
        "channel": ("社交软件", "其他"),
        "tool": ("虚假APP",),
        "rhythm": ("逐步加码",),
    },
    "pt_refund_share": {
        "script": ("冒充客服",),
        "channel": ("电话",),
        "tool": ("屏幕共享",),
    },
    "pt_stock_group": {
        "script": ("投资理财",),
        "channel": ("社交软件",),
        "tool": ("虚假APP",),
        "pressure": ("盈利截图",),
    },
    "pt_police_safe": {
        "script": ("冒充公检法",),
        "channel": ("电话",),
        "tool": ("伪造公文",),
        "pressure": ("保密恐吓",),
    },
    "pt_loan_freeze": {
        "script": ("贷款代办",),
        "channel": ("短信",),
        "tool": ("木马链接", "虚假APP"),
        "rhythm": ("逐步加码",),
    },
    "pt_romance_invest": {
        "script": ("婚恋交友", "投资理财"),
        "channel": ("婚恋APP",),
        "tool": ("虚假APP",),
        "pressure": ("情感操控",),
    },
    # ── 弱桥接 ────────────────────────────────────────────────
    "pt_game_account": {
        "script": ("游戏交易", "其他"),
        "channel": ("游戏平台", "社交软件"),
        "escape": ("拉黑失联",),
    },
    "pt_second_hand": {
        "script": ("二手交易",),
        "channel": ("二手平台", "社交软件"),
        "escape": ("拉黑失联",),
    },
    # ── 同类型负样本（手法不同才是关键差异）───────────────────────
    "neg_like_reward": {
        "script": ("其他",),
        "channel": ("社交软件", "其他"),
        "escape": ("拉黑失联",),
    },
    "neg_parcel_link": {
        "script": ("冒充客服",),
        "channel": ("短信",),
        "tool": ("木马链接",),
        "rhythm": ("多次小额",),
    },
    "neg_private_equity": {
        "script": ("投资理财",),
        "channel": ("线下",),
        "escape": ("拉黑失联",),
    },
    "neg_gift_card": {
        "script": ("冒充公检法",),
        "channel": ("短信",),
    },
    "neg_credit_card": {
        "script": ("贷款代办", "其他"),
        "escape": ("拉黑失联",),
    },
    "neg_same_sex_gamble": {
        "script": ("其他",),
        "channel": ("社交软件",),
    },
    # ── 桥接负样本 ────────────────────────────────────────────
    "neg_game_topup": {
        "script": ("游戏交易", "其他"),
        "channel": ("游戏平台", "社交软件"),
        "escape": ("拉黑失联",),
    },
    "neg_luxury_deposit": {
        "script": ("冒充客服", "二手交易"),
        "channel": ("二手平台",),
        "escape": ("拉黑失联",),
    },
}


def _cases() -> list[dict]:
    plan = build_plan()
    out = []
    for c in plan["cases"]:
        out.append({
            "case_id": c["case_id"], "profile": c["profile"],
            "group": c["group_id"], "kind": c["kind"],
            "text": c["narrative"],
        })
    return out


def _score(case: dict, result: dict) -> tuple[list, list, list, list]:
    """`(命中, 漏抽, 与金标冲突, 无金标维度)`。

    最后一类是**判不了**而不是错：该维度这条场景没立金标（如只写一次转账
    的场景不立「金额节奏」），抽出来既不奖也不罚。
    """
    gold = GOLD[case["profile"]]
    got: dict[str, set[str]] = defaultdict(set)
    for f in result.get("features") or []:
        got[f["key"]].add(f["value"])
    hits, miss, extras, unjudged = [], [], [], []
    for dim, accept in gold.items():
        vals = got.get(dim, set())
        if vals & set(accept):
            hits.append(dim)
        else:
            miss.append((dim, "/".join(accept), "/".join(sorted(vals)) or "—"))
    for dim, vals in got.items():
        if dim not in gold:
            for value in sorted(vals):
                unjudged.append((dim, value))
            continue
        accept = set(gold[dim])
        for value in sorted(vals):
            if value not in accept:
                extras.append((dim, value))
    return hits, miss, extras, unjudged


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--timeout", type=float, default=45.0)
    ap.add_argument("--save", default="data/s3_eval_last.json")
    ap.add_argument("--rescore", action="store_true",
                    help="读上次保存的模型输出重算（⛔ 不再调用模型）")
    args = ap.parse_args()

    all_cases = _cases()
    model = "?"
    if args.rescore:
        saved = json.loads(Path(args.save).read_text("utf-8"))
        keep = set(saved["cases"])
        cases = [c for c in all_cases if c["case_id"] in keep]
        results_map = {r["case_id"]: r for r in saved["results"]}
        batch = {
            "results": [results_map[c["case_id"]] for c in cases],
            "llm_calls": saved.get("llm_calls", 0),
            "cache_hits": saved.get("cache_hits", 0),
        }
        elapsed = saved.get("elapsed_s", 0)
        model = saved.get("model", "?")
    else:
        cases = all_cases[: args.limit] if args.limit else all_cases
        IM.clear_cache()
        from octoever.llm.langchain_agent import _build_llm

        llm = _build_llm(temperature=0.0, cost_label="investigation")
        model = IM._model_name(llm)
        t0 = time.perf_counter()
        batch = await IM.extract_cases(cases, llm=llm, budget=None,
                                       timeout=args.timeout)
        elapsed = time.perf_counter() - t0
        Path(args.save).parent.mkdir(parents=True, exist_ok=True)
        Path(args.save).write_text(json.dumps({
            "model": model, "elapsed_s": round(elapsed, 1),
            "llm_calls": batch["llm_calls"], "cache_hits": batch["cache_hits"],
            "cases": [c["case_id"] for c in cases],
            "results": batch["results"],
        }, ensure_ascii=False), "utf-8")

    results = {c["case_id"]: r for c, r in zip(cases, batch["results"], strict=True)}
    hit_n = gold_n = 0
    per_dim_hit: Counter = Counter()
    per_dim_gold: Counter = Counter()
    extras: Counter = Counter()
    unjudged: Counter = Counter()
    misses: list[tuple] = []
    per_profile: dict[str, dict] = defaultdict(
        lambda: {"hit": 0, "gold": 0, "extra": 0})

    for case in cases:
        r = results[case["case_id"]]
        if r.get("status") != "ok":
            for dim in GOLD[case["profile"]]:
                per_dim_gold[dim] += 1
                per_profile[case["profile"]]["gold"] += 1
            continue
        hits, miss, extra, free = _score(case, r)
        hit_n += len(hits)
        gold_n += len(hits) + len(miss)
        for dim in hits:
            per_dim_hit[dim] += 1
        for dim in GOLD[case["profile"]]:
            per_dim_gold[dim] += 1
        for dim, want, got in miss:
            misses.append((case["case_id"], case["profile"], dim, want, got))
        for dim, value in extra:
            extras[(dim, value)] += 1
        for dim, value in free:
            unjudged[(dim, value)] += 1
        p = per_profile[case["profile"]]
        p["hit"] += len(hits)
        p["gold"] += len(hits) + len(miss)
        p["extra"] += len(extra)

    status = Counter(r.get("status") for r in batch["results"])
    reasons = Counter(r.get("reason") for r in batch["results"] if r.get("reason"))
    feats = sum(len(r.get("features") or []) for r in batch["results"])
    dropped = sum(int(r.get("dropped") or 0) for r in batch["results"])

    print(f"模型 {model} · 案件 {len(cases)} · 耗时 {elapsed:.1f}s "
          f"· 调用 {batch['llm_calls']} · 缓存命中 {batch['cache_hits']}")
    print(f"状态 {dict(status)}  原因 {dict(reasons)}")
    print(f"抽出特征 {feats} 条 · 被丢弃 {dropped} 条 · 平均每案 {feats / max(1, len(cases)):.2f}")
    print(f"金标召回 {hit_n}/{gold_n} = {hit_n / max(1, gold_n):.1%}")
    print("\n每维召回：")
    for dim in IM.IMPLICIT_KEYS:
        if per_dim_gold[dim]:
            print(f"  {dim:<9} {IM.IMPLICIT_SCHEMA[dim][0]:<5} "
                  f"{per_dim_hit[dim]}/{per_dim_gold[dim]} = "
                  f"{per_dim_hit[dim] / per_dim_gold[dim]:.0%}")
    print("\n各场景：")
    for prof, s in sorted(per_profile.items(), key=lambda kv: kv[1]["hit"] / max(1, kv[1]["gold"])):
        print(f"  {prof:<20} 召回 {s['hit']}/{s['gold']}  多余 {s['extra']}")
    print(f"\n漏抽 {len(misses)} 项：")
    for cid, prof, dim, want, got in misses:
        print(f"  #{cid} {prof:<20} {dim:<9} 期望 {want:<12} 实得 {got}")
    print(f"\n与金标冲突的取值（该维度立了金标但抽成了别的）共 {sum(extras.values())} 条：")
    for (dim, value), n in extras.most_common(25):
        print(f"  {dim:<9} {value:<10} ×{n}")
    print(f"\n无金标维度（判不了，不奖不罚）共 {sum(unjudged.values())} 条：")
    for (dim, value), n in unjudged.most_common(15):
        print(f"  {dim:<9} {value:<10} ×{n}")
    print("\nSUMMARY " + json.dumps({
        "model": model, "cases": len(cases), "elapsed_s": round(elapsed, 1),
        "status": dict(status), "reasons": dict(reasons), "features": feats,
        "dropped": dropped, "recall": f"{hit_n}/{gold_n}",
        "gold_rate": round(hit_n / max(1, gold_n), 3),
        "conflicts": sum(extras.values()), "unjudged": sum(unjudged.values()),
        "llm_calls": batch["llm_calls"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

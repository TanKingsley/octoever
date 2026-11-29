"""S8c 案例知识检索评估：recall@k / MRR 的**纯装置**（replay）。

## 它是什么，不是什么

- **是**：题库（query + 相关条目 id）+ 排名文件（题 id → 召回顺序）⇒ 指标。
  零模型、零数据库、零随机性 ⇒ 同一个排名跑两遍逐字节一致。
- **不是**：评分器。`evaluate` 只消费排名；真检索由 `collect_rankings`
  （S8c-2）经调用方注入的 `search_fn` 采集 —— 本模块自己**不建 KB、不调模型**。
  采集器只是把「真检索」接上装置；真实基线仍要人工授权跑一次才有数字。

## 三态纪律（与 S5/S8b 同一条）

- 题库里有题**没标注** `relevant` ⇒ 加载即 `ValueError`：没标注的题**不进分母**，
  更⛔ 当负样本（把「不知道」算成「不相关」会虚高 precision / 压低 recall 的解释力）。
- 排名文件**缺**这道题 ⇒ 该题 `evaluated=False`，**⛔ 记 0 分**；宏平均分母只算
  评过的题，另报 `n_missing_rankings` 与覆盖率。缺排名是「没跑」，不是「全没召回」。
- 排名里出现题库没见过的条目 id ⇒ 只算未命中，不报错（检索本来会召回噪声）。
- 分母为 0 ⇒ `None`（未知 ≠ 0）。

## 指标口径

- **recall@k** = |相关 ∩ 前 k 条| / |相关|（按题目算，再对题目做宏平均）。
- **RR@K** = 第一条相关结果排名的倒数；K 内没有 ⇒ `0.0`；没评过 ⇒ `None`。
  汇总的 `mrr` 是这些 RR 的宏平均。
- **宏平均**：每题等权，⛔ 按相关条数加权（否则一条大题绑架整份基线）。
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

#: 默认截断点。S8b 的检索默认 `top_k=5` ⇒ 5 是产品口径的锚。
DEFAULT_CUTOFFS = (1, 3, 5)


def _unique(values) -> list[str]:
    """去空、去重、保序（条目 id / 题 id 都是字符串）。"""
    out: list[str] = []
    seen: set[str] = set()
    for value in values or []:
        text = str(value or "").strip()
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def load_questions(raw) -> list[dict]:
    """校验题库。支持 JSON 数组或 `{"questions": [...]}`。"""
    if isinstance(raw, dict):
        raw = raw.get("questions")
    if not isinstance(raw, list) or not raw:
        raise ValueError("题库必须是非空数组（或含 questions 数组的对象）")
    out: list[dict] = []
    for index, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            # 调用方（CLI / 测试）统一把 ValueError 当「数据错」处理
            raise ValueError(f"第 {index} 题不是对象")  # noqa: TRY004
        qid = str(item.get("id") or f"q{index}").strip()
        query = str(item.get("query") or "").strip()
        if not query:
            raise ValueError(f"第 {index} 题（{qid}）缺 query")
        relevant = _unique(item.get("relevant"))
        if not relevant:
            raise ValueError(
                f"第 {index} 题（{qid}）没有 relevant —— 未标注的题不进分母，⛔ 当负样本")
        out.append({"id": qid, "query": query, "relevant": relevant})
    ids = [q["id"] for q in out]
    if len(set(ids)) != len(ids):
        raise ValueError("题 id 重复（排名文件按 id 对号，重复会静默覆盖）")
    return out


def load_rankings(raw) -> dict[str, list[str]]:
    """`{题 id: [条目 id, …]}` ⇒ 去重后的顺序表。"""
    if not isinstance(raw, dict):
        raise ValueError("排名文件必须是对象：{题 id: [条目 id, …]}")  # noqa: TRY004
    return {str(k): _unique(v) for k, v in raw.items()}


def recall_at_k(relevant, retrieved, k: int) -> float | None:
    """前 `k` 条里命中了多少相关条目。`k<1` / 无相关 ⇒ `None`（未知 ≠ 0）。"""
    rel = set(_unique(relevant))
    if not rel or int(k) < 1:
        return None
    hits = set(_unique(retrieved)[:int(k)]) & rel
    return len(hits) / len(rel)


def reciprocal_rank(relevant, retrieved, k: int) -> float | None:
    """第一条相关结果的名次倒数（只看前 `k` 条）。没评过 ⇒ `None`，k 内没命中 ⇒ 0。"""
    rel = set(_unique(relevant))
    if not rel or int(k) < 1:
        return None
    for rank, doc_id in enumerate(_unique(retrieved)[:int(k)], 1):
        if doc_id in rel:
            return 1.0 / rank
    return 0.0


def evaluate(questions: list[dict], rankings: dict[str, list[str]],
             cutoffs=DEFAULT_CUTOFFS) -> dict:
    """逐题算 recall@k / RR@K，再对**评过的题**做宏平均。"""
    ks = sorted({int(k) for k in cutoffs if int(k) >= 1})
    if not ks:
        raise ValueError("截断点里至少要有一个 ≥1 的 k")
    rows: list[dict] = []
    for question in questions:
        base = {"id": question["id"], "query": question["query"],
                "n_relevant": len(question["relevant"])}
        if question["id"] not in rankings:
            rows.append({**base, "evaluated": False, "reason": "missing_ranking",
                         "recall": {k: None for k in ks}, "rr": None})
            continue
        got = rankings[question["id"]]
        rows.append({
            **base, "evaluated": True, "reason": "",
            "recall": {k: recall_at_k(question["relevant"], got, k) for k in ks},
            "rr": reciprocal_rank(question["relevant"], got, max(ks)),
        })
    evaluated = [r for r in rows if r["evaluated"]]

    def _mean(values):
        clean = [v for v in values if v is not None]
        return sum(clean) / len(clean) if clean else None

    summary = {
        "n_questions": len(rows),
        "n_evaluated": len(evaluated),
        "n_missing_rankings": len(rows) - len(evaluated),
        "coverage": (len(evaluated) / len(rows)) if rows else None,
        "ks": ks,
        "recall": {k: _mean([r["recall"][k] for r in evaluated]) for k in ks},
        "mrr": _mean([r["rr"] for r in evaluated]),
    }
    return {"summary": summary, "rows": rows}


async def collect_rankings(questions: list[dict], search_fn, *,
                           top_k: int = 5) -> dict:
    """用**真检索**给每题生成排名（S8c-2 采集器）。

    `search_fn` 必须由调用方**绑定空间**（`search_fn(query=…, top_k=…) ⇒ dict`）；
    装置⛔ 接受 tenant_id / kb_id 参数 —— 检索 scope 只能在服务端固定。

    🔴 **没查成 ≠ 0 召回**：`ok is not True`（`disabled` / `kb_not_configured` /
    `retrieve_failed`）或抛异常 ⇒ 这题**不写排名键**（`evaluate` 视同「没跑」），
    原因计数进 `report.reasons`；⛔ 写 `[]`（那会被当成「检索过且一条都没中」）。
    🔴 合法空结果（`ok:true, items:[]`）**照写 `[]`** —— 那是真的 0 召回。
    """
    rankings: dict[str, list[str]] = {}
    report = {"n_questions": len(questions), "ok": 0, "degraded": 0,
              "error": 0, "reasons": {}, "coverage": None}
    for question in questions:
        try:
            result = await search_fn(query=question["query"], top_k=top_k)
        except Exception as e:  # noqa: BLE001 —— 单题失败不能让整批没有基线
            report["error"] += 1
            report["reasons"]["exception"] = report["reasons"].get("exception", 0) + 1
            logger.warning("S8c 采集：题 %s 检索抛异常：%s", question["id"], e)
            continue
        if not isinstance(result, dict) or result.get("ok") is not True:
            report["degraded"] += 1
            reason = "unknown"
            if isinstance(result, dict):
                degraded = result.get("degraded")
                if isinstance(degraded, dict):
                    reason = str(degraded.get("reason") or "") or "unknown"
            report["reasons"][reason] = report["reasons"].get(reason, 0) + 1
            continue
        items = result.get("items")
        ids = [str(it.get("entry_id") or "") for it in (items or [])
               if isinstance(it, dict)]
        rankings[question["id"]] = _unique(ids)
        report["ok"] += 1
    if report["n_questions"]:
        report["coverage"] = report["ok"] / report["n_questions"]
    return {"rankings": rankings, "report": report}


def run_files(questions_path: Path, rankings_path: Path,
              cutoffs=DEFAULT_CUTOFFS) -> dict:
    """读两文件 → 校验 → 评估。坏 JSON / 坏形状一律 `ValueError`（⛔ 半截基线）。"""
    try:
        questions_raw = json.loads(Path(questions_path).read_text("utf-8"))
        rankings_raw = json.loads(Path(rankings_path).read_text("utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError(f"读题库/排名失败：{e}") from e
    return evaluate(load_questions(questions_raw), load_rankings(rankings_raw),
                    cutoffs=cutoffs)


def render_table(result: dict) -> str:
    """人读表格：每题的命中情况 + 汇总（缺排名的题单独标出来）。"""
    summary = result["summary"]
    ks = summary["ks"]
    head = "题 id | 相关 | " + " | ".join(f"R@{k}" for k in ks) + " | RR"
    lines = [head, "--- | ---: | " + " | ".join("---:" for _ in ks) + " | ---:"]

    def fmt(value):
        return "—" if value is None else f"{value:.3f}"

    for row in result["rows"]:
        if not row["evaluated"]:
            lines.append(f"{row['id']} | {row['n_relevant']} | "
                         + " | ".join("未跑" for _ in ks) + " | 未跑")
            continue
        lines.append(f"{row['id']} | {row['n_relevant']} | "
                     + " | ".join(fmt(row["recall"][k]) for k in ks)
                     + f" | {fmt(row['rr'])}")
    lines.append("")
    lines.append(f"题数 {summary['n_questions']} · 已评 {summary['n_evaluated']}"
                 f" · 缺排名 {summary['n_missing_rankings']}"
                 f" · 覆盖率 {fmt(summary['coverage'])}")
    lines.append("宏平均：" + " · ".join(
        [f"R@{k} {fmt(summary['recall'][k])}" for k in ks]
        + [f"MRR {fmt(summary['mrr'])}"]))
    return "\n".join(lines)

"""S4 兜底维：只对 **eps 附近的候选边**调 LLM 精判，作为可配置的兜底证据。

设计意图（用户 2026-12-02 确认）：
- 五槽位是主证据，但不可能枚举全部信号；
- 对确定性分数落在 `eps ± margin` 的边，用 S4 判 same/different；
- `same` ⇒ 按 `fallback_weight` 抬分（并保证过 eps），`different` ⇒ 删边，
  `uncertain`/失败 ⇒ 保留原分（失败不是否定）；
- 只判**簇边缘**，不重跑全量两两组合；默认最多 100 对，避免成本失控。

⛔ 不把 LLM 判断当成事实写入证据链：只在边载荷留 `fallback` 审计字段。
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

__all__ = ["refine", "switch"]

logger = logging.getLogger(__name__)


def _settings():
    from ..config import settings
    return settings


def switch() -> bool:
    return bool(getattr(_settings(), "entity_graph_similarity_fallback", True))


def _margin() -> float:
    try:
        value = float(getattr(
            _settings(), "entity_graph_similarity_fallback_margin", 0.05))
    except (TypeError, ValueError):
        value = 0.05
    return max(0.0, min(0.30, value))


def _weight() -> float:
    try:
        value = float(getattr(
            _settings(), "entity_graph_similarity_fallback_weight", 0.10))
    except (TypeError, ValueError):
        value = 0.10
    return max(0.0, min(0.30, value))


def _max_pairs() -> int:
    try:
        value = int(getattr(
            _settings(), "entity_graph_similarity_fallback_max_pairs", 100))
    except (TypeError, ValueError):
        value = 100
    return max(1, min(500, value))


def _concurrency() -> int:
    try:
        value = int(getattr(
            _settings(), "entity_graph_similarity_fallback_concurrency", 5))
    except (TypeError, ValueError):
        value = 5
    return max(1, min(10, value))


async def refine(cases: list[dict], edges: list[dict], *, eps: float,
                 tenant_id: str = "", datasource_id: str = "",
                 username: str = "", llm: Any = None,
                 timeout: float = 30.0, on_progress=None) -> dict:
    """只精判 eps 附近的边；返回 `{edges, stats}`，失败一律保留原边。"""
    from . import similarity_llm

    if not edges or not switch():
        return {"edges": edges, "stats": {"status": "off", "judged": 0,
                                          "same": 0, "different": 0,
                                          "uncertain": 0, "llm_calls": 0}}
    margin = _margin()
    weight = _weight()
    near: list[dict] = []
    for edge in edges:
        try:
            score = float(edge.get("score") or 0.0)
        except (TypeError, ValueError):
            continue
        if score > 0 and abs(score - eps) <= margin:
            near.append(edge)
    near.sort(key=lambda e: (abs(float(e.get("score") or 0) - eps),
                             -float(e.get("score") or 0)))
    near = near[:_max_pairs()]
    if not near:
        return {"edges": edges, "stats": {"status": "ok", "judged": 0,
                                          "same": 0, "different": 0,
                                          "uncertain": 0, "llm_calls": 0}}
    if callable(on_progress):
        on_progress(0, len(near))

    if llm is None:
        from ..cost.store import RECORD_TYPE_INVESTIGATION
        from ..llm.langchain_agent import _build_llm

        llm = _build_llm(temperature=0.0, cost_label="investigation",
                         cost_username=username,
                         record_type=RECORD_TYPE_INVESTIGATION)
    by_id = {str(c.get("case_id")): c for c in cases}
    sem = asyncio.Semaphore(_concurrency())
    judged = same = different = uncertain = llm_calls = 0
    done = 0

    async def _one(edge: dict) -> None:
        nonlocal judged, same, different, uncertain, llm_calls, done
        a = by_id.get(str(edge.get("from")))
        b = by_id.get(str(edge.get("to")))
        if a is None or b is None:
            uncertain += 1
            done += 1
            return
        async with sem:
            try:
                out = await similarity_llm.judge_pair(
                    a, b, tenant_id=tenant_id, datasource_id=datasource_id,
                    llm=llm, username=username, timeout=timeout)
            except Exception as exc:  # noqa: BLE001 —— 失败不是否定
                logger.warning("兜底精判失败（%s~%s）：%s",
                               a.get("case_id"), b.get("case_id"), exc)
                out = {"judgement": "uncertain", "confidence": 0.0,
                       "cache_hit": False, "reason": "llm_error"}
        judged += 1
        if not out.get("cache_hit"):
            llm_calls += 1
        judgement = str(out.get("judgement") or "uncertain")
        edge["fallback"] = {
            "judgement": judgement,
            "confidence": float(out.get("confidence") or 0.0),
            "reason": str(out.get("reason") or ""),
        }
        if judgement == "same":
            same += 1
            base = float(edge.get("score") or 0.0)
            boosted = base + weight * (1.0 - base) * float(
                out.get("confidence") or 1.0)
            # 兜底判断为同一 ⇒ 至少让它有机会过 eps（否则这一维没有意义）。
            edge["score"] = min(1.0, max(boosted, min(1.0, eps + 0.005)))
        elif judgement == "different":
            different += 1
            edge["score"] = 0.0
        else:
            uncertain += 1
        done += 1
        if callable(on_progress):
            on_progress(done, len(near))

    await asyncio.gather(*(_one(edge) for edge in near))
    return {"edges": edges, "stats": {
        "status": "ok", "judged": judged, "same": same,
        "different": different, "uncertain": uncertain,
        "llm_calls": llm_calls,
    }}

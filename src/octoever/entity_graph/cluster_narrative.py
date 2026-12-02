"""簇级模型说明：对**聚出来的簇**生成 150~300 字「为什么判为串案线索」。

为什么单独一段：
- 规则模板只能按固定顺序复述维度，簇一多就读起来千篇一律；
- 簇数量远小于案件数（通常几十个），一次运行只调几十次模型，成本可接受；
- 失败/超时/超预算 ⇒ **不写 narrative**，前端回退现有规则文案，⛔ 阻断研判。

缓存键含：模型 / prompt 版本 / spec 指纹 / 簇的事实摘要；同一簇重复查看或同口径
重跑时直接命中 Redis（`feature_cache`）。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from typing import Any

from . import feature_cache

__all__ = ["PROMPT_VERSION", "generate", "switch"]

logger = logging.getLogger(__name__)
PROMPT_VERSION = "cluster-narrative-v1"
DEFAULT_TIMEOUT = 45.0
MAX_CHARS = 320
MIN_CHARS = 100


def _settings():
    from ..config import settings
    return settings


def switch() -> bool:
    return bool(getattr(_settings(),
                        "entity_graph_similarity_cluster_narrative", True))


def _max_clusters() -> int:
    return max(0, int(getattr(
        _settings(), "entity_graph_similarity_cluster_narrative_max_clusters", 100)))


def _concurrency() -> int:
    try:
        value = int(getattr(
            _settings(), "entity_graph_similarity_cluster_narrative_concurrency", 5))
    except (TypeError, ValueError):
        value = 5
    return max(1, min(10, value))


def _model_name(llm: Any) -> str:
    for attr in ("model_name", "model"):
        value = getattr(llm, attr, "") or ""
        if value:
            return str(value)
    return "default"


def _content_text(resp: Any) -> str:
    content = getattr(resp, "content", resp)
    if isinstance(content, list):
        return "".join(part.get("text", "") if isinstance(part, dict) else str(part)
                       for part in content)
    return str(content or "")


def _facts(cluster: dict) -> dict:
    """只给模型**已经算好的事实**，⛔ 原文/证据之外的猜测。"""
    evidence = []
    absent = []
    for e in (cluster.get("evidence") or []):
        if not isinstance(e, dict):
            continue
        score = e.get("score")
        if score is None:
            absent.append(str(e.get("label") or e.get("key") or ""))
            continue
        evidence.append({
            "label": str(e.get("label") or e.get("key") or ""),
            "weight": round(float(e.get("weight") or 0), 4),
            "score": round(float(score), 4),
        })
    from .implicit_features import mask_case_text

    briefs = []
    for m in (cluster.get("member_briefs") or [])[:6]:
        if not isinstance(m, dict):
            continue
        briefs.append({
            "time": str(m.get("time") or "")[:16],
            "place": str(m.get("place") or "")[:40],
            "summary": mask_case_text(str(m.get("summary") or ""))[:120],
        })
    return {
        "title": str(cluster.get("title") or "")[:40],
        "size": int(cluster.get("size") or 0),
        "confidence": round(float(cluster.get("confidence") or 0), 4),
        "cohesion": round(float(cluster.get("cohesion") or 0), 4),
        "case_type_group": str(cluster.get("case_type_group") or ""),
        "case_types": list(cluster.get("case_types") or [])[:10],
        "methods": list(cluster.get("methods") or [])[:5],
        "shared_phrases": list(cluster.get("shared_phrases") or [])[:4],
        "evidence": evidence,
        "absent": [x for x in absent if x][:4],
        "districts": list(cluster.get("districts") or [])[:3],
        "streets": list(cluster.get("streets") or [])[:3],
        "time_buckets": list(cluster.get("time_buckets") or [])[:3],
        "time_from": str(cluster.get("time_from") or "")[:16],
        "time_to": str(cluster.get("time_to") or "")[:16],
        "longest_chain": int(cluster.get("longest_chain") or 0),
        "member_briefs": briefs,
    }


def _cache_key(facts: dict, model: str, spec_fingerprint: str) -> str:
    raw = json.dumps({
        "prompt": PROMPT_VERSION, "model": model,
        "spec": spec_fingerprint, "facts": facts,
    }, sort_keys=True, ensure_ascii=False)
    return "eg:cluster_narrative:" + hashlib.sha256(
        raw.encode("utf-8")).hexdigest()[:40]


def _clean(text: str) -> str:
    body = " ".join(str(text or "").replace("```", " ").split())
    body = body.replace("并案", "串案")
    if len(body) > MAX_CHARS:
        head = body[:MAX_CHARS]
        cut = max(head.rfind("。"), head.rfind("；"))
        body = head[:cut + 1] if cut >= MIN_CHARS else head[:MAX_CHARS - 1] + "。"
    return body


def _prompt(facts: dict) -> str:
    return (
        "以下是系统已经算好的一串案候选簇的事实。请写一段 150~300 字的中文说明，"
        "解释「为什么这些案件会被判为同一串案线索」。\n"
        "要求：\n"
        "1. 只能使用给定事实，⛔ 编造联系人、账号、作案人身份或未给出的细节；\n"
        "2. 先说最主要的依据，再按证据强弱说次要依据；没有数据的维度不要提；\n"
        "3. 用「串案线索」表述，⛔ 直接下「并案」结论；\n"
        "4. 不要写权重百分比/公式，写具体证据（共同短语、类型、时段、地点、画像等）；\n"
        "5. 只输出正文，不要标题、Markdown、JSON、前后缀。\n\n"
        f"事实：{json.dumps(facts, ensure_ascii=False)}"
    )


async def _one(cluster: dict, facts: dict, *, llm: Any, key: str,
               timeout: float) -> tuple[dict, str | None]:
    try:
        from langchain_core.messages import HumanMessage, SystemMessage

        async with asyncio.timeout(timeout):
            resp = await llm.ainvoke([
                SystemMessage(content=(
                    "你是反诈串案研判助手。只根据给定事实写理由，"
                    "不确定就不写；不要下并案结论。")),
                HumanMessage(content=_prompt(facts)),
            ])
        text = _clean(_content_text(resp))
        if len(text) < MIN_CHARS:
            return cluster, None
        feature_cache.put(key, {"text": text})
        return cluster, text
    except Exception as e:  # noqa: BLE001 —— 失败不阻断，前端回退规则文案
        logger.warning("簇说明：模型调用失败（簇 %s）：%s",
                       cluster.get("id"), e)
        return cluster, None


async def generate(clusters: list[dict], *, tenant_id: str = "",
                   username: str = "", spec_fingerprint: str = "",
                   llm: Any = None, budget: int | None = None,
                   on_progress=None) -> dict:
    """给每个簇写 `narrative`；失败/超预算的簇不写，前端回退规则文案。"""
    clusters = [c for c in (clusters or []) if isinstance(c, dict)]
    if not clusters:
        return {"status": "skipped", "generated": 0, "cache_hits": 0,
                "failed": 0, "llm_calls": 0, "reason": "no_clusters"}
    cap = _max_clusters()
    if budget is not None:
        cap = min(cap or budget, budget) if cap else budget
    if cap and len(clusters) > cap:
        return {"status": "skipped_budget", "generated": 0, "cache_hits": 0,
                "failed": 0, "llm_calls": 0,
                "reason": f"簇 {len(clusters)} 个 > 预算 {cap}"}
    if llm is None:
        from ..cost.store import RECORD_TYPE_INVESTIGATION
        from ..llm.langchain_agent import _build_llm

        llm = _build_llm(temperature=0.2, cost_label="investigation",
                         cost_username=username,
                         record_type=RECORD_TYPE_INVESTIGATION)

    model = _model_name(llm)
    pending: list[tuple[dict, dict, str]] = []
    cache_hits = 0
    for cluster in clusters:
        facts = _facts(cluster)
        key = _cache_key(facts, model, spec_fingerprint)
        hit = feature_cache.get(key)
        text = str((hit or {}).get("text") or "") if isinstance(hit, dict) else ""
        if text:
            cluster["narrative"] = _clean(text)
            cluster["narrative_source"] = "model"
            cache_hits += 1
        else:
            pending.append((cluster, facts, key))

    sem = asyncio.Semaphore(_concurrency())
    done = cache_hits
    generated = cache_hits
    failed = 0
    llm_calls = 0

    async def _run(cluster: dict, facts: dict, key: str):
        nonlocal done, generated, failed, llm_calls
        async with sem:
            result, text = await _one(cluster, facts, llm=llm, key=key,
                                      timeout=DEFAULT_TIMEOUT)
        llm_calls += 1
        if text:
            result["narrative"] = text
            result["narrative_source"] = "model"
            generated += 1
        else:
            failed += 1
        done += 1
        if callable(on_progress):
            on_progress(done, len(clusters))

    if pending:
        await asyncio.gather(*(_run(c, f, k) for c, f, k in pending))
    status = ("ok" if failed == 0 else
              "failed" if generated == 0 else "partial")
    return {"status": status, "generated": generated,
            "cache_hits": cache_hits, "failed": failed,
            "llm_calls": llm_calls,
            "reason": "" if failed == 0 else "partial_failure"}

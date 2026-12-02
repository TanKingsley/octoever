"""簇级模型说明：一簇一次调用、缓存命中、失败回退（不写 narrative）。"""
from __future__ import annotations

import asyncio

import pytest

from octoever.entity_graph import cluster_narrative as C
from octoever.entity_graph import feature_cache
from octoever.utils import redis_client


@pytest.fixture(autouse=True)
def _memory_cache(monkeypatch):
    monkeypatch.setattr(redis_client, "cache_get", lambda _key: None)
    monkeypatch.setattr(redis_client, "cache_set", lambda *_a, **_k: False)
    feature_cache.clear_cache()
    yield
    feature_cache.clear_cache()


class _Resp:
    def __init__(self, text: str):
        self.content = text


class _LLM:
    model_name = "fake-cluster"

    def __init__(self, text: str, *, fail: bool = False):
        self.text = text
        self.fail = fail
        self.calls = 0

    async def ainvoke(self, _messages):
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        return _Resp(self.text)


def _cluster(cid: str = "cluster:1") -> dict:
    return {
        "id": cid, "title": "提供银行卡", "size": 3,
        "confidence": 0.91, "cohesion": 0.88,
        "case_type_group": "网络赌博跑分洗钱",
        "case_types": [8],
        "methods": ["银行卡", "跑分"],
        "shared_phrases": ["提供银行卡", "跑分收款"],
        "evidence": [
            {"key": "method", "label": "作案手段", "weight": 0.5, "score": 0.95},
            {"key": "spacetime", "label": "时空", "weight": 0.1, "score": 0.4},
            {"key": "target", "label": "受害人画像", "weight": 0.2, "score": None},
        ],
        "districts": ["滨江区"],
        "streets": [{"name": "文三路", "count": 2}],
        "time_buckets": [{"name": "上午", "count": 2}],
        "time_from": "2026-09-01 09:00", "time_to": "2026-10-01 10:00",
        "member_briefs": [{"time": "2026-09-01 09:00", "place": "滨江区文三路",
                           "summary": "受害人提供银行卡用于跑分收款，账户后被冻结。"}],
    }


GOOD = ("本簇主要靠手法维支撑：至少两起都出现「提供银行卡」「跑分收款」，"
        "说明作案动作高度一致；时空上案发地集中在文三路、时段集中在上午；"
        "受害人画像维缺数据，本次未参与。综合这些证据，才归为同一串案线索；"
        "这与该类型的高发作案方式一致，仍建议人工核对联系人、收款账号和话术。")


def test_generates_narrative_and_caches() -> None:
    llm = _LLM(GOOD)
    out = asyncio.run(C.generate([_cluster()], llm=llm, spec_fingerprint="fp1"))
    assert out["status"] == "ok" and out["llm_calls"] == 1
    assert llm.calls == 1
    # 同簇同口径第二次 ⇒ 缓存命中，不再调模型
    cluster2 = _cluster()
    out2 = asyncio.run(C.generate([cluster2], llm=llm, spec_fingerprint="fp1"))
    assert out2["cache_hits"] == 1 and out2["llm_calls"] == 0
    assert cluster2["narrative_source"] == "model"
    assert len(cluster2["narrative"]) >= C.MIN_CHARS


def test_failure_leaves_no_narrative_for_rule_fallback() -> None:
    llm = _LLM(GOOD, fail=True)
    c = _cluster()
    out = asyncio.run(C.generate([c], llm=llm, spec_fingerprint="fp2"))
    assert out["status"] == "failed"
    assert "narrative" not in c


def test_short_output_is_rejected() -> None:
    llm = _LLM("太短了。")
    c = _cluster()
    out = asyncio.run(C.generate([c], llm=llm, spec_fingerprint="fp3"))
    assert out["status"] == "failed"
    assert "narrative" not in c


def test_never_outputs_merge_wording() -> None:
    llm = _LLM(GOOD.replace("串案", "并案"))
    c = _cluster()
    asyncio.run(C.generate([c], llm=llm, spec_fingerprint="fp4"))
    assert "并案" not in c["narrative"]
    assert "串案" in c["narrative"]


def test_budget_skips_whole_batch() -> None:
    out = asyncio.run(C.generate([_cluster("a"), _cluster("b")],
                                 llm=_LLM(GOOD), budget=1))
    assert out["status"] == "skipped_budget"

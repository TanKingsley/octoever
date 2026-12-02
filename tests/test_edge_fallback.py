"""S4 兜底维：只判 eps 附近的边；same 抬分、different 删边、失败保留。"""
from __future__ import annotations

import asyncio

import pytest

from octoever.entity_graph import edge_fallback as F
from octoever.entity_graph import similarity_llm


class _LLM:
    model_name = "fake"


def _cases() -> list[dict]:
    return [{"case_id": i, "text": f"案件{i}"} for i in range(1, 5)]


def _edges() -> list[dict]:
    return [
        {"from": 1, "to": 2, "score": 0.73},
        {"from": 2, "to": 3, "score": 0.77},
        {"from": 3, "to": 4, "score": 0.90},  # 离 eps 太远，不精判
    ]


def test_same_boosts_over_eps_different_drops_and_uncertain_keeps(monkeypatch) -> None:
    async def fake_judge(a, b, **_kw):
        return {"judgement": {1: "same", 2: "different", 3: "uncertain"}[
                    int(a["case_id"])], "confidence": 1.0,
                "cache_hit": False, "reason": ""}

    monkeypatch.setattr(similarity_llm, "judge_pair", fake_judge)
    out = asyncio.run(F.refine(_cases(), _edges(), eps=0.75, llm=_LLM()))
    edges = {(e["from"], e["to"]): e for e in out["edges"]}
    assert edges[(1, 2)]["score"] >= 0.75          # same ⇒ 至少过 eps
    assert edges[(2, 3)]["score"] == 0.0           # different ⇒ 删边
    assert edges[(3, 4)]["score"] == 0.90          # 不在邻域 ⇒ 不动
    assert out["stats"]["judged"] == 2
    assert out["stats"]["same"] == 1 and out["stats"]["different"] == 1


def test_switch_off_keeps_edges(monkeypatch) -> None:
    monkeypatch.setattr(F, "switch", lambda: False)
    edges = _edges()
    out = asyncio.run(F.refine(_cases(), edges, eps=0.75, llm=_LLM()))
    assert out["edges"] is edges and out["stats"]["status"] == "off"


def test_failure_keeps_original_score(monkeypatch) -> None:
    async def boom(*_a, **_k):
        raise RuntimeError("llm down")

    monkeypatch.setattr(similarity_llm, "judge_pair", boom)
    edges = _edges()
    out = asyncio.run(F.refine(_cases(), edges, eps=0.75, llm=_LLM()))
    assert {(e["from"], e["to"]): e["score"] for e in out["edges"]} == {
        (1, 2): 0.73, (2, 3): 0.77, (3, 4): 0.90}
    assert out["stats"]["uncertain"] == 2
    assert out["stats"]["same"] == 0 and out["stats"]["different"] == 0

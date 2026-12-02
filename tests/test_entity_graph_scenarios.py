"""v6 子类型包：按 scene_type 选 action 权重（默认 .18 / copycat .20）。"""
from __future__ import annotations

import asyncio
from datetime import datetime

import pytest

from octoever.entity_graph import similarity_run as S
from octoever.entity_graph.domain_pack import DEFAULT_PACK


@pytest.fixture(autouse=True)
def _no_fallback_llm(monkeypatch):
    """本文件只测场景分组/权重，不连兜底精判模型。"""
    from octoever.entity_graph import edge_fallback

    monkeypatch.setattr(edge_fallback, "switch", lambda: False)


def test_copycat_scene_wins_over_telecom_fraud() -> None:
    spec = DEFAULT_PACK.similarity
    telecom = spec.weights_for({"scene_type": 1, "case_type": 5})
    copycat = spec.weights_for({"scene_type": 9, "case_type": 5})
    # 电诈场景：空间 0，动作/文本/角色为主；copycat 在场景之上再抬 action。
    assert telecom["space"] == 0.0
    assert telecom["action"] == pytest.approx(0.20)
    assert copycat["action"] == pytest.approx(0.20)
    assert sum(telecom.values()) == pytest.approx(1.0)
    assert sum(copycat.values()) == pytest.approx(1.0)


def test_scene_type_wins_over_case_type_and_default_is_explicit() -> None:
    spec = DEFAULT_PACK.similarity
    assert spec.scenario_key({"scene_type": 9, "case_type": 5}) == "copycat"
    assert spec.scenario_key({"scene_type": 1, "case_type": 5}) == "telecom_fraud"
    assert spec.scenario_key({"scene_type": 1}) == "default"
    assert spec.scenario_key({}) == "default"


def test_unknown_scene_falls_back_to_default_weights() -> None:
    spec = DEFAULT_PACK.similarity
    weights = spec.weights_for({"scene_type": 77})
    assert weights == spec.weights


def _case(cid: int, scene: int) -> dict:
    return {
        "case_id": cid, "case_type": 5, "district": "西湖区",
        "happen_time": datetime(2026, 9, 1, 10, 0),  # noqa: DTZ001
        "text": "下载贷款APP，交解冻费", "method_tokens": ("解冻费",),
        "amount": 1000.0, "victim_age": 30, "victim_gender": 1,
        "victim_count": 1, "suspect_count": 1, "suspect_roles": ("话务",),
        "action_codes": ["pay_unfreeze"], "scene_type": scene,
    }


def test_build_by_scenario_groups_and_merges() -> None:
    """v6 场景分组：default 1 起不成簇，copycat 2 起成簇；载荷带场景权重。"""
    result = asyncio.run(S._build_by_scenario(
        [_case(1, 1), _case(2, 9), _case(3, 9)],
        DEFAULT_PACK.similarity, "bigram"))
    assert result["case_count"] == 3
    assert result["edge_count"] >= 1
    assert {c.get("scenario") for c in result["clusters"]} <= {
        "telecom_fraud", "copycat"}
    assert result["params"]["scenario_weights"]
    assert "copycat" in result["params"]["scenario_weights"]
    assert "telecom_fraud" in result["params"]["scenario_weights"]

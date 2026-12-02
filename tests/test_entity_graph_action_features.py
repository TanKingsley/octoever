"""v5 动作指纹：解析 / 挂载 / 打分 / 预算（⛔ 不调 LLM）。"""
from __future__ import annotations

import asyncio
import json

import pytest

from octoever.entity_graph import action_features as A
from octoever.entity_graph import similarity as S


TEXT = "受害人在短信中看到贷款广告，下载APP后要求交3000元解冻费，再交保证金。"


@pytest.fixture(autouse=True)
def _no_shared_redis(monkeypatch):
    """缓存走真实 Redis 时测试会读到上一次运行的值 ⇒ 一律断开共享缓存。"""
    from octoever.utils import redis_client

    monkeypatch.setattr(redis_client, "cache_get", lambda _key: None)
    monkeypatch.setattr(redis_client, "cache_set", lambda *_a, **_k: False)
    yield
    A.clear_cache()


def _raw(actions, phrases=None):
    return json.dumps({"actions": actions, "phrases": phrases or []},
                      ensure_ascii=False)


def test_parse_keeps_valid_action_and_evidence() -> None:
    out = A.parse_action(_raw([
        {"code": "pay_unfreeze", "evidence": "交3000元解冻费"},
        {"code": "pay_deposit", "evidence": "再交保证金"},
    ]), TEXT)
    assert out["status"] == "ok"
    assert [a["code"] for a in out["actions"]] == ["pay_unfreeze", "pay_deposit"]


def test_parse_drops_unknown_code_and_bad_evidence() -> None:
    out = A.parse_action(_raw([
        {"code": "not_a_code", "evidence": "下载APP"},
        {"code": "pay_unfreeze", "evidence": "原文里没有这句"},
        {"code": "pay_deposit", "evidence": "再交保证金"},
    ]), TEXT)
    assert out["status"] == "ok"
    assert [a["code"] for a in out["actions"]] == ["pay_deposit"]
    assert out["dropped"] == 2


def test_parse_invalid_json_is_failed_not_empty() -> None:
    out = A.parse_action("not json", TEXT)
    assert out["status"] == "failed"
    assert out["actions"] == []


def test_attach_actions_sets_codes_and_missing_is_empty() -> None:
    cases = [{"case_id": 1}, {"case_id": 2}]
    used = A.attach_actions(cases, [
        {"case_id": 1, "actions": [{"code": "pay_unfreeze"}]},
        {"case_id": 2, "status": "failed", "actions": []},
    ])
    assert used == 1
    assert cases[0]["action_codes"] == ["pay_unfreeze"]
    assert cases[1]["action_codes"] == []


def test_budget_too_small_skips_without_calling() -> None:
    out = asyncio.run(A.extract_cases([{"case_id": 1}, {"case_id": 2}],
                                      budget=1))
    assert out["status"] == "skipped_budget"
    assert out["llm_calls"] == 0 and out["results"] == []


def test_action_cache_persists_across_memory_clear(tmp_path, monkeypatch) -> None:
    """全库挖掘重启后不应重抽同一批案件：磁盘缓存按文本哈希命中。"""
    import types

    class _LLM:
        model_name = "fake"

        def __init__(self):
            self.calls = 0

        async def ainvoke(self, messages):
            self.calls += 1
            return types.SimpleNamespace(content=_raw([
                {"code": "pay_unfreeze", "evidence": "交3000元解冻费"},
            ]))

    monkeypatch.setattr(
        A, "_settings",
        lambda: types.SimpleNamespace(
            project_root=tmp_path,
            entity_graph_similarity_action_concurrency=2))
    A.clear_cache()
    first = _LLM()
    out = asyncio.run(A.extract_cases(
        [{"case_id": 1, "text": TEXT}], tenant_id="t_persist", llm=first))
    assert out["llm_calls"] == 1 and first.calls == 1
    assert (tmp_path / "data" / "t_persist" /
            "entity_graph_action_cache.json").exists()

    A.clear_cache()          # 只清进程内；磁盘文件应还在
    second = _LLM()
    out2 = asyncio.run(A.extract_cases(
        [{"case_id": 1, "text": TEXT}], tenant_id="t_persist", llm=second))
    assert out2["cache_hits"] == 1 and out2["llm_calls"] == 0
    assert second.calls == 0
    A.clear_cache()


def test_action_concurrency_clamps_to_1_20(monkeypatch) -> None:
    import types

    monkeypatch.setattr(
        A, "_settings",
        lambda: types.SimpleNamespace(entity_graph_similarity_action_concurrency=99))
    assert A.action_concurrency() == 20
    monkeypatch.setattr(
        A, "_settings",
        lambda: types.SimpleNamespace(entity_graph_similarity_action_concurrency=0))
    assert A.action_concurrency() == 1


def test_extract_cases_runs_with_bounded_concurrency(monkeypatch) -> None:
    active = 0
    peak = 0

    async def fake(case, **kwargs):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return {"case_id": case["case_id"], "status": "ok",
                "actions": [{"code": "pay_unfreeze"}], "phrases": [],
                "cache_hit": False}

    monkeypatch.setattr(A, "extract_case", fake)
    monkeypatch.setattr(A, "action_concurrency", lambda: 2)
    out = asyncio.run(A.extract_cases(
        [{"case_id": i} for i in range(8)], llm=object()))
    assert out["status"] == "ok" and out["extracted"] == 8
    assert 1 < peak <= 2, peak


def test_action_score_identical_partial_and_absent() -> None:
    a = {"action_codes": ["download_app", "pay_unfreeze", "pay_deposit"]}
    b = {"action_codes": ["download_app", "pay_member", "pay_unfreeze"]}
    c = {"action_codes": ["download_app", "pay_flow", "transfer"]}
    assert S.action_score(a, dict(a)) == 1.0
    assert S.action_score(a, b) < 0.75
    assert S.action_score(a, c) < S.action_score(a, b)
    assert S.action_score({}, a) is None
    assert S._DIM_SCORERS["action"] is S.action_score


def test_action_dimension_participates_but_absent_renormalizes() -> None:
    spec = S.DEFAULT_SPEC
    # v1 默认 spec 仍是四维；这里显式用七维验证 action 没有被偷偷塞进旧口径。
    weights = S.normalize_weights(
        {"time": 0.2, "space": 0.1, "method": 0.2, "text": 0.2,
         "amount": 0.1, "target": 0.1, "actor": 0.1},
        dimensions=("time", "space", "method", "text", "amount",
                    "target", "actor"))
    assert "action" not in weights
    # 显式声明 action 时，缺动作的对子该维 absent；有动作时进分。
    from octoever.entity_graph.similarity import pair_score
    base = {"case_id": 1, "case_type": 1, "district": "西湖区",
            "happen_time": None, "latitude": None, "longitude": None,
            "text": "刷单 返利", "method_tokens": ("刷单",), "amount": 100.0,
            "victim_age": 30, "victim_gender": 1, "victim_count": 1,
            "suspect_roles": ("话务",), "suspect_count": 1}
    other = dict(base, case_id=2, action_codes=["pay_unfreeze"])
    out = pair_score(dict(base, action_codes=["pay_unfreeze"]), other,
                     weights={"action": 1.0}, dimensions=("action",))
    assert out["score"] == pytest.approx(1.0)
    out2 = pair_score(base, other, weights={"action": 1.0},
                      dimensions=("action",))
    assert out2["dims"]["action"] is None
    assert out2["score"] == pytest.approx(0.0)
    assert spec.version == "v1"  # 默认 spec 不声明 action，v1 口径不变

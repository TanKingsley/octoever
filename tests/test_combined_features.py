"""动作 + 隐性特征合并抽取：一次调用、两块独立校验、缓存命中。"""
from __future__ import annotations

import asyncio
import json

import pytest

from octoever.entity_graph import combined_features as C
from octoever.entity_graph import feature_cache
from octoever.utils import redis_client


@pytest.fixture(autouse=True)
def _memory_cache(monkeypatch):
    monkeypatch.setattr(redis_client, "cache_get", lambda _key: None)
    monkeypatch.setattr(redis_client, "cache_set",
                        lambda *_a, **_k: False)
    feature_cache.clear_cache()
    yield
    feature_cache.clear_cache()


class _Resp:
    def __init__(self, payload: dict):
        self.content = json.dumps(payload, ensure_ascii=False)


class _LLM:
    model_name = "fake-combined"

    def __init__(self, payload: dict):
        self.payload = payload
        self.calls = 0

    async def ainvoke(self, _messages):
        self.calls += 1
        return _Resp(self.payload)


TEXT = "其下载APP后向指定账户转账，发现被骗。"


def _case(cid: int = 1) -> dict:
    return {"case_id": cid, "case_type": 1, "text": TEXT}


def test_extracts_actions_and_implicit_in_one_call_and_caches() -> None:
    payload = {
        "actions": [{"code": "download_app", "evidence": "下载APP"}],
        "phrases": [{"text": "下载APP", "evidence": "下载APP"}],
        "implicit": [{"key": "case_l3", "value": "电信网络诈骗",
                      "evidence": "转账"}],
    }
    llm = _LLM(payload)
    out = asyncio.run(C.extract_cases([_case()], llm=llm, budget=10))
    assert llm.calls == 1
    assert out["action"]["status"] == "ok" and out["action"]["extracted"] == 1
    assert out["implicit"]["status"] == "ok" and out["implicit"]["extracted"] == 1
    assert out["implicit"]["stats"]["public-security/generic"]["case_l3"][
        "电信网络诈骗"] == 1
    # 同文本第二次命中缓存，不再调模型。
    out2 = asyncio.run(C.extract_cases([_case()], llm=llm, budget=10))
    assert out2["action"]["cache_hits"] == 1 and llm.calls == 1


def test_one_bad_block_does_not_hide_the_other() -> None:
    payload = {
        "actions": [{"code": "download_app", "evidence": "下载APP"}],
        "phrases": [],
        "implicit": [{"key": "case_l3", "value": "枚举外", "evidence": "转账"}],
    }
    llm = _LLM(payload)
    out = asyncio.run(C.extract_cases([_case()], llm=llm, budget=10))
    assert out["action"]["status"] == "ok"
    assert out["implicit"]["status"] == "failed"
    # 两块不是都 ok ⇒ 不写缓存。
    llm2 = _LLM(payload)
    asyncio.run(C.extract_cases([_case(2)], llm=llm2, budget=10))
    # 两块没有都 ok ⇒ 不写缓存；失败块还会重试一次，共 2 次调用。
    assert llm2.calls == 2

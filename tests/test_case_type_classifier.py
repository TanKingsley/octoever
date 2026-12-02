"""规则优先的警情文本分类：确定、不碰非 linkable、叶节点优先、父级回退。"""
from __future__ import annotations

import asyncio
import json

from octoever.utils.case_type_classifier import classify_text, classify_text_llm
from octoever.utils.case_type_taxonomy import parse

RAW = {
    "case_mapping_dict": {
        "刑事类警情": {
            "侵犯财产权利": {
                "电信网络诈骗": ["刷单返利", "冒充电商物流客服"],
                "盗窃": ["入户盗窃", "其他刑事类盗窃"],
            },
        },
        "道路交通类警情": {
            "交通事故": {"道路交通事故": ["单方事故"]},
        },
    },
    "aliases": {"刷单": "刷单返利"},
}


def _tax():
    return parse(RAW)


def test_hits_leaf_and_exposes_parent_fallback() -> None:
    out = classify_text("受害人因刷单返利被骗，先后垫付 2.8 万元。",
                        taxonomy=_tax())
    best = out["best"]
    assert best["name"] == "刷单返利"
    assert best["path"] == "刑事类警情/侵犯财产权利/电信网络诈骗/刷单返利"
    assert best["level"] == 4 and best["linkable"] is True
    assert out["fallback"]["name"] == "电信网络诈骗"
    assert out["method"] == "rule"


def test_deeper_and_longer_name_wins_deterministically() -> None:
    out = classify_text("嫌疑人实施入户盗窃，盗走现金。", taxonomy=_tax())
    names = [c["name"] for c in out["candidates"]]
    assert out["best"]["name"] == "入户盗窃"
    assert "盗窃" in names and names.index("入户盗窃") < names.index("盗窃")


def test_non_linkable_domain_is_not_returned() -> None:
    out = classify_text("现场发生单方事故，车辆受损。", taxonomy=_tax())
    assert out["best"] is None and out["candidates"] == []


def test_no_match_is_none_not_default_type() -> None:
    out = classify_text("今天天气不错。", taxonomy=_tax())
    assert out["best"] is None and out["fallback"] is None
    assert out["text_len"] == len("今天天气不错。")


def test_exact_name_has_highest_rule_confidence() -> None:
    out = classify_text("刷单返利", taxonomy=_tax())
    assert out["best"]["confidence"] == 0.95
    assert classify_text("", taxonomy=_tax())["best"] is None


# ---------------------------------------------------------------- LLM 兜底


def _node_id(name: str) -> str:
    return next(n["node_id"] for n in _tax().nodes.values() if n["name"] == name)


class _Resp:
    def __init__(self, payload: dict):
        self.content = json.dumps(payload, ensure_ascii=False)


class _LLM:
    def __init__(self, payload: dict, *, fail: bool = False):
        self.payload = payload
        self.fail = fail
        self.calls = 0

    async def ainvoke(self, _messages):
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        return _Resp(self.payload)


def test_llm_only_runs_when_rule_is_not_confident() -> None:
    llm = _LLM({"node_id": _node_id("刷单返利"), "confidence": 0.9})
    out = asyncio.run(classify_text_llm("刷单返利", taxonomy=_tax(), llm=llm))
    assert out["method"] == "rule" and out["llm"]["status"] == "skipped"
    assert llm.calls == 0, "规则已经高置信度还调模型 = 白花钱"


def test_llm_shortlists_and_accepts_a_valid_leaf() -> None:
    llm = _LLM({"node_id": _node_id("刷单返利"), "confidence": 0.9,
                "reason": "兼职刷单"})
    out = asyncio.run(classify_text_llm("受害人被兼职刷单骗了", taxonomy=_tax(),
                                        llm=llm))
    assert out["method"] == "llm" and out["llm"]["status"] == "ok"
    assert out["best"]["name"] == "刷单返利"
    assert llm.calls == 1


def test_llm_low_confidence_falls_back_to_parent() -> None:
    llm = _LLM({"node_id": _node_id("刷单返利"), "confidence": 0.3})
    out = asyncio.run(classify_text_llm("受害人被兼职刷单骗了", taxonomy=_tax(),
                                        llm=llm))
    assert out["best"]["name"] == "电信网络诈骗"
    assert out["fallback_used"] is True


def test_llm_invalid_node_and_failure_degrade_to_rule() -> None:
    bad = _LLM({"node_id": "ct_not_in_list", "confidence": 0.9})
    out = asyncio.run(classify_text_llm("受害人被兼职刷单骗了", taxonomy=_tax(),
                                        llm=bad))
    assert out["method"] == "rule" and out["llm"]["status"] == "invalid"
    boom = _LLM({}, fail=True)
    out2 = asyncio.run(classify_text_llm("受害人被兼职刷单骗了", taxonomy=_tax(),
                                         llm=boom))
    assert out2["method"] == "rule" and out2["llm"]["status"] == "failed"

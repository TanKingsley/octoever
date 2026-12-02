"""概要模型兜底：只在规则不达标时调；输出必须长度合规且不编造数字。"""
from __future__ import annotations

import asyncio

import pytest

from octoever.entity_graph import summary_features as S


@pytest.fixture(autouse=True)
def _clean_cache():
    S.clear_cache()
    yield
    S.clear_cache()


class _Resp:
    def __init__(self, content: str):
        self.content = content


class _LLM:
    def __init__(self, content: str):
        self.content = content
        self.calls = 0

    async def ainvoke(self, _messages):
        self.calls += 1
        return _Resp(self.content)


TEXT = ("受害人接到自称京东客服的陌生电话，对方称其购买的商品存在质量问题可以办理退款，"
        "引导其添加社交账号并下载软件开启屏幕共享，随后要求其向指定账户转账，"
        "其发现被骗后报警求助，民警已介入调查并固定相关聊天记录。")


def test_needs_llm_only_when_rule_is_not_usable() -> None:
    assert S.needs_llm("", "") is False
    assert S.needs_llm(TEXT, "太短") is True
    usable = ("受害人接到客服电话后转账1.3万元到指定账户，对方随即失联，"
              "民警已调取相关转账记录与聊天记录，目前案件仍在进一步侦办处理中。")
    assert len(usable) >= 60
    assert S.needs_llm(TEXT, usable) is False
    long_blob = "受害人被骗" * 30
    assert S.needs_llm(long_blob, "已达标但没有任何数字和银行信息的概要，长度也超过六十个字符，"
                                  "用于测试长文无句读的分支逻辑是否真的会触发兜底。") is True


def test_valid_summary_is_attached_and_cache_hits() -> None:
    good = ("其接到自称京东客服电话，对方以商品质量问题退款为由，"
            "诱导其下载软件并开启屏幕共享后向指定账户转账，其发现被骗。")
    llm = _LLM(good)
    case = {"case_id": 1, "text": TEXT}
    out = asyncio.run(S.summarize_cases([case], llm=llm, budget=10))
    assert out["status"] == "ok" and out["used"] == 1
    assert case["summary_text"] == good
    # 同文本第二次走缓存，不再调模型。
    case2 = {"case_id": 2, "text": TEXT}
    out2 = asyncio.run(S.summarize_cases([case2], llm=llm, budget=10))
    assert out2["cache_hits"] == 1 and llm.calls == 1


def test_invented_number_is_rejected() -> None:
    llm = _LLM("其接到客服电话后被骗2.8万元，对方随即失联。")
    case = {"case_id": 3, "text": TEXT}
    out = asyncio.run(S.summarize_cases([case], llm=llm, budget=10))
    assert out["failed"] == 1 and out["used"] == 0
    assert "summary_text" not in case


def test_switch_off_and_budget_skip(monkeypatch) -> None:
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_similarity_summary", "off")
    llm = _LLM("不会调用")
    out = asyncio.run(S.summarize_cases([{"case_id": 4, "text": TEXT}], llm=llm))
    assert out["status"] == "skipped" and llm.calls == 0

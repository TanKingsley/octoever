"""对话上下文理解（判别 + 改写）测试。"""
from types import SimpleNamespace

import pytest

from octoever.config import settings
from octoever.conversation.contextualizer import (
    ContextResult, contextualize, build_history_digest, _has_pronoun_marker,
)
from octoever.conversation.store import ConversationTurn


def _turn(question, sql="SELECT 1", key_insight="", columns_summary="", row_count=3):
    return ConversationTurn(
        id="t", conversation_id="c", question=question, sql=sql,
        key_insight=key_insight, columns_summary=columns_summary, row_count=row_count,
    )


class FakeLLM:
    def __init__(self, text: str):
        self.text = text
        self.calls = 0

    async def ainvoke(self, messages):
        self.calls += 1
        return SimpleNamespace(content=self.text)


@pytest.fixture
def min_len(monkeypatch):
    monkeypatch.setattr(settings, "conversation_rewrite_min_len", 40)
    return 40


@pytest.fixture
def turns():
    return [
        _turn("不同地区的流入分布哪里最高？", "SELECT ... 流入 ...", key_insight="安徽省最高"),
    ]


class TestContextualize:
    @pytest.mark.asyncio
    async def test_no_turns_independent(self, min_len):
        r = await contextualize("那浙江的呢？", [], intent="query")
        assert r.relation == "independent"
        assert r.effective_question == "那浙江的呢？"
        assert r.retrieval_query == "那浙江的呢？"  # 无历史：检索词回退到原问题
        assert r.rewritten is False

    @pytest.mark.asyncio
    async def test_edit_intent_no_rewrite(self, min_len, turns):
        r = await contextualize("只看上个月的", turns, intent="edit")
        assert r.relation == "independent"
        assert r.effective_question == "只看上个月的"
        assert r.rewritten is False

    @pytest.mark.asyncio
    async def test_long_self_contained_no_llm(self, min_len, turns):
        fake = FakeLLM("{}")
        q = "帮我查询浙江省杭州市所有电信诈骗案件中嫌疑人的银行卡账户入账总流水和出账总流水的分布情况如何"
        assert len(q) > settings.conversation_rewrite_min_len
        r = await contextualize(q, turns, intent="query", llm=fake)
        assert r.relation == "independent"
        assert r.effective_question == q
        assert r.rewritten is False
        assert fake.calls == 0, "长且自包含的问题不应触发 LLM"

    @pytest.mark.asyncio
    async def test_pronoun_marker_triggers_llm(self, min_len, turns):
        fake = FakeLLM('{"intent":"query","relation":"follow_up","rewritten_question":"浙江省的流入分布情况如何","retrieval_query":"浙江 地区 流入 分布"}')
        r = await contextualize("那浙江的呢？", turns, intent="query", llm=fake)
        assert fake.calls == 1, "含代词标记的问题应触发 LLM"
        assert r.relation == "follow_up"
        assert r.effective_question == "浙江省的流入分布情况如何"
        assert r.retrieval_query == "浙江 地区 流入 分布"   # 方案 b：紧凑检索关键词透传
        assert r.rewritten is True

    @pytest.mark.asyncio
    async def test_llm_follow_up_rewrites(self, min_len, turns):
        fake = FakeLLM('{"intent":"query","relation":"follow_up","rewritten_question":"浙江省的流入分布情况如何"}')
        r = await contextualize("那浙江的呢？", turns, intent="query", llm=fake)
        assert r.relation == "follow_up"
        assert r.effective_question == "浙江省的流入分布情况如何"
        assert r.rewritten is True
        assert r.intent == "query"

    @pytest.mark.asyncio
    async def test_follow_up_missing_retrieval_query_falls_back(self, min_len, turns):
        # LLM 给了 rewritten 但没给 retrieval_query → 回退到改写后问题本身
        fake = FakeLLM('{"intent":"query","relation":"follow_up","rewritten_question":"浙江省的流入分布情况如何"}')
        r = await contextualize("那浙江的呢？", turns, intent="query", llm=fake)
        assert r.relation == "follow_up"
        assert r.retrieval_query == "浙江省的流入分布情况如何"

    @pytest.mark.asyncio
    async def test_llm_independent_keeps_original(self, min_len, turns):
        fake = FakeLLM('{"intent":"query","relation":"independent","rewritten_question":"帮我查张某的涉案流水"}')
        r = await contextualize("帮我查张某的涉案流水", turns, intent="query", llm=fake)
        assert r.relation == "independent"
        assert r.effective_question == "帮我查张某的涉案流水"
        assert r.retrieval_query == "帮我查张某的涉案流水"  # 独立问题：检索词回退到原问题
        assert r.rewritten is False

    @pytest.mark.asyncio
    async def test_llm_malformed_failsafe(self, min_len, turns):
        for bad in ("not json", "```\nnot json\n```", "{}", ""):
            fake = FakeLLM(bad)
            r = await contextualize("那浙江的呢？", turns, intent="query", llm=fake)
            assert r.relation == "independent"
            assert r.effective_question == "那浙江的呢？"
            assert r.rewritten is False

    @pytest.mark.asyncio
    async def test_follow_up_same_as_original_treated_independent(self, min_len, turns):
        # LLM 判 follow_up 但没给出改写文本 → 视为独立，不回退到空
        fake = FakeLLM('{"intent":"query","relation":"follow_up","rewritten_question":""}')
        r = await contextualize("那浙江的呢？", turns, intent="query", llm=fake)
        assert r.relation == "independent"
        assert r.effective_question == "那浙江的呢？"

    def test_pronoun_markers(self):
        assert _has_pronoun_marker("那浙江的呢？")
        assert _has_pronoun_marker("它的账户类型呢？")
        assert _has_pronoun_marker("按刚才的方式")
        assert not _has_pronoun_marker("帮我查询杭州市的入账总流水分布")


class TestHistoryDigest:
    def test_digest_uses_insight(self):
        turns = [
            _turn("不同地区流入", key_insight="安徽省最高"),
            _turn("那浙江呢", key_insight="浙江省 12850 元"),
        ]
        d = build_history_digest(turns)
        assert "Q1: 不同地区流入" in d
        assert "R1: 安徽省最高" in d
        assert "Q2: 那浙江呢" in d
        assert "R2: 浙江省 12850 元" in d

    def test_digest_fallback_columns(self):
        turns = [_turn("查询账户", columns_summary="account_id, total_in_flow", row_count=3)]
        d = build_history_digest(turns)
        assert "[3 rows, columns: account_id, total_in_flow]" in d

    def test_digest_empty(self):
        assert build_history_digest([]) == "(无)"

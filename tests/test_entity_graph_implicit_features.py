"""S3 隐性特征抽取：枚举、原文证据、掩码、失败不是「没有」、预算与全量合并。假模型，不连网。

判据集中在五处**会静默错**的地方：

1. 枚举外的 free text 记成特征 ⇒ 缓存键与回测口径都跟着模型发挥漂移；
2. 证据不是原文子串还留着 ⇒ 复核时找不到依据；
3. 失败画成「0 个隐性特征」 ⇒ 把「没抽」说成「没有」；
4. 超预算时先抽前 N 起 ⇒ 白花钱，而且抽出的部分会被丢掉；
5. 只要一案失败仍部分合并 ⇒ 手法 Jaccard 系统性偏低，真阳对静默丢分。
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from octoever.entity_graph import implicit_features as M


@pytest.fixture(autouse=True)
def _isolated_disk_cache(monkeypatch, tmp_path):
    from octoever.utils import redis_client

    monkeypatch.setattr(M, "_cache_path",
                        lambda _tenant: tmp_path / "implicit_cache.json")
    # Redis 是共享缓存主路径：测试不连真实实例，也避免读到上一次运行的值。
    monkeypatch.setattr(redis_client, "cache_get", lambda _key: None)
    monkeypatch.setattr(redis_client, "cache_set", lambda *_a, **_k: False)
    M.clear_cache()
    yield
    M.clear_cache()


@pytest.fixture(autouse=True)
def _isolated_schema(monkeypatch, tmp_path):
    """测试不读/写仓库 data/ 下的真实 schema 文件。"""
    from octoever.entity_graph import implicit_schema_store as S

    monkeypatch.setattr(S, "_path", lambda _pack: tmp_path / "schema.json")
    yield


class FakeLLM:
    model_name = "fake-s3"

    def __init__(self, replies: list[str] | None = None):
        self.replies = list(replies or [])
        self.calls: list[list] = []

    async def ainvoke(self, messages):
        self.calls.append(messages)
        if not self.replies:
            raise RuntimeError("no reply")
        return SimpleNamespace(content=self.replies.pop(0))


def _case(cid: int, text: str) -> dict:
    return {"case_id": cid, "case_type": 1, "text": text,
            "method_tokens": ("刷单",)}


def _reply(*features) -> str:
    return json.dumps({"features": [
        {"key": k, "value": v, "evidence": e} for k, v, e in features
    ]}, ensure_ascii=False)


TEXT = "受害人称被刷单返利诱导，通过社交软件联系，对方要求屏幕共享并垫付。"


# ---------------------------------------------------------------- 解析口径


def test_parse_keeps_only_enum_and_verbatim_evidence():
    raw = _reply(
        ("case_l3", "电信网络诈骗", "刷单返利"),      # 合法
        ("channel", "社交软件", "社交软件"),    # 合法
        ("case_l3", "电信网络诈骗", "第一句"),  # 重复 key ⇒ 丢
        ("escape", "飞单跑路", "刷单返利"),     # 枚举外（key 还没出现过）⇒ 丢
        ("unknown", "其他", "刷单返利"),        # 未知维度 ⇒ 丢
        ("tool", "屏幕共享", "原文没有这句"),   # 非原文子串 ⇒ 丢
    )
    out = M.parse_extraction(raw, TEXT)
    assert out["status"] == "ok"
    assert [(f["key"], f["value"]) for f in out["features"]] == [
        ("case_l3", "电信网络诈骗"), ("channel", "社交软件")]
    assert out["dropped"] == 4
    assert out["features"][0]["label"] == "案由"


def test_parse_invalid_json_and_all_invalid_are_failed():
    assert M.parse_extraction("不是 JSON", TEXT)["status"] == "failed"
    assert M.parse_extraction('{"features": {}}', TEXT)["status"] == "failed"
    # 有输出但一条都不合法 ⇒ failed（⛔ 当成「确实没有隐性特征」）
    bad = _reply(("tool", "屏幕共享", "原文没有这句"))
    out = M.parse_extraction(bad, TEXT)
    assert out["status"] == "failed" and out["reason"] == "no_valid_features"
    # 模型明确回「没有」⇒ ok + 空列表
    empty = M.parse_extraction('{"features": []}', TEXT)
    assert empty == {"status": "ok", "features": [], "dropped": 0}


# ---------------------------------------------------------------- 掩码与调用


def test_prompt_masks_pii_and_keeps_evidence_substring():
    llm = FakeLLM([_reply(("case_l3", "电信网络诈骗", "刷单返利"))])
    case = _case(1, "刷单返利，电话13800138000，身份证330102199001011234。")
    out = asyncio.run(M.extract_case(case, llm=llm, use_cache=False))
    assert out["status"] == "ok"
    user = llm.calls[0][1].content
    assert "13800138000" not in user and "330102199001011234" not in user
    assert "*" * 11 in user and "*" * 18 in user
    # 证据要在**掩码后**文本里逐字找得到（掩码只动数字，不动中文）
    assert "刷单返利" in user


def test_model_error_is_failed_not_empty():
    llm = FakeLLM([])
    out = asyncio.run(M.extract_case(_case(1, TEXT), llm=llm, use_cache=False))
    assert out["status"] == "failed" and out["reason"] == "llm_error"
    assert out["features"] == []


def test_no_text_skips_model_call():
    llm = FakeLLM([_reply()])
    out = asyncio.run(M.extract_case(_case(1, "   "), llm=llm, use_cache=False))
    assert out["status"] == "failed" and out["reason"] == "no_text"
    assert llm.calls == []


def test_cache_hit_reuses_within_process():
    M.clear_cache()
    llm = FakeLLM([_reply(("case_l3", "电信网络诈骗", "刷单返利"))])
    first = asyncio.run(M.extract_case(_case(1, TEXT), llm=llm))
    second = asyncio.run(M.extract_case(_case(2, TEXT), llm=llm))
    assert first["status"] == second["status"] == "ok"
    assert second["cache_hit"] is True
    assert len(llm.calls) == 1
    M.clear_cache()


# ---------------------------------------------------------------- 预算与聚合


def test_disk_cache_survives_memory_clear():
    """重启后仍应命中：清内存/进程内表，磁盘文件还在。"""
    llm = FakeLLM([_reply(("case_l3", "电信网络诈骗", "刷单返利"))])
    cases = [_case(1, TEXT)]
    first = asyncio.run(M.extract_cases(cases, llm=llm, budget=None))
    assert first["extracted"] == 1
    M.clear_cache()  # 清内存 + _DISK，模拟进程重启；文件保留
    second_llm = FakeLLM([])
    second = asyncio.run(M.extract_cases(
        [_case(1, TEXT)], llm=second_llm, budget=None))
    assert second["cache_hits"] == 1 and second_llm.calls == []
    assert second["extracted"] == 1


def test_budget_overrun_calls_nothing():
    llm = FakeLLM([_reply() for _ in range(5)])
    cases = [_case(i, TEXT) for i in range(3)]
    out = asyncio.run(M.extract_cases(cases, llm=llm, budget=2))
    assert out["status"] == "skipped_budget"
    assert out["llm_calls"] == 0 and llm.calls == []
    assert "3 起" in out["reason"] and "预算 2" in out["reason"]


def test_aggregate_partial_when_some_fail():
    replies = [_reply(("case_l3", "电信网络诈骗", "刷单返利")), "坏掉"]
    llm = FakeLLM(replies)
    cases = [_case(1, TEXT), _case(2, "受害人被冒充客服诱导转账。")]
    out = asyncio.run(M.extract_cases(cases, llm=llm, budget=None))
    assert out["status"] == "partial"
    assert out["extracted"] == 1 and out["failed"] == 1


# ---------------------------------------------------------------- 合并口径


def test_merge_only_when_all_ok():
    cases = [_case(1, TEXT), _case(2, TEXT)]
    ok = [{"status": "ok", "features": [{"key": "case_l3", "value": "电信网络诈骗"}]},
          {"status": "ok", "features": []}]
    assert M.merge_method_tokens(cases, ok) is True
    # 🔴 不再并入 method_tokens；结构化手法词保持原样。
    assert cases[0]["method_tokens"] == ("刷单",)
    assert cases[1]["method_tokens"] == ("刷单",)
    assert "implicit:case_l3:电信网络诈骗" in cases[0]["implicit_tokens"]
    # v7 槽位来源：只存枚举，不存原文/evidence。
    assert cases[0]["implicit_features"] == {"case_l3": "电信网络诈骗"}
    assert cases[1]["implicit_features"] == {}
    assert cases[0]["implicit_version"]
    assert cases[0]["implicit_schema_id"].endswith("/generic")

    cases2 = [_case(1, TEXT), _case(2, TEXT)]
    mixed = [ok[0], {"status": "failed", "features": []}]
    assert M.merge_method_tokens(cases2, mixed) is False
    assert cases2[0]["method_tokens"] == ("刷单",)    # 一案失败 ⇒ 整批不动


# ---------------------------------------------------------------- 开关


def test_switch_default_on_and_override(monkeypatch):
    from octoever.config import settings

    monkeypatch.setattr(M, "_tenant_override", lambda tenant: None)
    monkeypatch.setattr(settings, "entity_graph_similarity_implicit", True)
    assert M.switch("t1") is True
    monkeypatch.setattr(settings, "entity_graph_similarity_implicit", False)
    assert M.switch("t1") is False
    # 租户覆盖优先于平台默认。
    monkeypatch.setattr(M, "_tenant_override", lambda tenant: True)
    assert M.switch("t1") is True
    monkeypatch.setattr(M, "_tenant_override", lambda tenant: False)
    assert M.switch("t1") is False


MUTATIONS = [
    ("S3-1 隐性特征不验枚举（自由文本混进手法维度，口径随模型漂）",
     "src/octoever/entity_graph/implicit_features.py",
     "        if (allowed is None or value not in allowed[1] or not evidence",
     "        if (allowed is None or not evidence",
     "tests/test_entity_graph_implicit_features.py::"
     "test_parse_keeps_only_enum_and_verbatim_evidence"),

    ("S3-2 模型失败被画成「0 个隐性特征」（没抽 ≠ 没有）",
     "src/octoever/entity_graph/implicit_features.py",
     '        return {"case_id": cid, "status": "failed",\n'
     '                "reason": "llm_error", "features": [], "dropped": 0,\n'
     '                "cache_hit": False}',
     '        return {"case_id": cid, "status": "ok",\n'
     '                "reason": "llm_error", "features": [], "dropped": 0,\n'
     '                "cache_hit": False}',
     "tests/test_entity_graph_implicit_features.py::"
     "test_model_error_is_failed_not_empty"),

    ("S3-3 超预算先抽前 N 起（白花钱且抽完就丢）",
     "src/octoever/entity_graph/implicit_features.py",
     '    if budget and n > budget:\n'
     '        return {"status": "skipped_budget", "results": [],',
     '    if False and budget and n > budget:\n'
     '        return {"status": "skipped_budget", "results": [],',
     "tests/test_entity_graph_implicit_features.py::test_budget_overrun_calls_nothing"),

    ("S3-4 一案失败仍部分合并（跨案词集不可比，真阳静默丢分）",
     "src/octoever/entity_graph/implicit_features.py",
     '    if any(r.get("status") != "ok" for r in results):\n        return False',
     '    if False:\n        return False',
     "tests/test_entity_graph_implicit_features.py::test_merge_only_when_all_ok"),
]

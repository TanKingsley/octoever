"""
JSON 鲁棒提取 —— LLM 输出带 ```json 围栏/尾随文字/数组 body 时的规整。

回归背景：PA 等模型在「必须只输出 JSON」约束下仍会包 ```json 围栏、围栏可能未闭合、
JSON 尾随解释文字，且要点列表常输出成数组（前端 renderCardBody 对数组 .trim() 会抛错）。
"""

import json as _json
import sys
import types

from octoever.utils.json_extract import extract_json_object, normalize_insight_json


# ---- extract_json_object ----

def test_extract_fenced_json():
    text = '```json\n{"cards":[{"title":"t"}]}\n```\n（说明文字）'
    assert extract_json_object(text) == '{"cards":[{"title":"t"}]}'


def test_extract_no_fence_with_trailing_text():
    text = '好的，结果如下 {"a":1} 以上为分析结果'
    assert extract_json_object(text) == '{"a":1}'


def test_extract_missing_closing_fence():
    """围栏开了没关 → 按平衡花括号截取到对象结束。"""
    text = '```json\n{"cards":[{"title":"t","body":"b"}]}'
    assert extract_json_object(text) == '{"cards":[{"title":"t","body":"b"}]}'


def test_extract_nested_string_braces_ignored():
    """字符串内的花括号不应计入深度。"""
    text = '{"body":"包含 { 和 } 的文字","cards":[{"t":"x"}]}'
    assert extract_json_object(text) == text


def test_extract_no_json_returns_none():
    assert extract_json_object("这是纯散文，没有 JSON") is None
    assert extract_json_object("") is None


# ---- normalize_insight_json ----

def test_normalize_fenced_json():
    out = normalize_insight_json('```json\n{"cards":[{"title":"t","body":"b"}]}\n```')
    assert not out.startswith("```"), "围栏应被剥离"
    assert _json.loads(out)["cards"][0]["body"] == "b"


def test_normalize_array_body_joined():
    """数组 body 归一为多行字符串（- 前缀保持）。"""
    out = normalize_insight_json('{"cards":[{"title":"k","body":["- a","b"]}]}')
    parsed = _json.loads(out)
    assert parsed["cards"][0]["body"] == "- a\n- b"


def test_normalize_unclosed_fence():
    out = normalize_insight_json('```json\n{"cards":[{"title":"t","body":"b"}]}')
    assert _json.loads(out)["cards"][0]["title"] == "t"


def test_normalize_prose_unchanged():
    """非 JSON 输出原样返回，交给下游降级。"""
    prose = "该查询返回 100 条记录，其中 case_type 为 1 的最多。"
    assert normalize_insight_json(prose) == prose


def test_normalize_json_repair_fallback(monkeypatch):
    """json.loads 失败（尾逗号）时，json_repair 兜底修复。"""
    fake = types.ModuleType("json_repair")
    fake.loads = lambda s: {"cards": [{"title": "t", "body": "b"}]}
    monkeypatch.setitem(sys.modules, "json_repair", fake)
    out = normalize_insight_json('{"cards":[{"title":"t","body":"b"},]}')
    assert _json.loads(out) == {"cards": [{"title": "t", "body": "b"}]}


def test_normalize_unrepairable_returns_original(monkeypatch):
    """json.loads 失败且 json_repair 也失败 → 原样返回。"""
    fake = types.ModuleType("json_repair")
    fake.loads = lambda s: (_ for _ in ()).throw(ValueError("unfixable"))
    monkeypatch.setitem(sys.modules, "json_repair", fake)
    broken = '{"cards": 不完全的 JSON'
    assert normalize_insight_json(broken) == broken

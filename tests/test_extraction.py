"""测试 extraction engine 核心纯函数。"""

from __future__ import annotations

import pytest


# ---------------------------------------------------------------------------
# ExtractionConfig / ModelConfig 简写
# ---------------------------------------------------------------------------

def _mk_config(**kw):
    from octoever.extraction.store import ExtractionConfig
    return ExtractionConfig(**kw)


def _mk_result(**kw):
    return kw


# ---------------------------------------------------------------------------
# _compare_val
# ---------------------------------------------------------------------------

def test_compare_val_basic():
    from octoever.extraction.engine_review import _compare_val

    assert _compare_val(0.5, "<", 0.8) is True
    assert _compare_val(0.5, ">", 0.8) is False
    assert _compare_val(0.5, "=", 0.5) is True
    assert _compare_val(0.5, "!=", 0.5) is False
    assert _compare_val(0.8, ">=", 0.82) is False


def test_compare_val_invalid():
    from octoever.extraction.engine_review import _compare_val

    assert _compare_val("abc", "<", 5) is False
    assert _compare_val(None, ">", 0) is False


# ---------------------------------------------------------------------------
# _compare_str
# ---------------------------------------------------------------------------

def test_compare_str_ops():
    from octoever.extraction.engine_review import _compare_str

    assert _compare_str("hello", "=", "hello") is True
    assert _compare_str("hello", "!=", "world") is True
    assert _compare_str("hello world", "contains", "world") is True
    assert _compare_str("hello", "contains", "x") is False
    assert _compare_str("a", "unknown", "b") is False


# ---------------------------------------------------------------------------
# _parse_json_response
# ---------------------------------------------------------------------------

class TestParseJsonResponse:
    def test_direct_json(self):
        from octoever.extraction.engine import ExtractionEngine
        engine = ExtractionEngine()
        r = engine._parse_json_response('{"name": "张三", "age": 30}')
        assert r == {"name": "张三", "age": 30}

    def test_markdown_code_block(self):
        from octoever.extraction.engine import ExtractionEngine
        engine = ExtractionEngine()
        raw = 'Here is the result:\n```json\n{"name": "张三"}\n```\nDone.'
        r = engine._parse_json_response(raw)
        assert r == {"name": "张三"}

    def test_extract_first_braces(self):
        from octoever.extraction.engine import ExtractionEngine
        engine = ExtractionEngine()
        raw = 'Prefix text {"key": "value"} suffix text'
        r = engine._parse_json_response(raw)
        assert r == {"key": "value"}

    def test_nested_braces(self):
        from octoever.extraction.engine import ExtractionEngine
        engine = ExtractionEngine()
        raw = '{"outer": {"inner": "val"}}'
        r = engine._parse_json_response(raw)
        assert r == {"outer": {"inner": "val"}}

    def test_empty(self):
        from octoever.extraction.engine import ExtractionEngine
        engine = ExtractionEngine()
        assert engine._parse_json_response("") is None
        assert engine._parse_json_response("not json at all") is None


# ---------------------------------------------------------------------------
# _validate_fields
# ---------------------------------------------------------------------------

class TestValidateFields:
    def test_required_missing(self):
        from octoever.extraction.engine import ExtractionEngine
        engine = ExtractionEngine()
        config = _mk_config(fields=[
            {"name": "name", "label": "姓名", "required": True},
            {"name": "amount", "label": "金额", "required": False},
        ])
        errors, blocking = engine._validate_fields({"name": ""}, config)
        assert len(errors) == 1
        assert "姓名" in errors[0]

    def test_block_on_required(self):
        from octoever.extraction.engine import ExtractionEngine
        engine = ExtractionEngine()
        config = _mk_config(
            block_on_required=True,
            fields=[{"name": "name", "label": "姓名", "required": True}],
        )
        errors, blocking = engine._validate_fields({}, config)
        assert blocking is True

    def test_number_format_fail(self):
        from octoever.extraction.engine import ExtractionEngine
        engine = ExtractionEngine()
        config = _mk_config(fields=[
            {"name": "amount", "label": "金额", "type": "number", "validation": r"\d+"},
        ])
        errors, blocking = engine._validate_fields({"amount": "abc"}, config)
        assert len(errors) == 1

    def test_number_format_ok(self):
        from octoever.extraction.engine import ExtractionEngine
        engine = ExtractionEngine()
        config = _mk_config(fields=[
            {"name": "amount", "label": "金额", "type": "number", "validation": r"\d+"},
        ])
        errors, _ = engine._validate_fields({"amount": "100万元"}, config)
        assert len(errors) == 0

    def test_enum_validation(self):
        from octoever.extraction.engine import ExtractionEngine
        engine = ExtractionEngine()
        config = _mk_config(fields=[
            {"name": "type", "label": "类型", "type": "enum", "validation": "转账,汇款,现金"},
        ])
        errors, _ = engine._validate_fields({"type": "转账"}, config)
        assert len(errors) == 0

        errors, _ = engine._validate_fields({"type": "刷卡"}, config)
        assert len(errors) == 1

    def test_string_regex(self):
        from octoever.extraction.engine import ExtractionEngine
        engine = ExtractionEngine()
        config = _mk_config(fields=[
            {"name": "id_card", "label": "身份证", "type": "string",
             "validation": r"\d{17}[\dXx]"},
        ])
        errors, _ = engine._validate_fields({"id_card": "12345678901234567X"}, config)
        assert errors == []

        errors, _ = engine._validate_fields({"id_card": "12345"}, config)
        assert len(errors) == 1


# ---------------------------------------------------------------------------
# _extract_token_count
# ---------------------------------------------------------------------------

def test_extract_token_count_none():
    from octoever.extraction.engine import ExtractionEngine
    engine = ExtractionEngine()
    assert engine._extract_token_count(None) == (0, 0, 0)
    assert engine._extract_token_count({}) == (0, 0, 0)


def test_extract_token_count():
    from octoever.extraction.engine import ExtractionEngine
    engine = ExtractionEngine()

    class FakeResp:
        def __init__(self):
            self.response_metadata = {"token_usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150}}

    i, o, t = engine._extract_token_count(FakeResp())
    assert i == 100
    assert o == 50
    assert t == 150


# ---------------------------------------------------------------------------
# _calc_confidence
# ---------------------------------------------------------------------------

def test_calc_confidence_basic():
    from octoever.extraction.engine import ExtractionEngine
    engine = ExtractionEngine()
    config = _mk_config(fields=[
        {"name": "name", "type": "string"},
        {"name": "amount", "type": "number", "validation": r"\d+"},
    ])
    # raw 中包含字段名 → +0.1 加分
    scores = engine._calc_confidence(
        {"name": "张三", "amount": "10000"}, config, '\"name\": \"张三\"'
    )
    assert scores["name"] >= 0.8
    assert scores["amount"] >= 0.8  # 有值: 0.8, 数字类型走 string regex 分支? no


def test_calc_confidence_empty():
    from octoever.extraction.engine import ExtractionEngine
    engine = ExtractionEngine()
    config = _mk_config(fields=[{"name": "name"}])
    scores = engine._calc_confidence({"name": ""}, config, "")
    assert scores["name"] == 0.0


# ---------------------------------------------------------------------------
# _match_review_conditions
# ---------------------------------------------------------------------------

class _FakeRule:
    def __init__(self, trigger_mode="none", conditions=None):
        self.trigger_mode = trigger_mode
        self.conditions = conditions or []


def test_match_review_no_condition():
    from octoever.extraction.engine_review import _match_review_conditions

    rule = _FakeRule(trigger_mode="none")
    assert _match_review_conditions(rule, {}) is True


def test_match_review_confidence():
    from octoever.extraction.engine_review import _match_review_conditions

    rule = _FakeRule(trigger_mode="any", conditions=[
        {"field": "confidence", "operator": "<", "value": "50"},
    ])
    # 所有字段置信度平均 < 50%
    result = {"confidence": {"name": 0.3, "amount": 0.4}}
    assert _match_review_conditions(rule, result) is True

    # 置信度高 → 不触发
    result2 = {"confidence": {"name": 0.8}}
    assert _match_review_conditions(rule, result2) is False


def test_match_review_extracted_contains():
    from octoever.extraction.engine_review import _match_review_conditions

    rule = _FakeRule(trigger_mode="any", conditions=[
        {"field": "extracted_field", "operator": "contains", "value": "异常"},
    ])
    result = {"extracted": {"remark": "资金异常流入"}}
    assert _match_review_conditions(rule, result) is True

    result2 = {"extracted": {"remark": "正常"}}
    assert _match_review_conditions(rule, result2) is False


def test_match_review_all_conditions():
    from octoever.extraction.engine_review import _match_review_conditions

    rule = _FakeRule(trigger_mode="all", conditions=[
        {"field": "confidence", "operator": "<", "value": "80"},
        {"field": "extracted_field", "operator": "contains", "value": "异常"},
    ])
    result = {"confidence": {"name": 0.5}, "extracted": {"remark": "异常"}}
    assert _match_review_conditions(rule, result) is True

    # 只满足第一个，不满足第二个 → 不触发
    result2 = {"confidence": {"name": 0.5}, "extracted": {"remark": "正常"}}
    assert _match_review_conditions(rule, result2) is False


# ---------------------------------------------------------------------------
# _extract_by_regex
# ---------------------------------------------------------------------------

def test_extract_by_regex_basic():
    from octoever.extraction.engine import ExtractionEngine
    engine = ExtractionEngine()
    config = _mk_config(fields=[
        {"name": "phone", "validation": r"(1[3-9]\d{9})"},
        {"name": "amount", "validation": r"(\d+\.?\d*)元"},
    ])
    result = engine._extract_by_regex(
        "张三电话13812345678汇款5000.5元到账", "src_001", 0, config, None
    )
    assert result["status"] == "success"
    assert result["extracted"]["phone"] == "13812345678"
    assert result["extracted"]["amount"] == "5000.5"
    assert result["model_name"] == "regex"


def test_extract_by_regex_missing_required():
    from octoever.extraction.engine import ExtractionEngine
    engine = ExtractionEngine()
    config = _mk_config(fields=[
        {"name": "phone", "validation": r"(1[3-9]\d{9})", "required": True,
         "label": "手机号"},
    ])
    result = engine._extract_by_regex("没有手机号的文本", "src_002", 0, config, None)
    assert result["status"] == "pending_review"
    assert "手机号" in result["error"]
    assert "提取" not in result["extracted"] or result["extracted"] == {}


def test_extract_by_regex_block_on_required():
    from octoever.extraction.engine import ExtractionEngine
    engine = ExtractionEngine()
    config = _mk_config(
        block_on_required=True,
        fields=[{"name": "phone", "validation": r"(1[3-9]\d{9})", "required": True,
                 "label": "手机号"}],
    )
    result = engine._extract_by_regex("无手机号", "src_003", 0, config, None)
    assert result["status"] == "failed"


def test_extract_by_regex_invalid_pattern():
    from octoever.extraction.engine import ExtractionEngine
    engine = ExtractionEngine()
    config = _mk_config(fields=[
        {"name": "bad", "validation": r"((((unclosed group", "label": "错误字段"},
    ])
    result = engine._extract_by_regex("some text", "src_004", 0, config, None)
    assert "正则无效" in result["error"]


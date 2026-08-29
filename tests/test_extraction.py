"""测试 extraction engine 核心纯函数。"""

from __future__ import annotations

from datetime import datetime

import pytest

from octoever.extraction.engine_extract import (
    _calc_confidence,
    _extract_by_regex,
    _extract_token_count,
    _parse_json_response,
    _sensitive_hits,
    _validate_fields,
)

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
        r = _parse_json_response('{"name": "张三", "age": 30}')
        assert r == {"name": "张三", "age": 30}

    def test_markdown_code_block(self):
        raw = 'Here is the result:\n```json\n{"name": "张三"}\n```\nDone.'
        r = _parse_json_response(raw)
        assert r == {"name": "张三"}

    def test_extract_first_braces(self):
        raw = 'Prefix text {"key": "value"} suffix text'
        r = _parse_json_response(raw)
        assert r == {"key": "value"}

    def test_nested_braces(self):
        raw = '{"outer": {"inner": "val"}}'
        r = _parse_json_response(raw)
        assert r == {"outer": {"inner": "val"}}

    def test_empty(self):
        assert _parse_json_response("") is None
        assert _parse_json_response("not json at all") is None


# ---------------------------------------------------------------------------
# _validate_fields
# ---------------------------------------------------------------------------

class TestValidateFields:
    def test_required_missing(self):
        config = _mk_config(fields=[
            {"name": "name", "label": "姓名", "required": True},
            {"name": "amount", "label": "金额", "required": False},
        ])
        errors, _ = _validate_fields({"name": ""}, config)
        assert len(errors) == 1
        assert "姓名" in errors[0]

    def test_block_on_required(self):
        config = _mk_config(
            block_on_required=True,
            fields=[{"name": "name", "label": "姓名", "required": True}],
        )
        _, blocking = _validate_fields({}, config)
        assert blocking is True

    def test_number_format_fail(self):
        config = _mk_config(fields=[
            {"name": "amount", "label": "金额", "type": "number", "validation": r"\d+"},
        ])
        errors, _ = _validate_fields({"amount": "abc"}, config)
        assert len(errors) == 1

    def test_number_format_ok(self):
        config = _mk_config(fields=[
            {"name": "amount", "label": "金额", "type": "number", "validation": r"\d+"},
        ])
        errors, _ = _validate_fields({"amount": "100万元"}, config)
        assert len(errors) == 0

    def test_enum_validation(self):
        config = _mk_config(fields=[
            {"name": "type", "label": "类型", "type": "enum", "validation": "转账,汇款,现金"},
        ])
        errors, _ = _validate_fields({"type": "转账"}, config)
        assert len(errors) == 0

        errors, _ = _validate_fields({"type": "刷卡"}, config)
        assert len(errors) == 1

    def test_string_regex(self):
        config = _mk_config(fields=[
            {"name": "id_card", "label": "身份证", "type": "string",
             "validation": r"\d{17}[\dXx]"},
        ])
        errors, _ = _validate_fields({"id_card": "12345678901234567X"}, config)
        assert errors == []

        errors, _ = _validate_fields({"id_card": "12345"}, config)
        assert len(errors) == 1


# ---------------------------------------------------------------------------
# PIPL 敏感字段闸门（_sensitive_hits + 正则路径 pending_review）
# ---------------------------------------------------------------------------

class TestSensitiveGate:
    def _config(self, **over):
        fields = [{"name": "id_card", "label": "身份证号", "sensitive": True},
                  {"name": "name", "label": "姓名"}]
        return _mk_config(fields=fields, **over)

    def test_hits_sensitive_value(self):
        assert _sensitive_hits({"id_card": "330483199001011234"}, self._config()) == ["身份证号"]

    def test_empty_value_no_hit(self):
        assert _sensitive_hits({"id_card": ""}, self._config()) == []

    def test_non_sensitive_field_ignored(self):
        assert _sensitive_hits({"name": "张三"}, self._config()) == []

    def test_regex_sensitive_hit_pending_review(self):
        config = _mk_config(fields=[
            {"name": "id_card", "label": "身份证号", "sensitive": True,
             "validation": r"(\d{17}[\dXx])"},
            {"name": "name", "label": "姓名", "validation": r"([一-龥]{2,4})"},
        ])
        result = _extract_by_regex(
            "嫌疑人张三身份证330483199001011234", "src_s_01", 0, config, None
        )
        # 敏感字段命中 → pending_review + review_reason + error 说明
        assert result["status"] == "pending_review"
        assert result["review_reason"] == "敏感字段命中（需人工确认）"
        assert "身份证号" in result["error"]
        assert result["extracted"]["id_card"] == "330483199001011234"

    def test_regex_sensitive_no_value_success(self):
        config = _mk_config(fields=[
            {"name": "id_card", "label": "身份证号", "sensitive": True,
             "validation": r"(\d{17}[\dXx])"},
        ])
        result = _extract_by_regex("文本里没有身份证", "src_s_02", 0, config, None)
        # 敏感字段声明但未抽出值 → 不误伤，仍为 success
        assert result["status"] == "success"
        assert result["review_reason"] == ""

    def test_regex_sensitive_plus_blocking_failed(self):
        config = _mk_config(
            block_on_required=True,
            fields=[{"name": "id_card", "label": "身份证号", "sensitive": True,
                     "validation": r"(\d{17}[\dXx])", "required": True}],
        )
        result = _extract_by_regex("无身份证", "src_s_03", 0, config, None)
        # 阻断性必填缺失优先 → failed（敏感命中不覆盖 failed）
        assert result["status"] == "failed"


# ---------------------------------------------------------------------------
# _trigger_review：PIPL 敏感字段命中 → 自动建审核记录（rule_id="sensitive"）+ 去重
# ---------------------------------------------------------------------------

class TestSensitiveReviewTrigger:
    def _mk_task(self):
        from octoever.extraction.store import ExtractionTask
        return ExtractionTask(id="t_sens_01", name="敏感任务", config_id="", status="finished")

    def _save_sensitive_results(self, task_id: str):
        from octoever.extraction.store import get_extraction_store
        store = get_extraction_store("default")
        # 不建任务行：_trigger_review 只需 task.id + 结果行（无外键依赖）
        store.save_results(task_id, [
            {"id": "r1", "index": 0, "status": "pending_review",
             "review_reason": "敏感字段命中（需人工确认）",
             "extracted": {"id_card": "330483199001011234"},
             "created_at": datetime(2026, 8, 29, 10, 0, 0)},
            {"id": "r2", "index": 1, "status": "success", "review_reason": "",
             "extracted": {"name": "张三"},
             "created_at": datetime(2026, 8, 29, 10, 0, 1)},
        ])
        return store

    @pytest.mark.asyncio
    async def test_trigger_review_creates_sensitive_record(self):
        from octoever.extraction.engine_review import _trigger_review
        from octoever.review.store import get_review_store
        task = self._mk_task()
        self._save_sensitive_results("t_sens_01")
        await _trigger_review(task, "default")
        records = get_review_store("default").list_records(limit=99999)
        sens = [r for r in records if r.rule_id == "sensitive"]
        assert len(sens) == 1
        assert sens[0].task_id == "t_sens_01"
        assert sens[0].result_id == "r1"
        assert sens[0].status == "pending"
        # 普通 success 结果不建敏感审核记录
        assert len(records) == 1

    @pytest.mark.asyncio
    async def test_trigger_review_dedupes_sensitive_records(self):
        from octoever.extraction.engine_review import _trigger_review
        from octoever.review.store import get_review_store
        task = self._mk_task()
        self._save_sensitive_results("t_sens_01")
        await _trigger_review(task, "default")
        await _trigger_review(task, "default")
        records = get_review_store("default").list_records(limit=99999)
        sens = [r for r in records if r.rule_id == "sensitive"]
        assert len(sens) == 1  # 重复触发不重复建

    @pytest.mark.asyncio
    async def test_trigger_review_sensitive_survives_persist(self):
        """review_reason 标记经 save_results 落库后仍可读回（此前被丢弃导致闸门失效）。"""
        from octoever.extraction.store import get_extraction_store
        store = self._save_sensitive_results("t_sens_01")
        results = store.get_results("t_sens_01", limit=99999)
        r1 = next(r for r in results if r["id"] == "r1")
        assert r1["status"] == "pending_review"
        assert r1["review_reason"] == "敏感字段命中（需人工确认）"


# ---------------------------------------------------------------------------
# _apply_sampling_gate：抽样人工确认闸门（off/sample/all + 置信度优先 + 溢出全抽）
# ---------------------------------------------------------------------------

class TestSamplingGate:
    def _mk_task(self, sampling):
        from octoever.extraction.store import ExtractionTask
        return ExtractionTask(id="t_sample_01", name="抽样任务", config_id="",
                              status="finished",
                              exec_settings={"save_to_db": True, "sampling": sampling})

    def _save_results(self, task_id: str, results: list[dict]):
        from octoever.extraction.store import get_extraction_store
        store = get_extraction_store("default")
        store.save_results(task_id, [
            {"id": r["id"], "index": i, "status": "success", "review_reason": "",
             "confidence": r.get("confidence", {"f": 0.5}),
             "extracted": {"name": r["id"]},
             "created_at": datetime(2026, 8, 29, 10, 0, i)}
            for i, r in enumerate(results)
        ])
        return store

    @pytest.mark.asyncio
    async def test_sampling_off_no_change(self):
        from octoever.extraction.engine_review import _apply_sampling_gate
        task = self._mk_task({"mode": "off"})
        store = self._save_results("t_sample_01", [{"id": "r0"}, {"id": "r1"}])
        n = await _apply_sampling_gate(task, store)
        assert n == 0
        results = store.get_results("t_sample_01", limit=99999)
        assert all(r["status"] == "success" for r in results)

    @pytest.mark.asyncio
    async def test_sampling_picks_n_and_marks_pending(self):
        from octoever.extraction.engine_review import _apply_sampling_gate
        task = self._mk_task({"mode": "sample", "sample_size": 2})
        store = self._save_results("t_sample_01", [{"id": f"r{i}"} for i in range(4)])
        n = await _apply_sampling_gate(task, store)
        assert n == 2
        results = store.get_results("t_sample_01", limit=99999)
        pending = [r for r in results if r["status"] == "pending_review"]
        success = [r for r in results if r["status"] == "success"]
        assert len(pending) == 2 and len(success) == 2
        assert all(r["review_reason"] == "抽样人工确认" for r in pending)

    @pytest.mark.asyncio
    async def test_sampling_all_marks_all(self):
        from octoever.extraction.engine_review import _apply_sampling_gate
        task = self._mk_task({"mode": "all"})
        store = self._save_results("t_sample_01", [{"id": f"r{i}"} for i in range(3)])
        n = await _apply_sampling_gate(task, store)
        assert n == 3
        results = store.get_results("t_sample_01", limit=99999)
        assert all(r["status"] == "pending_review" and r["review_reason"] == "全量人工确认"
                   for r in results)

    @pytest.mark.asyncio
    async def test_sampling_size_overflow(self):
        from octoever.extraction.engine_review import _apply_sampling_gate
        task = self._mk_task({"mode": "sample", "sample_size": 10})
        store = self._save_results("t_sample_01", [{"id": f"r{i}"} for i in range(3)])
        n = await _apply_sampling_gate(task, store)
        assert n == 3  # sample_size 大于结果数 → 全抽，不崩
        results = store.get_results("t_sample_01", limit=99999)
        assert all(r["status"] == "pending_review" for r in results)

    @pytest.mark.asyncio
    async def test_sampling_confidence_max_prefers_low(self):
        from octoever.extraction.engine_review import _apply_sampling_gate
        task = self._mk_task({"mode": "sample", "sample_size": 2, "confidence_max": 0.6})
        store = self._save_results("t_sample_01", [
            {"id": "low1", "confidence": {"f": 0.2}},
            {"id": "low2", "confidence": {"f": 0.3}},
            {"id": "hi1", "confidence": {"f": 0.9}},
            {"id": "hi2", "confidence": {"f": 0.95}},
        ])
        n = await _apply_sampling_gate(task, store)
        assert n == 2
        results = store.get_results("t_sample_01", limit=99999)
        pending_ids = {r["id"] for r in results if r["status"] == "pending_review"}
        assert pending_ids == {"low1", "low2"}  # 确定性：只抽低置信度


# ---------------------------------------------------------------------------
# _trigger_review：抽样人工确认命中 → 自动建审核记录（rule_id="sample"）+ 去重
# ---------------------------------------------------------------------------

class TestSampleReviewTrigger:
    def _mk_task(self):
        from octoever.extraction.store import ExtractionTask
        return ExtractionTask(id="t_sample_02", name="抽样任务", config_id="", status="finished")

    def _save_sample_results(self, task_id: str):
        from octoever.extraction.store import get_extraction_store
        store = get_extraction_store("default")
        store.save_results(task_id, [
            {"id": "s1", "index": 0, "status": "pending_review",
             "review_reason": "抽样人工确认", "extracted": {"name": "a"},
             "created_at": datetime(2026, 8, 29, 10, 0, 0)},
            {"id": "s2", "index": 1, "status": "pending_review",
             "review_reason": "全量人工确认", "extracted": {"name": "b"},
             "created_at": datetime(2026, 8, 29, 10, 0, 1)},
            {"id": "s3", "index": 2, "status": "success", "review_reason": "",
             "extracted": {"name": "c"},
             "created_at": datetime(2026, 8, 29, 10, 0, 2)},
        ])
        return store

    @pytest.mark.asyncio
    async def test_trigger_review_creates_sample_records(self):
        from octoever.extraction.engine_review import _trigger_review
        from octoever.review.store import get_review_store
        task = self._mk_task()
        self._save_sample_results("t_sample_02")
        await _trigger_review(task, "default")
        records = get_review_store("default").list_records(limit=99999)
        sample = [r for r in records if r.rule_id == "sample"]
        assert len(sample) == 2  # 抽样 + 全量各建一条
        assert {r.result_id for r in sample} == {"s1", "s2"}
        assert all(r.status == "pending" for r in sample)
        # 普通 success 结果不建抽样审核记录
        assert {r.result_id for r in records} == {"s1", "s2"}

    @pytest.mark.asyncio
    async def test_trigger_review_dedupes_sample_records(self):
        from octoever.extraction.engine_review import _trigger_review
        from octoever.review.store import get_review_store
        task = self._mk_task()
        self._save_sample_results("t_sample_02")
        await _trigger_review(task, "default")
        await _trigger_review(task, "default")
        records = get_review_store("default").list_records(limit=99999)
        sample = [r for r in records if r.rule_id == "sample"]
        assert len(sample) == 2  # 重复触发不重复建


# ---------------------------------------------------------------------------
# _extract_token_count
# ---------------------------------------------------------------------------

def test_extract_token_count_none():
    assert _extract_token_count(None) == (0, 0, 0)
    assert _extract_token_count({}) == (0, 0, 0)


def test_extract_token_count():

    class FakeResp:
        def __init__(self):
            self.response_metadata = {"token_usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150}}

    i, o, t = _extract_token_count(FakeResp())
    assert i == 100
    assert o == 50
    assert t == 150


# ---------------------------------------------------------------------------
# _calc_confidence
# ---------------------------------------------------------------------------

def test_calc_confidence_basic():
    config = _mk_config(fields=[
        {"name": "name", "type": "string"},
        {"name": "amount", "type": "number", "validation": r"\d+"},
    ])
    # raw 中包含字段名 → +0.1 加分
    scores = _calc_confidence(
        {"name": "张三", "amount": "10000"}, config, '\"name\": \"张三\"'
    )
    assert scores["name"] >= 0.8
    assert scores["amount"] >= 0.8  # 有值: 0.8, 数字类型走 string regex 分支? no


def test_calc_confidence_empty():
    config = _mk_config(fields=[{"name": "name"}])
    scores = _calc_confidence({"name": ""}, config, "")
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
    config = _mk_config(fields=[
        {"name": "phone", "validation": r"(1[3-9]\d{9})"},
        {"name": "amount", "validation": r"(\d+\.?\d*)元"},
    ])
    result = _extract_by_regex(
        "张三电话13812345678汇款5000.5元到账", "src_001", 0, config, None
    )
    assert result["status"] == "success"
    assert result["extracted"]["phone"] == "13812345678"
    assert result["extracted"]["amount"] == "5000.5"
    assert result["model_name"] == "regex"


def test_extract_by_regex_missing_required():
    config = _mk_config(fields=[
        {"name": "phone", "validation": r"(1[3-9]\d{9})", "required": True,
         "label": "手机号"},
    ])
    result = _extract_by_regex("没有手机号的文本", "src_002", 0, config, None)
    assert result["status"] == "pending_review"
    assert "手机号" in result["error"]
    assert "提取" not in result["extracted"] or result["extracted"] == {}


def test_extract_by_regex_block_on_required():
    config = _mk_config(
        block_on_required=True,
        fields=[{"name": "phone", "validation": r"(1[3-9]\d{9})", "required": True,
                 "label": "手机号"}],
    )
    result = _extract_by_regex("无手机号", "src_003", 0, config, None)
    assert result["status"] == "failed"


def test_extract_by_regex_invalid_pattern():
    config = _mk_config(fields=[
        {"name": "bad", "validation": r"((((unclosed group", "label": "错误字段"},
    ])
    result = _extract_by_regex("some text", "src_004", 0, config, None)
    assert "正则无效" in result["error"]


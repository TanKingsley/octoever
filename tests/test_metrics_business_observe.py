"""B6 问数耗时/token 观测测试 —— metrics_business.py 新增的 stage/request/token 指标。

与 test_metrics_business.py（计数器+派生比率）互补：聚焦 B6 追加的三族直方图/Counter，
只进 /metrics 不参与比率派生、不写 _SEEN_TENANTS。每测试用唯一 tenant 隔离标签系列。

skipif：prometheus_client 缺失或 BUSINESS_METRICS_ENABLED=False → 降级 no-op。
"""

from __future__ import annotations

import pytest

import octoever.metrics_business as mb

pytestmark = pytest.mark.skipif(
    mb._NL2SQL_STAGE_DURATION is None, reason="prometheus_client 未装/指标关闭，业务观测降级 no-op"
)


def _find(prefix, suffix, tenant, stage=None):
    """REGISTRY collect 中取直方图/Counter 某样本（suffix ∈ {_count,_sum,_total}）。"""
    for m in mb.REGISTRY.collect():
        for s in m.samples:
            s_labels = getattr(s, "labels", None) or {}
            if not s.name.startswith(prefix + suffix):
                continue
            if s_labels.get("tenant_id") != tenant:
                continue
            if stage is not None and s_labels.get("stage") != stage:
                continue
            return s.value
    return None


def test_stage_duration_histogram():
    t = "b6_stage"
    mb.stage_duration(t, "schema", 500.0)
    mb.stage_duration(t, "schema", 1500.0)
    mb.stage_duration(t, "llm", 3000.0)

    # 毫秒入参 → 内部 /1000 记秒
    assert _find("nl2sql_stage_duration_seconds", "_count", t, "schema") == 2
    assert _find("nl2sql_stage_duration_seconds", "_sum", t, "schema") == pytest.approx(2.0)
    assert _find("nl2sql_stage_duration_seconds", "_count", t, "llm") == 1
    assert _find("nl2sql_stage_duration_seconds", "_sum", t, "llm") == pytest.approx(3.0)
    # 只记了 schema/llm，未记别的 stage
    assert _find("nl2sql_stage_duration_seconds", "_count", t, "execution") is None


def test_request_duration_histogram():
    t = "b6_req"
    mb.request_finished(t, 1234.5)
    assert _find("nl2sql_request_duration_seconds", "_count", t) == 1
    assert _find("nl2sql_request_duration_seconds", "_sum", t) == pytest.approx(1.2345)


def test_llm_tokens_counter():
    t = "b6_tok"
    mb.llm_tokens(t, 100)
    mb.llm_tokens(t, 50)
    assert _find("nl2sql_llm_tokens", "_total", t) == 150
    # 0 与 None 不计数
    mb.llm_tokens(t, 0)
    mb.llm_tokens(t, None)  # type: ignore[arg-type]
    assert _find("nl2sql_llm_tokens", "_total", t) == 150


def test_observe_does_not_seed_rate_tenants():
    """耗时/token 只进 /metrics，不写 _SEEN_TENANTS（比率 Collector 不受噪声租户污染）。"""
    t = "b6_no_rate"
    mb.stage_duration(t, "schema", 10.0)
    mb.request_finished(t, 20.0)
    mb.llm_tokens(t, 3)
    assert t not in mb._SEEN_TENANTS


def test_registry_exposes_b6_families():
    t = "b6_reg"
    mb.stage_duration(t, "schema", 10.0)
    mb.request_finished(t, 20.0)
    mb.llm_tokens(t, 3)
    names = {m.name for m in mb.REGISTRY.collect()}
    assert "nl2sql_stage_duration_seconds" in names
    assert "nl2sql_request_duration_seconds" in names
    assert "nl2sql_llm_tokens" in names

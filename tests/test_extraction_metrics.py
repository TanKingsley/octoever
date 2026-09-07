"""B6 智能提取观测指标测试 —— extraction/metrics.py + engine_extract._provider_and_model。

- 每测试用唯一 tenant：计数器/直方图按标签系列隔离（prometheus_client 全局 REGISTRY），
  跨测试零污染。
- skipif：prometheus_client 缺失或 EXTRACTION_METRICS_ENABLED=False 时整模块降级 no-op。
- 引擎级埋点走真实 run_task 路径，由 test_extraction*.py 既有回归覆盖（默认 metrics 开启、
  对象非 None），本文件聚焦函数级计数语义。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import octoever.extraction.metrics as em
from octoever.extraction.engine_extract import _provider_and_model

try:
    from prometheus_client import REGISTRY
except Exception:  # noqa: BLE001  与 metrics 模块同款降级
    REGISTRY = None

pytestmark = pytest.mark.skipif(
    em.EXTRACTION_TASKS is None, reason="prometheus_client 未装/指标关闭，extraction 指标降级 no-op"
)


def _counter(metric, *labels):
    return metric.labels(*labels)._value.get()


def _h_sample(metric, name_suffix, tenant, *labels):
    """REGISTRY collect 里找 Histogram 的 _count/_sum 样本（含 stage 等额外标签匹配）。"""
    for m in REGISTRY.collect():
        for s in m.samples:
            s_labels = getattr(s, "labels", None) or {}
            if s.name == metric._name + name_suffix and s_labels.get("tenant_id") == tenant:
                if labels and s_labels.get("stage") != labels[0]:
                    continue
                return s.value
    return None


# ───────────────────────── 函数级计数 ─────────────────────────

def test_task_finished_buckets_and_duration():
    t = "ex_metrics_task"
    em.task_finished(t, "completed", 1.25)
    em.task_finished(t, "completed", 0.75)
    em.task_finished(t, "failed", 0.5)

    assert _counter(em.EXTRACTION_TASKS, t, "completed") == 2
    assert _counter(em.EXTRACTION_TASKS, t, "failed") == 1
    # 任务墙钟直方图：2 次 completed 的累计时间（总收尾 3 次含 failed）
    assert _h_sample(em.EXTRACTION_TASK_DURATION, "_count", t) == 3
    assert _h_sample(em.EXTRACTION_TASK_DURATION, "_sum", t) == pytest.approx(2.5)


def test_stage_duration_records_seconds():
    t = "ex_metrics_stage"
    em.stage_duration(t, "prepare", 0.2)
    em.stage_duration(t, "extract", 1.5)
    assert _h_sample(em.EXTRACTION_STAGE_DURATION, "_count", t, "prepare") == 1
    assert _h_sample(em.EXTRACTION_STAGE_DURATION, "_sum", t, "prepare") == pytest.approx(0.2)
    assert _h_sample(em.EXTRACTION_STAGE_DURATION, "_count", t, "extract") == 1
    assert _h_sample(em.EXTRACTION_STAGE_DURATION, "_sum", t, "extract") == pytest.approx(1.5)


def test_record_llm_call_tokens_and_duration():
    t = "ex_metrics_llm"
    # total+input+output 齐备 → 三个 direction 都计；elapsed_ms → Histogram 记秒
    em.record_llm(t, "openai", "gpt-x", elapsed_ms=800.0, input_tokens=10, output_tokens=20, total_tokens=30)
    assert _counter(em.EXTRACTION_LLM_CALLS, t, "openai", "gpt-x") == 1
    assert _counter(em.EXTRACTION_LLM_TOKENS, t, "openai", "gpt-x", "total") == 30
    assert _counter(em.EXTRACTION_LLM_TOKENS, t, "openai", "gpt-x", "input") == 10
    assert _counter(em.EXTRACTION_LLM_TOKENS, t, "openai", "gpt-x", "output") == 20
    assert _h_sample(em.EXTRACTION_LLM_DURATION, "_count", t) == 1
    assert _h_sample(em.EXTRACTION_LLM_DURATION, "_sum", t) == pytest.approx(0.8)


def test_record_llm_zero_tokens_not_counted():
    """适配器缺省只回 total、input/output 为 0 → 不伪造 input/output 计数。"""
    t = "ex_metrics_llm_zerotok"
    em.record_llm(t, "openai", "gpt-x", elapsed_ms=100.0, input_tokens=0, output_tokens=0, total_tokens=5)
    assert _counter(em.EXTRACTION_LLM_TOKENS, t, "openai", "gpt-x", "total") == 5
    # 未触碰的 input/output 系列读为 0（prometheus_client 未创建标签系列）
    assert _counter(em.EXTRACTION_LLM_TOKENS, t, "openai", "gpt-x", "input") == 0
    assert _counter(em.EXTRACTION_LLM_TOKENS, t, "openai", "gpt-x", "output") == 0


def test_record_llm_duration_units_are_seconds():
    """elapsed_ms=1000 → Histogram _sum 记 1.0 秒（观测统一秒口径）。"""
    t = "ex_metrics_llm_secs"
    em.record_llm(t, "deepseek", "m", elapsed_ms=1000.0, input_tokens=0, output_tokens=0, total_tokens=1)
    assert _h_sample(em.EXTRACTION_LLM_DURATION, "_sum", t) == pytest.approx(1.0)


# ───────────────────────── _provider_and_model 标签推导 ─────────────────────────

def test_provider_and_model_branches():
    # None → 全局默认 provider / light_model
    assert _provider_and_model(None)[0] in ("openai",)
    # 自建 mode（poweragent/fastgpt/dify）且带 base_url → 各用其 mode
    for mode in ("poweragent", "fastgpt", "dify"):
        m = SimpleNamespace(mode=mode, base_url="http://x", model_name="m1", name="")
        assert _provider_and_model(m) == (mode, "m1")
    # 其余带 base_url → openai_compat
    m = SimpleNamespace(mode="custom", base_url="http://x", model_name="m2", name="")
    assert _provider_and_model(m) == ("openai_compat", "m2")
    # model_name 为空 → 回退 name
    m = SimpleNamespace(mode="custom", base_url="", model_name="", name="fallback")
    assert _provider_and_model(m) == ("openai", "fallback")


# ───────────────────────── /metrics 暴露 ─────────────────────────

def test_registry_exposes_extraction_families():
    """REGISTRY 端到端可收集：各 family 出现（先各触发一次以产生标签系列）。"""
    t = "ex_metrics_reg"
    em.task_finished(t, "completed", 0.1)
    em.stage_duration(t, "prepare", 0.1)
    em.record_llm(t, "openai", "gpt-x", elapsed_ms=100.0, input_tokens=0, output_tokens=0, total_tokens=1)
    names = {m.name for m in REGISTRY.collect()}
    assert "extraction_tasks" in names
    assert "extraction_task_duration_seconds" in names
    assert "extraction_stage_duration_seconds" in names
    assert "extraction_llm_calls" in names
    assert "extraction_llm_duration_seconds" in names
    assert "extraction_llm_tokens" in names

"""智能提取观测指标 —— 任务收尾 / 阶段耗时 / LLM 调用与 token → Prometheus /metrics。

镜像 crawl/metrics.py：模块导入即注册、依赖缺失降级 no-op、进程内计数（后端重启清零，
Prometheus 抓取端保留历史）。开关 EXTRACTION_METRICS_ENABLED（config.py，默认 True）为逃生口。

指标（标签均含 tenant_id，多租户隔离）：
- extraction_tasks_total{status}                 任务收尾分桶，status ∈ {completed, failed, partial, cancelled}
- extraction_task_duration_seconds              单任务墙钟耗时 Histogram
- extraction_stage_duration_seconds{stage}      阶段耗时 Histogram，stage ∈ {prepare, extract, save}
- extraction_llm_calls_total{provider,model}    LLM 调用次数
- extraction_llm_duration_seconds{provider,model}  单次 LLM 调用墙钟耗时 Histogram
- extraction_llm_tokens_total{provider,model,direction}  token 计数，direction ∈ {total, input, output}
  （input/output 仅当适配器返回真实 usage 时计数，缺省只记 total，不伪造）
"""

from __future__ import annotations

try:
    from prometheus_client import Counter, Histogram

    _PROM = True
except Exception:  # noqa: BLE001 —— 依赖缺失降级，与 crawl/metrics.py 同款
    Counter = Histogram = None
    _PROM = False

# 总开关：EXTRACTION_METRICS_ENABLED=False 时全部指标降级为 None（配合逃生口）。
try:
    from ..config import settings as _settings

    _ENABLED = _PROM and bool(getattr(_settings, "extraction_metrics_enabled", True))
except Exception:  # noqa: BLE001 —— config 异常不影响引擎
    _ENABLED = _PROM


def _metric(name: str, doc: str, labelnames: tuple[str, ...], typ) -> object | None:
    if not _PROM or not _ENABLED:
        return None
    return typ(name, doc, labelnames)


EXTRACTION_TASKS = _metric(
    "extraction_tasks_total",
    "智能提取任务收尾次数（按结果分桶：completed / failed / partial / cancelled）",
    ("tenant_id", "status"),
    Counter,
)
EXTRACTION_TASK_DURATION = _metric(
    "extraction_task_duration_seconds",
    "智能提取单任务墙钟耗时（秒，Histogram；_execute 入口到完成/收尾）",
    ("tenant_id",),
    Histogram,
)
EXTRACTION_STAGE_DURATION = _metric(
    "extraction_stage_duration_seconds",
    "智能提取阶段耗时（秒，Histogram；prepare=配置加载+读源，extract=并发逐条，save=落库）",
    ("tenant_id", "stage"),
    Histogram,
)
EXTRACTION_LLM_CALLS = _metric(
    "extraction_llm_calls_total",
    "智能提取 LLM 调用次数（按 provider/model）",
    ("tenant_id", "provider", "model"),
    Counter,
)
EXTRACTION_LLM_DURATION = _metric(
    "extraction_llm_duration_seconds",
    "智能提取单次 LLM 调用墙钟耗时（秒，Histogram）",
    ("tenant_id", "provider", "model"),
    Histogram,
)
EXTRACTION_LLM_TOKENS = _metric(
    "extraction_llm_tokens_total",
    "智能提取 LLM 调用累计 token（按 provider/model/direction：total / input / output）",
    ("tenant_id", "provider", "model", "direction"),
    Counter,
)


def task_finished(tenant_id: str, status: str, seconds: float) -> None:
    """记录一次任务收尾：耗时 Histogram + 结果分桶。status ∈ {completed, failed, partial, cancelled}。"""
    if EXTRACTION_TASK_DURATION is not None:
        EXTRACTION_TASK_DURATION.labels(tenant_id).observe(seconds)
    if EXTRACTION_TASKS is not None:
        EXTRACTION_TASKS.labels(tenant_id, status).inc()


def stage_duration(tenant_id: str, stage: str, seconds: float) -> None:
    """记录一个阶段墙钟耗时。stage ∈ {prepare, extract, save}。"""
    if EXTRACTION_STAGE_DURATION is not None:
        EXTRACTION_STAGE_DURATION.labels(tenant_id, stage).observe(seconds)


def record_llm(tenant_id: str, provider: str, model: str, elapsed_ms: float,
               input_tokens: int, output_tokens: int, total_tokens: int) -> None:
    """记录一次成功 LLM 调用：耗时 Histogram + 调用计数 + token（按 direction，0 值不计数）。

    elapsed_ms 为单次推理墙钟（不含云端文件上传等前置）。token 缺省（仅 total）时只记 total，
    不伪造 input/output。
    """
    if EXTRACTION_LLM_DURATION is not None:
        EXTRACTION_LLM_DURATION.labels(tenant_id, provider, model).observe(elapsed_ms / 1000.0)
    if EXTRACTION_LLM_CALLS is not None:
        EXTRACTION_LLM_CALLS.labels(tenant_id, provider, model).inc()
    total = int(total_tokens or 0)
    if total > 0 and EXTRACTION_LLM_TOKENS is not None:
        EXTRACTION_LLM_TOKENS.labels(tenant_id, provider, model, "total").inc(total)
        inp = int(input_tokens or 0)
        out = int(output_tokens or 0)
        if inp > 0:
            EXTRACTION_LLM_TOKENS.labels(tenant_id, provider, model, "input").inc(inp)
        if out > 0:
            EXTRACTION_LLM_TOKENS.labels(tenant_id, provider, model, "output").inc(out)

"""爬虫观测指标 —— 抓取成功率 / 解析失败率 / 去重率 / 数据新鲜度 → Prometheus /metrics。

用 prometheus_client 默认全局 REGISTRY（main.py:232 的 Instrumentator 已暴露 /metrics），
模块导入即注册，无需改 main.py。依赖缺失时降级 no-op（main.py 同款 try/except 风格），
爬取功能不因观测缺失而中断。

五个指标（标签均含 tenant_id + source_id，多租户隔离）：
- crawl_fetches_total{outcome}：抓取尝试按结果分桶，outcome ∈ {ok, http_4xx, http_5xx, error}
- crawl_parse_fail_total{stage}：页面抓取成功但解析产出为空，stage ∈ {list, detail, sitemap}
- crawl_dedup_skipped_total{kind}：URL / 内容 hash 去重跳过，kind ∈ {url, content}
- crawl_items_produced_total：去重后实际产出条数（去重率 / 解析失败率的分母）
- crawl_last_success_unixtime_seconds：最近一次产出数据的 unix 秒，新鲜度 = now - value

计数进程内、后端重启清零（Prometheus 抓取端保留历史）——v1 有意为之，不落库。
"""

from __future__ import annotations

import time

try:
    from prometheus_client import Counter, Gauge, Histogram

    _PROM = True
except Exception:  # pragma: no cover —— 依赖缺失降级，与 main.py:232 同款
    Counter = Gauge = Histogram = None
    _PROM = False

# 总开关：CRAWL_METRICS_ENABLED=False 时全部指标降级为 None（配合 CRAWL_METRICS_ENABLED 逃生口）。
try:
    from ..config import settings as _settings

    _ENABLED = _PROM and bool(getattr(_settings, "crawl_metrics_enabled", True))
except Exception:  # pragma: no cover —— config 异常不影响引擎
    _ENABLED = _PROM


def _metric(name: str, doc: str, labelnames: tuple[str, ...], typ) -> object | None:
    if not _PROM or not _ENABLED:
        return None
    return typ(name, doc, labelnames)


CRAWL_FETCHES = _metric(
    "crawl_fetches_total",
    "爬取抓取尝试次数（按结果分桶：ok / http_4xx / http_5xx / error）",
    ("tenant_id", "source_id", "outcome"),
    Counter,
)
CRAWL_PARSE_FAIL = _metric(
    "crawl_parse_fail_total",
    "解析失败次数（页面抓取成功但选择器/解析产出为空）",
    ("tenant_id", "source_id", "stage"),
    Counter,
)
CRAWL_DEDUP_SKIP = _metric(
    "crawl_dedup_skipped_total",
    "去重跳过条数（URL 重复 / 内容 hash 重复）",
    ("tenant_id", "source_id", "kind"),
    Counter,
)
CRAWL_ITEMS = _metric(
    "crawl_items_produced_total",
    "产出数据条数（经 URL/内容去重后落 items）",
    ("tenant_id", "source_id"),
    Counter,
)
CRAWL_LAST_SUCCESS = _metric(
    "crawl_last_success_unixtime_seconds",
    "最近一次成功产出数据的 unix 时间戳（秒）；新鲜度 = 当前时间 - 该值",
    ("tenant_id", "source_id"),
    Gauge,
)


def fetch(source_id: str, tenant_id: str, outcome: str) -> None:
    """记录一次抓取尝试（页面已实际请求）。outcome ∈ {ok, http_4xx, http_5xx, error}。"""
    if CRAWL_FETCHES is not None:
        CRAWL_FETCHES.labels(tenant_id, source_id, outcome).inc()


def parse_fail(source_id: str, tenant_id: str, stage: str) -> None:
    """记录一次解析失败（页面抓取成功但解析产出为空）。stage ∈ {list, detail, sitemap}。"""
    if CRAWL_PARSE_FAIL is not None:
        CRAWL_PARSE_FAIL.labels(tenant_id, source_id, stage).inc()


def dedup_skip(source_id: str, tenant_id: str, kind: str) -> None:
    """记录一次去重跳过。kind ∈ {url, content}。"""
    if CRAWL_DEDUP_SKIP is not None:
        CRAWL_DEDUP_SKIP.labels(tenant_id, source_id, kind).inc()


def item_produced(source_id: str, tenant_id: str) -> None:
    """记录一条经去重后实际产出的数据。"""
    if CRAWL_ITEMS is not None:
        CRAWL_ITEMS.labels(tenant_id, source_id).inc()


def mark_success(source_id: str, tenant_id: str) -> None:
    """标记最近一次成功产出数据的时间（数据新鲜度）。"""
    if CRAWL_LAST_SUCCESS is not None:
        CRAWL_LAST_SUCCESS.labels(tenant_id, source_id).set_to_current_time()


CRAWL_RUN_DURATION = _metric(
    "crawl_run_duration_seconds",
    "单次采集任务时长（秒，Histogram；start_run 到 finish_run 的墙钟耗时）",
    ("tenant_id", "source_id"),
    Histogram,
)
CRAWL_RUNS = _metric(
    "crawl_runs_total",
    "采集任务收尾次数（按结果分类：success / partial / empty / error / cancelled / paused）",
    ("tenant_id", "source_id", "status"),
    Counter,
)
CRAWL_RUN_HIT_RATE = _metric(
    "crawl_run_hit_rate",
    "最近一次运行的选择器命中率（0-100，Gauge 快照）",
    ("tenant_id", "source_id"),
    Gauge,
)
CRAWL_RUNNING = _metric(
    "crawl_running_sources",
    "当前正在运行的采集源数（Gauge）",
    ("tenant_id",),
    Gauge,
)
CRAWL_QUEUE_DEPTH = _metric(
    "crawl_queue_depth",
    "本轮调度 tick 到期但未能启动的采集源数（近似队列深度；多实例仅代表持锁实例视角）",
    ("tenant_id",),
    Gauge,
)


def run_finished(source_id: str, tenant_id: str, status: str, seconds: float) -> None:
    """记录一次任务收尾：运行时长 + 结果分类。

    status ∈ {success, partial, empty, error, cancelled, paused}，按 runner 回写的原始值
    直接作 Prometheus label（paused = 任务暂停；partial/empty = 部分采集/未采集到）。
    **不收口成少量桶**：前端「可达率/采集率」与任务面文案都依赖这些值各自可辨。
    """
    if CRAWL_RUN_DURATION is not None:
        CRAWL_RUN_DURATION.labels(tenant_id, source_id).observe(seconds)
    if CRAWL_RUNS is not None:
        CRAWL_RUNS.labels(tenant_id, source_id, status).inc()


def set_running(tenant_id: str, n: int) -> None:
    """刷新「正在运行的采集源数」Gauge（runner 状态变更处调用）。"""
    if CRAWL_RUNNING is not None:
        CRAWL_RUNNING.labels(tenant_id).set(n)


def set_queue_depth(tenant_id: str, n: int) -> None:
    """刷新「到期未启动的采集源数」Gauge（调度器 tick 末尾调用）。"""
    if CRAWL_QUEUE_DEPTH is not None:
        CRAWL_QUEUE_DEPTH.labels(tenant_id).set(n)


def set_hit_rate(source_id: str, tenant_id: str, rate: float) -> None:
    """刷新最近一次运行的选择器命中率 Gauge（不 gate 在 drift.enabled）。"""
    if CRAWL_RUN_HIT_RATE is not None:
        CRAWL_RUN_HIT_RATE.labels(tenant_id, source_id).set(rate)


CRAWL_PREVIEW_LIMITED = _metric(
    "crawl_preview_rate_limited_total",
    "试抓预览被限流拒绝次数（按桶：static / render）",
    ("tenant_id", "bucket"),
    Counter,
)
CRAWL_QUOTA_DENIED = _metric(
    "crawl_quota_denied_total",
    "每日配额用尽被拒启动的任务次数（manual / scheduler 触发合计）",
    ("tenant_id",),
    Counter,
)


def preview_rate_limited(tenant_id: str, bucket: str) -> None:
    """记录一次试抓预览限流拒绝。bucket ∈ {static, render}。"""
    if CRAWL_PREVIEW_LIMITED is not None:
        CRAWL_PREVIEW_LIMITED.labels(tenant_id, bucket).inc()


def quota_denied(tenant_id: str) -> None:
    """记录一次因当日配额用尽被拒启动（手动 429 / 调度退避共用此计数点）。"""
    if CRAWL_QUOTA_DENIED is not None:
        CRAWL_QUOTA_DENIED.labels(tenant_id).inc()


def _now_ts() -> float:
    """暴露当前 unix 秒（供面板/测试计算新鲜度）。"""
    return time.time()

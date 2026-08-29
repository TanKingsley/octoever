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
    from prometheus_client import Counter, Gauge

    _PROM = True
except Exception:  # pragma: no cover —— 依赖缺失降级，与 main.py:232 同款
    Counter = Gauge = None
    _PROM = False


def _metric(name: str, doc: str, labelnames: tuple[str, ...], typ) -> object | None:
    return typ(name, doc, labelnames) if _PROM else None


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


def _now_ts() -> float:
    """暴露当前 unix 秒（供面板/测试计算新鲜度）。"""
    return time.time()

"""
业务观测指标 —— NL2SQL 管线质量信号 → Prometheus /metrics。

跟随 crawl/metrics.py 同款模式：模块导入即注册、依赖缺失降级 no-op、进程内计数。
采集端每次抓取 /metrics 时由自定义 Collector 实时算比率（不落库、不依赖后台任务）。

四组计数器（标签均含 tenant_id，多租户隔离）：
- nl2sql_cache_lookups_total{source}   语义缓存查询按来源分桶
  source ∈ {hit_direct, hit_substituted, hit_llm_fill, miss}
- nl2sql_validation_total{outcome}     Step 6 生成 SQL 校验结果（修复率分母）
  outcome ∈ {pass, fail}
- nl2sql_sql_repairs_total{method}     校验失败后的修复次数
  method ∈ {rule, llm}
- nl2sql_executions_total{outcome}     Step 7 执行结果
  outcome ∈ {ok, error}；error 即「校验通过但执行失败」= 验证器假阳
- nl2sql_breaker_open_total{leg}       链路熔断**跳闸次数**（每次跳闸 +1，不是当前状态；leg ∈ {llm, execution}）
- nl2sql_breaker_rejected_total{leg}   被熔断**短路**、没有真正发出的调用次数（用户看到的"稍后重试"）
- nl2sql_validation_degraded_total{reason} 校验因 schema 不完整而**放宽**的次数
  reason ∈ {partial_introspection, schema_unavailable}；⛔ 这不是校验失败（status 仍可能是 pass）

三个派生比率 Gauge（BUSINESS_METRICS_RATE_WINDOW_SECONDS 秒滑窗，scrape 时实时算）：
- nl2sql_cache_hit_rate{tenant_id}      = 命中 / 全部缓存查询
- nl2sql_repair_rate{tenant_id}         = 修复 / 全部校验
- nl2sql_false_positive_rate{tenant_id} = 执行失败 / 全部执行（校验通过仍报错的假阳）

耗时 / token 指标（B6 可观测性，进 /metrics 但不参与比率派生）：
- nl2sql_stage_duration_seconds{stage}  各阶段墙钟耗时 Histogram，stage ∈ {schema,fewshot,cache,llm,validation,execution,insight}
- nl2sql_request_duration_seconds       单次请求总墙钟耗时 Histogram
- nl2sql_llm_tokens_total               生成阶段累计 token Counter
"""

from __future__ import annotations

import time
from collections import deque

try:
    from prometheus_client import REGISTRY, Counter, Histogram
    from prometheus_client.metrics_core import Metric
    from prometheus_client.registry import Collector

    _PROM = True
except Exception:  # noqa: BLE001  依赖缺失降级，与 crawl/metrics.py 同款
    Counter = REGISTRY = Metric = Collector = Histogram = None
    _PROM = False

# 总开关：BUSINESS_METRICS_ENABLED=False 时全部指标降级为 None（逃生口）。
try:
    from ..config import settings as _settings

    _ENABLED = _PROM and bool(getattr(_settings, "business_metrics_enabled", True))
    _WINDOW_SECONDS = float(getattr(_settings, "business_metrics_rate_window_seconds", 600))
except Exception:  # noqa: BLE001  config 异常不影响管线
    _ENABLED = _PROM
    _WINDOW_SECONDS = 600.0


def _metric(name: str, doc: str, labelnames: tuple[str, ...], typ) -> object | None:
    if not _PROM or not _ENABLED:
        return None
    return typ(name, doc, labelnames)


# ── 计数器 ────────────────────────────────────────────────────────────────

_CACHE_LOOKUPS = _metric(
    "nl2sql_cache_lookups_total",
    "语义缓存查询次数（按来源：hit_direct / hit_substituted / hit_llm_fill / miss）",
    ("tenant_id", "source"),
    Counter,
)
_VALIDATIONS = _metric(
    "nl2sql_validation_total",
    "生成 SQL 校验结果（pass / fail；修复率分母）",
    ("tenant_id", "outcome"),
    Counter,
)
_REPAIRS = _metric(
    "nl2sql_sql_repairs_total",
    "SQL 修复次数（rule=确定性表名修复，llm=LLM 修复）",
    ("tenant_id", "method"),
    Counter,
)
_EXECUTIONS = _metric(
    "nl2sql_executions_total",
    "SQL 执行结果（ok / error；error=校验通过但执行失败，即验证器假阳）",
    ("tenant_id", "outcome"),
    Counter,
)

# 🔴 熔断指标**不带 tenant_id**：leg 只有两个取值，加租户就是「租户 × 腿」基数；
# 谁被熔断了看日志（`[nl2sql] leg=... key=...`）与 `/metrics` 的计数就够。
# ⛔ 数据源 id / 表名更不许进 label。
_BREAKER_OPEN = _metric(
    "nl2sql_breaker_open_total",
    "查询链路熔断跳闸次数（leg ∈ {llm, execution}）",
    ("leg",),
    Counter,
)
_BREAKER_REJECTED = _metric(
    "nl2sql_breaker_rejected_total",
    "被熔断短路、没有真正发出的调用次数（leg ∈ {llm, execution}）",
    ("leg",),
    Counter,
)

_VALIDATION_DEGRADED = _metric(
    "nl2sql_validation_degraded_total",
    "校验因 schema 不完整而放宽的次数（reason ∈ {partial_introspection, schema_unavailable}）",
    ("reason",),
    Counter,
)

_SEEN_TENANTS: set[str] = set()  # 出现过的租户（Collector 据此枚举 per-tenant 比率）


def _child_value(counter, *label_vals: str) -> float:
    """读取计数器某组标签的当前累计值（封装 _value.get，避免散落私有 API）。"""
    try:
        return counter.labels(*label_vals)._value.get()
    except Exception:  # noqa: BLE001  标签组合未创建 / 类型异常 → 视为 0
        return 0.0


def cache_lookup(tenant_id: str, source: str) -> None:
    """记录一次语义缓存查询。source ∈ {hit_direct, hit_substituted, hit_llm_fill, miss}。"""
    if _CACHE_LOOKUPS is not None:
        _SEEN_TENANTS.add(tenant_id)
        _CACHE_LOOKUPS.labels(tenant_id, source).inc()


def validation(tenant_id: str, outcome: str) -> None:
    """记录一次生成 SQL 校验结论。outcome ∈ {pass, fail}。"""
    if _VALIDATIONS is not None:
        _SEEN_TENANTS.add(tenant_id)
        _VALIDATIONS.labels(tenant_id, outcome).inc()


def repair(tenant_id: str, method: str) -> None:
    """记录一次修复动作。method ∈ {rule, llm}。"""
    if _REPAIRS is not None:
        _SEEN_TENANTS.add(tenant_id)
        _REPAIRS.labels(tenant_id, method).inc()


def execution(tenant_id: str, outcome: str) -> None:
    """记录一次实际执行结果。outcome ∈ {ok, error}。"""
    if _EXECUTIONS is not None:
        _SEEN_TENANTS.add(tenant_id)
        _EXECUTIONS.labels(tenant_id, outcome).inc()


def breaker_open(leg: str) -> None:
    """记录一次链路熔断**跳闸**（leg ∈ {llm, execution}）。⛔ 不记租户/数据源。"""
    if _BREAKER_OPEN is not None:
        _BREAKER_OPEN.labels(leg).inc()


def breaker_rejected(leg: str) -> None:
    """记录一次被熔断**短路**的调用（没有真正发出）。"""
    if _BREAKER_REJECTED is not None:
        _BREAKER_REJECTED.labels(leg).inc()


def validation_degraded(reason: str) -> None:
    """记录一次「因 schema 不完整而放宽校验」（未知 ≠ 不存在，账本 O-6）。

    ⛔ 不计入 `validation(pass/fail)`：那次校验可能仍然通过，放宽本身是另一个事实。
    """
    if _VALIDATION_DEGRADED is not None:
        _VALIDATION_DEGRADED.labels(reason).inc()


# ── 耗时 / token（B6：阶段时长与请求时长 Histogram + LLM token Counter）──
# 只进 /metrics，不进 _SEEN_TENANTS / 比率 Collector（无派生语义）。

_NL2SQL_STAGE_DURATION = _metric(
    "nl2sql_stage_duration_seconds",
    "NL2SQL 各阶段墙钟耗时（秒，Histogram；schema/fewshot/cache/llm/validation/execution/insight）",
    ("tenant_id", "stage"),
    Histogram,
)
_NL2SQL_REQUEST_DURATION = _metric(
    "nl2sql_request_duration_seconds",
    "单次 NL2SQL 请求总墙钟耗时（秒，Histogram）",
    ("tenant_id",),
    Histogram,
)
_NL2SQL_LLM_TOKENS = _metric(
    "nl2sql_llm_tokens_total",
    "NL2SQL LLM 生成阶段累计 token（Counter）",
    ("tenant_id",),
    Counter,
)


def stage_duration(tenant_id: str, stage: str, elapsed_ms: float) -> None:
    """记录一个管线阶段的墙钟耗时（毫秒入参，Histogram 记秒）。

    stage ∈ {schema, fewshot, cache, llm, validation, execution, insight}。
    """
    if _NL2SQL_STAGE_DURATION is not None:
        _NL2SQL_STAGE_DURATION.labels(tenant_id, stage).observe(elapsed_ms / 1000.0)


def request_finished(tenant_id: str, elapsed_ms: float) -> None:
    """记录一次请求总耗时（毫秒入参，Histogram 记秒）。"""
    if _NL2SQL_REQUEST_DURATION is not None:
        _NL2SQL_REQUEST_DURATION.labels(tenant_id).observe(elapsed_ms / 1000.0)


def llm_tokens(tenant_id: str, tokens: int) -> None:
    """累加一次 LLM 生成的 token 数。"""
    if _NL2SQL_LLM_TOKENS is not None:
        _NL2SQL_LLM_TOKENS.labels(tenant_id).inc(int(tokens or 0))


# ── O-11：Schema 阶段的**召回规模**（只记数量，⛔ 不记表名）──
# 🔴 表名绝不进 label：标签是 `(tenant, status)`，加表名就等于按「租户 × 表数」基数爆炸。
#    「召回了哪几张表、得分多少」走 SSE 事件（前端当场可见，不进时序库）。
_NL2SQL_SCHEMA_RECALL = _metric(
    "nl2sql_schema_recall_tables",
    "NL2SQL Schema 阶段注入提示词的表数（Histogram；status ∈ done / degraded）",
    ("tenant_id", "status"),
    Histogram,
)
_NL2SQL_SCHEMA_COLUMNS = _metric(
    "nl2sql_schema_columns",
    "NL2SQL Schema 阶段列数（Histogram；phase ∈ before / after，after = 列级 ACL 裁后进提示词的）",
    ("tenant_id", "phase"),
    Histogram,
)


def schema_recall(tenant_id: str, status: str, tables: int,
                  columns_before: int, columns_after: int) -> None:
    """记录本次 Schema 阶段的召回规模（⛔ 不记表名 / 列名，与事件面同一纪律）。"""
    if _NL2SQL_SCHEMA_RECALL is not None:
        _NL2SQL_SCHEMA_RECALL.labels(tenant_id, status).observe(int(tables))
    if _NL2SQL_SCHEMA_COLUMNS is not None:
        _NL2SQL_SCHEMA_COLUMNS.labels(tenant_id, "before").observe(int(columns_before))
        _NL2SQL_SCHEMA_COLUMNS.labels(tenant_id, "after").observe(int(columns_after))


# ── 派生比率 Collector（scrape 时按滑窗实时算）──────────────────────────

_CACHE_SOURCES = ("hit_direct", "hit_substituted", "hit_llm_fill", "miss")


class _BusinessRateCollector(Collector):
    """每次 /metrics 抓取时，从计数器累计值按滑窗算三个业务比率 Gauge。"""

    def __init__(self, window_seconds: float = _WINDOW_SECONDS):
        self._window = window_seconds
        self._samples: deque[tuple[float, dict[str, dict[str, float]]]] = deque()

    # ---- 快照：每个租户的原始累计值 ----

    def _snapshot(self) -> dict[str, dict[str, float]]:
        snap: dict[str, dict[str, float]] = {}
        for t in _SEEN_TENANTS:
            cache_total = sum(_child_value(_CACHE_LOOKUPS, t, s) for s in _CACHE_SOURCES)
            cache_hit = cache_total - _child_value(_CACHE_LOOKUPS, t, "miss")
            val_total = _child_value(_VALIDATIONS, t, "pass") + _child_value(_VALIDATIONS, t, "fail")
            repairs = _child_value(_REPAIRS, t, "rule") + _child_value(_REPAIRS, t, "llm")
            exec_total = _child_value(_EXECUTIONS, t, "ok") + _child_value(_EXECUTIONS, t, "error")
            exec_err = _child_value(_EXECUTIONS, t, "error")
            snap[t] = {
                "cache_hit": cache_hit, "cache_total": cache_total,
                "repairs": repairs, "val_total": val_total,
                "exec_err": exec_err, "exec_total": exec_total,
            }
        return snap

    def collect(self):
        if not _PROM or not _ENABLED or _CACHE_LOOKUPS is None:
            return

        now = time.time()
        self._samples.append((now, self._snapshot()))
        while len(self._samples) > 1 and now - self._samples[0][0] > self._window:
            self._samples.popleft()

        old_ts, old = self._samples[0]
        elapsed = now - old_ts
        if elapsed <= 0:
            return  # 只有一帧，无窗口可比
        _, cur = self._samples[-1]

        cache_m = Metric("nl2sql_cache_hit_rate", "缓存命中率（滑窗，命中/全部缓存查询）", "gauge")
        repair_m = Metric("nl2sql_repair_rate", "SQL 修复率（滑窗，修复/全部校验）", "gauge")
        fp_m = Metric("nl2sql_false_positive_rate", "假阳率（滑窗，校验通过但执行失败/全部执行）", "gauge")

        for t, cur_v in cur.items():
            # 新租户首个窗口内无旧帧 → 以零为基线（增量=自出现以来的全部值）
            old_v = old.get(t) or {k: 0.0 for k in cur_v}
            d = {k: cur_v[k] - old_v[k] for k in cur_v}
            if d["cache_total"] > 0:
                cache_m.add_sample("nl2sql_cache_hit_rate", {"tenant_id": t},
                                   d["cache_hit"] / d["cache_total"])
            if d["val_total"] > 0:
                repair_m.add_sample("nl2sql_repair_rate", {"tenant_id": t},
                                    d["repairs"] / d["val_total"])
            if d["exec_total"] > 0:
                fp_m.add_sample("nl2sql_false_positive_rate", {"tenant_id": t},
                                d["exec_err"] / d["exec_total"])

        for m in (cache_m, repair_m, fp_m):
            if m.samples:
                yield m


if _ENABLED:
    try:
        REGISTRY.register(_BusinessRateCollector())
    except Exception:  # noqa: S110, BLE001  重复注册/注册异常不阻断管线
        pass

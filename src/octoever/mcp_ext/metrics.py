"""外部工具（第三方 MCP server）的观测指标 → Prometheus /metrics。

照 `crawl/metrics.py` 的形状：用 prometheus_client 默认全局 REGISTRY
（`main.py` 的 Instrumentator 已暴露 `/metrics`）、**模块导入即注册**（无需改 main.py）、
依赖缺失时降级 no-op（每个调用点先判 `is not None`）。

⚠️ **不是**照 `metrics_business.py` —— 那是 NL4SQL 专用文件，只有命名风格可借。

四个指标（标签均含 tenant_id，多租户隔离；server 维度另带 server_id）：
- `mcp_ext_calls_total{tenant_id,server_id,outcome}`：外部调用按结果分桶，
  outcome ∈ {ok, remote_error, transport_error}
- `mcp_ext_tool_duration_seconds{tenant_id,server_id}`：外部调用耗时直方图
- `mcp_ext_breaker_open_total{server_id}`：熔断跳闸**次数**（每次跳闸 +1，不是当前状态）
- `mcp_ext_quota_denied_total{tenant_id}`：因超配额而未装配的次数

🔴 **`outcome` 的三档与熔断的计入判据是两件事**，别混：
`remote_error` 含「业务错误」与「4xx 拒绝」，它们**进指标但不进熔断**。
指标要的是"发生了什么"，熔断要的是"要不要暂停它"。

计数进程内、后端重启清零（Prometheus 抓取端保留历史）—— 与 crawl 同款，**有意不落库**。
"""

from __future__ import annotations

try:
    from prometheus_client import Counter, Histogram

    _PROM = True
except Exception:  # pragma: no cover —— 依赖缺失降级，与 crawl/metrics.py 同款
    Counter = Histogram = None
    _PROM = False

# 总开关：MCP_EXT_METRICS_ENABLED=False 时全部指标降级为 None。
try:
    from ..config import settings as _settings

    _ENABLED = _PROM and bool(getattr(_settings, "mcp_ext_metrics_enabled", True))
except Exception:  # pragma: no cover —— config 异常不影响外部工具
    _ENABLED = _PROM


def _metric(name: str, doc: str, labelnames: tuple[str, ...], typ) -> object | None:
    if not _PROM or not _ENABLED:
        return None
    return typ(name, doc, labelnames)


MCP_CALLS = _metric(
    "mcp_ext_calls_total",
    "外部工具调用次数（outcome: ok / remote_error / transport_error）",
    ("tenant_id", "server_id", "outcome"),
    Counter,
)
MCP_DURATION = _metric(
    "mcp_ext_tool_duration_seconds",
    "外部工具调用耗时（秒）",
    ("tenant_id", "server_id"),
    Histogram,
)
MCP_BREAKER_OPEN = _metric(
    "mcp_ext_breaker_open_total",
    "外部服务熔断跳闸次数（每次跳闸 +1；不是「当前是否跳闸」）",
    ("server_id",),
    Counter,
)
MCP_QUOTA_DENIED = _metric(
    "mcp_ext_quota_denied_total",
    "因超出每日调用配额而未装配外部工具的次数",
    ("tenant_id",),
    Counter,
)


def record_call(tenant_id: str, server_id: str, outcome: str, elapsed_s: float) -> None:
    """记一次外部调用的结果与耗时。🔴 **绝不抛**（调用点在 `_handler` 的 `finally` 里）。"""
    try:
        if MCP_CALLS is not None:
            MCP_CALLS.labels(tenant_id=tenant_id, server_id=server_id,
                             outcome=outcome).inc()
        if MCP_DURATION is not None:
            MCP_DURATION.labels(tenant_id=tenant_id, server_id=server_id).observe(elapsed_s)
    except Exception:  # pragma: no cover —— 观测失败绝不影响调用本身
        pass


def record_breaker_open(server_id: str) -> None:
    """记一次跳闸。🔴 绝不抛。"""
    try:
        if MCP_BREAKER_OPEN is not None:
            MCP_BREAKER_OPEN.labels(server_id=server_id).inc()
    except Exception:  # pragma: no cover
        pass


def record_quota_denied(tenant_id: str) -> None:
    """记一次"因为超配额所以一个外部工具都没挂"。🔴 绝不抛。

    ⚠️ 每次装配命中一次 —— 不是每次调用。它与 `mcp_ext_calls_total` 的量级不同是正常的
    （前者按"轮"计，后者按"次"计）。
    """
    try:
        if MCP_QUOTA_DENIED is not None:
            MCP_QUOTA_DENIED.labels(tenant_id=tenant_id).inc()
    except Exception:  # pragma: no cover
        pass

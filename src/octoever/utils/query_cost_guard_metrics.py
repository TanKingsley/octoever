"""查询成本防护的观测指标 → Prometheus /metrics（P0-2 C3）。

照 `crawl/metrics.py` 的形状：模块导入即注册、`prometheus_client` 缺失时降级 no-op、
进程内计数（重启清零，Prometheus 抓取端保留历史）。

两个指标，问的是**两个相反的问题**：

- `query_cost_guard_blocked_total{tenant_id, table}` —— 防护**起了作用**多少次。
  按表分桶是为了回答「哪张表在被人无脑全表扫」，那是调索引/调阈值的依据。
- `query_cost_guard_failopen_total{tenant_id, dialect}` —— 防护**没起作用**了多少次
  （EXPLAIN 失败 / 方言不支持 / 配置读不到 ⇒ 一律放行）。
  🔴 这个数**必须有人看**：它涨起来时防护是"看着开着、其实没在拦"，
  而行为上完全正常（查询照样成功）—— 唯一能发现的方式就是看这个计数器。

⚠️ 与防护本身**不同开关**：`QUERY_COST_GUARD_ENABLED=false` 时防护不判，
但「被拦」本来就不会发生；这里不再单独加 `*_METRICS_ENABLED` 逃生口 ——
多一个键就多一处升级时 `.env` 漂移的机会（见 deploy-env-key-upgrade-drift）。
"""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)

# 🔴 进程内镜像计数（P1-4）。为什么不能直接读 Prometheus：
# ① `prometheus_client` 缺失时上面整块是 no-op —— 那时大盘读到 0，看起来像「这个月没人被拦」；
# ② 从 REGISTRY 反查 label 组合要在客户端侧做，形状脆。
# ⇒ 写侧顺手记一份原始计数，读侧只读这份。⚠️ 同样**重启清零**，大盘必须显示这句话。
_counts: dict[str, dict[tuple[str, str], int]] = {"blocked": {}, "failopen": {}}
_counts_lock = threading.Lock()


def _bump(bucket: str, tenant_id: str | None, key: str) -> None:
    try:
        with _counts_lock:
            d = _counts[bucket]
            d[(tenant_id or "", key or "")] = d.get((tenant_id or "", key or ""), 0) + 1
    except Exception as e:  # noqa: BLE001
        logger.debug("成本防护计数镜像失败: %s", e)

try:
    from prometheus_client import Counter

    _PROM = True
except Exception:  # noqa: BLE001 —— 依赖缺失降级，与 crawl/metrics.py 同款
    Counter = None
    _PROM = False


def _metric(name: str, doc: str, labelnames: tuple[str, ...]) -> object | None:
    if not _PROM:
        return None
    try:
        return Counter(name, doc, labelnames)
    except Exception:  # noqa: BLE001 重复注册 / 无 REGISTRY 都不该影响查询
        return None


BLOCKED = _metric(
    "query_cost_guard_blocked_total",
    "查询成本防护拦截次数（通过 EXPLAIN 判定为无过滤的全表扫描且超阈值）",
    ("tenant_id", "table"),
)
FAILOPEN = _metric(
    "query_cost_guard_failopen_total",
    "查询成本防护**放行**次数（拿不到计划/配置 ⇒ 不敢判 ⇒ 放行）",
    ("tenant_id", "dialect"),
)


def _inc(metric, labels: tuple[str, ...]) -> None:
    if metric is None:
        return
    try:
        metric.labels(*labels).inc()
    except Exception as e:  # noqa: BLE001 指标失败绝不拖累查询
        logger.debug("成本防护指标计数失败: %s", e)


def record_blocked(tenant_id: str | None, table: str) -> None:
    _inc(BLOCKED, (tenant_id or "", table or ""))
    _bump("blocked", tenant_id, table)


def record_failopen(tenant_id: str | None, dialect: str) -> None:
    _inc(FAILOPEN, (tenant_id or "", dialect or ""))
    _bump("failopen", tenant_id, dialect)


def snapshot(tenant_id: str | None = None) -> dict:
    """大盘口径的拒绝量快照。

    `tenant_id` 为空 = 全平台；非空 = 只算该空间。
    🔴 `blocked` 与 `failopen` 必须**同时**出现在返回里：只看被拦数会把
    「防护根本没生效」读成「今天很干净」（见模块 docstring）。
    """
    with _counts_lock:
        blocked = dict(_counts["blocked"])
        failopen = dict(_counts["failopen"])

    def _pick(d):
        return {k: v for k, v in d.items() if not tenant_id or k[0] == tenant_id}

    b, f = _pick(blocked), _pick(failopen)
    return {
        "blocked": sum(b.values()),
        "failopen": sum(f.values()),
        "blocked_by_table": [
            {"table": k[1], "count": v}
            for k, v in sorted(b.items(), key=lambda kv: kv[1], reverse=True)[:10]
        ],
        "failopen_by_dialect": [
            {"dialect": k[1], "count": v}
            for k, v in sorted(f.items(), key=lambda kv: kv[1], reverse=True)[:10]
        ],
        "scope": "进程内（重启清零）",
    }


def reset_for_tests() -> None:
    """仅测试用：清空镜像计数。"""
    with _counts_lock:
        _counts["blocked"].clear()
        _counts["failopen"].clear()

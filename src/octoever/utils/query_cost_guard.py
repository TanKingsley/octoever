"""查询成本防护 —— 执行前「明显全表扫描」的拦截策略（P0-2）。

本模块**只做判定**，不连库、不发 EXPLAIN（那是 `db/executor.py` 的活儿）：
执行器把 EXPLAIN 出来的节点摊成 `ScanNode`，这里回答「拦不拦、为什么」。

## 判据：三件事**同时**成立才拦

```
① 计划里有一个**全表扫描**节点（MySQL type=ALL / PG Seq Scan / Oracle TABLE ACCESS FULL）
② 该节点的**估算行数** ≥ `max_scan_rows`
③ 语句里**没有任何过滤**（没有 WHERE / HAVING / LIMIT）
```

🔴 **①+② 单独不够**、**③ 单独也不够**：
- 大表带时间范围是**正常业务**（同样可能走全表扫描，估算行数也可能很大）⇒ 只按行数拦会一刀切；
- 没有 WHERE 的小表是全表扫描但很便宜 ⇒ 只按"有没有过滤"拦会误杀元数据查询。

🔴 **`LIMIT` 算过滤**：`SELECT * FROM big LIMIT 10` 在 MySQL/PG 上会提前停止，不贵。
⚠️ 这确实放过了「`LIMIT` 很大」与「`ORDER BY` + `LIMIT` 仍要全量排序」两种形状 ——
本版只求「明显」二字（见设计稿 §3 的取舍），⛔ 别为了多拦 5% 把误杀率抬上去。

## 放行的四种失败（全部 fail-open，且都要留日志）

| 情况 | 处置 | 理由 |
|---|---|---|
| EXPLAIN 失败 / 方言不支持 | 放行 | 拿不到计划 ≠ 查询有问题 |
| 估算行数未知（`None`） | 该节点不算候选 | 未知 ≠ 很大 |
| SQL 解析失败（判 ③ 时） | 放行 | 解析不了就不敢说它"没有过滤" |
| 防护总开关关闭 / 表在白名单 | 放行 | 配置意图 |

## 租户覆盖

`Tenant.config["query_cost_guard"]` = `{enabled?, max_scan_rows?, whitelist?}`，
**缺键回落平台 `settings`**（这与租户能力门控 ①「缺键必须=开」是同一条方向：
防护类开关缺失时，安全的那一侧是"开着"）。
⚠️ 白名单是**并集**：平台名单永远生效，租户只能**加**不能减
（否则租户把表全加进白名单就等于关掉功能，而界面看起来"防护还开着"）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from ..config import settings

logger = logging.getLogger(__name__)

#: 拒绝码。执行器把它放进 `ExecuteResult.error` 的前缀，管线据此给用户人话 + 写审计。
ERR_COST_GUARD = "COST_GUARD_FULL_SCAN"

#: 租户覆盖在 `Tenant.config` 里的键名。
_TENANT_KEY = "query_cost_guard"


@dataclass(frozen=True)
class ScanNode:
    """EXPLAIN 计划里的一个扫描节点（方言适配器摊平后的最小形状）。"""

    table: str
    full_scan: bool
    estimated_rows: int | None = None


@dataclass(frozen=True)
class GuardConfig:
    enabled: bool
    max_scan_rows: int
    whitelist: tuple[str, ...] = ()

    def is_whitelisted(self, table: str) -> bool:
        """按**裸名**或 `库.表` 匹配，大小写不敏感。

        `db.users` 进白名单时 `users` 也命中：EXPLAIN 各方言给的表名带不带库名不一致，
        要求两边写法完全一致会让「我明明加进白名单了」变成一个查不出来的哑巴。
        """
        if not table:
            return False
        t = table.strip().lower()
        bare = t.rsplit(".", 1)[-1]
        for item in self.whitelist:
            if t == item or bare == item.rsplit(".", 1)[-1]:
                return True
        return False


@dataclass(frozen=True)
class GuardDecision:
    blocked: bool
    code: str = ""
    table: str = ""
    estimated_rows: int = 0
    threshold: int = 0
    reason: str = ""

    def to_audit(self) -> dict:
        """进审计的载荷。⛔ 不含 SQL 原文（与 P0-3 同一条纪律，只描述判定）。"""
        return {"code": self.code, "table": self.table,
                "estimated_rows": self.estimated_rows, "threshold": self.threshold}


def parse_whitelist(raw: str | list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    """把 `"a, b.c"` / 列表 统一成小写去重的元组。空值 ⇒ 空元组。"""
    if not raw:
        return ()
    items = raw if isinstance(raw, (list, tuple)) else str(raw).split(",")
    out: list[str] = []
    for it in items:
        s = str(it).strip().lower()
        if s and s not in out:
            out.append(s)
    return tuple(out)


def platform_config() -> GuardConfig:
    return GuardConfig(
        enabled=bool(settings.query_cost_guard_enabled),
        max_scan_rows=int(settings.query_cost_guard_max_scan_rows or 0),
        whitelist=parse_whitelist(settings.query_cost_guard_whitelist),
    )


def resolve_config(override: dict | None) -> GuardConfig:
    """平台配置 + 租户覆盖 ⇒ 生效配置。**缺键回落平台值**（⛔ 不是回落「关」）。"""
    base = platform_config()
    if not isinstance(override, dict):
        return base
    enabled = override.get("enabled")
    rows = override.get("max_scan_rows")
    extra = parse_whitelist(override.get("whitelist"))
    return GuardConfig(
        enabled=base.enabled if enabled is None else bool(enabled),
        max_scan_rows=base.max_scan_rows if rows is None else int(rows),
        # 并集：平台名单是下限，租户只能加（见模块 docstring 最后一段）
        whitelist=tuple(dict.fromkeys(base.whitelist + extra)),
    )


def config_for(tenant_id: str | None) -> GuardConfig:
    """读租户覆盖（`Tenant.config["query_cost_guard"]`）后合并。

    🔴 **失败一律回落平台配置**：这是防护功能的配置读取，读不到时应当
    「按平台默认继续防护」而不是「因为读失败就放行」（那会让一次 DB 抖动关掉防护）。
    ⚠️ 本版**没有写面**（不做界面）⇒ 租户覆盖目前只能通过改库里那一列来设置；
    将来加写面**必须**走 `utils/tenant_config_store.py` 的串行化纪律。
    """
    if not tenant_id:
        return platform_config()
    try:
        from ..models.base import get_meta_session
        from ..models.core import Tenant as TenantModel
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            cfg = (row.config or {}) if row is not None else {}
        finally:
            session.close()
        return resolve_config(cfg.get(_TENANT_KEY))
    except Exception as e:  # noqa: BLE001 配置读失败不该让查询失败
        logger.warning("查询成本防护：读租户配置失败，回落平台默认（tenant=%s）：%s",
                       tenant_id, e)
        return platform_config()


#: 本仓内部方言名 → sqlglot 方言名（sqlglot 用 `postgres` / `tsql`，**不认**
#: `postgresql` / `mssql`）。
#: 🔴🔴 **漏掉这张表的后果是静默的**：sqlglot 抛 "Unknown dialect"，被下面的 fail-open
#: 接住 ⇒ 每一条 PG 查询都被判成「有过滤」⇒ 防护在 PG 上**从来没生效过，而且全绿**。
#: 与 `db/executor.py::_SQLGLOT_DIALECT` 是同一张表（那边给 `validate` 用），
#: 外加 `mariadb → mysql`（`explain_plan.SUPPORTED_DIALECTS` 里有 mariadb，
#: 但 sqlglot 同样只认 `mysql` ⇒ 漏了它，MariaDB 上防护一样静默失效）。
_SQLGLOT_DIALECT = {"postgresql": "postgres", "mssql": "tsql", "mariadb": "mysql"}


def is_filtered(sql: str, dialect: str | None = None) -> bool:
    """语句根节点上有没有 WHERE / HAVING / LIMIT。

    🔴 **解析失败 ⇒ True（当作"有过滤"= 放行）**：判定 ③ 只在能确定语句形状时成立，
    解析不了就不敢断言它「没有过滤」。⛔ 别改成 False —— 那样一条本地方言不支持的
    合法查询会被当成裸全表扫拦掉。
    """
    import sqlglot

    try:
        read = _SQLGLOT_DIALECT.get(dialect, dialect) if dialect else None
        stmts = sqlglot.parse(sql, read=read)
    except Exception as e:  # noqa: BLE001
        logger.debug("成本防护：SQL 解析失败，按有过滤放行: %s", e)
        return True
    if not stmts or stmts[0] is None:
        return True
    root = stmts[0]
    for key in ("where", "having", "limit"):
        if root.args.get(key) is not None:
            return True
    return False


def decide(scans: list[ScanNode], *, filtered: bool, config: GuardConfig) -> GuardDecision:
    """核心判定（纯函数）。`filtered` 由 `is_filtered()` 给出。"""
    if not config.enabled or filtered:
        return GuardDecision(blocked=False)
    threshold = config.max_scan_rows
    # 🔴 `0` / 负数 = **关闭判定**（与 `agent_retention_days` 等同一口径：0 是「关」，不是
    # 「阈值为零 ⇒ 每条都拦」）。⛔ 别在这里兜底成默认值 —— 那会让「我关了」变成「照拦」。
    if threshold <= 0:
        return GuardDecision(blocked=False)
    candidates = [
        s for s in scans
        if s.full_scan
        and s.estimated_rows is not None
        and s.estimated_rows >= threshold
        and not config.is_whitelisted(s.table)
    ]
    if not candidates:
        return GuardDecision(blocked=False)
    worst = max(candidates, key=lambda s: s.estimated_rows or 0)
    rows = int(worst.estimated_rows or 0)
    reason = (
        f"预计扫描 {rows:,} 行（阈值 {threshold:,}），且查询里没有 WHERE / LIMIT 过滤。"
        f"为避免打满数据库，已拒绝执行。请加上时间或主键条件后重试；"
        f"如确需全量导出，请联系管理员调整 QUERY_COST_GUARD_MAX_SCAN_ROWS。"
    )
    return GuardDecision(blocked=True, code=ERR_COST_GUARD, table=worst.table,
                         estimated_rows=rows, threshold=threshold, reason=reason)

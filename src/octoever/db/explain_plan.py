"""把 EXPLAIN 的计划摊成 `ScanNode` —— 查询成本防护的方言适配层（P0-2 C2）。

判定逻辑在 `utils/query_cost_guard.py`（纯函数）；这里只负责**问数据库要计划**，
并把它翻译成「哪个表、是不是全表扫描、估算多少行」。

| 方言 | 做法 | 全表扫描的判据 |
|---|---|---|
| MySQL / MariaDB | `EXPLAIN <sql>` | `type == "ALL"` |
| PostgreSQL | `EXPLAIN (FORMAT JSON) <sql>` | 计划树里 `Node Type` 以 `Seq Scan` 结尾 |
| Oracle | `EXPLAIN PLAN SET STATEMENT_ID=… FOR <sql>` + 读 `PLAN_TABLE` | `OPERATION='TABLE ACCESS'` 且 `OPTIONS='FULL'` |
| SQLite / MSSQL / 未知 | 不做 | —— |

## 三条纪律

1. 🔴 **失败就抛，由调用方 fail-open**：这里不吞异常 —— 吞在这里会让执行器
   分不清「计划没问题」与「拿不到计划」，而那两件事的处置完全相反（拦住 vs 放行）。
2. 🔴 **Oracle 的 `EXPLAIN PLAN` 是往 `PLAN_TABLE` 写行**，所以必须**带 statement_id
   并在 finally 里删掉自己的行**：既要不污染别人（并发的另一条查询），又要不留垃圾。
   ⚠️ 账号没有 `PLAN_TABLE` 权限时这一步直接失败 ⇒ 由调用方放行 + 日志写明「可能无权限」。
3. ⛔ **不执行被 EXPLAIN 的那条 SQL**：`EXPLAIN` 只出计划。⚠️ 但 `EXPLAIN PLAN FOR`
   在 Oracle 上确实会写 PLAN_TABLE（见 ②），那是唯一一处副作用。
"""

from __future__ import annotations

import json
import logging
import uuid

from ..utils.query_cost_guard import ScanNode

logger = logging.getLogger(__name__)

#: 支持跑 EXPLAIN 的方言。⛔ 不在表里的**一律不拦**（拿不到计划就不敢判）。
SUPPORTED_DIALECTS = frozenset({"mysql", "mariadb", "postgresql", "oracle"})


def is_supported(dialect: str) -> bool:
    return (dialect or "").lower() in SUPPORTED_DIALECTS


def _timeout_options(dialect: str, timeout_ms: int) -> dict:
    """EXPLAIN 语句**自己**的超时（红线：防护的防护）。

    形态照 `SQLExecutor._get_timeout_options()`：
    - PG 用 `statement_timeout`（对任意语句生效）；
    - MySQL 用 `max_execution_time`（毫秒；主要覆盖 SELECT 家族）。
    ⚠️ Oracle 的超时靠连接级 `call_timeout`（`SQLExecutor.__init__` 已注册），这里不重复设。
    """
    if timeout_ms and timeout_ms > 0:
        if dialect == "postgresql":
            return {"postgresql_execution_options": {"statement_timeout": f"{timeout_ms}ms"}}
        if dialect in ("mysql", "mariadb"):
            return {"mysql_execution_options": {"max_execution_time": int(timeout_ms)}}
    return {}


def _to_int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# ── 各方言 ────────────────────────────────────────────────────────────────


def _mysql_nodes(conn, sql: str, opts: dict) -> list[ScanNode]:
    from sqlalchemy import text

    result = conn.execute(text(f"EXPLAIN {sql}").execution_options(**opts))
    rows = result.mappings().all() if hasattr(result, "mappings") else []
    out = []
    for r in rows:
        table = r.get("table")
        if not table:  # 派生表 / 子查询行没有表名
            continue
        out.append(ScanNode(
            table=str(table),
            full_scan=str(r.get("type") or "").upper() == "ALL",
            estimated_rows=_to_int(r.get("rows")),
        ))
    return out


def _pg_nodes(conn, sql: str, opts: dict) -> list[ScanNode]:
    from sqlalchemy import text

    payload = conn.execute(
        text(f"EXPLAIN (FORMAT JSON) {sql}").execution_options(**opts)).scalar()
    if isinstance(payload, str):
        payload = json.loads(payload)
    # 驱动差异：asyncpg 给 dict，psycopg 给 [{"Plan": {...}}]
    root = payload[0] if isinstance(payload, list) and payload else payload
    if not isinstance(root, dict):
        return []
    out: list[ScanNode] = []

    def walk(node) -> None:
        if not isinstance(node, dict):
            return
        node_type = str(node.get("Node Type") or "")
        if node_type.endswith("Seq Scan"):
            out.append(ScanNode(
                table=str(node.get("Relation Name") or node.get("Alias") or ""),
                full_scan=True,
                estimated_rows=_to_int(node.get("Plan Rows")),
            ))
        for child in (node.get("Plans") or []):
            walk(child)

    walk(root.get("Plan"))
    return out


def _oracle_nodes(conn, sql: str, opts: dict) -> list[ScanNode]:
    from sqlalchemy import text

    # statement_id ≤ 30 字符；带随机后缀，避免与并发请求的 PLAN_TABLE 行互相污染。
    sid = f"occg{uuid.uuid4().hex[:12]}"
    try:
        conn.execute(text(
            f"EXPLAIN PLAN SET STATEMENT_ID = '{sid}' FOR {sql}").execution_options(**opts))
        rows = conn.execute(text(
            "SELECT OBJECT_NAME, OPERATION, OPTIONS, CARDINALITY FROM PLAN_TABLE "
            "WHERE STATEMENT_ID = :sid"), {"sid": sid}).fetchall()
    finally:
        # 🔴 自己的行自己删：PLAN_TABLE 是**共享表**，不清理会让后面每一次读都变慢，
        #    也会让别人（或下一次自己）读到脏行。清理失败不改变判定结果。
        try:
            conn.execute(text("DELETE FROM PLAN_TABLE WHERE STATEMENT_ID = :sid"), {"sid": sid})
        except Exception as e:  # noqa: BLE001
            logger.debug("成本防护：清理 PLAN_TABLE 失败（sid=%s）：%s", sid, e)

    out = []
    for name, operation, options, cardinality in rows:
        op = str(operation or "").upper()
        opt = str(options or "").upper()
        out.append(ScanNode(
            table=str(name or ""),
            full_scan=(op == "TABLE ACCESS" and "FULL" in opt),
            estimated_rows=_to_int(cardinality),
        ))
    return out


_ADAPTERS = {
    "mysql": _mysql_nodes,
    "mariadb": _mysql_nodes,
    "postgresql": _pg_nodes,
    "oracle": _oracle_nodes,
}


def collect_scan_nodes(conn, sql: str, dialect: str, timeout_ms: int = 0) -> list[ScanNode]:
    """跑 EXPLAIN 并返回扫描节点。方言不支持 ⇒ `[]`；EXPLAIN 本身失败 ⇒ **抛异常**。"""
    adapter = _ADAPTERS.get((dialect or "").lower())
    if adapter is None:
        return []
    return adapter(conn, sql, _timeout_options((dialect or "").lower(), timeout_ms))

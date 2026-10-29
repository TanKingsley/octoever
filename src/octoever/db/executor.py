"""
安全 SQL 执行器 —— AST 级别只读校验、超时控制、结果集上限。
支持 PostgreSQL / MySQL / SQLite / Oracle / MSSQL。
"""

from __future__ import annotations

import asyncio
import functools
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.engine import Engine

from ..config import settings

logger = logging.getLogger(__name__)

# sqlglot AST 节点类型：只允许只读语句
_ALLOWED_STATEMENT_TYPES = {
    "Select",       # SELECT
    "CTE",          # WITH ... AS (...)
    "Explain",      # EXPLAIN
    "Describe",     # DESCRIBE
    "Show",         # SHOW
    "Command",      # EXPLAIN/SHOW 等方言无关命令
    "Set",          # SET (用于超时/只读配置)
    "Use",          # USE database
    "Commit",       # COMMIT (只读事务)
    "Rollback",     # ROLLBACK
    "Union",        # UNION / UNION ALL
}

# Command 类型需额外检查 SQL 前缀（防止 DROP/ALTER 被误解析为 Command）
_ALLOWED_COMMAND_PREFIXES = (
    "EXPLAIN", "DESCRIBE", "DESC ", "SHOW", "SET ", "USE ",
    "COMMIT", "ROLLBACK",
)

# 明确禁止的语句类型（即使出现在子查询中也拒绝）
_FORBIDDEN_STATEMENT_TYPES = {
    "Insert", "Update", "Delete", "Drop", "Alter", "Create",
    "Truncate", "Replace", "Grant", "Revoke", "Execute", "Exec",
    "Merge", "Lock", "Unlock", "Call",
}

# 禁止的危险函数（文件读取 / 命令执行 / DoS），即使语句类型为 SELECT 也拒绝
_FORBIDDEN_FUNCTIONS = {
    # PostgreSQL 文件 / 系统目录访问
    "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_stat_file",
    "pg_logdir_ls",
    # PostgreSQL 大对象导入导出 / 跨库扩展（可用于文件读写/SSRF）
    "lo_import", "lo_export", "dblink", "dblink_exec", "dblink_connect",
    "server_import", "server_export", "copy_to_program", "copy_from_program",
    # MySQL 文件访问
    "load_file", "load_data",
    # SQLite 文件读写 / 扩展加载
    "readfile", "writefile", "load_extension",
    # 命令执行（MySQL UDF / 扩展）
    "sys_exec", "sys_eval", "sys_get", "sys_set",
    # 时间型 DoS
    "pg_sleep", "sleep", "benchmark",
    # PostgreSQL 后端进程控制
    "pg_terminate_backend", "pg_cancel_backend", "pg_reload_conf",
    "pg_rotate_logfile",
}

# SET 语句：仅允许会话级安全变量（超时/时区），禁止 GLOBAL/PERSIST 服务端全局配置。
# 与 _ALLOWED_STATEMENT_TYPES 中 Set 的注释「用于超时/只读配置」保持一致。
_ALLOWED_SET_VARS = {
    "statement_timeout", "lock_timeout",      # PostgreSQL
    "max_execution_time",                     # MySQL
    "time_zone", "timezone",                  # 时区
}

# 服务端全局作用域（禁止）：SET GLOBAL / SET PERSIST / SET @@global. / SET @@persist.
_FORBIDDEN_SET_SCOPE_RE = re.compile(
    r"\bset\s+(?:global|persist)\b|\bset\s+@@(?:global|persist)\s*\.", re.I
)

# Command 类型中以 SET 开头的语句，走 SET 白名单校验（而非通用 Command 前缀白名单）
_SET_COMMAND_RE = re.compile(r"^set\b", re.I)

# 内部方言名 → sqlglot 方言名（sqlglot 25 不认 postgresql / mssql / mariadb）
# 🔴 与 `utils/query_cost_guard.py::_SQLGLOT_DIALECT` 是**同一组映射**：漏一个的效果是
#    `sqlglot.parse` 抛 "Unknown dialect" —— 这里 `validate_sql` 会把它读成
#    「SQL 解析失败」⇒ **该方言上一条语句都执行不了**（全红，不是静默）。
#    ⚠️ `mariadb` 今天**不在**数据源下拉里（只有 mysql/postgresql/sqlite/oracle/mssql），
#    但 `explain_plan.SUPPORTED_DIALECTS` 与成本闸都已认它 ⇒ 表保持同形，别等接进来那天再踩。
_SQLGLOT_DIALECT = {
    "postgresql": "postgres",
    "mssql": "tsql",
    "mariadb": "mysql",
}


def _func_name(node) -> str:
    """提取函数节点名称（Anonymous 节点需从 .name 读取，其余用 sql_name()）。"""
    from sqlglot import exp
    if isinstance(node, exp.Anonymous):
        return (node.name or "").lower()
    return (node.sql_name() or "").lower()


@dataclass
class ExecuteResult:
    success: bool
    sql: str
    columns: list[str] = field(default_factory=list)
    rows: list[tuple[Any, ...]] = field(default_factory=list)
    row_count: int = 0
    error: str | None = None
    truncated: bool = False
    #: P0-2 成本防护的判定摘要（`{code, table, estimated_rows, threshold}`）。
    #: 空 dict = 没被防护拦过（含「没跑 EXPLAIN」）—— ⛔ 别把「没跑」写成「通过了」。
    cost_guard: dict[str, Any] = field(default_factory=dict)

    def to_dicts(self) -> list[dict[str, Any]]:
        return [dict(zip(self.columns, row)) for row in self.rows]


def _detect_dialect(engine: Engine) -> str:
    """从 engine URL 检测数据库方言。"""
    url = str(engine.url)
    for dialect in ["postgresql", "mysql", "sqlite", "oracle", "mssql"]:
        if dialect in url:
            return dialect
    return "unknown"


class SQLExecutor:
    """带安全策略的 SQL 执行器 —— AST 级别只读校验 + 方言适配。"""

    def __init__(self, engine: Engine, allow_execution: bool | None = None):
        self.engine = engine
        self.allow_execution = allow_execution if allow_execution is not None else settings.allow_execution
        self._dialect = _detect_dialect(engine)

        logger.info(f"🔧 SQL 执行器初始化: dialect={self._dialect}, "
                     f"allow_execution={self.allow_execution}, "
                     f"timeout={settings.sql_timeout}s, max_rows={settings.max_result_rows}")

        # Oracle: 注册事件在每次连接时设置 call_timeout（毫秒）
        if self._dialect == "oracle":
            timeout_ms = settings.sql_timeout * 1000
            logger.info(f"🔧 Oracle call_timeout 已设置: {timeout_ms}ms")

            @event.listens_for(engine, "connect")
            def _set_oracle_timeout(dbapi_connection, _connection_record):
                try:
                    dbapi_connection.call_timeout = timeout_ms
                except AttributeError:
                    pass  # 旧版 oracledb 可能不支持

    # ⚠️ 这两个集合**用途不同，别合并**：
    #   `_DML_TYPES` = **检测**集合，只给 `is_dml()` 用（「这条 SQL 有写操作吗」）
    #                  ⇒ `execute()` 靠它把「没走审批的写」劝去审批（`DML_REQUIRES_APPROVAL`）
    #                  ⇒ **故意保持宽**：Delete/Alter/Create 也在这里，缩窄会让那句提示消失，
    #                    错误信息退化成「不允许的 SQL 语句类型」（不再告诉用户该走哪条路）。
    #   `_WRITE_OK`  = **放行**集合，只给 `validate(allow_dml=True)` 用（「批准后允许哪些操作」）
    #                  ⇒ **只有「增改」**。Delete/Drop/Truncate/Alter/Create/Replace/Merge
    #                    永不进入这里（用户口径：增改查可、删不行）。
    _DML_TYPES = {"Insert", "Update", "Delete", "Alter", "Create"}  # 检测用（见上）
    _WRITE_OK = {"Insert", "Update"}                                # 放行用（见上）

    @classmethod
    def is_dml(cls, sql: str) -> bool:
        """检测 SQL 是否包含写操作（Insert/Update/Delete/Alter/Create，含子查询内）。

        ⚠️ 判据是 `_DML_TYPES`（**检测**集合），与 `validate(allow_dml=True)` 放行什么无关。
        """
        import re as _re
        import sqlglot as _sg
        # 先剥 markdown 代码块（LLM 输出通常带 ```sql ... ```）
        clean = sql.strip()
        m = _re.match(r"```(?:sql)?\s*\n?(.*?)```", clean, _re.S)
        if m:
            clean = m.group(1).strip()
        try:
            statements = _sg.parse(clean)
            for stmt in statements:
                if stmt is None:
                    continue
                stmt_type = type(stmt).__qualname__
                for dml in cls._DML_TYPES:
                    if dml in stmt_type:
                        return True
                # 深度遍历子查询
                for node in stmt.walk():
                    node_type = type(node).__qualname__
                    for dml in cls._DML_TYPES:
                        if dml in node_type:
                            return True
        except Exception:
            pass
        return False

    def validate(self, sql: str, allow_dml: bool = False) -> tuple[bool, str | None]:
        """基于 AST 的 SQL 安全校验 —— 默认只允许只读语句类型。

        使用 sqlglot 解析 SQL 为抽象语法树，遍历顶层语句，
        拒绝任何非只读操作（INSERT/UPDATE/DELETE/DROP/CREATE/ALTER 等）。
        比正则黑名单更安全，不受注释或编码绕过影响。

        Args:
            sql: 待校验 SQL
            allow_dml: True 时**只**额外放行 INSERT / UPDATE（「增改」）。
                🔴 DELETE / DROP / TRUNCATE / ALTER / CREATE / REPLACE / MERGE
                **任何情况下都不放行**（用户口径：增改查可、删不行）——
                连 admin 审批通道也一样，见 `_WRITE_OK` 的注释。
        """
        import sqlglot
        from sqlglot import exp

        if not sql or not sql.strip():
            return False, "SQL 为空"

        try:
            read_dialect = _SQLGLOT_DIALECT.get(self._dialect, self._dialect)
            statements = sqlglot.parse(sql, read=read_dialect, error_level=sqlglot.ErrorLevel.RAISE)
        except Exception as e:
            return False, f"SQL 解析失败: {e}"

        # 🔴 **分号不是语句**：sqlglot 在「尾分号 + 同一行还有 `--` 注释」时会多解析出一个
        # `Semicolon` 节点。不滤掉它，下面那句按类型判白名单就会把它当成一种语句，
        # 回一句 `不允许的 SQL 语句类型: Semicolon` —— 而 SQL 本身是**完全合法**的。
        #   实测（sqlglot 25.34.1，read='mysql'）：
        #     `SELECT 1;            ` → ['Select']
        #     `SELECT 1;  -- 注释   ` → ['Select', 'Semicolon']   ← 多出来的就是它
        #   ⚠️ 这条**不是**放宽安全边界：`SELECT 1; DROP TABLE t; -- x` 里 `Drop` 仍是
        #   独立节点，照样被下面的黑名单拦下（`tests/test_executor.py` 钉着）。
        statements = [s for s in statements if s is not None and not isinstance(s, exp.Semicolon)]

        if not statements:
            return False, "SQL 解析结果为空"

        # allow_dml 时**只**放行「增改」（Insert/Update）
        forbidden_set = set(_FORBIDDEN_STATEMENT_TYPES)
        allowed_set = set(_ALLOWED_STATEMENT_TYPES)
        if allow_dml:
            # ⚠️ 必须**成对**，且只对 `_WRITE_OK` 成对：Insert/Update **同时也在这张黑名单里**
            #    （见 `_FORBIDDEN_STATEMENT_TYPES`），只加白的会被黑名单先杀掉 ⇒ 增改全被拒。
            #    而 Delete/Alter/Create **刻意不从黑名单里减** ⇒ 黑白两道同时挡住，
            #    修掉的就是旧写法「成对挪整套 `_DML_TYPES`」那个最脆的地方。
            forbidden_set -= self._WRITE_OK
            allowed_set |= self._WRITE_OK

        for stmt in statements:
            if stmt is None:
                continue

            stmt_type = type(stmt).__qualname__

            # 1. 检查是否为禁止类型
            for forbidden in forbidden_set:
                if forbidden in stmt_type:
                    return False, f"禁止的 SQL 操作: {forbidden}"

            # 2. 检查是否为允许类型
            allowed = any(allowed_type in stmt_type for allowed_type in allowed_set)
            if not allowed:
                return False, f"不允许的 SQL 语句类型: {stmt_type}"

            # 2.5 Command 类型额外检查 SQL 前缀
            if "Command" in stmt_type:
                sql_upper = sql.upper().strip()
                if _SET_COMMAND_RE.match(sql_upper):
                    ok, err = self._validate_set(stmt)
                    if not ok:
                        return False, err
                elif not sql_upper.startswith(_ALLOWED_COMMAND_PREFIXES):
                    return False, f"不允许的命令: {sql_upper[:50]}"

            # 2.6 SET 语句白名单校验（仅会话级安全变量，禁止 GLOBAL/PERSIST）
            if "Set" in stmt_type:
                ok, err = self._validate_set(stmt)
                if not ok:
                    return False, err

            # 3. 深度遍历子查询，确保无写操作
            for node in stmt.walk():
                node_type = type(node).__qualname__
                for forbidden in forbidden_set:
                    if forbidden in node_type:
                        return False, f"子查询中包含禁止操作: {forbidden}"

            # 4. 禁止危险函数（文件读取 / 命令执行 / DoS）
            for node in stmt.walk():
                if isinstance(node, exp.Func):
                    fname = _func_name(node)
                    if fname in _FORBIDDEN_FUNCTIONS:
                        return False, f"禁止的 SQL 函数: {fname}"

            # 5. 拒绝 SELECT ... INTO（PG SELECT INTO 建表；MySQL SELECT INTO 变量等写语义）
            for node in stmt.walk():
                if isinstance(node, exp.Into):
                    return False, "禁止的 SQL 操作: SELECT INTO"

        return True, None

    def _validate_set(self, stmt) -> tuple[bool, str | None]:
        """校验 SET 语句：仅放行会话级安全变量，禁止 GLOBAL/PERSIST 服务端全局配置。

        - 作用域：拒绝 SET GLOBAL / SET PERSIST / SET @@global. / SET @@persist.
          （sqlglot 在多数方言下会丢弃作用域关键字，故用 stmt.sql() 忠实重放的文本做正则）。
        - 变量：逐项从 AST 提取目标名，命中 _ALLOWED_SET_VARS 白名单才放行；
          SET TRANSACTION / SET NAMES 单独按前缀放行，其余一律拒绝。
        """
        from sqlglot import exp

        stmt_sql = (stmt.sql() if stmt is not None else "").upper().strip()
        if _FORBIDDEN_SET_SCOPE_RE.search(stmt_sql):
            return False, "禁止修改服务端全局配置（SET GLOBAL / PERSIST）"

        for item in getattr(stmt, "expressions", []):
            this = item.this
            if this is None:
                # SET TRANSACTION READ ONLY / ISOLATION LEVEL
                if not stmt_sql.startswith(("SET TRANSACTION", "SET SESSION TRANSACTION",
                                            "SET LOCAL TRANSACTION")):
                    return False, "不允许的 SET 语句"
                continue
            if isinstance(this, exp.Var):
                # SET NAMES utf8mb4
                if not stmt_sql.startswith("SET NAMES"):
                    return False, "不允许的 SET 语句（仅允许 SET NAMES 字符集）"
                continue
            if isinstance(this, exp.EQ):
                lhs = this.this
                var = (getattr(lhs, "name", None) or "").lower()
                if var not in _ALLOWED_SET_VARS:
                    return False, f"不允许的 SET 变量: {var or lhs}"
                continue
            return False, "不允许的 SET 语句"
        return True, None

    def execute(self, sql: str, allow_dml: bool = False, max_rows: int | None = None,
                tenant_id: str | None = None, *, guard_sql: str | None = None) -> ExecuteResult:
        """安全执行 SQL，返回结构化结果（方言级超时 + 只读控制）。

        Args:
            sql: 待执行的 SQL
            allow_dml: 是否放行 INSERT/UPDATE（「增改」；仅 admin 审批通过后）。
                🔴 DELETE / ALTER / CREATE 等**不放行** —— 走 `validate` 的同一套 `_WRITE_OK`
                ⇒ 审批通道也跑不了 DELETE（「删不行」是全平台的唯一口径，不是"少给一个工具"）
            max_rows: 本次查询返回行数上限；为空使用全局 settings.max_result_rows，
                      超出全局上限时收敛到全局上限（双重保护）
            guard_sql: 🆕 **成本闸判形状用的那一份 SQL**（RLS 注入**之前**的原文）。
                🔴 只在 `sql` 是「注入过行级谓词的执行版」时才传（见 `_cost_guard`）——
                不传 ⇒ 与历史逐字节一致（`sql` 自己就是被判形状的那一份）。
        """
        import time as _time
        limit = min(max(max_rows or 1, 1), settings.max_result_rows) if max_rows else settings.max_result_rows
        # 0. DML 检测：非 allow_dml 模式下检测到增删改 → 直接拒绝，提示走审批
        if not allow_dml and self.is_dml(sql):
            return ExecuteResult(
                success=False, sql=sql,
                error="DML_REQUIRES_APPROVAL",
            )
        # 1. 安全校验
        t_val = _time.perf_counter()
        valid, err = self.validate(sql, allow_dml=allow_dml)
        val_elapsed = _time.perf_counter() - t_val
        if not valid:
            logger.warning(f"❌ SQL 校验失败: {err[:100]}, 耗时 {val_elapsed:.3f}s")
            return ExecuteResult(success=False, sql=sql, error=err)
        logger.debug(f"✅ SQL AST 校验通过, 耗时 {val_elapsed:.3f}s")

        # 2. 执行权限检查
        if not self.allow_execution:
            return ExecuteResult(success=False, sql=sql, error="SQL 执行已被禁用 (allow_execution=false)")

        # 2.5 P0-2 查询成本防护：**明显全表扫描**才拦（判定见 utils/query_cost_guard）
        blocked = self._cost_guard(sql, tenant_id, guard_sql=guard_sql)
        if blocked is not None:
            return ExecuteResult(success=False, sql=sql,
                                 error=f"{blocked.code}: {blocked.reason}",
                                 cost_guard=blocked.to_audit())

        # 3. 执行
        t0 = _time.perf_counter()
        try:
            with self.engine.connect() as conn:
                conn = self._configure_connection(conn)
                stmt = self._build_statement(sql)
                result = conn.execute(stmt)

                # DML 语句没有结果集，返回 rowcount
                # ⚠️ 这里用**检测**集合（宽）是安全的**过度近似**：走到这说明 `validate` 已过，
                # 而 allow_dml 下只有 Insert/Update 过得去（`_WRITE_OK`）⇒ 不会把只读语句当写提交。
                _is_dml = allow_dml and self.is_dml(sql)
                if _is_dml:
                    conn.commit()  # DML 需要显式提交
                    return ExecuteResult(
                        success=True, sql=sql,
                        columns=["affected_rows"], rows=[[result.rowcount]],
                        row_count=result.rowcount,
                    )

                rows = result.fetchmany(limit + 1)
                truncated = len(rows) > limit
                if truncated:
                    rows = rows[: limit]

                elapsed = _time.perf_counter() - t0
                logger.info(f"✅ SQL 执行成功: {len(rows)} 行, 截断={truncated}, 耗时 {elapsed:.3f}s")
                return ExecuteResult(
                    success=True,
                    sql=sql,
                    columns=list(result.keys()),
                    rows=[tuple(row) for row in rows],
                    row_count=len(rows),
                    truncated=truncated,
                )
        except Exception as e:
            logger.warning(f"⚠️ SQL 执行失败: {str(e)[:200]}, 耗时 {_time.perf_counter()-t0:.3f}s")
            return ExecuteResult(success=False, sql=sql, error=str(e))

    async def execute_async(self, sql: str, max_rows: int | None = None, *,
                            guard_sql: str | None = None) -> ExecuteResult:
        """异步安全执行 SQL —— 在独立线程中运行同步 execute()。

        调用此方法不会阻塞 FastAPI 事件循环。
        `guard_sql` 见 `execute`（🔴 传了 RLS 注入版 `sql` 时，必须把注入前的原文传进来）。
        """
        # 🔴 `run_in_executor` **不传播 contextvar** ⇒ 租户必须在**这里**取好再传进去
        #    （工作在另一个线程里，那边 `current_tenant()` 是 None）。
        #    这里只读 contextvar（纯内存），DB 读取留给线程里的 `config_for()`。
        from ..utils.audit_log import current_tenant
        loop = asyncio.get_running_loop()
        # `run_in_executor` 不收 kwargs ⇒ 关键字参数只能走 partial
        call = functools.partial(self.execute, sql, False, max_rows,
                                 current_tenant(), guard_sql=guard_sql)
        return await loop.run_in_executor(None, call)

    # ---- P0-2 成本防护 ----

    def _cost_guard(self, sql: str, tenant_id: str | None, *,
                    guard_sql: str | None = None):
        """返回 `GuardDecision`（拦）或 `None`（放行）。

        顺序是先便宜后昂贵：
          ① 方言支持吗（SQLite/MSSQL 直接跳过）
          ② 租户/平台配置开着吗
          ③ **语句有过滤吗**（纯 AST）—— 有过滤**直接放行、连 EXPLAIN 都不跑**。
             这是绝大多数查询的路径：防护只在「裸全表扫」这种形状上花一次往返。
          ④ 跑 EXPLAIN，拿计划判。
        🔴 ③ 之后才 EXPLAIN，意味着 EXPLAIN 的开销只落在**本来就可疑**的查询上。

        🔴🔴 **③ 判的是 `guard_sql`（RLS 注入之前），④ 跑的是 `sql`（真正要执行的那份）**。
        两个入参不能合并：行级权限会给每条查询拼上 `WHERE ...`，拿注入版去判 ③ ⇒
        `is_filtered` 恒 True ⇒ **开了 RLS 的数据源上成本闸一次都没生效过，而且全绿**
        （与 `postgresql` 方言漏翻译同一类静默失效）。
        反过来只拿注入前的 SQL 去 EXPLAIN 也不行：注入的谓词若正好走索引，计划本来不贵，
        按"裸全表扫"拦它就成了误杀 ⇒ 计划必须取**实际执行**的那份。
        """
        from ..db import explain_plan as EP
        from ..utils import query_cost_guard as CG
        from ..utils import query_cost_guard_metrics as QGM

        # 空串不是「注入前的原文」⇒ 回落 `sql`（否则一次手误就把 ③ 整条关掉）
        shape_sql = guard_sql if (guard_sql and guard_sql.strip()) else sql

        try:
            # ⚠️ 方言不支持是**设计内的不做**（SQLite/MSSQL），不算 fail-open ⇒ 不计数。
            if not EP.is_supported(self._dialect):
                return None
            cfg = CG.config_for(tenant_id)
            if not cfg.enabled or cfg.max_scan_rows <= 0:
                return None
            if CG.is_filtered(shape_sql, self._dialect):
                return None
            with self.engine.connect() as conn:
                nodes = EP.collect_scan_nodes(
                    conn, sql, self._dialect,
                    int(settings.query_cost_guard_explain_timeout_ms or 0))
        except Exception as e:  # noqa: BLE001 拿不到计划 ⇒ 放行（红线）
            logger.warning("成本防护：EXPLAIN 失败，放行（dialect=%s）：%s", self._dialect, e)
            QGM.record_failopen(tenant_id, self._dialect)
            return None

        decision = CG.decide(nodes, filtered=False, config=cfg)
        if decision.blocked:
            logger.warning("🚧 成本防护拦截: table=%s 预计 %s 行（阈值 %s）",
                           decision.table, decision.estimated_rows, decision.threshold)
            QGM.record_blocked(tenant_id, decision.table)
            return decision
        return None

    # ---- 方言适配 ----

    def _configure_connection(self, conn):
        """配置连接级选项：只读模式 + 隔离级别。"""
        exec_opts: dict[str, Any] = {"isolation_level": "AUTOCOMMIT"}

        if self._dialect == "postgresql":
            exec_opts["postgresql_readonly"] = True
        elif self._dialect == "oracle":
            # Oracle 的只读需要在事务中执行
            try:
                conn.execute(text("SET TRANSACTION READ ONLY"))
            except Exception:
                pass  # 非事务场景可能失败，忽略

        return conn.execution_options(**exec_opts)

    def _build_statement(self, sql: str):
        """构建带方言超时的 SQL 语句。"""
        stmt = text(sql)
        timeout_opts = self._get_timeout_options()
        if timeout_opts:
            stmt = stmt.execution_options(**timeout_opts)
        return stmt

    def _get_timeout_options(self) -> dict:
        """根据数据库方言返回语句级超时配置。

        支持情况：
        - PostgreSQL: statement_timeout (秒)
        - MySQL: max_execution_time (毫秒)
        - Oracle: 连接级 call_timeout (在 __init__ 中通过事件注册)
        - MSSQL: 不支持通用语句超时，可选 SET LOCK_TIMEOUT
        - SQLite: 连接级 timeout（在 connector 中设置）
        """
        if self._dialect == "postgresql":
            return {
                "postgresql_execution_options": {
                    "statement_timeout": f"{settings.sql_timeout}s",
                }
            }
        if self._dialect == "mysql":
            return {
                "mysql_execution_options": {
                    "max_execution_time": settings.sql_timeout * 1000,
                }
            }
        # Oracle / MSSQL / SQLite：语句级超时由连接级机制兜底
        return {}

"""P0-2 C2：成本防护接进 `SQLExecutor.execute()` 的那一层。

判定本身在 `tests/test_query_cost_guard.py`（已覆盖）；这里只测**接缝**：

| 判据 | 打错的后果 |
|---|---|
| 有过滤的语句**根本不跑 EXPLAIN** | 每条查询多一次往返，且很容易把正常查询判错 |
| 拦下之后**真正的 SQL 不执行** | 拦了个寂寞：用户照样收到「已拒绝」但库已经被打满 |
| EXPLAIN 失败 ⇒ 放行 | 拿不到计划就拒查询 = 误杀 |
| 各方言计划解析正确 | 永远解析出空计划 ⇒ 防护静默失效（全绿但什么都不拦） |
| Oracle 清理 PLAN_TABLE | 共享表越积越多 + 并发请求互相读脏行 |

替身只伪造「连接」这一层：`validate()` / `is_dml()` 用真实现（纯 sqlglot）。
"""

from __future__ import annotations

import pytest

from octoever.db.executor import SQLExecutor

FULL_SCAN_SQL = "SELECT * FROM orders"
FILTERED_SQL = "SELECT * FROM orders WHERE created_at > '2026-01-01'"


class _FakeConn:
    """记录发出去的每条语句；按前缀交给 handler 决定返回什么。"""

    def __init__(self, log: list[str], handler):
        self._log = log
        self._handler = handler

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def execution_options(self, **_kw):
        return self

    def execute(self, stmt, params=None):
        sql = str(stmt)
        self._log.append(sql)
        return self._handler(sql, params)


class _FakeEngine:
    def __init__(self, url: str, handler):
        self.url = url
        self.log: list[str] = []
        self._handler = handler

    def connect(self):
        return _FakeConn(self.log, self._handler)


class _Result:
    def __init__(self, rows=None, scalar=None):
        self._rows = rows or []
        self._scalar = scalar

    def mappings(self):
        return self

    def all(self):
        return self._rows

    def fetchall(self):
        return self._rows

    def fetchmany(self, n):
        return self._rows[:n]

    def scalar(self):
        return self._scalar

    def keys(self):
        return ["id", "name"]


def _executor(url: str, handler) -> tuple[SQLExecutor, _FakeEngine]:
    eng = _FakeEngine(url, handler)
    return SQLExecutor(eng), eng


def _is_plan_stmt(sql: str) -> bool:
    s = sql.lstrip().upper()
    return s.startswith(("EXPLAIN", "DELETE FROM PLAN_TABLE"))


@pytest.fixture(autouse=True)
def _no_sqlalchemy_events(monkeypatch):
    """Oracle 分支在 `__init__` 里往 engine 上挂 `connect` 事件。

    `_FakeEngine` 不是真的 `Engine` ⇒ `event.listens_for` 会抛 InvalidRequestError。
    那个事件只负责设置 `call_timeout`，与本文件要测的「计划解析 + 拦截」无关。
    """
    monkeypatch.setattr("octoever.db.executor.event.listens_for",
                        lambda *_a, **_k: (lambda fn: fn))


@pytest.fixture(autouse=True)
def _guard_on(monkeypatch):
    monkeypatch.setattr("octoever.config.settings.query_cost_guard_enabled", True, raising=False)
    monkeypatch.setattr("octoever.config.settings.query_cost_guard_max_scan_rows", 1000, raising=False)
    monkeypatch.setattr("octoever.config.settings.query_cost_guard_whitelist", "", raising=False)
    monkeypatch.setattr("octoever.config.settings.query_cost_guard_explain_timeout_ms", 1000, raising=False)


def _mysql_handler(scan_type="ALL", rows=10_000_000):
    def _h(sql, _params):
        if sql.lstrip().upper().startswith("EXPLAIN"):
            return _Result(rows=[{"table": "orders", "type": scan_type, "rows": rows}])
        return _Result(rows=[(1, "a")])
    return _h


# ═══════════════════════════════════════════════════════════


def test_mysql_full_scan_is_blocked_and_the_sql_never_runs():
    ex, eng = _executor("mysql+pymysql://u:p@h/db", _mysql_handler())

    res = ex.execute(FULL_SCAN_SQL)

    assert res.success is False
    assert res.error.startswith("COST_GUARD_FULL_SCAN")
    assert res.cost_guard == {"code": "COST_GUARD_FULL_SCAN", "table": "orders",
                              "estimated_rows": 10_000_000, "threshold": 1000}
    assert "10,000,000" in res.error, "原因必须可读"
    # 🔴 拦下之后 SQL 一次都不许执行
    assert not [s for s in eng.log if not _is_plan_stmt(s)], f"被拦截的 SQL 竟然执行了: {eng.log}"


def test_filtered_query_never_even_runs_explain():
    """有过滤 ⇒ 连 EXPLAIN 都不跑（正常查询零额外开销）。"""
    ex, eng = _executor("mysql+pymysql://u:p@h/db", _mysql_handler())

    res = ex.execute(FILTERED_SQL)

    assert res.success is True
    assert res.cost_guard == {}
    assert not [s for s in eng.log if s.lstrip().upper().startswith("EXPLAIN")], eng.log
    assert len([s for s in eng.log if not _is_plan_stmt(s)]) == 1, "真查询必须执行一次"


def test_index_scan_is_not_blocked():
    ex, eng = _executor("mysql+pymysql://u:p@h/db", _mysql_handler(scan_type="index", rows=10**8))

    res = ex.execute(FULL_SCAN_SQL)

    assert res.success is True
    assert res.cost_guard == {}
    assert [s for s in eng.log if not _is_plan_stmt(s)], "没拦就该执行"


def test_explain_failure_fails_open(monkeypatch):
    """🔴 拿不到计划 ⇒ 放行。变异：把 `except` 改成 `return _blocked` 之类 ⇒ 本用例红。"""
    def _boom(sql, _p):
        if sql.lstrip().upper().startswith("EXPLAIN"):
            raise RuntimeError("EXPLAIN not supported")
        return _Result(rows=[(1, "a")])

    ex, eng = _executor("mysql+pymysql://u:p@h/db", _boom)
    res = ex.execute(FULL_SCAN_SQL)

    assert res.success is True
    assert res.cost_guard == {}
    assert [s for s in eng.log if not _is_plan_stmt(s)], "放行后必须真的执行"


def test_unsupported_dialect_skips_the_guard_entirely():
    """SQLite 不做 EXPLAIN（列进设计里），⛔ 也别把它算成「通过」。"""
    ex, eng = _executor("sqlite:///tmp.db", _mysql_handler())

    res = ex.execute(FULL_SCAN_SQL)

    assert res.success is True
    assert res.cost_guard == {}
    assert not [s for s in eng.log if "EXPLAIN" in s.upper()], eng.log


def test_whitelisted_table_passes(monkeypatch):
    monkeypatch.setattr("octoever.config.settings.query_cost_guard_whitelist", "ORDERS", raising=False)
    ex, _eng = _executor("mysql+pymysql://u:p@h/db", _mysql_handler())

    res = ex.execute(FULL_SCAN_SQL)

    assert res.success is True
    assert res.cost_guard == {}


def test_guard_off_means_no_explain(monkeypatch):
    monkeypatch.setattr("octoever.config.settings.query_cost_guard_enabled", False, raising=False)
    ex, eng = _executor("mysql+pymysql://u:p@h/db", _mysql_handler())

    res = ex.execute(FULL_SCAN_SQL)

    assert res.success is True
    assert not [s for s in eng.log if "EXPLAIN" in s.upper()], eng.log


def test_postgres_json_plan_seq_scan_is_detected():
    plan = [{"Plan": {"Node Type": "Seq Scan", "Relation Name": "orders",
                      "Plan Rows": 9_000_000}}]

    def _h(sql, _p):
        if sql.lstrip().upper().startswith("EXPLAIN"):
            return _Result(scalar=plan)
        return _Result(rows=[(1, "a")])

    ex, _eng = _executor("postgresql+psycopg://u:p@h/db", _h)
    res = ex.execute(FULL_SCAN_SQL)

    assert res.success is False
    assert res.cost_guard["table"] == "orders"


def test_postgres_index_scan_in_plan_is_not_a_full_scan():
    plan = [{"Plan": {"Node Type": "Index Scan", "Relation Name": "orders",
                      "Plan Rows": 9_000_000}}]

    def _h(sql, _p):
        if sql.lstrip().upper().startswith("EXPLAIN"):
            return _Result(scalar=plan)
        return _Result(rows=[(1, "a")])

    ex, _eng = _executor("postgresql+psycopg://u:p@h/db", _h)
    assert ex.execute(FULL_SCAN_SQL).success is True


def test_oracle_reads_plan_table_and_cleans_up_its_own_rows():
    def _h(sql, params):
        s = sql.lstrip().upper()
        if s.startswith("EXPLAIN PLAN"):
            return _Result()
        if s.startswith("SELECT") and "PLAN_TABLE" in s:
            return _Result(rows=[("ORDERS", "TABLE ACCESS", "FULL", 8_000_000)])
        if s.startswith("DELETE FROM PLAN_TABLE"):
            return _Result()
        return _Result(rows=[(1, "a")])

    ex, eng = _executor("oracle+oracledb://u:p@h/db", _h)
    res = ex.execute(FULL_SCAN_SQL)

    assert res.success is False
    assert res.cost_guard["table"] == "ORDERS"
    deletes = [s for s in eng.log if s.lstrip().upper().startswith("DELETE FROM PLAN_TABLE")]
    assert len(deletes) == 1, "🔴 自己写的 PLAN_TABLE 行必须自己删"


def test_oracle_plan_table_privilege_failure_fails_open():
    """账号没有 PLAN_TABLE 权限 ⇒ 放行（日志会写「EXPLAIN 失败」，不是「查询有问题」）。"""
    def _h(sql, _p):
        if sql.lstrip().upper().startswith("EXPLAIN"):
            raise RuntimeError("ORA-01031: insufficient privileges")
        return _Result(rows=[(1, "a")])

    ex, _eng = _executor("oracle+oracledb://u:p@h/db", _h)
    assert ex.execute(FULL_SCAN_SQL).success is True


def test_block_is_counted_in_metrics(monkeypatch):
    """大盘「拒绝量」靠这个计数器 ⇒ 别只在日志里写一行。"""
    import octoever.utils.query_cost_guard_metrics as QM

    calls = []
    monkeypatch.setattr(QM, "record_blocked", lambda t, tbl: calls.append((t, tbl)))
    ex, _eng = _executor("mysql+pymysql://u:p@h/db", _mysql_handler())

    ex.execute(FULL_SCAN_SQL)

    assert calls == [(None, "orders")], "按表分桶（哪张表在被人无脑全表扫）"


def test_failopen_is_counted_in_metrics(monkeypatch):
    """🔴 防护「看着开着、其实没拦」的唯一信号：这个数涨起来要有人看。"""
    import octoever.utils.query_cost_guard_metrics as QM

    calls = []
    monkeypatch.setattr(QM, "record_failopen", lambda t, d: calls.append((t, d)))

    def _boom(sql, _p):
        if sql.lstrip().upper().startswith("EXPLAIN"):
            raise RuntimeError("no EXPLAIN")
        return _Result(rows=[(1, "a")])

    ex, _eng = _executor("postgresql+psycopg://u:p@h/db", _boom)
    ex.execute(FULL_SCAN_SQL)

    assert calls == [(None, "postgresql")]


def test_unsupported_dialect_is_not_counted_as_failopen(monkeypatch):
    """SQLite/MSSQL 是**设计内的不做** ⇒ 报了只会让指标永远在响。"""
    import octoever.utils.query_cost_guard_metrics as QM

    calls = []
    monkeypatch.setattr(QM, "record_failopen", lambda t, d: calls.append((t, d)))
    ex, _eng = _executor("sqlite:///tmp.db", _mysql_handler())
    ex.execute(FULL_SCAN_SQL)

    assert calls == []


def test_blocked_error_text_is_human_readable():
    """机器码只留给程序看；用户看到的是中文原因（`decide()` 里那一份，⛔ 别另写）。"""
    from octoever.utils.error_i18n import translate

    msg = translate("COST_GUARD_FULL_SCAN: 预计扫描 10,000,000 行（阈值 5,000,000），"
                    "且查询里没有 WHERE / LIMIT 过滤。")

    assert msg.startswith("查询已被成本防护拦截：")
    assert "COST_GUARD" not in msg
    assert "10,000,000" in msg


# ═══════════════════════════════════════════════════════════
#  行级权限 × 成本闸：形状认**注入前**，计划认**注入后**
# ═══════════════════════════════════════════════════════════
#
#  `apply_rls` 会给每条查询拼上 `WHERE ...`。注入版直接进 `is_filtered()` ⇒ 恒 True
#  ⇒ **只要数据源配了行级策略，成本闸就一次都没生效过，而且全绿**（与 `postgresql`
#  方言漏翻译同一类：静默、无害的样子、只在真出事时暴露）。
#  但只拿注入前的 SQL 去 EXPLAIN 也不行 —— 注入的谓词若正好走索引，计划本来不贵，
#  按"裸全表扫"拦它就是误杀。⇒ ③ 判 `guard_sql`，④ 跑 `sql`。

RLS_SQL = "SELECT * FROM orders WHERE tenant_id = 't1'"


def _explain_log(eng) -> list[str]:
    return [s for s in eng.log if s.lstrip().upper().startswith("EXPLAIN")]


def test_rls_injected_where_does_not_turn_the_guard_off():
    """🔴 注入版带 WHERE、原文是裸全表扫 ⇒ **必须照样拦**（今天它会静默放行）。"""
    ex, eng = _executor("mysql+pymysql://u:p@h/db", _mysql_handler())

    res = ex.execute(RLS_SQL, guard_sql=FULL_SCAN_SQL)

    assert res.success is False
    assert res.error.startswith("COST_GUARD_FULL_SCAN")
    assert not [s for s in eng.log if not _is_plan_stmt(s)], f"被拦截的 SQL 竟然执行了: {eng.log}"


def _plan_by_shape_handler():
    """计划**按被 EXPLAIN 的那份 SQL 变**：注入版走索引，注入前是裸全表扫。

    固定返回同一种计划的话，「EXPLAIN 的是哪一份」这件事根本测不出来（假绿）。
    """

    def _h(sql, _params):
        if sql.lstrip().upper().startswith("EXPLAIN"):
            scan = "index" if "tenant_id" in sql else "ALL"
            return _Result(rows=[{"table": "orders", "type": scan, "rows": 10_000_000}])
        return _Result(rows=[(1, "a")])

    return _h


def test_explain_runs_on_the_injected_sql_not_the_original():
    """④ 必须 EXPLAIN 真正要执行的那份 —— 否则「注入的谓词走索引」会被误杀。"""
    ex, eng = _executor("mysql+pymysql://u:p@h/db", _plan_by_shape_handler())

    res = ex.execute(RLS_SQL, guard_sql=FULL_SCAN_SQL)

    assert res.success is True, "注入的谓词走索引 ⇒ 计划不贵 ⇒ 不该拦"
    explains = _explain_log(eng)
    assert explains and "tenant_id" in explains[0], f"EXPLAIN 的对象必须是注入后的 SQL: {eng.log}"
    assert len([s for s in eng.log if not _is_plan_stmt(s)]) == 1, "真查询只执行一次"


def test_original_filter_still_skips_explain_entirely():
    """原文自己就有过滤 ⇒ 连 EXPLAIN 都不跑（注入不改变"正常查询零开销"）。"""
    ex, eng = _executor("mysql+pymysql://u:p@h/db", _mysql_handler())

    res = ex.execute(RLS_SQL, guard_sql=FILTERED_SQL)

    assert res.success is True
    assert _explain_log(eng) == [], eng.log


def test_empty_guard_sql_falls_back_to_the_executed_sql():
    """空串不是「注入前的原文」⇒ 回落 `sql`（⛔ 别让一次手误把判定 ③ 整条关掉）。"""
    ex, eng = _executor("mysql+pymysql://u:p@h/db", _mysql_handler())

    res = ex.execute(FULL_SCAN_SQL, guard_sql="  ")

    assert res.success is False
    assert res.error.startswith("COST_GUARD_FULL_SCAN")


def test_async_entry_passes_guard_sql_through():
    """`execute_async` 收的是 kwargs（`run_in_executor` 只吃位置参数）—— 漏传⇒主路径全白做。"""
    import asyncio

    ex, _eng = _executor("mysql+pymysql://u:p@h/db", _mysql_handler())

    res = asyncio.run(ex.execute_async(RLS_SQL, guard_sql=FULL_SCAN_SQL))

    assert res.success is False, "异步入口漏传 guard_sql ⇒ 注入版被判成有过滤 ⇒ 静默放行"
    assert res.error.startswith("COST_GUARD_FULL_SCAN")


# ═══════════════════════════════════════════════════════════
#  变异（scripts/mutate.py tests/test_cost_guard_executor.py）
# ═══════════════════════════════════════════════════════════
#
#  这一层最容易出的不是「判错」，而是**什么都没做还很绿**：
#  少跑一次 EXPLAIN、放行了被拦的 SQL、解析空计划 —— 都不报错。

MUTATIONS = [
    ("E1 拦下之后照样执行（拦了个寂寞）",
     "src/octoever/db/executor.py",
     "        blocked = self._cost_guard(sql, tenant_id, guard_sql=guard_sql)\n        if blocked is not None:",
     "        blocked = self._cost_guard(sql, tenant_id, guard_sql=guard_sql)\n        if False:",
     "tests/test_cost_guard_executor.py::test_mysql_full_scan_is_blocked_and_the_sql_never_runs"),

    ("E2 有过滤也照样跑 EXPLAIN（每条查询多一次往返）",
     "src/octoever/db/executor.py",
     "            if CG.is_filtered(shape_sql, self._dialect):\n                return None",
     "            if False:\n                return None",
     "tests/test_cost_guard_executor.py::test_filtered_query_never_even_runs_explain"),

    ("E3 EXPLAIN 失败改成拒绝（误杀）",
     "src/octoever/db/executor.py",
     "        except Exception as e:  # noqa: BLE001 拿不到计划 ⇒ 放行（红线）",
     "        except ZeroDivisionError as e:  # noqa: BLE001",
     "tests/test_cost_guard_executor.py::test_explain_failure_fails_open"),

    ("E4 内部方言名不翻译（PG 上防护静默失效）",
     "src/octoever/utils/query_cost_guard.py",
     "        read = _SQLGLOT_DIALECT.get(dialect, dialect) if dialect else None",
     "        read = dialect or None",
     "tests/test_cost_guard_executor.py::test_postgres_json_plan_seq_scan_is_detected"),

    ("E5 拦了但不计数（大盘拒绝量永远是 0）",
     "src/octoever/db/executor.py",
     "            QGM.record_blocked(tenant_id, decision.table)",
     "            pass",
     "tests/test_cost_guard_executor.py::test_block_is_counted_in_metrics"),

    ("E6 判形状用注入版（有 RLS 的数据源上防护永不生效）",
     "src/octoever/db/executor.py",
     "        shape_sql = guard_sql if (guard_sql and guard_sql.strip()) else sql",
     "        shape_sql = sql",
     "tests/test_cost_guard_executor.py::test_rls_injected_where_does_not_turn_the_guard_off"),

    ("E7 EXPLAIN 跑注入前那份（索引走法被误杀）",
     "src/octoever/db/executor.py",
     "                nodes = EP.collect_scan_nodes(\n                    conn, sql, self._dialect,",
     "                nodes = EP.collect_scan_nodes(\n                    conn, shape_sql, self._dialect,",
     "tests/test_cost_guard_executor.py::test_explain_runs_on_the_injected_sql_not_the_original"),

    ("E8 异步入口丢 guard_sql（主路径静默失效）",
     "src/octoever/db/executor.py",
     "        call = functools.partial(self.execute, sql, False, max_rows,\n                                 current_tenant(), guard_sql=guard_sql)",
     "        call = functools.partial(self.execute, sql, False, max_rows, current_tenant())",
     "tests/test_cost_guard_executor.py::test_async_entry_passes_guard_sql_through"),

    ("E9 空 guard_sql 当成注入前原文（手误即关闸）",
     "src/octoever/db/executor.py",
     "        shape_sql = guard_sql if (guard_sql and guard_sql.strip()) else sql",
     "        shape_sql = guard_sql or sql",
     "tests/test_cost_guard_executor.py::test_empty_guard_sql_falls_back_to_the_executed_sql"),
]

"""P0-2 查询成本防护：**判定**这一段（不连库、不跑 EXPLAIN）。

最关键的三格（每条都配了变异，见文件末）：

| 判据 | 打错的后果 |
|---|---|
| 只有「全表扫描 ∧ 超阈值 ∧ 无过滤」同时成立才拦 | 一刀切 ⇒ 带时间范围的正常查询被拒 |
| 白名单 / 未知行数 / 解析失败 / EXPLAIN 失败 ⇒ 放行 | 误杀正常查询，用户看到「查询用不了」 |
| 租户覆盖**缺键回落平台**（不是回落「关」） | 少写一个键 ⇒ 防护静默失效 |

执行器里的方言适配与 EXPLAIN 本身在 `tests/test_cost_guard_executor.py`（C2）。
"""

from __future__ import annotations

import pytest

from octoever.utils import query_cost_guard as G


def _cfg(enabled=True, rows=1000, whitelist=()):
    return G.GuardConfig(enabled=enabled, max_scan_rows=rows, whitelist=whitelist)


def _scan(table="orders", full=True, rows=5000):
    return G.ScanNode(table=table, full_scan=full, estimated_rows=rows)


# ═══════════════════════════════════════════════════════════
#  白名单 / 配置解析
# ═══════════════════════════════════════════════════════════


def test_parse_whitelist_normalises_and_dedups():
    assert G.parse_whitelist(" A, b.C ,,a ") == ("a", "b.c")
    assert G.parse_whitelist(["x", " X "]) == ("x",)
    assert G.parse_whitelist("") == ()
    assert G.parse_whitelist(None) == ()


def test_whitelist_matches_bare_or_qualified_name_either_way():
    """EXPLAIN 各方言给的表名带不带库名不一致 ⇒ 两边都要认。"""
    cfg = _cfg(whitelist=("reporting.orders", "users"))

    assert cfg.is_whitelisted("orders"), "白名单带库名、计划给裸名"
    assert cfg.is_whitelisted("reporting.ORDERS"), "反过来 + 大小写不敏感"
    assert cfg.is_whitelisted("users")
    assert not cfg.is_whitelisted("payments")
    assert not cfg.is_whitelisted("")


def test_tenant_override_supplies_only_what_it_states():
    """🔴 缺键回落**平台值**。变异：去掉 `is None` 分支 ⇒ 本用例红。"""
    base = G.platform_config()

    only_rows = G.resolve_config({"max_scan_rows": 42})
    assert only_rows.enabled == base.enabled, "没写 enabled ⇒ 用平台的"
    assert only_rows.max_scan_rows == 42
    assert only_rows.whitelist == base.whitelist, "没写白名单 ⇒ 用平台的"

    assert G.resolve_config({}).enabled == base.enabled
    assert G.resolve_config(None).enabled == base.enabled


def test_tenant_whitelist_is_additive_never_subtractive(monkeypatch):
    """租户只能**加**白名单：否则把表全加进去就等于关掉防护，而界面还显示「开着」。"""
    monkeypatch.setattr(G.settings, "query_cost_guard_whitelist", "platform_tbl", raising=False)

    cfg = G.resolve_config({"whitelist": ["tenant_tbl"]})

    assert "platform_tbl" in cfg.whitelist and "tenant_tbl" in cfg.whitelist


def test_config_read_failure_falls_back_to_platform_not_to_off(monkeypatch):
    """⚠️ 读配置的 DB 抖动**不许**关掉防护。"""
    def _boom(*_a, **_k):
        raise RuntimeError("meta db down")

    monkeypatch.setattr("octoever.models.base.get_meta_session", _boom)
    cfg = G.config_for("t_x")

    assert cfg == G.platform_config()


# ═══════════════════════════════════════════════════════════
#  过滤判据（AST）
# ═══════════════════════════════════════════════════════════


@pytest.mark.parametrize("sql", [
    "SELECT * FROM orders WHERE created_at > '2026-01-01'",
    "SELECT * FROM orders GROUP BY a HAVING count(*) > 1",
    "SELECT * FROM orders LIMIT 10",
])
def test_where_having_limit_all_count_as_filtered(sql):
    assert G.is_filtered(sql) is True


def test_bare_select_is_not_filtered():
    assert G.is_filtered("SELECT * FROM orders") is False


@pytest.mark.parametrize("dialect", ["postgresql", "mysql", "mariadb", "oracle"])
def test_internal_dialect_names_are_translated_for_sqlglot(dialect):
    """🔴 sqlglot 不认 `postgresql`（要 `postgres`）⇒ 不翻译就被 fail-open 接住，
    **PG 上防护静默失效且全绿**。"""
    assert G.is_filtered("SELECT * FROM orders", dialect) is False
    assert G.is_filtered("SELECT * FROM orders WHERE id = 1", dialect) is True


def test_execution_error_free_outer_query_with_subquery_filter_is_not_filtered():
    """子查询里有 WHERE **不算**：外层的全表扫描照样扫全表。"""
    assert G.is_filtered("SELECT * FROM (SELECT id FROM orders WHERE id = 1) t") is False


def test_parse_failure_counts_as_filtered(monkeypatch):
    """🔴 解析不了 ⇒ 放行。变异：`return True` 改成 `return False` ⇒ 本用例红。"""
    import sqlglot

    def _boom(*_a, **_k):
        raise ValueError("cannot parse")

    monkeypatch.setattr(sqlglot, "parse", _boom)
    assert G.is_filtered("SELECT ??? FROM") is True


# ═══════════════════════════════════════════════════════════
#  核心判定
# ═══════════════════════════════════════════════════════════


def test_blocks_the_obvious_full_scan():
    d = G.decide([_scan(rows=10_000_000)], filtered=False, config=_cfg(rows=5_000_000))

    assert d.blocked is True
    assert d.code == G.ERR_COST_GUARD
    assert d.table == "orders"
    assert d.estimated_rows == 10_000_000
    assert "10,000,000" in d.reason and "5,000,000" in d.reason
    assert "WHERE" in d.reason, "原因必须可读（验收：原因可读）"


def test_time_filtered_query_passes_even_on_the_same_table():
    """验收第二条：带时间范围的**正常通过** —— 哪怕还是全表扫描。"""
    d = G.decide([_scan(rows=10_000_000)], filtered=True, config=_cfg(rows=5_000_000))
    assert d.blocked is False


def test_index_scan_above_threshold_is_not_blocked():
    """不是全表扫描 ⇒ 不拦（走索引拿 1000 万行也比裸扫便宜得多）。"""
    d = G.decide([_scan(full=False, rows=10_000_000)], filtered=False,
                 config=_cfg(rows=5_000_000))
    assert d.blocked is False


def test_threshold_is_inclusive_boundary():
    assert G.decide([_scan(rows=999)], filtered=False, config=_cfg(rows=1000)).blocked is False
    assert G.decide([_scan(rows=1000)], filtered=False, config=_cfg(rows=1000)).blocked is True


def test_unknown_estimate_is_never_a_candidate():
    """估算行数未知 ≠ 很大。"""
    d = G.decide([G.ScanNode("orders", True, None)], filtered=False, config=_cfg(rows=1))
    assert d.blocked is False


def test_whitelisted_table_passes():
    cfg = _cfg(rows=1000, whitelist=("orders",))
    assert G.decide([_scan(rows=10**9)], filtered=False, config=cfg).blocked is False


def test_disabled_guard_passes_everything():
    assert G.decide([_scan(rows=10**9)], filtered=False,
                    config=_cfg(enabled=False, rows=1)).blocked is False


@pytest.mark.parametrize("rows", [0, -1])
def test_zero_or_negative_threshold_means_off(rows):
    """🔴 `0` = 关（不是「阈值为零 ⇒ 每条都拦」）。变异：`<= 0` 改 `< 0` ⇒ 0 那条红。"""
    assert G.decide([_scan(rows=10**9)], filtered=False,
                    config=_cfg(rows=rows)).blocked is False


def test_reports_the_worst_node_and_names_only_that_table():
    d = G.decide([_scan("small", True, 2000), _scan("huge", True, 9_000_000)],
                 filtered=False, config=_cfg(rows=1000))

    assert d.blocked is True
    assert d.table == "huge" and d.estimated_rows == 9_000_000


def test_audit_payload_has_no_sql_text():
    d = G.decide([_scan(rows=10**9)], filtered=False, config=_cfg(rows=1000))
    payload = d.to_audit()

    assert set(payload) == {"code", "table", "estimated_rows", "threshold"}
    assert "SELECT" not in str(payload)


# ═══════════════════════════════════════════════════════════
#  变异（scripts/mutate.py tests/test_query_cost_guard.py）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("Q1 不看「有没有过滤」（一刀切拦）",
     "src/octoever/utils/query_cost_guard.py",
     "    if not config.enabled or filtered:",
     "    if not config.enabled:",
     "tests/test_query_cost_guard.py::test_time_filtered_query_passes_even_on_the_same_table"),

    ("Q2 不看是不是全表扫描（走索引也拦）",
     "src/octoever/utils/query_cost_guard.py",
     "        if s.full_scan\n",
     "        if True\n",
     "tests/test_query_cost_guard.py::test_index_scan_above_threshold_is_not_blocked"),

    ("Q3 白名单不生效",
     "src/octoever/utils/query_cost_guard.py",
     "        and not config.is_whitelisted(s.table)",
     "        and True",
     "tests/test_query_cost_guard.py::test_whitelisted_table_passes"),

    ("Q4 租户缺键回落「关」而不是平台值",
     "src/octoever/utils/query_cost_guard.py",
     "        enabled=base.enabled if enabled is None else bool(enabled),",
     "        enabled=bool(enabled),",
     "tests/test_query_cost_guard.py::test_tenant_override_supplies_only_what_it_states"),

    ("Q5 解析失败当作「没有过滤」（误杀）",
     "src/octoever/utils/query_cost_guard.py",
     '        logger.debug("成本防护：SQL 解析失败，按有过滤放行: %s", e)\n        return True',
     '        logger.debug("成本防护：SQL 解析失败，按有过滤放行: %s", e)\n        return False',
     "tests/test_query_cost_guard.py::test_parse_failure_counts_as_filtered"),

    ("Q6 阈值为 0 变成「每条都拦」",
     "src/octoever/utils/query_cost_guard.py",
     "    if threshold <= 0:",
     "    if threshold < 0:",
     "tests/test_query_cost_guard.py::test_zero_or_negative_threshold_means_off"),
]

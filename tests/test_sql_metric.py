"""SQL 型指标（`source_kind="sql"`）—— 校验闸门 / 渲染 / 执行分流 / 字段通路。

这个特性的全部风险都在"**静默**"上，所以判据按那几条写：

* 写操作 / 注释 / 系统库 / 危险函数 ⇒ 必须**当场拒**（存进去就等于给报告开了一条
  绕过只读校验的路，而它平时不响）；
* CTE 名**不算表** —— 不减掉它，合法语句会被判成"表不存在"（RLS 注入器踩过同一个坑）；
* 时间窗口与占位符**必须成对**：缺一边就静默出错（每期发同一批数字 / 把 `{{start}}`
  原样发给数据库）；
* 新字段必须进 `revisions._FIELDS`（总白名单）与列表契约（含 `source_kind`、
  ⛔ 不含 `sql_text`）。
"""

from types import SimpleNamespace

import pytest

from octoever.api.routes_metrics import MetricQueryRequest, build_metric_sql
from octoever.semantic import sql_metric as SM


class _Table:
    """形状对齐 `TableInfo`（`_columns_of` 只读 `.name` / `.qualified_name` / `.columns`）。"""

    def __init__(self, name, qualified_name=None, columns=()):
        self.name = name
        self.qualified_name = qualified_name or name
        self.columns = [{"name": c} for c in columns]


TABLES = [
    _Table("orders", columns=("id", "user_id", "amount")),
    _Table("users", columns=("id", "name")),
    _Table("regions", "dw.regions", columns=("id", "name")),
]


def _metric(**kw):
    base = dict(
        id="m0000001", name="跨表销售额", aliases="", expr="", default_table="",
        default_filter="", source_kind="sql", sql_text="",
        time_column="", group_columns=[], format="number", target="", category="",
        definition="", published=True, visible_roles=[], owner="", version="",
        pack_id="", pack_version="", created_at="",
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _req(**kw):
    kw.setdefault("metric", "m0000001")
    return MetricQueryRequest(**kw)


# ---------------------------------------------------------------- 校验闸门


def test_validate_allows_join_cte_and_union():
    for sql in (
        "SELECT o.id, u.name FROM orders o JOIN users u ON o.user_id = u.id",
        "WITH t AS (SELECT id FROM orders) SELECT COUNT(*) FROM t",
        "SELECT * FROM orders UNION ALL SELECT * FROM users",
        "SELECT * FROM dw.regions",
    ):
        assert SM.validate(sql, TABLES) == sql.strip()


def test_cte_name_is_not_a_table():
    """CTE 别名在 AST 里也是一个 Table 节点 —— 当成表判，合法语句会被拒。"""
    sql = "WITH recent AS (SELECT id FROM orders) SELECT * FROM recent"
    assert SM.validate(sql, TABLES) == sql


def test_validate_rejects_write_comments_and_system_schemas():
    cases = {
        "INSERT INTO orders VALUES (1)": "只能保存查询语句",
        "SELECT * FROM orders WHERE id = 1; DROP TABLE users": "分号",
        "SELECT * FROM information_schema.tables": "系统库",
        "SELECT * FROM not_exist": "不在当前数据源里",
        "SELECT 1": "至少要引用一张",
    }
    for sql, needle in cases.items():
        with pytest.raises(SM.SqlMetricError) as ei:
            SM.validate(sql, TABLES)
        assert needle in str(ei.value), (sql, str(ei.value))


def test_validate_rejects_server_side_functions():
    """只读 ≠ 无害：`LOAD_FILE` 也是一条"合法的 SELECT"。"""
    for sql in (
        "SELECT LOAD_FILE('/etc/passwd') FROM orders",
        "SELECT SLEEP(10) FROM orders",
    ):
        with pytest.raises(SM.SqlMetricError) as ei:
            SM.validate(sql, TABLES)
        assert "不能调用该函数" in str(ei.value)


def test_comments_are_stripped_not_rejected():
    """用户：「每一条都要人工删注释太烦」。⇒ 注释就地剥掉，⛔ 不再当成错误。

    剥的必须是**注释本身**：字符串里的 `--` / `#` 一个字节都不能动（见下一条）。
    """
    cases = {
        "SELECT * FROM orders -- 备注": "SELECT * FROM orders",
        "SELECT * FROM orders /* 口径 */ ": "SELECT * FROM orders",
        "SELECT *\nFROM orders # 备注": "SELECT *\nFROM orders",
        "SELECT * FROM orders;  -- 结束": "SELECT * FROM orders",
    }
    for sql, want in cases.items():
        assert SM.validate(sql, TABLES) == want, sql


def test_comment_markers_inside_strings_survive():
    """`'a--b; c'` 与 `'#1'` 是**值**，不是注释 —— 正则剥法会把它吃掉。"""
    sql = "SELECT * FROM orders WHERE note = 'a--b; c' AND tag = '#1'"
    assert SM.validate(sql, TABLES) == sql


def test_executable_mysql_comment_is_rejected():
    """`/*! ... */` 是 MySQL 的**可执行**注释 —— 当空白扔掉等于改语义。"""
    with pytest.raises(SM.SqlMetricError) as ei:
        SM.validate("SELECT /*!50000 id */ FROM orders", TABLES)
    assert "可执行注释" in str(ei.value)


def test_saving_metric_writes_the_cleaned_sql_back():
    """存进去的那份 == 执行的那份 == ⇪ 弹窗里显示的那份。"""
    from octoever.api.routes_semantic import _check_metric_source

    payload = {"source_kind": "sql", "sql_text": "SELECT * FROM orders -- 备注"}
    _check_metric_source(payload)
    assert payload["sql_text"] == "SELECT * FROM orders"


def test_validate_without_catalog_still_checks_shape():
    """保存时没有目录（指标不绑数据源）⇒ 只判形状，但写操作照样拒。"""
    assert SM.validate("SELECT * FROM whatever_table", None).startswith("SELECT")
    with pytest.raises(SM.SqlMetricError):
        SM.validate("DELETE FROM orders", None)


# ---------------------------------------------------------------- 渲染


def test_render_fills_window_and_limit():
    sql = "SELECT * FROM orders WHERE d >= {{start}} AND d < {{end}}"
    out = SM.render(sql, start="2026-09-01", end="2026-10-01", limit=20)
    assert "{{start}}" not in out and "'2026-09-01'" in out and "'2026-10-01'" in out
    assert out.rstrip().endswith("LIMIT 20")


def test_render_keeps_user_limit():
    out = SM.render("SELECT * FROM orders LIMIT 5", limit=100)
    assert out.count("LIMIT") == 1 and "LIMIT 5" in out


def test_window_and_placeholder_must_pairs():
    """缺一边就静默出错 ⇒ 两个方向都必须拒。"""
    with pytest.raises(SM.SqlMetricError) as ei:
        SM.render("SELECT * FROM orders", start="2026-09-01", end="2026-10-01")
    assert "没有时间占位符" in str(ei.value)
    with pytest.raises(SM.SqlMetricError) as ei:
        SM.render("SELECT * FROM orders WHERE d >= {{start}}")
    assert "要求时间窗口" in str(ei.value)


# ---------------------------------------------------------------- 执行分流


def test_build_sql_metric_uses_sql_text():
    sql = "SELECT o.id FROM orders o JOIN users u ON o.user_id = u.id"
    out = build_metric_sql(_metric(sql_text=sql), _req(), TABLES)
    assert out.startswith(sql)


def test_build_sql_metric_rejects_dimensions_and_filters():
    """外挂维度/过滤不生效却看着正常 ⇒ 必须 400，⛔ 静默忽略。"""
    m = _metric(sql_text="SELECT * FROM orders")
    for req in (_req(dimensions=["region"]), _req(filters={"region": ["a"]})):
        with pytest.raises(Exception) as ei:
            build_metric_sql(m, req, TABLES)
        assert "不支持外挂" in str(getattr(ei.value, "detail", ei.value))


def test_build_sql_metric_checks_tables_at_query_time():
    m = _metric(sql_text="SELECT * FROM orders JOIN ghosts ON 1 = 1")
    with pytest.raises(Exception) as ei:
        build_metric_sql(m, _req(), TABLES)
    assert "ghosts" in str(getattr(ei.value, "detail", ei.value))


def test_table_kind_is_untouched():
    """缺 `source_kind` 的存量指标走老路（单表聚合），逐字节不变。"""
    m = _metric(source_kind="", expr="SUM(amount)", default_table="orders")
    m.sql_text = ""
    out = build_metric_sql(m, _req(), TABLES)
    assert out.startswith("SELECT SUM(amount) AS ")


# ---------------------------------------------------------------- 字段通路


def test_metric_from_dict_defaults_to_table():
    from octoever.semantic.store import Metric

    assert Metric.from_dict({"id": "x", "name": "y"}).source_kind == "table"
    got = Metric.from_dict({"id": "x", "name": "y", "source_kind": "SQL",
                            "sql_text": "SELECT 1"})
    assert got.source_kind == "sql" and got.sql_text == "SELECT 1"


def test_revisions_whitelist_carries_source_fields():
    """`_FIELDS` 是创建/更新/审核/快照/回滚的**总白名单** —— 漏加 = 全链路静默丢。"""
    from octoever.semantic.revisions import _FIELDS

    assert {"source_kind", "sql_text"} <= set(_FIELDS["metric"])


def test_list_contract_has_kind_but_never_the_sql():
    from octoever.api.routes_metrics import _metric_brief

    brief = _metric_brief(_metric(sql_text="SELECT * FROM orders"))
    assert brief["source_kind"] == "sql"
    assert "sql_text" not in brief


def test_metric_first_forwards_the_dialect(monkeypatch):
    """NL2SQL 的指标优先也要按**数据源方言**校验 SQL 口径。

    漏传 ⇒ 按 mysql 解析：PG 写法（`::date`、`ILIKE`）被判成语法错 ⇒ 白回落自由 SQL。
    回落是"安全"的，但用户看到的是「指标明明配好了却没用上」。
    """
    from octoever.api import routes_metrics as RM
    from octoever.semantic import metric_first as MF

    seen = {}

    def _spy(metric, req, tables, dialect=""):
        seen["dialect"] = dialect
        return "SELECT 1"

    monkeypatch.setattr(RM, "build_metric_sql", _spy)
    m = _metric(sql_text="SELECT COUNT(*) FROM orders")
    m.time_column = ""
    plan = MF.plan_metric_query("跨表销售额是多少", [m], TABLES, dialect="postgresql")
    assert plan.sql == "SELECT 1", plan.reason
    assert seen["dialect"] == "postgresql"


# ------------------------------------------------ 问答 SQL 升格成指标前的建议


def test_suggest_rewrites_between_window():
    """生成 SQL 最常见的样子：范围写死成两个字面量 ⇒ 换成占位符。"""
    out = SM.suggest_tokens("SELECT * FROM orders WHERE d BETWEEN '2026-09-01' AND '2026-09-30'")
    assert out["windows"] == [{"start": "2026-09-01", "end": "2026-09-30", "expr": "d"}]
    assert out["rewritten"] == "SELECT * FROM orders WHERE d BETWEEN {{start}} AND {{end}}"


def test_suggest_rewrites_comparison_pair_and_reports_limit():
    out = SM.suggest_tokens(
        "SELECT * FROM orders WHERE created_at >= '2026-09-01' "
        "AND created_at < '2026-10-01' LIMIT 100")
    assert out["windows"] == [{"start": "2026-09-01", "end": "2026-10-01", "expr": "created_at"}]
    assert "{{start}}" in out["rewritten"] and "{{end}}" in out["rewritten"]
    # 用户自带的 LIMIT 会被指标带进每一期（`render` 尊重它）⇒ 要如实报出来
    assert out["limit"] == 100


def test_suggest_leaves_tokenized_sql_alone():
    out = SM.suggest_tokens("SELECT * FROM orders WHERE d >= {{start}} AND d < {{end}}")
    assert out["rewritten"] == ""
    assert "已经有" in out["notes"][0]


def test_suggest_refuses_when_the_date_appears_twice():
    """同一日期在别处也出现过 ⇒ 按位置替换会改错那一个，**且不报错**。"""
    out = SM.suggest_tokens(
        "SELECT * FROM orders WHERE d BETWEEN '2026-09-01' AND '2026-09-30' "
        "OR d = '2026-09-01'")
    assert out["windows"], "范围本身要认得出来（只报不改）"
    assert out["rewritten"] == ""
    assert "手工" in out["notes"][0]


def test_suggest_says_why_when_no_window_found():
    """认不出也必须给理由 —— ⛔ 静默返回空 `notes` 等于界面上一句话都没有。"""
    out = SM.suggest_tokens("SELECT * FROM orders")
    assert out["rewritten"] == "" and out["notes"]


MUTATIONS = [
    ("S1 口径类型分流死掉（SQL 型指标被当成表型拼聚合）",
     "src/octoever/api/routes_metrics.py",
     '    return (str(getattr(metric, "source_kind", "") or "").strip().lower() or "table")',
     '    return "table"',
     "tests/test_sql_metric.py::test_build_sql_metric_uses_sql_text"),

    ("S2 时间窗口缺占位符也放行（每期发同一批数字且不报错）",
     "src/octoever/semantic/sql_metric.py",
     '    if bool(start and end) and not has:\n'
     '        raise SqlMetricError("这个口径没有时间占位符，不能套用时间窗口（否则每期都会发同一批数字）")',
     '    if False:\n'
     '        raise SqlMetricError("这个口径没有时间占位符，不能套用时间窗口（否则每期都会发同一批数字）")',
     "tests/test_sql_metric.py::test_window_and_placeholder_must_pairs"),

    ("S3 危险函数黑名单失效（只读不等于无害）",
     "src/octoever/semantic/sql_metric.py",
     "        hit = names & _BANNED_FUNCS\n        if hit:",
     "        hit = names & _BANNED_FUNCS\n        if False:",
     "tests/test_sql_metric.py::test_validate_rejects_server_side_functions"),

    ("S4 CTE 名被当成表（合法语句被判成表不存在）",
     "src/octoever/semantic/sql_metric.py",
     "        if not low or low in cte_names:\n            continue",
     "        if not low:\n            continue",
     "tests/test_sql_metric.py::test_cte_name_is_not_a_table"),

    ("S5 总白名单漏掉口径类型（保存成功但字段没落库）",
     "src/octoever/semantic/revisions.py",
     '        "source_kind", "sql_text",',
     '',
     "tests/test_sql_metric.py::test_revisions_whitelist_carries_source_fields"),

    ("S6 列表契约下发整条 SQL（等于开第二条执行路径）",
     "src/octoever/api/routes_metrics.py",
     '                "source_kind")',
     '                "source_kind", "sql_text")',
     "tests/test_sql_metric.py::test_list_contract_has_kind_but_never_the_sql"),

    ("C1 剥注释时不认字符串（`'a--b'` 里的值被当注释吃掉）",
     "src/octoever/semantic/sql_metric.py",
     '        if ch == "\'":                                  # 单引号字符串（\'\' 是转义）',
     "        if False:",
     "tests/test_sql_metric.py::test_comment_markers_inside_strings_survive"),

    ("C2 MySQL 可执行注释被当普通注释剥掉（语义变了还全绿）",
     "src/octoever/semantic/sql_metric.py",
     '            if sql.startswith("/*!", i):\n'
     '                raise SqlMetricError("SQL 里不能有 MySQL 可执行注释（/*! … */）")\n',
     "",
     "tests/test_sql_metric.py::test_executable_mysql_comment_is_rejected"),

    ("S8 建议认不出 BETWEEN 范围（写死日期的 SQL 被当成「每期可跑」）",
     "src/octoever/semantic/sql_metric.py",
     "    for node in root.find_all(exp.Between):",
     "    for node in []:",
     "tests/test_sql_metric.py::test_suggest_rewrites_between_window"),

    ("S9 同一日期出现两次也照改（改错位置且不报错）",
     "src/octoever/semantic/sql_metric.py",
     "        if text.count(raw) != 1:",
     "        if False:",
     "tests/test_sql_metric.py::test_suggest_refuses_when_the_date_appears_twice"),

    ("S10 已带占位符的 SQL 还要再建议一次（用户以为它没配好）",
     "src/octoever/semantic/sql_metric.py",
     '    if has_period_tokens(text):\n'
     '        out["notes"].append("这条 SQL 已经有 {{start}} / {{end}}，不需要改写")\n'
     "        return out\n",
     "",
     "tests/test_sql_metric.py::test_suggest_leaves_tokenized_sql_alone"),

    ("S7 指标优先漏传方言（PG 写法被误判 ⇒ 白回落自由 SQL）",
     "src/octoever/semantic/metric_first.py",
     "            tables,\n            dialect=dialect,\n",
     "            tables,\n",
     "tests/test_sql_metric.py::test_metric_first_forwards_the_dialect"),
]

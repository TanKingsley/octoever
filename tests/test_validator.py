"""
SQL 校验器测试。
"""

import pytest
from octoever.validator import SQLValidator


class TestSQLValidator:
    def setup_method(self):
        self.validator = SQLValidator()

    # ---- 语法校验 ----

    def test_valid_select(self):
        result = self.validator.validate_syntax("SELECT * FROM users")
        assert result.is_valid

    def test_valid_select_with_join(self):
        result = self.validator.validate_syntax(
            "SELECT u.name, o.total FROM users u JOIN orders o ON u.id = o.user_id"
        )
        assert result.is_valid

    def test_valid_with_cte(self):
        result = self.validator.validate_syntax(
            "WITH active AS (SELECT * FROM users WHERE status = 1) SELECT * FROM active"
        )
        assert result.is_valid

    def test_invalid_syntax(self):
        """关键字拼写错误（新版 sqlglot 会将错误关键字解析为标识符，
        需要用语句结构错误来测试语法校验）。"""
        result = self.validator.validate_syntax("SELECT FROM WHERE users")
        assert not result.is_valid
        assert len(result.errors) > 0

    def test_garbled_sql(self):
        result = self.validator.validate_syntax("not a sql statement at all !!!")
        assert not result.is_valid

    def test_malformed_bracket_sql_no_crash(self):
        """畸形方括号（`FROM []`）在不同 sqlglot 版本下可能抛 ParseError 或 AttributeError
        （.venv 25.34.1 抛 AttributeError），两者都必须判定为语法不合法，绝不能冒泡崩掉查询流。"""
        for sql in ("SELECT * FROM []", "SELECT * FROM [1,2,3]"):
            result = self.validator.validate_syntax(sql)
            assert not result.is_valid
            assert len(result.errors) > 0
            assert "SQL 语法错误" in result.errors[0]

    # ---- 表名校验 ----

    def test_table_reference_valid(self):
        result = self.validator.validate_references(
            "SELECT * FROM users",
            table_names={"users", "orders"},
        )
        assert result.is_valid

    def test_table_reference_invalid(self):
        result = self.validator.validate_references(
            "SELECT * FROM nonexistent",
            table_names={"users", "orders"},
        )
        assert not result.is_valid
        assert any("nonexistent" in err.lower() for err in result.errors)

    def test_multi_table_join(self):
        result = self.validator.validate_references(
            "SELECT * FROM users JOIN orders ON users.id = orders.user_id",
            table_names={"users", "orders"},
        )
        assert result.is_valid

    # ---- 字段校验 ----

    def test_column_reference_valid(self):
        result = self.validator.validate_references(
            "SELECT id, name FROM users",
            table_names={"users"},
            column_names={"id", "name", "email"},
        )
        assert result.is_valid

    def test_column_reference_invalid(self):
        result = self.validator.validate_references(
            "SELECT id, bad_column FROM users",
            table_names={"users"},
            column_names={"id", "name", "email"},
        )
        assert not result.is_valid

    # ---- 格式化 ----

    def test_format_pretty(self):
        formatted = self.validator.format("select id,name from users where status=1")
        assert "SELECT" in formatted
        assert "FROM" in formatted
        assert "WHERE" in formatted

    # ---- 表名提取 ----

    def test_get_referenced_tables(self):
        tables = self.validator.get_referenced_tables(
            "SELECT * FROM users JOIN orders ON users.id = orders.user_id WHERE users.status = 1"
        )
        assert "users" in tables
        assert "orders" in tables

    def test_get_referenced_tables_subquery(self):
        tables = self.validator.get_referenced_tables(
            "SELECT * FROM (SELECT * FROM users) u JOIN orders o ON u.id = o.user_id"
        )
        assert "users" in tables
        assert "orders" in tables

    # ---- 表存在性闸门（validate_tables / validate） ----

    def test_validate_tables_missing(self):
        """引用不存在的表（如把 case_account 幻觉成 accounts）→ 返回缺失表。"""
        missing = self.validator.validate_tables(
            "SELECT account_type, COUNT(*) FROM accounts GROUP BY account_type",
            {"case_account", "case_victim", "case_suspect"},
        )
        assert missing == ["accounts"]

    def test_validate_tables_all_exist(self):
        missing = self.validator.validate_tables(
            "SELECT account_type, COUNT(*) FROM case_account GROUP BY account_type",
            {"case_account", "case_victim"},
        )
        assert missing == []

    def test_validate_tables_case_insensitive(self):
        missing = self.validator.validate_tables(
            "SELECT * FROM CASE_ACCOUNT",
            {"case_account"},
        )
        assert missing == []

    def test_validate_tables_cte_not_flagged(self):
        """CTE 别名不算真实表；CTE 体内的真实表仍被检查。"""
        missing = self.validator.validate_tables(
            "WITH r AS (SELECT * FROM case_info) SELECT * FROM r JOIN case_victim ON r.case_id = case_victim.case_id",
            {"case_info", "case_victim"},
        )
        assert missing == []

    def test_validate_tables_cte_internal_table_missing(self):
        """CTE 体内引用不存在的表 → 仍报缺失。"""
        missing = self.validator.validate_tables(
            "WITH r AS (SELECT * FROM ghost) SELECT * FROM r",
            {"case_info"},
        )
        assert missing == ["ghost"]

    def test_validate_tables_strips_markdown_fence(self):
        missing = self.validator.validate_tables(
            "```sql\nSELECT * FROM accounts\n```",
            {"case_account"},
        )
        assert missing == ["accounts"]

    def test_validate_combined_bad_table(self):
        result = self.validator.validate(
            "SELECT account_type FROM accounts GROUP BY account_type",
            table_names={"case_account"},
        )
        assert not result.is_valid
        assert any("accounts" in e for e in result.errors)

    def test_validate_combined_valid(self):
        result = self.validator.validate(
            "SELECT account_type, COUNT(*) FROM case_account GROUP BY account_type",
            table_names={"case_account"},
        )
        assert result.is_valid

    def test_validate_combined_syntax_error_shortcircuits(self):
        """语法错误优先返回，不做表校验（避免解析错误掩盖语法问题）。"""
        result = self.validator.validate(
            "SELECT FROM WHERE",
            table_names={"case_account"},
        )
        assert not result.is_valid

    # ---- 确定性表名修复（repair_tables） ----

    def test_repair_tables_hallucinated(self):
        """幻觉表本地改对：accounts → case_account（无 LLM）。"""
        repaired = self.validator.repair_tables(
            "SELECT account_type, COUNT(*) FROM accounts GROUP BY account_type",
            {"case_account", "case_victim"},
        )
        assert repaired is not None
        assert "case_account" in repaired
        assert "accounts" not in repaired

    def test_repair_tables_no_missing_returns_none(self):
        """无缺失表 → 不需要修复。"""
        assert self.validator.repair_tables(
            "SELECT * FROM case_account", {"case_account", "case_victim"}
        ) is None

    def test_repair_tables_ambiguous_returns_none(self):
        """歧义（missing 表与多个真实表强匹配）→ 不冒险，回退 LLM。"""
        assert self.validator.repair_tables(
            "SELECT * FROM account", {"case_account", "bank_account"}
        ) is None

    def test_repair_tables_no_strong_match_returns_none(self):
        """无强匹配（users 与 case_* 表毫无相似）→ 回退 LLM。"""
        assert self.validator.repair_tables(
            "SELECT * FROM users", {"case_account", "case_victim"}
        ) is None

    def test_repair_tables_cte_body_repaired_alias_untouched(self):
        """CTE 体内幻觉表修复；CTE 别名（r）不被误改。"""
        repaired = self.validator.repair_tables(
            "WITH r AS (SELECT * FROM accounts) SELECT * FROM r",
            {"case_account"},
        )
        assert repaired is not None
        assert "case_account" in repaired  # 体内 FROM accounts 被修复
        assert "FROM r" in repaired  # 别名 r 保留

    def test_repair_tables_markdown_fence(self):
        """剥 markdown 围栏后修复。"""
        repaired = self.validator.repair_tables(
            "```sql\nSELECT * FROM accounts\n```",
            {"case_account"},
        )
        assert repaired is not None
        assert "case_account" in repaired

    def test_repair_tables_plural_matches_singular(self):
        """单复数：FROM order 匹配真实表 orders。"""
        repaired = self.validator.repair_tables(
            "SELECT * FROM order", {"orders", "departments"}
        )
        assert repaired is not None
        assert "FROM orders" in repaired

    def test_repair_tables_joins(self):
        """JOIN 中多个幻觉表逐一修复。"""
        repaired = self.validator.repair_tables(
            "SELECT u.name, o.total FROM user u JOIN order o ON u.id = o.user_id",
            {"users", "orders"},
        )
        assert repaired is not None
        assert "FROM users" in repaired
        assert "JOIN orders" in repaired


class TestValidateColumns:
    """表→字段白名单的 AST 字段校验（P0：执行前拦截字段幻觉，如 region/inflow）。"""

    def setup_method(self):
        self.validator = SQLValidator()

    SCHEMA = {
        "users": {"id", "name", "email", "department_id"},
        "departments": {"id", "dept_name"},
        "orders": {"id", "user_id", "total"},
        "case_fund_flow": {"inflow", "suspect_id", "create_time", "amount"},
    }

    def _check(self, sql):
        return self.validator.validate_columns(sql, self.SCHEMA)

    def test_valid_basic(self):
        assert self._check("SELECT id, name, email FROM users") == []

    def test_hallucinated_column(self):
        """幻觉列（region 不存在于 case_fund_flow）→ 报错（原始故障场景）。"""
        errs = self._check(
            "SELECT region, SUM(inflow) AS total_inflow FROM case_fund_flow GROUP BY region")
        assert any("region" in e for e in errs)

    def test_hallucinated_column_in_projection_not_exempted(self):
        """投影里的幻觉列不能借「输出别名」豁免放行（order_id 不在 orders 中）。"""
        errs = self._check("SELECT order_id, total FROM orders WHERE user_id = 1")
        assert any("order_id" in e for e in errs)

    def test_alias_in_order_by_not_flagged(self):
        """ORDER BY 引用 SELECT 输出别名（grand）→ 不误报。"""
        assert self._check(
            "SELECT user_id, SUM(total) AS grand FROM orders GROUP BY user_id "
            "ORDER BY grand DESC"
        ) == []

    def test_alias_in_group_by_not_flagged(self):
        assert self._check(
            "SELECT user_id, SUM(total) AS grand FROM orders GROUP BY grand"
        ) == []

    def test_valid_join(self):
        assert self._check(
            "SELECT u.name, d.dept_name FROM users u "
            "JOIN departments d ON u.department_id = d.id"
        ) == []

    def test_column_from_unreferenced_table_rejected(self):
        """email 只在 users 中，但本查询只 FROM orders → 判缺失。"""
        errs = self._check("SELECT email FROM orders")
        assert any("email" in e for e in errs)

    def test_qualified_column_via_alias(self):
        errs = self._check("SELECT u.nonexist FROM users u")
        assert any("nonexist" in e for e in errs)
        assert any("users" in e for e in errs)  # 错误信息带归属表

    def test_error_includes_available_columns(self):
        """限定列错误信息附带该表可用列，供 LLM 修复参考。"""
        errs = self._check("SELECT cf.region FROM case_fund_flow cf")
        assert errs
        assert "region" in errs[0]
        assert "可用列" in errs[0]
        assert "inflow" in errs[0]

    def test_cte_output_columns(self):
        assert self._check(
            "WITH r AS (SELECT id, name FROM users) SELECT r.id, r.name FROM r"
        ) == []

    def test_cte_hallucinated_column(self):
        errs = self._check(
            "WITH r AS (SELECT id, name FROM users) SELECT r.bad FROM r")
        assert any("bad" in e for e in errs)

    def test_derived_table_output_columns(self):
        assert self._check(
            "SELECT t.total FROM (SELECT SUM(total) AS total FROM orders) t"
        ) == []

    # ---- 集合运算（UNION / EXCEPT）：两侧的表都要登记 ----

    def test_union_branches_are_collected(self):
        """🔴 UNION 两侧的表都要登记，否则**合法查询**被判成字段幻觉。

        原先 `_collect_select_sources` 只认 `exp.Select` ⇒ 顶层是 `exp.Union` 时一张表都
        没登记，每个列都报「不存在于任何已引用表的字段中」⇒ 进 LLM 修复，模型在"修"的时候
        把列名改成猜的（用户看到的就是「AI 自己造列名」）。
        变异：`if isinstance(node, (exp.Union, …))` 改成 `if False and …` ⇒ 本条红。
        """
        assert self._check("SELECT id FROM users UNION SELECT id FROM orders") == []
        assert self._check("SELECT id FROM users UNION ALL SELECT total FROM orders") == []

    def test_except_and_parenthesized_union(self):
        assert self._check("SELECT id FROM users EXCEPT SELECT id FROM orders") == []
        assert self._check("(SELECT id FROM users) UNION (SELECT id FROM orders)") == []

    def test_union_hallucinated_column_still_flagged(self):
        """修好误报之后，真幻觉列在 UNION 里照样拦（⛔ 别修成"Union 一律放行"）。"""
        errs = self._check("SELECT id FROM users UNION SELECT nonexist FROM orders")
        assert any("nonexist" in e for e in errs)

    def test_union_order_by_alias_not_flagged(self):
        assert self._check(
            "SELECT id, name AS n FROM users "
            "UNION SELECT id, user_id AS n FROM orders ORDER BY n"
        ) == []

    # ---- 列级相似匹配：给"最近的那个"，而不是一串按字母序的可用列 ----

    def test_error_suggests_closest_column(self):
        """限定列的错误里带最接近的真实列。
        变异：`_closest_names` 恒返回 `[]` ⇒ 本条红。
        """
        errs = self._check("SELECT cf.inflowx FROM case_fund_flow cf")
        assert errs and "最接近" in errs[0] and "inflow" in errs[0]

    def test_unqualified_error_suggests_closest_column(self):
        errs = self._check("SELECT amout FROM case_fund_flow")
        assert errs and "最接近" in errs[0] and "amount" in errs[0]

    def test_no_suggestion_when_nothing_close(self):
        """没有足够接近的列 ⇒ 不硬凑候选（⛔ 别为了"有提示"塞一个不相干的）。"""
        errs = self._check("SELECT zzzzz FROM case_fund_flow")
        assert errs and "最接近" not in errs[0]

    def test_markdown_fence_stripped(self):
        assert self._check("```sql\nSELECT id FROM users\n```") == []

    def test_empty_schema_skips(self):
        """空白名单 → 不校验（向后兼容）。"""
        assert self.validator.validate_columns("SELECT x FROM y", {}) == []


class TestValidateWithColumns:
    """validate() 集成：语法 + 表名 + 字段三层一起校验。"""

    def setup_method(self):
        self.validator = SQLValidator()

    SCHEMA = {
        "users": {"id", "name", "email"},
        "orders": {"id", "user_id", "total"},
    }

    def test_valid_with_columns(self):
        r = self.validator.validate(
            "SELECT u.name, o.total FROM users u JOIN orders o ON u.id = o.user_id",
            table_names={"users", "orders"},
            schema_columns=self.SCHEMA,
        )
        assert r.is_valid

    def test_bad_column_rejected(self):
        r = self.validator.validate(
            "SELECT id, bad_col FROM users",
            table_names={"users"},
            schema_columns=self.SCHEMA,
        )
        assert not r.is_valid
        assert any("bad_col" in e for e in r.errors)

    def test_bad_table_and_column_both_reported(self):
        r = self.validator.validate(
            "SELECT region, SUM(inflow) FROM flows",
            table_names={"case_fund_flow"},
            schema_columns={"case_fund_flow": {"inflow", "amount"}},
        )
        assert not r.is_valid
        joined = "; ".join(r.errors)
        assert "flows" in joined and "region" in joined

    def test_without_schema_columns_backward_compat(self):
        """不传 schema_columns 时只查表名（旧行为，不误伤）。"""
        r = self.validator.validate(
            "SELECT id, bad_col FROM users", table_names={"users"})
        assert r.is_valid


MUTATIONS = [
    ("V1 集合运算不收集表（合法 UNION 被判字段幻觉 ⇒ 修复时造列名）",
     "src/octoever/validator/sql_validator.py",
     "        if isinstance(node, (exp.Union, exp.Except, exp.Intersect)):\n"
     "            self._collect_select_sources(node.left, alias_map, derived_cols)\n",
     "        if False:  # 变异：退回只认 exp.Select\n"
     "            self._collect_select_sources(node.left, alias_map, derived_cols)\n",
     "tests/test_validator.py::TestValidateColumns::test_union_branches_are_collected"),

    ("V2 列级不给最近候选（错误里只剩字母序可用列）",
     "src/octoever/validator/sql_validator.py",
     "        return _difflib.get_close_matches(name, sorted(available), n=n, cutoff=0.5)\n",
     "        return []\n",
     "tests/test_validator.py::TestValidateColumns::test_error_suggests_closest_column"),
]

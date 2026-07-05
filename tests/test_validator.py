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

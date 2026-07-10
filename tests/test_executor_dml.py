"""Executor DML 检测 + allow_dml 校验测试。"""
import pytest
from octoever.db.executor import SQLExecutor


class TestDmlDetection:
    def test_select_not_dml(self):
        assert not SQLExecutor.is_dml("SELECT * FROM users")

    def test_update_is_dml(self):
        assert SQLExecutor.is_dml("UPDATE users SET name = 'test' WHERE id = 1")

    def test_insert_is_dml(self):
        assert SQLExecutor.is_dml("INSERT INTO users (name) VALUES ('test')")

    def test_delete_is_dml(self):
        assert SQLExecutor.is_dml("DELETE FROM users WHERE id = 1")

    def test_create_is_dml(self):
        assert SQLExecutor.is_dml("CREATE TABLE test (id INT)")

    def test_alter_is_dml(self):
        assert SQLExecutor.is_dml("ALTER TABLE users ADD COLUMN email VARCHAR")

    def test_markdown_wrapped_dml(self):
        sql = "```sql\nUPDATE users SET name = 'test'\n```"
        assert SQLExecutor.is_dml(sql)

    def test_explain_not_dml(self):
        assert not SQLExecutor.is_dml("EXPLAIN SELECT * FROM users")

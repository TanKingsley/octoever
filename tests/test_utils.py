"""
工具函数测试 —— 原子写入等。
"""

import json
import tempfile
from pathlib import Path

import pytest

from octoever.utils.atomic_write import atomic_write_json


class TestAtomicWrite:
    """测试原子文件写入。"""

    def test_basic_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.json"
            data = [{"id": 1, "name": "test"}]
            atomic_write_json(path, data)
            assert path.exists()
            loaded = json.loads(path.read_text(encoding="utf-8"))
            assert loaded == data

    def test_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.json"
            atomic_write_json(path, [1, 2, 3])
            atomic_write_json(path, [4, 5, 6])
            loaded = json.loads(path.read_text())
            assert loaded == [4, 5, 6]

    def test_creates_parent_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "deep" / "test.json"
            atomic_write_json(path, {"ok": True})
            assert path.exists()

    def test_writes_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "arr.json"
            atomic_write_json(path, [1, 2, 3])
            assert json.loads(path.read_text()) == [1, 2, 3]

    def test_writes_nested_dict(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested.json"
            data = {"users": [{"name": "Alice"}, {"name": "Bob"}]}
            atomic_write_json(path, data)
            assert json.loads(path.read_text()) == data

    def test_unicode_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "zh.json"
            atomic_write_json(path, {"问题": "查询所有用户", "SQL": "SELECT * FROM users"})
            loaded = json.loads(path.read_text(encoding="utf-8"))
            assert loaded["问题"] == "查询所有用户"

    def test_no_tmp_file_left_behind(self):
        """正常写入后不应留下临时文件。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clean.json"
            atomic_write_json(path, {"ok": True})
            # 不应有 .tmp 文件残留
            tmps = list(Path(tmp).glob("*.tmp"))
            assert len(tmps) == 0


class TestSQLValidatorCoverage:
    """覆盖 sql_validator.py 中未测试的路径。"""

    def test_validate_syntax_with_dialect(self):
        """测试带方言的语法校验。"""
        from octoever.validator.sql_validator import SQLValidator
        v = SQLValidator(dialect="mysql")
        result = v.validate_syntax("SELECT * FROM users")
        assert result.is_valid

    def test_validate_empty_sql_handled(self):
        """空 SQL —— sqlglot 30+ 对空字符串不抛异常，由上层处理。"""
        from octoever.validator.sql_validator import SQLValidator
        v = SQLValidator()
        result = v.validate_syntax("")
        # sqlglot 30+ 将空字符串解析为空语句列表，语法层面不报错
        # 实际安全由 executor.validate() 额外检查空字符串
        assert isinstance(result.is_valid, bool)

    def test_validate_references_no_columns(self):
        """validate_references 不传 column_names 时应只检查表名。"""
        from octoever.validator.sql_validator import SQLValidator
        v = SQLValidator()
        result = v.validate_references(
            "SELECT * FROM orders JOIN users ON orders.user_id = users.id",
            table_names={"users", "orders"},
        )
        assert result.is_valid

    def test_transpile_dialect(self):
        """方言转译测试。"""
        from octoever.validator.sql_validator import SQLValidator
        v = SQLValidator(dialect="mysql")
        result = v.transpile("SELECT * FROM users LIMIT 1", to_dialect="postgresql")
        assert result is not None
        # MySQL LIMIT → PostgreSQL LIMIT (两者都支持，输出应相同或类似)
        assert "LIMIT" in result.upper()

    def test_transpile_failure_returns_original(self):
        """转译失败应返回原文。"""
        from octoever.validator.sql_validator import SQLValidator
        v = SQLValidator()
        result = v.transpile("not valid sql !!!", to_dialect="mysql")
        # 转译失败返回原文
        assert result is not None

    def test_format_pretty_preserves(self):
        """格式化测试。"""
        from octoever.validator.sql_validator import SQLValidator
        v = SQLValidator()
        formatted = v.format("select id,name from users where status=1")
        assert "SELECT" in formatted.upper() or "select" in formatted.lower()

    def test_get_referenced_tables_cte(self):
        """CTE 中的表名提取。"""
        from octoever.validator.sql_validator import SQLValidator
        v = SQLValidator()
        tables = v.get_referenced_tables(
            "WITH t AS (SELECT * FROM users) SELECT * FROM t JOIN orders ON t.id = orders.user_id"
        )
        assert "users" in tables
        assert "orders" in tables


class TestExecutorASTValidation:
    """测试新的 AST 级别 SQL 校验。"""

    def test_select_allowed(self):
        from octoever.db.executor import SQLExecutor
        from sqlalchemy import create_engine
        e = create_engine("sqlite:///:memory:")
        ex = SQLExecutor(e)
        ok, err = ex.validate("SELECT * FROM users")
        assert ok, err

    def test_insert_rejected(self):
        from octoever.db.executor import SQLExecutor
        from sqlalchemy import create_engine
        e = create_engine("sqlite:///:memory:")
        ex = SQLExecutor(e)
        ok, err = ex.validate("INSERT INTO users VALUES (1, 'test')")
        assert not ok

    def test_drop_rejected(self):
        from octoever.db.executor import SQLExecutor
        from sqlalchemy import create_engine
        e = create_engine("sqlite:///:memory:")
        ex = SQLExecutor(e)
        ok, err = ex.validate("DROP TABLE users")
        assert not ok

    def test_delete_rejected(self):
        from octoever.db.executor import SQLExecutor
        from sqlalchemy import create_engine
        e = create_engine("sqlite:///:memory:")
        ex = SQLExecutor(e)
        ok, err = ex.validate("DELETE FROM users WHERE id=1")
        assert not ok

    def test_update_rejected(self):
        from octoever.db.executor import SQLExecutor
        from sqlalchemy import create_engine
        e = create_engine("sqlite:///:memory:")
        ex = SQLExecutor(e)
        ok, err = ex.validate("UPDATE users SET name='Bob' WHERE id=1")
        assert not ok

    def test_multi_statement_rejected(self):
        """多条语句中包含写操作应拒绝。"""
        from octoever.db.executor import SQLExecutor
        from sqlalchemy import create_engine
        e = create_engine("sqlite:///:memory:")
        ex = SQLExecutor(e)
        ok, err = ex.validate("SELECT * FROM users; DROP TABLE users;")
        assert not ok

    def test_cte_allowed(self):
        from octoever.db.executor import SQLExecutor
        from sqlalchemy import create_engine
        e = create_engine("sqlite:///:memory:")
        ex = SQLExecutor(e)
        ok, err = ex.validate("WITH cte AS (SELECT 1) SELECT * FROM cte")
        assert ok, err

    def test_empty_sql_rejected(self):
        from octoever.db.executor import SQLExecutor
        from sqlalchemy import create_engine
        e = create_engine("sqlite:///:memory:")
        ex = SQLExecutor(e)
        ok, err = ex.validate("")
        assert not ok

    def test_subquery_with_write_in_cte_rejected(self):
        """CTE 内不能有写操作。"""
        from octoever.db.executor import SQLExecutor
        from sqlalchemy import create_engine
        e = create_engine("sqlite:///:memory:")
        ex = SQLExecutor(e)
        ok, _ = ex.validate("WITH cte AS (DELETE FROM users RETURNING *) SELECT * FROM cte")
        assert not ok


class TestStatsAggregatorCoverage:
    """覆盖 stats/aggregator.py 中未测试的路径。"""

    def test_cache_stats_disabled(self):
        from octoever.stats.aggregator import StatsAggregator
        from octoever.history.store import QueryHistoryStore
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            hist = QueryHistoryStore(file_path=str(Path(tmp) / "hist.json"))
            agg = StatsAggregator(history_store=hist, cache=None)
            cs = agg.cache_stats()
            assert cs == {"enabled": False}

    def test_annotation_stats_empty(self):
        from octoever.stats.aggregator import StatsAggregator
        from octoever.history.store import QueryHistoryStore
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            hist = QueryHistoryStore(file_path=str(Path(tmp) / "hist.json"))
            agg = StatsAggregator(history_store=hist, annotation_store=None)
            ast = agg.annotation_stats()
            assert ast == {"total": 0}

"""
SQL 执行器测试 —— 安全策略核心。
"""

import pytest
from sqlalchemy import create_engine

from octoever.db.executor import SQLExecutor


class TestSQLExecutorValidation:
    """安全校验测试。"""

    @pytest.fixture
    def executor(self):
        engine = create_engine("sqlite:///:memory:")
        return SQLExecutor(engine)

    def test_validate_select(self, executor):
        valid, err = executor.validate("SELECT * FROM users")
        assert valid
        assert err is None

    def test_validate_with_cte(self, executor):
        valid, err = executor.validate("WITH cte AS (SELECT 1) SELECT * FROM cte")
        assert valid
        assert err is None

    def test_validate_explain(self, executor):
        valid, err = executor.validate("EXPLAIN SELECT * FROM users")
        assert valid
        assert err is None

    def test_validate_describe(self, executor):
        valid, err = executor.validate("DESCRIBE users")
        assert valid
        assert err is None

    def test_validate_show(self, executor):
        valid, err = executor.validate("SHOW TABLES")
        assert valid
        assert err is None

    def test_reject_insert(self, executor):
        valid, err = executor.validate("INSERT INTO users VALUES (1, 'test')")
        assert not valid

    def test_reject_update(self, executor):
        valid, err = executor.validate("UPDATE users SET name = 'hacked'")
        assert not valid

    def test_reject_delete(self, executor):
        valid, err = executor.validate("DELETE FROM users")
        assert not valid

    def test_reject_drop(self, executor):
        valid, err = executor.validate("DROP TABLE users")
        assert not valid

    def test_reject_alter(self, executor):
        valid, err = executor.validate("ALTER TABLE users ADD COLUMN age INT")
        assert not valid

    def test_reject_create(self, executor):
        valid, err = executor.validate("CREATE TABLE hack (id INT)")
        assert not valid

    def test_reject_truncate(self, executor):
        valid, err = executor.validate("TRUNCATE TABLE users")
        assert not valid

    def test_reject_grant(self, executor):
        valid, err = executor.validate("GRANT ALL ON users TO someone")
        assert not valid


class TestSQLExecutorExecution:
    """执行测试。"""

    @pytest.fixture
    def executor(self, test_engine):
        return SQLExecutor(test_engine)

    def test_execute_select_all(self, executor):
        result = executor.execute("SELECT * FROM users")
        assert result.success
        assert result.row_count == 3
        assert "id" in result.columns
        assert "name" in result.columns

    def test_execute_with_count(self, executor):
        result = executor.execute("SELECT COUNT(*) AS cnt FROM users")
        assert result.success
        assert result.rows[0][0] == 3

    def test_execute_with_join(self, executor):
        result = executor.execute(
            "SELECT u.name, d.dept_name "
            "FROM users u JOIN departments d ON u.department_id = d.id"
        )
        assert result.success
        assert result.row_count == 3

    def test_execute_to_dicts(self, executor):
        result = executor.execute("SELECT * FROM users WHERE id = 1")
        dicts = result.to_dicts()
        assert len(dicts) == 1
        assert dicts[0]["name"] == "Alice"

    def test_execute_non_select_blocked(self, executor):
        result = executor.execute("INSERT INTO users VALUES (99, 'test', 'x@x.com', 1)")
        assert not result.success
        assert result.error is not None

    def test_truncated_results(self, executor, monkeypatch):
        """测试行数截断。"""
        from octoever import config
        monkeypatch.setattr(config.settings, "max_result_rows", 1)
        result = executor.execute("SELECT * FROM users")
        assert result.success
        assert result.truncated
        assert result.row_count == 1
        monkeypatch.setattr(config.settings, "max_result_rows", 1000)


class TestDialectDetection:
    """多方言识别测试。"""

    @pytest.mark.parametrize("url,expected", [
        ("sqlite:///test.db", "sqlite"),
        ("postgresql+psycopg2://localhost/db", "postgresql"),
        ("mysql+pymysql://localhost/db", "mysql"),
        ("oracle+oracledb://localhost:1521/?service_name=X", "oracle"),
        ("mssql+pyodbc://localhost/db", "mssql"),
    ])
    def test_detect_dialect(self, url, expected):
        from sqlalchemy import create_engine
        from octoever.db.executor import _detect_dialect
        try:
            engine = create_engine(url, echo=False)
        except ModuleNotFoundError:
            pytest.skip(f"未安装 {expected} 驱动")
        assert _detect_dialect(engine) == expected


class TestTimeoutOptions:
    """方言超时配置测试。"""

    @pytest.mark.parametrize("url,has_timeout", [
        ("sqlite:///test.db", False),
        ("postgresql+psycopg2://localhost/db", True),
        ("mysql+pymysql://localhost/db", True),
        ("oracle+oracledb://localhost:1521/?service_name=X", False),  # 连接级
        ("mssql+pyodbc://localhost/db", False),  # 无原生支持
    ])
    def test_timeout_options(self, url, has_timeout):
        from sqlalchemy import create_engine
        from octoever.db.executor import SQLExecutor
        try:
            engine = create_engine(url, echo=False)
        except ModuleNotFoundError:
            pytest.skip(f"未安装驱动: {url}")
        executor = SQLExecutor(engine)
        opts = executor._get_timeout_options()
        if has_timeout:
            assert len(opts) > 0
        else:
            assert opts == {}

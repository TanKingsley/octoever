"""
数据库连接器测试。
"""

import pytest

from octoever.db.connector import DatabaseConnector


class TestDatabaseConnector:
    """测试 Schema 提取和连接管理。"""

    @pytest.fixture
    def connector(self, test_engine):
        conn = DatabaseConnector("sqlite:///:memory:")
        conn._engine = test_engine  # 注入已建好的 engine
        return conn

    def test_test_connection(self, connector):
        assert connector.test_connection() is True

    def test_get_table_names(self, connector):
        tables = connector.get_table_names()
        assert "users" in tables
        assert "departments" in tables
        assert "orders" in tables
        assert len(tables) == 3

    def test_get_table_info(self, connector):
        info = connector.get_table_info("users")
        assert info.name == "users"
        col_names = [c["name"] for c in info.columns]
        assert "id" in col_names
        assert "name" in col_names
        assert "email" in col_names
        assert "department_id" in col_names

        # 外键
        assert len(info.foreign_keys) == 0  # users 表无外键

    def test_get_table_info_with_fk(self, connector):
        info = connector.get_table_info("orders")
        assert info.name == "orders"
        assert len(info.foreign_keys) == 1
        assert info.foreign_keys[0]["column"] == "user_id"
        assert info.foreign_keys[0]["referred_table"] == "users"

    def test_get_all_tables_info(self, connector):
        tables = connector.get_all_tables_info()
        assert len(tables) == 3

    def test_get_schema_prompt(self, connector):
        prompt = connector.get_schema_prompt()
        assert "[users]" in prompt
        assert "[departments]" in prompt
        assert "[orders]" in prompt
        # 应该包含 FK 信息
        assert "FK" in prompt

    def test_get_full_ddl(self, connector):
        ddl = connector.get_full_ddl()
        assert "CREATE TABLE users" in ddl
        assert "PRIMARY KEY" in ddl
        assert "FOREIGN KEY" in ddl

    def test_table_info_to_ddl(self, connector):
        info = connector.get_table_info("users")
        ddl = info.to_ddl()
        assert "CREATE TABLE users" in ddl
        assert "PRIMARY KEY" in ddl

    def test_table_info_to_prompt_text(self, connector):
        info = connector.get_table_info("users")
        text = info.to_prompt_text()
        assert "[users]" in text
        assert "id" in text
        assert "PK" in text


class TestConnectorDialectDetection:
    """连接器方言识别测试。"""

    @pytest.mark.parametrize("url,expected", [
        ("sqlite:///test.db", "sqlite"),
        ("postgresql+psycopg2://localhost/db", "postgresql"),
        ("mysql+pymysql://localhost/db", "mysql"),
        ("oracle+oracledb://localhost:1521/?service_name=X", "oracle"),
        ("mssql+pyodbc://localhost/db", "mssql"),
        ("duckdb:///test.duckdb", "unknown"),
    ])
    def test_get_dialect_name(self, url, expected):
        from octoever.db.connector import DatabaseConnector
        conn = DatabaseConnector(url)
        assert conn._get_dialect_name() == expected

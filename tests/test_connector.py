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

    def test_schema_cache_ttl_picks_up_new_tables(self):
        """🔴 内省缓存必须有 TTL：爬虫落库会**新建表**，而全仓没有地方调
        `invalidate_schema_cache()`。无 TTL ⇒ 建表前已内省过的连接**永远**看不见新表
        （NL2SQL 表列表缺表，schema 索引也因此永不重建）。"""
        from sqlalchemy import create_engine, text

        engine = create_engine("sqlite:///:memory:")
        conn = DatabaseConnector("sqlite:///:memory:")
        conn._engine = engine
        with engine.begin() as c:
            c.execute(text("CREATE TABLE before_tbl (id INTEGER PRIMARY KEY)"))

        assert {t.name for t in conn.get_all_tables_info()} == {"before_tbl"}

        with engine.begin() as c:
            c.execute(text("CREATE TABLE after_tbl (id INTEGER PRIMARY KEY)"))

        # TTL 内命中缓存（刻意的：避免每次查询都 N+1 内省）
        assert {t.name for t in conn.get_all_tables_info()} == {"before_tbl"}

        # TTL 过期 ⇒ 重新内省，新表出现
        conn._schema_cache_at -= conn._schema_cache_ttl + 1
        assert {t.name for t in conn.get_all_tables_info()} == {"before_tbl", "after_tbl"}

    def test_invalidate_schema_cache_resets_ttl_clock(self, connector):
        connector.get_all_tables_info()
        assert connector._schema_cache is not None
        connector.invalidate_schema_cache()
        assert connector._schema_cache is None
        assert connector._schema_cache_at == 0.0

    def test_views_are_listed_as_tables_info_but_not_as_tables(self):
        """视图必须进 schema 面（NL2SQL 才能问答「总表」），但⛔ 不能进 `get_table_names()`
        —— 写侧用它判"表是否存在"，把视图当表会去 UPDATE 一个只读对象。"""
        from sqlalchemy import create_engine, text

        engine = create_engine("sqlite:///:memory:")
        conn = DatabaseConnector("sqlite:///:memory:")
        conn._engine = engine
        with engine.begin() as c:
            c.execute(text("CREATE TABLE landing (id INTEGER PRIMARY KEY, title TEXT)"))
            c.execute(text("CREATE VIEW landing_ext_view AS SELECT id, title FROM landing"))

        assert conn.get_table_names() == ["landing"]
        assert conn.get_view_names() == ["landing_ext_view"]

        infos = {t.name: t for t in conn.get_all_tables_info()}
        assert set(infos) == {"landing", "landing_ext_view"}
        assert infos["landing"].is_view is False
        assert infos["landing_ext_view"].is_view is True
        assert "CREATE VIEW landing_ext_view" in infos["landing_ext_view"].to_ddl()
        assert "CREATE TABLE landing_ext_view" not in infos["landing_ext_view"].to_ddl()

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

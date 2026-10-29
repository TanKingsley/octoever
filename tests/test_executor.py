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

    def test_trailing_semicolon_with_comment_is_valid(self, executor):
        """🔴 尾分号 + 行尾 `--` 注释：sqlglot 会多解析出一个 `Semicolon` 节点。

        不滤掉它就会回「不允许的 SQL 语句类型: Semicolon」，而 SQL 完全合法 ——
        模型生成的 SQL 大量是这个形状（实测里 5 次查询连续撞上）。
        """
        valid, err = executor.validate(
            "SELECT a FROM users LIMIT 5;   -- 取最新 5 条"
        )
        assert valid, err
        assert err is None

    def test_trailing_semicolon_and_comment_does_not_let_ddl_through(self, executor):
        """滤掉 Semicolon **不削弱**安全边界：同批的 DDL 仍是独立节点。"""
        valid, err = executor.validate("SELECT 1; DROP TABLE users;  -- x")
        assert not valid
        assert err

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

    def test_execute_with_max_rows(self, executor):
        """按次 max_rows 生效：超过上限即截断。"""
        result = executor.execute("SELECT * FROM users", max_rows=2)
        assert result.success
        assert result.truncated
        assert result.row_count == 2

    def test_execute_max_rows_below_total(self, executor):
        """max_rows 大于实际行数时不截断。"""
        result = executor.execute("SELECT * FROM users", max_rows=5)
        assert result.success
        assert not result.truncated
        assert result.row_count == 3

    def test_execute_max_rows_clamped_to_global(self, executor, monkeypatch):
        """max_rows 超出全局上限时收敛到全局上限（双重保护）。"""
        from octoever import config
        monkeypatch.setattr(config.settings, "max_result_rows", 2)
        result = executor.execute("SELECT * FROM users", max_rows=10)
        assert result.success
        assert result.truncated
        assert result.row_count == 2

    async def test_execute_async_max_rows(self):
        """异步执行同样支持按次 max_rows（跨线程共享内存库需 StaticPool）。"""
        from sqlalchemy import text
        from sqlalchemy.pool import StaticPool
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        with engine.connect() as conn:
            conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)"))
            conn.execute(text("INSERT INTO users VALUES (1, 'a'), (2, 'b'), (3, 'c')"))
            conn.commit()
        ex = SQLExecutor(engine)
        result = await ex.execute_async("SELECT * FROM users", max_rows=1)
        assert result.success
        assert result.truncated
        assert result.row_count == 1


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


class TestDialectNameTranslation:
    """🔴 内部方言名（`postgresql` / `mssql` / `mariadb`）sqlglot 25 **一个都不认**。

    不翻译的后果**不是静默放行**，而是 `validate` 回「SQL 解析失败」⇒
    该方言上**一条语句都执行不了**。用例全跑 sqlite ⇒ 这个洞永远全绿。
    （成本闸那边是同一个坑的镜像：不翻译 ⇒ `is_filtered` 抛错 ⇒ fail-open。）
    """

    @pytest.mark.parametrize("internal", ["postgresql", "mssql", "mariadb"])
    def test_validate_accepts_internal_dialect_names(self, internal):
        ex = SQLExecutor(create_engine("sqlite:///:memory:"))
        ex._dialect = internal          # 绕开 URL 探测：只验「名字翻译」这一层
        valid, err = ex.validate("SELECT 1")
        assert valid, f"{internal} 上的合法 SELECT 被判非法：{err}"

    def test_guard_and_executor_use_the_same_map(self):
        """两张表**必须同形**：漂掉一张时，那一侧的表现是「某些方言整片不可用」。"""
        from octoever.db.executor import _SQLGLOT_DIALECT as ex_map
        from octoever.utils.query_cost_guard import _SQLGLOT_DIALECT as guard_map

        assert dict(ex_map) == dict(guard_map)


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
# 判据 = `test_trailing_semicolon_with_comment_is_valid`。变异把过滤行整行删掉，
# 等价于「回到修之前」；⚠️ 删过滤**不该**让 DDL 漏过去（另一条用例守着）。
MUTATIONS = [
    ("E2 不滤掉 sqlglot 多出的 Semicolon 节点", "src/octoever/db/executor.py",
     '        statements = [s for s in statements if s is not None and not isinstance(s, exp.Semicolon)]\n',
     '',
     "tests/test_executor.py::TestSQLExecutorValidation::test_trailing_semicolon_with_comment_is_valid"),
    ("E3 校验时不翻译方言名（postgresql/mssql/mariadb 一条语句都执行不了）",
     "src/octoever/db/executor.py",
     '            read_dialect = _SQLGLOT_DIALECT.get(self._dialect, self._dialect)',
     '            read_dialect = self._dialect',
     "tests/test_executor.py::TestDialectNameTranslation::test_validate_accepts_internal_dialect_names"),
    ("E4 翻译表漏掉 mariadb（与成本闸那张表漂开）",
     "src/octoever/db/executor.py",
     '    "mariadb": "mysql",\n',
     '',
     "tests/test_executor.py::TestDialectNameTranslation::test_guard_and_executor_use_the_same_map"),
]

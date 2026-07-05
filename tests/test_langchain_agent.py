"""
LangChainSQLAgent 单元测试 —— SQL 提取、Prompt 构建。
"""

import pytest

from octoever.llm.langchain_agent import LangChainSQLAgent, _looks_like_sql


class TestSQLExtraction:
    """测试 _extract_sql 各种输入格式。"""

    def test_markdown_sql_block(self):
        sql = LangChainSQLAgent._extract_sql(
            "```sql\nSELECT * FROM users;\n```"
        )
        assert sql == "SELECT * FROM users;"

    def test_markdown_no_lang(self):
        sql = LangChainSQLAgent._extract_sql(
            "```\nSELECT * FROM users;\n```"
        )
        assert sql == "SELECT * FROM users;"

    def test_multiple_code_blocks_returns_first(self):
        sql = LangChainSQLAgent._extract_sql(
            "```sql\nSELECT * FROM users;\n```\nSome text\n```sql\nSELECT 2;\n```"
        )
        assert sql == "SELECT * FROM users;"

    def test_plain_select_at_start(self):
        sql = LangChainSQLAgent._extract_sql(
            "SELECT * FROM users WHERE id = 1;"
        )
        assert "SELECT * FROM users" in sql

    def test_with_cte(self):
        sql = LangChainSQLAgent._extract_sql(
            "```sql\nWITH cte AS (SELECT 1) SELECT * FROM cte;\n```"
        )
        assert "WITH cte" in sql

    def test_with_explain(self):
        sql = LangChainSQLAgent._extract_sql(
            "```sql\nEXPLAIN SELECT * FROM users;\n```"
        )
        assert sql.startswith("EXPLAIN")

    def test_empty_input(self):
        sql = LangChainSQLAgent._extract_sql("")
        assert sql == ""

    def test_whitespace_only(self):
        sql = LangChainSQLAgent._extract_sql("   \n  \t  ")
        assert sql == ""  # strip() 后变空

    def test_no_sql_in_text(self):
        sql = LangChainSQLAgent._extract_sql(
            "I cannot generate SQL for this question because..."
        )
        assert sql == "I cannot generate SQL for this question because..."

    def test_select_in_middle_of_text(self):
        sql = LangChainSQLAgent._extract_sql(
            "Here is the query:\nSELECT * FROM users;\nHope this helps!"
        )
        assert "SELECT * FROM users" in sql

    def test_multiline_sql(self):
        sql = LangChainSQLAgent._extract_sql(
            "```sql\nSELECT u.name, o.total\nFROM users u\nJOIN orders o ON u.id = o.user_id\nWHERE o.total > 100;\n```"
        )
        assert "JOIN" in sql
        assert "WHERE" in sql

    def test_sql_with_comments(self):
        # 注释在 SELECT 之前时 _looks_like_sql 会跳过，回退到按关键字行提取
        sql = LangChainSQLAgent._extract_sql(
            "```sql\n-- Get all active users\nSELECT * FROM users WHERE status = 'active';\n```"
        )
        assert "SELECT * FROM users" in sql
        # 注释行不保留（_looks_like_sql 跳过非 SQL 开头的块）
        assert sql.startswith("SELECT")


class TestLooksLikeSQL:
    """测试 _looks_like_sql 辅助函数。"""

    def test_select(self):
        assert _looks_like_sql("SELECT * FROM users") is True

    def test_with(self):
        assert _looks_like_sql("WITH cte AS (...) SELECT") is True

    def test_explain(self):
        assert _looks_like_sql("EXPLAIN SELECT") is True

    def test_insert_is_not_select(self):
        assert _looks_like_sql("INSERT INTO users VALUES (1)") is True  # 仍被认为是 SQL

    def test_random_text(self):
        assert _looks_like_sql("Hello world") is False

    def test_empty(self):
        assert _looks_like_sql("") is False


class TestMockEngineCompatibility:
    """验证 MockEngine 的 generate_sql 与真实接口兼容。"""

    @pytest.mark.asyncio
    async def test_mock_engine_accepts_all_params(self):
        from tests.test_api import MockEngine
        engine = MockEngine()
        result = await engine.generate_sql(
            question="test",
            schema_prompt="schema",
            fewshot_prompt="fewshot",
            dialect="SQL",
            conversation_history="history",
            system_prompt_template="sys: {schema_prompt}",
            user_prompt_template="usr: {question}",
        )
        assert result.sql is not None
        assert result.model == "mock-model"

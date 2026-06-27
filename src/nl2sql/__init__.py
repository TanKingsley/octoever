"""
NL2SQL —— 自然语言到 SQL 查询系统。

快速开始:
    from nl2sql.db import DatabaseConnector, SQLExecutor
    from nl2sql.validator import SQLValidator
    from nl2sql.llm import LangChainSQLAgent

    connector = DatabaseConnector("sqlite:///data/dev.db")
    agent = LangChainSQLAgent()
    result = agent.generate_sql("查询所有用户", connector.get_schema_prompt())
    print(result.sql)
"""

__version__ = "0.10.0"

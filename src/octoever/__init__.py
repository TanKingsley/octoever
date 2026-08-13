"""
NL2SQL —— 自然语言到 SQL 查询系统。

快速开始:
    from octoever.db import DatabaseConnector, SQLExecutor
    from octoever.validator import SQLValidator
    from octoever.llm import LangChainSQLAgent

    connector = DatabaseConnector("sqlite:///data/dev.db")
    agent = LangChainSQLAgent()
    result = agent.generate_sql("查询所有用户", connector.get_schema_prompt())
    print(result.sql)
"""

__version__ = "0.24.10"

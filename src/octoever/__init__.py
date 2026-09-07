"""
OctoEver —— 数据供给 → 治理 → 问数的一体化数据平台。

内置四大引擎（相对独立，可各自 import / 运行）：
  - NL2SQL 问数    自然语言 → SQL → 只读执行 → 洞察（见下例）
  - 爬虫采集 crawl     公网数据抓取、落库成表（页面 /crawl）
  - 智能提取 extraction  LLM 结构化字段抽取（页面 /extraction）
  - 语义层/看板/KB    semantic · board · kb

NL2SQL 引擎快速开始:
    from octoever.db import DatabaseConnector, SQLExecutor
    from octoever.validator import SQLValidator
    from octoever.llm import LangChainSQLAgent

    connector = DatabaseConnector("sqlite:///data/dev.db")
    agent = LangChainSQLAgent()
    result = agent.generate_sql("查询所有用户", connector.get_schema_prompt())
    print(result.sql)

平台全貌与上手路径见 docs/onboarding.md。
"""

__version__ = "0.42.0"

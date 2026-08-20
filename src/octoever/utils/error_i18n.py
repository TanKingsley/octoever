"""
错误信息中文化 —— 将技术错误翻译为用户可理解的业务语言。
"""

import re
from typing import Any

# 匹配模式 → 中文翻译（按优先级排列，越具体越靠前）
ERROR_PATTERNS: list[tuple[str, str]] = [
    # ---- MySQL ----
    (r"Table '(.*?)' doesn't exist",
     r"数据表「\1」不存在，请检查表名是否正确"),
    (r"Unknown column '(.*?)' in",
     r"字段「\1」不存在，请检查列名是否正确"),
    (r"Duplicate entry '(.*?)' for key",
     r"数据重复：\1 已存在，无法插入重复记录"),
    (r"Data too long for column '(.*?)'",
     r"字段「\1」的值过长，超出了数据库限制"),
    (r"Column '(.*?)' cannot be null",
     r"字段「\1」不能为空，请补充必要信息"),

    # ---- PostgreSQL ----
    (r'relation "(.*?)" does not exist',
     r"数据表「\1」不存在，请检查表名是否正确"),
    (r'column "(.*?)" does not exist',
     r"字段「\1」不存在，请检查列名是否正确"),
    (r'duplicate key value violates unique constraint "(.*?)"',
     r"数据重复，违反了唯一约束「\1」"),
    (r'permission denied for (.*)',
     r"没有操作「\1」的权限，请联系管理员"),

    # ---- SQLite ----
    (r"no such table: (\S+)",
     r"数据表「\1」不存在，请检查表名是否正确"),
    (r"no such column: (\S+)",
     r"字段「\1」不存在，请检查列名是否正确"),
    (r"UNIQUE constraint failed: (\S+)",
     r"数据重复，违反了「\1」的唯一约束"),

    # ---- SQL 语法 ----
    (r"You have an error in your SQL syntax",
     "SQL 语法错误，请检查查询语句的拼写和结构"),
    (r"syntax error at or near",
     "SQL 语法错误，请检查关键字和标点是否正确"),
    (r"incomplete input",
     "SQL 语句不完整，可能缺少必要的关键字或括号"),
    (r"mismatched input",
     "SQL 语句中存在意外的字符，请检查拼写"),

    # ---- SQL 校验 (sqlglot) ----
    (r"表 '(.*?)' 不存在于 schema 中",
     r"数据表「\1」不存在于当前库中，请检查表名"),
    (r"字段 '(.*?)' 不存在于表 '(.*?)' 中",
     r"字段「\1」在表「\2」中不存在，请检查列名是否正确"),
    (r"字段 '(.*?)' 不存在于任何已引用表的字段中",
     r"字段「\1」不存在于当前查询涉及的表中，请检查列名是否正确"),
    (r"Expecting (.*)",
     r"SQL 结构不完整，缺少「\1」"),
    (r"Invalid expression / Unexpected token",
     "SQL 语法不正确，请检查语句结构"),
    (r"Required keyword: (.*) missing",
     r"缺少必要的 SQL 关键字「\1」"),

    # ---- 通用数据库 ----
    (r"Access denied for user '(.*?)'",
     r"数据库用户名「\1」或密码错误，请检查连接配置"),
    (r"Can't connect to (?:MySQL )?server",
     "无法连接到数据库服务器，请检查网络和数据库是否正常运行"),
    (r"Connection (?:refused|timed out|reset)",
     "数据库连接失败，请检查数据库是否已启动"),
    (r"Lost connection to (?:MySQL )?server",
     "数据库连接已断开，可能是查询执行时间过长"),
    (r"current transaction is aborted",
     "当前事务已中止，请重新执行查询"),
    (r"out of memory",
     "数据库内存不足，请简化查询或联系管理员"),

    # ---- 超时 ----
    (r"Query execution was cancelled|query timeout|timeout",
     "查询执行超时，建议缩小查询范围或添加筛选条件"),
    (r"Statement cancelled|execution timeout",
     "SQL 执行超时，请尝试限制返回行数或优化查询条件"),

    # ---- LLM / API ----
    (r"Authentication Fails|invalid.*api.?key|401",
     "API Key 无效或已过期，请在系统配置中更新"),
    (r"Rate limit|429|Too Many Requests",
     "请求过于频繁，请稍等片刻再试"),
    (r"Connection error|APIConnectionError",
     "连接 AI 服务失败，请检查网络和代理设置"),
    (r"model.*not found|404.*model",
     "AI 模型配置有误，请检查模型名称是否正确"),
    (r"context length|maximum context length|token.*limit",
     "输入内容超出了模型的处理上限，请精简查询或减少 Schema"),

    # ---- 数据相关 ----
    (r"division by zero",
     "计算中出现了除以零的错误，请检查数据是否包含零值"),
    (r"NULL value|NULL result",
     "查询结果中包含了空值，可能影响了计算"),

    # ---- 通用兜底 ----
    (r"Operation not allowed|read-only",
     "该操作不被允许，仅支持数据查询"),
]


def translate(error_text: str, context: str = "general") -> str:
    """将技术错误翻译为中文业务语言。

    Args:
        error_text: 原始错误信息
        context: 错误上下文 (db/sql/llm/general)

    Returns:
        翻译后的中文错误信息
    """
    if not error_text:
        return "未知错误，请查看后台日志"

    text = str(error_text).strip()

    # 按优先级匹配
    for pattern, translation in ERROR_PATTERNS:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            try:
                return match.expand(translation)
            except (IndexError, re.error):
                return translation

    # 无匹配时的降级处理
    return _fallback(text, context)


def _fallback(text: str, context: str) -> str:
    """无匹配模式时的通用降级翻译。"""
    # 清理技术细节
    cleaned = text.replace("\n", " ").replace("  ", " ")[:200]

    if context == "db":
        return f"数据库查询出错：{cleaned}"
    elif context == "sql":
        return f"SQL 语法有误：{cleaned}"
    elif context == "llm":
        return f"AI 服务异常：{cleaned}"
    else:
        return f"系统错误：{cleaned}"


def translate_validation_errors(errors: list[str]) -> list[str]:
    """批量翻译 SQL 校验错误。"""
    return [translate(e, context="sql") for e in errors]

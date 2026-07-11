"""
基于 sqlglot 的 SQL 校验器 —— 语法检查、表名/字段验证、格式化。
"""

from __future__ import annotations

import logging
import sqlglot
from sqlglot import errors as sqlglot_errors
from sqlglot import exp

logger = logging.getLogger(__name__)


class ValidationResult:
    def __init__(self, is_valid: bool, sql: str, errors: list[str] | None = None):
        self.is_valid = is_valid
        self.sql = sql
        self.errors = errors or []

    def __bool__(self) -> bool:
        return self.is_valid


class SQLValidator:
    """SQL 语法校验 + 表名/字段引用验证。"""

    _DIALECT_MAP = {
        'mysql': 'mysql', 'postgresql': 'postgres', 'postgres': 'postgres',
        'sqlite': 'sqlite', 'oracle': 'oracle', 'mssql': 'tsql', 'tsql': 'tsql',
        'clickhouse': 'clickhouse', 'sql': None, '': None,
    }

    def __init__(self, dialect: str | None = None):
        """
        Args:
            dialect: 目标 SQL 方言，如 'mysql', 'postgresql', 'sqlite'。
                     为 None 时自动通用解析。
        """
        self.dialect = self._DIALECT_MAP.get((dialect or '').lower(), None)

    # ---- 语法校验 ----

    def validate_syntax(self, sql: str) -> ValidationResult:
        """纯语法校验，不依赖 schema。"""
        errors: list[str] = []
        try:
            parsed = sqlglot.parse(sql, read=self.dialect, error_level=sqlglot.ErrorLevel.RAISE)
            if not parsed:
                errors.append("无法解析 SQL：解析结果为空")
        except sqlglot_errors.ParseError as e:
            errors.append(f"SQL 语法错误: {e}")
            return ValidationResult(is_valid=False, sql=sql, errors=errors)
        return ValidationResult(is_valid=len(errors) == 0, sql=sql, errors=errors)

    # ---- 表名 / 字段校验 ----

    def validate_references(
        self, sql: str, table_names: set[str], column_names: set[str] | None = None
    ) -> ValidationResult:
        """校验 SQL 中引用的表名和字段是否在 schema 中存在。

        Args:
            sql: 待校验 SQL
            table_names: schema 中存在的表名集合
            column_names: schema 中存在的字段名集合 (可选，严格模式下启用)
        """
        errors: list[str] = []

        # 先过语法
        syntax_result = self.validate_syntax(sql)
        if not syntax_result.is_valid:
            return syntax_result

        try:
            parsed = sqlglot.parse(sql, read=self.dialect)
        except Exception as e:
            logger.warning(f"sqlglot 解析失败: {e}")
            return ValidationResult(is_valid=False, sql=sql, errors=["解析失败"])

        for statement in parsed:
            # 提取表名
            tables = [t.name.lower() for t in statement.find_all(exp.Table) if t.name]
            for tbl in tables:
                if tbl not in {t.lower() for t in table_names}:
                    errors.append(f"表 '{tbl}' 不存在于 schema 中")

            # 严格模式：校验字段名
            if column_names:
                cols = [c.name.lower() for c in statement.find_all(exp.Column) if c.name]
                known_cols = {c.lower() for c in (column_names or set())}
                for col in cols:
                    # 排除 * 和 别名
                    if col != "*" and col not in known_cols:
                        errors.append(f"字段 '{col}' 不存在于 schema 中")

        return ValidationResult(is_valid=len(errors) == 0, sql=sql, errors=errors)

    # ---- 格式化 ----

    def format(self, sql: str, pretty: bool = True) -> str:
        """格式化 SQL（缩进、大写关键字等）。"""
        try:
            return sqlglot.transpile(sql, read=self.dialect, pretty=pretty)[0]
        except Exception as e:
            logger.warning(f"SQL 格式化失败: {e}")
            return sql  # 格式化失败返回原文

    # ---- 转译 ----

    def transpile(self, sql: str, to_dialect: str) -> str:
        """SQL 方言转译，如 sqlite -> postgres。"""
        try:
            return sqlglot.transpile(sql, read=self.dialect, write=to_dialect)[0]
        except Exception as e:
            logger.warning(f"SQL 方言转译失败: {e}")
            return sql

    # ---- 快速解析 ----

    def get_referenced_tables(self, sql: str) -> list[str]:
        """提取 SQL 中引用的所有表名。"""
        try:
            parsed = sqlglot.parse(sql, read=self.dialect)
            tables: list[str] = []
            for stmt in parsed:
                for t in stmt.find_all(exp.Table):
                    if t.name:
                        tables.append(t.name)
            return list(dict.fromkeys(tables))  # 去重保序
        except Exception as e:
            logger.warning(f"SQL 表名提取失败: {e}")
            return []

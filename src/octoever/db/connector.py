"""
数据库连接器 —— 基于 SQLAlchemy，负责连接管理和 Schema 提取。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.schema import Column, ForeignKey, Table as SATable

from ..config import settings
import logging

logger = logging.getLogger(__name__)


class TableInfo:
    """单表元信息（送给 LLM 的结构化描述）。"""

    def __init__(self, name: str, columns: list[dict[str, Any]], foreign_keys: list[dict[str, Any]]):
        self.name = name
        self.columns = columns  # [{name, type, nullable, primary_key, comment}]
        self.foreign_keys = foreign_keys  # [{column, referred_table, referred_column}]

    def to_ddl(self) -> str:
        """生成简化的 CREATE TABLE 语句供 LLM 理解。"""
        lines = [f"CREATE TABLE {self.name} ("]
        for col in self.columns:
            line = f"  {col['name']} {col['type']}"
            if col.get("primary_key"):
                line += " PRIMARY KEY"
            if not col.get("nullable", True):
                line += " NOT NULL"
            lines.append(line + ",")
        for fk in self.foreign_keys:
            lines.append(
                f"  FOREIGN KEY ({fk['column']}) REFERENCES {fk['referred_table']}({fk['referred_column']}),"
            )
        lines.append(");")
        return "\n".join(lines)

    def to_prompt_text(self) -> str:
        """紧凑文本表示，适合放入 prompt。"""
        cols = ", ".join(
            f"{c['name']} ({c['type']})" + (" PK" if c.get("primary_key") else "")
            for c in self.columns
        )
        text = f"[{self.name}]: {cols}"
        if self.foreign_keys:
            fks = ", ".join(
                f"{fk['column']} -> {fk['referred_table']}({fk['referred_column']})"
                for fk in self.foreign_keys
            )
            text += f"  | FK: {fks}"
        return text


class DatabaseConnector:
    """封装数据库连接与 schema 内省。"""

    def __init__(self, database_url: str | None = None):
        self.database_url = database_url or settings.database_url
        self._engine: Engine | None = None
        self._schema_cache: list[TableInfo] | None = None

    @property
    def engine(self) -> Engine:
        if self._engine is None:
            connect_args = self._build_connect_args()
            dialect = self._get_dialect_name()
            logger.info(f"🔗 创建数据库引擎: dialect={dialect}")
            try:
                self._engine = create_engine(
                    self.database_url,
                    echo=False,
                    pool_pre_ping=True,
                    connect_args=connect_args,
                )
                # 注册连接池事件监听
                self._register_pool_events(self._engine)
                logger.info(f"✅ 数据库引擎创建成功: dialect={dialect}")
            except Exception as e:
                logger.error(f"❌ 数据库引擎创建失败: dialect={dialect}, error={e}")
                raise
        return self._engine

    def _register_pool_events(self, engine: Engine) -> None:
        """注册连接池事件监听，DEBUG 级别记录连接池状态。"""
        @event.listens_for(engine, "checkout")
        def _on_checkout(dbapi_conn, conn_record, conn_proxy):
            pool = engine.pool
            logger.debug(f"🔌 连接池 checkout: checked_out={pool.checkedout()}, "
                         f"overflow={pool.overflow()}, size={pool.size()}")

        @event.listens_for(engine, "checkin")
        def _on_checkin(dbapi_conn, conn_record):
            pool = engine.pool
            logger.debug(f"🔌 连接池 checkin: checked_out={pool.checkedout()}, "
                         f"overflow={pool.overflow()}")

    def _build_connect_args(self) -> dict:
        """根据数据库方言构建连接参数。"""
        url_lower = self.database_url.lower()
        args: dict = {}

        if "sqlite" in url_lower:
            args["timeout"] = settings.sql_timeout
        elif "oracle" in url_lower:
            # Oracle: 需要 thick mode 来支持某些高级特性
            # 连接超时由 sqlnet.ora 或 connect string 控制
            pass
        elif "mysql" in url_lower:
            args["connect_timeout"] = settings.sql_timeout

        return args

    def _get_dialect_name(self) -> str:
        """返回小写的方言名称。"""
        url_lower = self.database_url.lower()
        if "postgresql" in url_lower:
            return "postgresql"
        if "mysql" in url_lower:
            return "mysql"
        if "sqlite" in url_lower:
            return "sqlite"
        if "oracle" in url_lower:
            return "oracle"
        if "mssql" in url_lower:
            return "mssql"
        return "unknown"

    # ---- Schema 提取 ----

    def get_table_names(self) -> list[str]:
        inspector = inspect(self.engine)
        return inspector.get_table_names()

    def get_table_info(self, table_name: str) -> TableInfo:
        """提取单表完整元信息。"""
        inspector = inspect(self.engine)

        try:
            columns = []
            for col in inspector.get_columns(table_name):
                columns.append({
                    "name": col["name"],
                    "type": str(col["type"]),
                    "nullable": col.get("nullable", True),
                    "primary_key": bool(col.get("primary_key", {})),
                    "comment": col.get("comment"),
                })

            foreign_keys = []
            for fk in inspector.get_foreign_keys(table_name):
                for local_col, ref_col in zip(fk["constrained_columns"], fk["referred_columns"]):
                    foreign_keys.append({
                        "column": local_col,
                        "referred_table": fk["referred_table"],
                        "referred_column": ref_col,
                    })

            logger.debug(f"📋 表结构提取: {table_name}, {len(columns)} 列, {len(foreign_keys)} 外键")
            return TableInfo(name=table_name, columns=columns, foreign_keys=foreign_keys)
        except Exception as e:
            logger.warning(f"⚠️ 表结构提取失败: {table_name}, error={e}")
            raise

    def get_all_tables_info(self, use_cache: bool = True) -> list[TableInfo]:
        """获取所有表信息（首次调用缓存，避免 N+1 内省查询）。"""
        if use_cache and self._schema_cache is not None:
            return self._schema_cache
        import time
        t0 = time.perf_counter()
        table_names = self.get_table_names()
        tables: list[TableInfo] = []
        failed: list[str] = []
        for t in table_names:
            try:
                tables.append(self.get_table_info(t))
            except Exception as e:
                logger.warning(f"⚠️ 表 {t} 内省失败，跳过: {e}")
                failed.append(t)
        if failed:
            logger.warning(f"⚠️ Schema 内省部分失败: {len(tables)}/{len(table_names)} 成功, "
                           f"失败={failed}")
        self._schema_cache = tables
        logger.info(f"📋 Schema 内省完成: {len(tables)} 张表, 耗时 {time.perf_counter()-t0:.2f}s")
        return self._schema_cache

    def invalidate_schema_cache(self) -> None:
        """清除 schema 缓存（表结构变更后调用）。"""
        self._schema_cache = None
        logger.info("🔄 Schema 缓存已失效")

    def get_schema_prompt(self) -> str:
        """生成可直接喂给 LLM 的 schema 描述。"""
        tables = self.get_all_tables_info()
        return "\n".join(t.to_prompt_text() for t in tables)

    def get_full_ddl(self) -> str:
        """生成完整 DDL 文本。"""
        tables = self.get_all_tables_info()
        return "\n\n".join(t.to_ddl() for t in tables)

    # ---- 连接测试 ----

    def test_connection(self) -> bool:
        import time
        t0 = time.perf_counter()
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            elapsed = time.perf_counter() - t0
            logger.info(f"✅ 数据库连接测试成功, 耗时 {elapsed:.3f}s")
            return True
        except Exception as e:
            elapsed = time.perf_counter() - t0
            logger.warning(f"❌ 数据库连接测试失败: {e}, 耗时 {elapsed:.3f}s")
            return False

"""
数据库连接器 —— 基于 SQLAlchemy，负责连接管理和 Schema 提取。
"""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.schema import Column, ForeignKey, Table as SATable
from sqlalchemy.sql import quoted_name as _quoted_name

from ..config import settings
import logging

logger = logging.getLogger(__name__)


def _display_type(col_type: str) -> str:
    """精简类型展示：剥掉 COLLATE / CHARACTER SET 噪音（对 LLM 无价值且占 token）。"""
    import re as _re
    t = col_type or ""
    t = _re.sub(r"\s+COLLATE\s+\S+", "", t, flags=_re.I)
    t = _re.sub(r"\s+CHARACTER SET\s+\S+", "", t, flags=_re.I)
    return t.strip()


def split_qualified(name: str) -> tuple[str, str]:
    """拆分 `db.table` 限定名为 (db, table)；无点号返回 ("", name)。"""
    if "." in name:
        db, _, tbl = name.rpartition(".")
        return db, tbl
    return "", name


class TableInfo:
    """单表元信息（送给 LLM 的结构化描述）。

    db_name 非空表示该表来自实例级数据源的某个库（跨库模式），此时
    qualified_name 为 `db.table`。单库模式 db_name 为空，qualified_name 与
    裸表名一致 → 既有行为零变化。
    """

    def __init__(self, name: str, columns: list[dict[str, Any]], foreign_keys: list[dict[str, Any]],
                 comment: str = "", db_name: str = "", is_view: bool = False):
        self.name = name
        self.db_name = db_name or ""
        self.columns = columns  # [{name, type, nullable, primary_key, comment}]
        self.foreign_keys = foreign_keys  # [{column, referred_table, referred_column}]
        self.comment = comment  # 表级注释（如「涉案银行卡/支付账户表」）
        # 视图也进 schema（采集+提取的「总表」就是视图）：只读、可查询，但不是写入目标
        self.is_view = bool(is_view)

    @property
    def qualified_name(self) -> str:
        return f"{self.db_name}.{self.name}" if self.db_name else self.name

    def _qualified_ref(self, ref: str) -> str:
        """外键参照表限定名：单库保持裸名；跨库且 ref 未限定 → 补当前库前缀。"""
        if "." in ref or not self.db_name:
            return ref
        return f"{self.db_name}.{ref}"

    def to_ddl(self) -> str:
        """生成简化的 CREATE TABLE / CREATE VIEW 语句供 LLM 理解。"""
        kind = "CREATE VIEW" if self.is_view else "CREATE TABLE"
        lines = [f"{kind} {self.qualified_name} ("]
        for col in self.columns:
            line = f"  {col['name']} {col['type']}"
            if col.get("primary_key"):
                line += " PRIMARY KEY"
            if not col.get("nullable", True):
                line += " NOT NULL"
            lines.append(line + ",")
        for fk in self.foreign_keys:
            lines.append(
                f"  FOREIGN KEY ({fk['column']}) REFERENCES {self._qualified_ref(fk['referred_table'])}({fk['referred_column']}),"
            )
        lines.append(");")
        return "\n".join(lines)

    def to_prompt_text(self, sample_rows: list[list] | None = None) -> str:
        """紧凑文本表示，适合放入 prompt。含列注释 + 可选样例数据 + 低基数列值推断。

        让 LLM「先懂表再写 SQL」：每列带中文注释（如 total_in_flow → 入账总流水），
        模型可直接把「流入/地区」映射到真实列，而不是凭空编造列名。
        """
        lines = [f"[{self.qualified_name}]"]
        for c in self.columns:
            line = f"  {c['name']} {_display_type(c['type'])}" + (" PK" if c.get("primary_key") else "")
            if c.get("comment"):
                line += f"  — {c['comment']}"
            lines.append(line)
        text = "\n".join(lines)
        if self.foreign_keys:
            fks = "; ".join(
                f"{fk['column']} -> {self._qualified_ref(fk['referred_table'])}({fk['referred_column']})"
                for fk in self.foreign_keys
            )
            text += f"\n  FK: {fks}"
        if sample_rows:
            col_names = [c['name'] for c in self.columns]
            sample_lines = []
            for row in sample_rows[:3]:
                vals = ", ".join(f"{col_names[i]}={repr(row[i])}" if i < len(row) else f"{col_names[i]}=NULL" for i in range(len(col_names)))
                sample_lines.append(f"  ({vals})")
            text += "\n-- 样例:\n" + "\n".join(sample_lines)
            # 低基数列标注：从样例推断可用值，帮助 LLM 写准确的 WHERE 条件
            low_card_hints = _infer_low_cardinality_values(self.columns, sample_rows)
            if low_card_hints:
                text += "\n-- 可用值:\n" + "\n".join(low_card_hints)
        return text


def _infer_low_cardinality_values(
    columns: list[dict[str, Any]], sample_rows: list[list],
) -> list[str]:
    """从采样数据推断低基数列的可用值，帮助 LLM 写准确的 WHERE 条件。"""
    hints: list[str] = []
    for ci, col in enumerate(columns):
        col_name = col["name"]
        col_type = col.get("type", "").upper()
        # 只关注字符串/枚举类列
        if not any(t in col_type for t in ("VARCHAR", "CHAR", "TEXT", "ENUM")):
            continue
        col_values = [str(row[ci]) for row in sample_rows if ci < len(row) and row[ci] is not None]
        if not col_values:
            continue
        unique = list(set(col_values))
        # 必须是「出现重复值」才算枚举列——否则唯一列（如 account_no）每行都不重复，
        # 2 行样例会有 2 个不同值，被误当枚举塞进「可用值」噪音。
        if len(unique) < len(col_values) and len(unique) <= 2:
            hints.append(f"  {col_name}: {', '.join(repr(v) for v in unique)}")
    return hints


class DatabaseConnector:
    """封装数据库连接与 schema 内省。"""

    def __init__(self, database_url: str | None = None):
        self.database_url = database_url or settings.database_url
        self._engine: Engine | None = None
        self._schema_cache: list[TableInfo] | None = None
        # 单库内省缓存的时间戳 + TTL（见 `get_all_tables_info` 的 🔴 注释）
        self._schema_cache_at: float = 0.0
        # 墙钟时间（人看得懂的「最后内省」）：`_schema_cache_at` 是 monotonic，只能算 TTL，⛔ 不能展示。
        self._schema_cache_wall_at: str = ""
        self._schema_cache_ttl: float = 30.0
        # O-6：「内省失败」的表清单，与 `_schema_cache` **同寿命**（成功内省时写入、
        # `invalidate_schema_cache()` 清空）。内省失败 = 这些表的列**未知**，
        # ⛔ 不是「不存在」——交给校验器放宽，见 `schema_failures()`。
        self._schema_failed: list[str] = []
        self._sample_cache: dict[str, tuple[float, list[list]]] = {}  # {table: (timestamp, rows)}
        # 跨库内省缓存：{sorted(db_names): (timestamp, tables)}，TTL 覆盖一次查询/一次 schema 加载内的多次调用，
        # 避免每次 get_schema/pipeline 都真连库内省并重复打日志
        self._multi_db_cache: dict[tuple[str, ...], tuple[float, list[TableInfo]]] = {}
        self._multi_db_cache_ttl: float = 30.0
        # 跨库失败表清单，按同一缓存 key 存（值形如 `db.tbl`；整个库列不出来记 `db.*`）。
        self._multi_db_failed: dict[tuple[str, ...], list[str]] = {}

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
                    pool_size=5,
                    max_overflow=10,
                    pool_recycle=1800,  # 30 分钟回收旧连接，防止 DB 端超时断开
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
            # 允许跨线程使用同一连接（FastAPI 线程池执行 SQL，连接可能在多个线程间复用）
            args["check_same_thread"] = False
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
        if "clickhouse" in url_lower:
            return "clickhouse"
        return "unknown"

    # ---- Schema 提取 ----

    def get_table_names(self) -> list[str]:
        """**只列表**（不含视图）。

        ⚠️ 刻意不把视图混进来：这里被大量"表存在吗 / 要不要建 / 要不要删"的写入侧判断
           使用（落库建表、恢复快照、删源 DROP 表…），把只读视图算成表会让那些判断出错。
           需要"可查询对象全集（表+视图）"请用 `get_all_tables_info()`。
        """
        inspector = inspect(self.engine)
        return inspector.get_table_names()

    def get_view_names(self) -> list[str]:
        """视图名（读失败按"无视图"降级 —— 不能因为权限不足拖垮整个 schema 面）。"""
        try:
            return list(inspect(self.engine).get_view_names())
        except Exception as e:  # noqa: BLE001
            logger.warning(f"⚠️ 视图清单读取失败，按无视图处理: {e}")
            return []

    def get_table_info(self, table_name: str, *, is_view: bool = False) -> TableInfo:
        """提取单表/单视图完整元信息。"""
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

            # 表级注释（MySQL DDL 的 COMMENT='...'）；SQLite 等方言不支持，静默降级为空
            table_comment = ""
            try:
                _tc = inspector.get_table_comment(table_name)
                if _tc and _tc.get("text"):
                    table_comment = _tc["text"]
            except Exception:
                table_comment = ""

            logger.debug(f"📋 表结构提取: {table_name}, {len(columns)} 列, {len(foreign_keys)} 外键")
            return TableInfo(name=table_name, columns=columns, foreign_keys=foreign_keys,
                             comment=table_comment, is_view=is_view)
        except Exception as e:
            logger.warning(f"⚠️ 表结构提取失败: {table_name}, error={e}")
            raise

    def get_all_tables_info(self, use_cache: bool = True) -> list[TableInfo]:
        """获取所有表信息（缓存 `_schema_cache_ttl` 秒，避免 N+1 内省查询）。

        🔴 缓存**必须有 TTL**：爬虫落库会**新建表**（`crawl_<源ID后6位>`，旧名含类型与日期），
           而全仓**没有任何地方调 `invalidate_schema_cache()`**。无 TTL ⇒ 建表之前已经
           内省过的连接**永远**看不到新表：NL2SQL 左侧表列表里没有它，schema 向量索引
           也永远不重建（它比对的是同一份陈旧清单）⇒ 「落库后 NL2SQL 可查」整条承诺静默失效。
           实测现场：服务进程返回 11 张表、缺 3 张当天新建的 `crawl_list_page_*`。
        """
        if use_cache and self._schema_cache is not None \
                and time.monotonic() - self._schema_cache_at < self._schema_cache_ttl:
            return self._schema_cache
        t0 = time.perf_counter()
        table_names = self.get_table_names()
        # 视图也算「可查询对象」：采集+提取的「总表」就是视图，NL2SQL 必须能看见它。
        # ⚠️ 只在这里并进来；`get_table_names()` 保持纯表（写入侧判断依赖它）。
        view_names = [v for v in self.get_view_names() if v not in set(table_names)]
        names = [*table_names, *view_names]
        _views = set(view_names)
        tables: list[TableInfo] = []
        failed: list[str] = []
        for t in names:
            try:
                tables.append(self.get_table_info(t, is_view=t in _views))
            except Exception as e:
                logger.warning(f"⚠️ 表/视图 {t} 内省失败，跳过: {e}")
                failed.append(t)
        if failed:
            logger.warning(f"⚠️ Schema 内省部分失败: {len(tables)}/{len(names)} 成功, "
                           f"失败={failed}")
        self._schema_cache = tables
        self._schema_failed = list(failed)
        self._schema_cache_at = time.monotonic()
        self._schema_cache_wall_at = time.strftime("%Y-%m-%d %H:%M:%S")
        logger.info(f"📋 Schema 内省完成: {len(tables)} 张表, 耗时 {time.perf_counter()-t0:.2f}s")
        return self._schema_cache

    def get_multi_db_tables_info(self, db_names: list[str]) -> list[TableInfo]:
        """跨库内省：在服务器级连接上按 schema 列出多库全部表。

        用于实例级 MySQL 数据源的多库选择（跨库 NL2SQL）。每个 TableInfo 带
        db_name，qualified_name 为 `db.table`。不存在的库/失败的表跳过。
        """
        import time
        now = time.perf_counter()
        key = tuple(sorted(n for n in db_names if n and str(n).strip()))
        hit = self._multi_db_cache.get(key)
        if hit and now - hit[0] < self._multi_db_cache_ttl:
            return hit[1]

        t0 = now
        inspector = inspect(self.engine)
        tables: list[TableInfo] = []
        failed: list[str] = []
        for db in db_names:
            if not db or not str(db).strip():
                continue
            try:
                names = inspector.get_table_names(schema=db)
            except Exception as e:
                # 🔴 整个库列不出来 ⇒ 该库下的表全部「未知」（记 `db.*`），
                # 不能当成「这个库没有表」——那会让模型引用的真表被判幻觉。
                logger.warning(f"⚠️ 列出库 {db} 的表失败，跳过: {e}")
                failed.append(f"{db}.*")
                continue
            # 视图也要进 schema 面：爬虫/提取联动生成的「总表」就是视图，
            # 漏了它 ⇒ NL2SQL 看得见两张分表、看不见那张可问答的总表。
            try:
                view_names = [v for v in inspector.get_view_names(schema=db) if v not in names]
            except Exception as e:  # noqa: BLE001 权限不足等：按"无视图"降级
                logger.warning(f"⚠️ 列出库 {db} 的视图失败，按无视图处理: {e}")
                view_names = []
            _views = set(view_names)
            for t in [*names, *view_names]:
                try:
                    columns = []
                    for col in inspector.get_columns(t, schema=db):
                        columns.append({
                            "name": col["name"],
                            "type": str(col["type"]),
                            "nullable": col.get("nullable", True),
                            "primary_key": bool(col.get("primary_key", {})),
                            "comment": col.get("comment"),
                        })
                    foreign_keys = []
                    for fk in inspector.get_foreign_keys(t, schema=db):
                        for local_col, ref_col in zip(fk["constrained_columns"], fk["referred_columns"]):
                            foreign_keys.append({
                                "column": local_col,
                                "referred_table": fk["referred_table"],
                                "referred_column": ref_col,
                            })
                    table_comment = ""
                    try:
                        _tc = inspector.get_table_comment(t, schema=db)
                        if _tc and _tc.get("text"):
                            table_comment = _tc["text"]
                    except Exception:
                        table_comment = ""
                    tables.append(TableInfo(name=t, columns=columns, foreign_keys=foreign_keys,
                                            comment=table_comment, db_name=db,
                                            is_view=t in _views))
                except Exception as e:
                    logger.warning(f"⚠️ 表 {db}.{t} 内省失败，跳过: {e}")
                    failed.append(f"{db}.{t}")
        self._multi_db_cache[key] = (time.perf_counter(), tables)
        self._multi_db_failed[key] = list(failed)
        logger.info(f"📋 跨库 Schema 内省完成: {len(tables)} 张表 / {len(db_names)} 库, "
                    f"耗时 {time.perf_counter()-t0:.2f}s")
        return tables

    def schema_failures(self, db_names: list[str] | None = None) -> list[str]:
        """最近一次内省**失败的表**（`db.tbl` / 裸表名；整库失败记 `db.*`）。

        🔴 语义是「未知」而不是「不存在」：内省失败只说明这次没读到列，
        不代表表不在库里。NL2SQL 的表名/字段校验必须把这些表从「必须存在」
        的判据域里排除，否则真表会被误判成幻觉、还会被 `repair_tables`
        改名成另一张真表 ⇒ **查错数据**（账本 O-6）。

        与缓存同寿命：内省成功时写入，`invalidate_schema_cache()` 清空。
        列表为空 = 要么全部内省成功，要么还没内省过（调用方以本次内省为准）。
        """
        if db_names:
            key = tuple(sorted(n for n in db_names if n and str(n).strip()))
            return list(self._multi_db_failed.get(key, ()))
        return list(self._schema_failed)

    def _quote_qualified(self, db_name: str, table_name: str) -> str:
        """按方言逐段 quote `db`.`table`（服务器级连接上访问限定表）。"""
        p = self.engine.dialect.identifier_preparer
        return f"{p.quote(db_name)}.{p.quote(table_name)}"

    def invalidate_schema_cache(self) -> None:
        """清除 schema 缓存（表结构变更后调用）。"""
        self._schema_cache = None
        self._schema_cache_at = 0.0
        self._schema_cache_wall_at = ""
        self._schema_failed = []
        self._multi_db_cache.clear()
        self._multi_db_failed.clear()
        logger.info("🔄 Schema 缓存已失效")

    def get_schema_prompt(self, include_samples: bool = False) -> str:
        """生成可直接喂给 LLM 的 schema 描述。

        Args:
            include_samples: 是否包含每张表的样例数据（全表场景慎用，token 消耗大）。
        """
        tables = self.get_all_tables_info()
        lines: list[str] = []
        for t in tables:
            sample = self.get_table_sample(t.name) if include_samples else None
            lines.append(t.to_prompt_text(sample_rows=sample))
        return "\n".join(lines)

    def get_full_ddl(self) -> str:
        """生成完整 DDL 文本。"""
        tables = self.get_all_tables_info()
        return "\n\n".join(t.to_ddl() for t in tables)

    _SAMPLE_TTL = 300  # 采样缓存 5 分钟

    def get_table_sample(self, table_name: str, limit: int = 3) -> list[list] | None:
        """获取表的样例数据（带缓存，5分钟内不重复查询）。"""
        import time as _time
        import re as _re
        now = _time.time()
        cached = self._sample_cache.get(table_name)
        if cached and (now - cached[0]) < self._SAMPLE_TTL:
            return cached[1]

        # 安全校验：表名仅允许标准 SQL 标识符字符，防止注入
        if not _re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', table_name):
            raise ValueError(f"非法表名: {table_name}")

        try:
            with self.engine.connect() as conn:
                # 用 SQLAlchemy quoted_name 让方言自动处理引号包裹
                q = str(_quoted_name(table_name, quote=True))
                result = conn.execute(
                    text(f"SELECT * FROM {q} LIMIT :lim").bindparams(lim=limit)
                )
                rows = [list(row) for row in result.fetchall()]
                self._sample_cache[table_name] = (now, rows)
                logger.debug(f"📋 采样 {table_name}: {len(rows)} rows")
                return rows
        except Exception as e:
            logger.warning(f"⚠️ 采样 {table_name} 失败: {e}")
            self._sample_cache[table_name] = (now, [])  # 缓存失败结果也保留 TTL
            return None

    def get_table_sample_qualified(self, db_name: str, table_name: str, limit: int = 3) -> list[list] | None:
        """跨库模式的表采样：`db`.`table` 限定名，走服务器级连接。"""
        import time as _time
        now = _time.time()
        key = f"{db_name}.{table_name}"
        cached = self._sample_cache.get(key)
        if cached and (now - cached[0]) < self._SAMPLE_TTL:
            return cached[1]
        try:
            q = self._quote_qualified(db_name, table_name)
            with self.engine.connect() as conn:
                result = conn.execute(
                    text(f"SELECT * FROM {q} LIMIT :lim").bindparams(lim=limit)
                )
                rows = [list(row) for row in result.fetchall()]
                self._sample_cache[key] = (now, rows)
                logger.debug(f"📋 采样 {key}: {len(rows)} rows")
                return rows
        except Exception as e:
            logger.warning(f"⚠️ 采样 {key} 失败: {e}")
            self._sample_cache[key] = (now, [])
            return None

    # ---- 连接测试 ----

    def test_connection(self) -> bool:
        import time
        t0 = time.perf_counter()
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            elapsed = time.perf_counter() - t0
            logger.debug(f"✅ 数据库连接测试成功, 耗时 {elapsed:.3f}s")
            return True
        except Exception as e:
            elapsed = time.perf_counter() - t0
            logger.warning(f"❌ 数据库连接测试失败: {e}, 耗时 {elapsed:.3f}s")
            return False

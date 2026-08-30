"""Semantic layer — terms, metrics, relations, folders."""

import logging
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

logger = logging.getLogger(__name__)


class SemanticTerm(Base):
    __tablename__ = "semantic_terms"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    aliases: Mapped[str] = mapped_column(String(512), default="")
    definition: Mapped[str] = mapped_column(Text, default="")
    sql_fragment: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[str] = mapped_column(String(256), default="")
    category: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class SemanticMetric(Base):
    __tablename__ = "semantic_metrics"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    aliases: Mapped[str] = mapped_column(String(512), default="")
    expr: Mapped[str] = mapped_column(Text, default="")
    default_table: Mapped[str] = mapped_column(String(128), default="")
    default_filter: Mapped[str] = mapped_column(String(256), default="")
    format: Mapped[str] = mapped_column(String(32), default="number")
    target: Mapped[str] = mapped_column(String(64), default="")
    category: Mapped[str] = mapped_column(String(64), default="")
    definition: Mapped[str] = mapped_column(Text, default="")     # 指标字典：人工可读定义
    published: Mapped[bool] = mapped_column(Boolean, default=True)  # 指标字典：发布开关（True 才进业务字典）
    visible_roles: Mapped[list | None] = mapped_column(JSON, default=list)  # 指标级 ACL：角色白名单（空=全角色可见）
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class SemanticRelation(Base):
    __tablename__ = "semantic_relations"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    from_col: Mapped[str] = mapped_column(String(256), default="")
    to_col: Mapped[str] = mapped_column(String(256), default="")
    join_type: Mapped[str] = mapped_column(String(16), default="LEFT JOIN")
    description: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class SemanticFolder(Base):
    __tablename__ = "semantic_folders"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), default="")
    folder_type: Mapped[str] = mapped_column(String(16), default="term")  # "term" | "metric"


def ensure_semantic_metric_acl_column(engine) -> list[str]:
    """给已有 semantic_metrics 表补 visible_roles 列（指标级 ACL，幂等，跨 SQLite/MySQL）。

    与 ensure_board_columns 同一模式：create_all 不碰已有表，先自省再 ALTER。
    visible_roles 存角色白名单（JSON 数组），空 = 全角色可见（一旦 published）。
    默认空 = 与指标字典既有行为一致（存量发布指标全员可见，不做多余拦截）。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    added: list[str] = []
    with engine.connect() as conn:
        existing = {c["name"] for c in inspector.get_columns("semantic_metrics")}
        if "visible_roles" not in existing:
            conn.execute(sa_text("ALTER TABLE semantic_metrics ADD COLUMN visible_roles JSON"))
            added.append("semantic_metrics.visible_roles")
        conn.commit()
    if added:
        logger.info(f"📋 semantic_metrics 表补列: {', '.join(added)}")
    return added

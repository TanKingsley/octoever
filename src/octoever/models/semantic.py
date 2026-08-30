"""Semantic layer — terms, metrics, relations, folders."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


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

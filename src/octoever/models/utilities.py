"""
Utility tables — audit log, favorites, shares, boards, approvals, docs, annotations.
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class AuditLogEntry(Base):
    __tablename__ = "audit_log"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    timestamp: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    user: Mapped[str] = mapped_column(String(64), default="")
    action: Mapped[str] = mapped_column(String(32), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    ip: Mapped[str] = mapped_column(String(45), default="")


class Favorite(Base):
    __tablename__ = "favorites"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    question: Mapped[str] = mapped_column(Text, default="")
    sql: Mapped[str] = mapped_column(Text, default="")
    group_name: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    insight: Mapped[str] = mapped_column(Text, default="")
    followup_questions: Mapped[list] = mapped_column(JSON, default=list)
    analysis_type: Mapped[str] = mapped_column(String(64), default="")


class Share(Base):
    __tablename__ = "shares"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, default="")
    sql: Mapped[str] = mapped_column(Text, default="")
    insight: Mapped[str] = mapped_column(Text, default="")
    columns: Mapped[list] = mapped_column(JSON, default=list)
    rows: Mapped[list] = mapped_column(JSON, default=list)
    chart_img: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class Board(Base):
    __tablename__ = "boards"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class BoardCard(Base):
    __tablename__ = "board_cards"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    board_id: Mapped[str] = mapped_column(
        String(8), ForeignKey("boards.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question: Mapped[str] = mapped_column(Text, default="")
    sql: Mapped[str] = mapped_column(Text, default="")
    chart_type: Mapped[str] = mapped_column(String(32), default="")
    x_col: Mapped[str] = mapped_column(String(128), default="")
    y_col: Mapped[str] = mapped_column(String(128), default="")
    y2_col: Mapped[str] = mapped_column(String(128), default="")
    width: Mapped[int] = mapped_column(Integer, default=1)
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class BoardCardResult(Base):
    """卡片 SQL 结果缓存（看板重开不重查）。

    card_id 为主键（uuid hex[:8]，跨租户碰撞概率极低），
    但为保持与所有 meta 表一致的租户过滤模式，仍保留 tenant_id 索引列。
    卡片删除时由 DB 级 ON DELETE CASCADE 级联清理。
    """
    __tablename__ = "board_card_results"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    card_id: Mapped[str] = mapped_column(
        String(8), ForeignKey("board_cards.id", ondelete="CASCADE"), primary_key=True
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    columns: Mapped[list] = mapped_column(JSON, default=list)
    rows: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class ApprovalEntry(Base):
    __tablename__ = "approvals"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, default="")
    sql: Mapped[str] = mapped_column(Text, default="")
    submitter: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending")
    reviewer: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    error: Mapped[str] = mapped_column(Text, default="")


class DocEntry(Base):
    __tablename__ = "docs"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    kb_id: Mapped[str | None] = mapped_column(String(12), nullable=True, index=True)  # 归属知识库（迁移回填）
    override: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 单文档覆盖解析参数 {strategy?, chunk_size?, chunk_overlap?, delimiter?}
    filename: Mapped[str] = mapped_column(String(256), default="")
    file_type: Mapped[str] = mapped_column(String(16), default="")
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    stages: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    text_chars: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 解析出的文本字符数（0.13 新增）


class DocConfig(Base):
    __tablename__ = "doc_config"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    strategy: Mapped[str] = mapped_column(String(32), default="")
    search_method: Mapped[str] = mapped_column(String(32), default="")
    chunk_size: Mapped[int] = mapped_column(Integer, default=0)
    chunk_overlap: Mapped[int] = mapped_column(Integer, default=0)
    top_k: Mapped[int] = mapped_column(Integer, default=0)
    delimiter: Mapped[str] = mapped_column(String(16), default="")


class Annotation(Base):
    __tablename__ = "annotations"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, default="")
    original_sql: Mapped[str] = mapped_column(Text, default="")
    corrected_sql: Mapped[str] = mapped_column(Text, default="")
    rating: Mapped[str] = mapped_column(String(16), default="")
    comment: Mapped[str] = mapped_column(Text, default="")
    reviewer: Mapped[str] = mapped_column(String(64), default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)

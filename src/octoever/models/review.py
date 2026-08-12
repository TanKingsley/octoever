"""Review rules, auditors, records, audit logs."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class ReviewRule(Base):
    __tablename__ = "review_rules"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    config_ids: Mapped[list] = mapped_column(JSON, default=list)
    audit_mode: Mapped[str] = mapped_column(String(16), default="single")
    trigger_mode: Mapped[str] = mapped_column(String(16), default="any")
    conditions: Mapped[list] = mapped_column(JSON, default=list)
    primary_auditor: Mapped[str] = mapped_column(String(64), default="")
    backup_auditors: Mapped[list] = mapped_column(JSON, default=list)
    audit_timeout: Mapped[int] = mapped_column(Integer, default=24)
    timeout_action: Mapped[str] = mapped_column(String(16), default="auto_pass")
    joint_timeout: Mapped[int] = mapped_column(Integer, default=48)
    batch_limit: Mapped[int] = mapped_column(Integer, default=50)
    allow_transfer: Mapped[bool] = mapped_column(Boolean, default=True)
    transfer_targets: Mapped[list] = mapped_column(JSON, default=list)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class ReviewAuditor(Base):
    __tablename__ = "review_auditors"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    username: Mapped[str] = mapped_column(String(64), default="")
    config_types: Mapped[list] = mapped_column(JSON, default=list)
    daily_limit: Mapped[int] = mapped_column(Integer, default=200)
    priority: Mapped[str] = mapped_column(String(8), default="high")
    status: Mapped[str] = mapped_column(String(16), default="online")
    current_pending: Mapped[int] = mapped_column(Integer, default=0)
    today_reviewed: Mapped[int] = mapped_column(Integer, default=0)
    avg_duration_sec: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class ReviewRecord(Base):
    __tablename__ = "review_records"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(String(12), default="", index=True)
    result_id: Mapped[str] = mapped_column(String(12), default="")
    rule_id: Mapped[str] = mapped_column(String(12), default="")
    auditor_username: Mapped[str] = mapped_column(String(64), default="")
    original_auditor: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending")
    action: Mapped[str] = mapped_column(String(24), default="")
    reject_reason: Mapped[str] = mapped_column(Text, default="")
    corrections: Mapped[dict] = mapped_column(JSON, default=dict)
    need_recheck: Mapped[bool] = mapped_column(Boolean, default=True)
    locked_by: Mapped[str] = mapped_column(String(64), default="")
    locked_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    recheck_status: Mapped[str] = mapped_column(String(16), default="")
    audit_duration_sec: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class ReviewLog(Base):
    __tablename__ = "review_logs"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    username: Mapped[str] = mapped_column(String(64), default="")
    action: Mapped[str] = mapped_column(String(32), default="")
    target: Mapped[str] = mapped_column(String(256), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)

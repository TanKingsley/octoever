"""Extraction configs, models, tasks, results."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class ExtractionConfig(Base):
    __tablename__ = "extraction_configs"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    mode: Mapped[str] = mapped_column(String(32), default="public")
    fields: Mapped[list] = mapped_column(JSON, default=list)
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    user_prompt: Mapped[str] = mapped_column(Text, default="")
    output_example: Mapped[str] = mapped_column(Text, default="")
    rule_type: Mapped[str] = mapped_column(String(16), default="direct")
    rule_mappings: Mapped[list] = mapped_column(JSON, default=list)
    block_on_required: Mapped[bool] = mapped_column(Boolean, default=False)
    usage_count: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_called_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class ExtractionModel(Base):
    __tablename__ = "extraction_models"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    mode: Mapped[str] = mapped_column(String(32), default="public")
    base_url: Mapped[str] = mapped_column(String(512), default="")
    api_key: Mapped[str] = mapped_column(String(256), default="")
    model_name: Mapped[str] = mapped_column(String(128), default="")
    temperature: Mapped[float] = mapped_column(Float, default=0.1)
    max_tokens: Mapped[int] = mapped_column(Integer, default=4096)
    agent_id: Mapped[str] = mapped_column(String(128), default="")
    task_id: Mapped[str] = mapped_column(String(128), default="")
    chat_id: Mapped[str] = mapped_column(String(128), default="")
    access_key: Mapped[str] = mapped_column(String(256), default="")
    secret_key: Mapped[str] = mapped_column(String(256), default="")
    sign_method: Mapped[str] = mapped_column(String(32), default="HMAC-SHA256")
    callback_url: Mapped[str] = mapped_column(String(512), default="")
    app_id: Mapped[str] = mapped_column(String(128), default="")
    authorization: Mapped[str] = mapped_column(String(512), default="")
    dify_inputs: Mapped[str] = mapped_column(Text, default="")
    timeout: Mapped[int] = mapped_column(Integer, default=60)
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean, default=None, nullable=True)
    last_test_msg: Mapped[str] = mapped_column(String(512), default="")
    today_call_count: Mapped[int] = mapped_column(Integer, default=0)
    call_count_date: Mapped[str] = mapped_column(String(10), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class ExtractionTask(Base):
    __tablename__ = "extraction_tasks"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(256), default="")
    config_id: Mapped[str] = mapped_column(String(12), default="")
    model_id: Mapped[str] = mapped_column(String(12), default="")
    source: Mapped[dict] = mapped_column(JSON, default=dict)
    exec_settings: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    total_count: Mapped[int] = mapped_column(Integer, default=0)
    success_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    pending_count: Mapped[int] = mapped_column(Integer, default=0)
    progress_pct: Mapped[float] = mapped_column(Float, default=0.0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    total_duration_ms: Mapped[float] = mapped_column(Float, default=0.0)
    avg_duration_ms: Mapped[float] = mapped_column(Float, default=0.0)
    model_avg_ms: Mapped[float] = mapped_column(Float, default=0.0)
    error: Mapped[str] = mapped_column(Text, default="")
    logs: Mapped[list] = mapped_column(JSON, default=list)
    failure_items: Mapped[list] = mapped_column(JSON, default=list)
    cursor: Mapped[dict] = mapped_column(JSON, default=dict)
    schedule_history: Mapped[list] = mapped_column(JSON, default=list)
    actual_concurrency: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    created_by: Mapped[str] = mapped_column(String(64), default="")


class ExtractionResult(Base):
    __tablename__ = "extraction_results"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    task_type: Mapped[str] = mapped_column(String(16), default="extraction")  # "extraction" | "chain"
    index: Mapped[int] = mapped_column(Integer, default=0)
    source_ref: Mapped[str] = mapped_column(String(512), default="")
    source_content: Mapped[str] = mapped_column(Text, default="")
    extracted: Mapped[dict] = mapped_column(JSON, default=dict)
    confidence: Mapped[dict] = mapped_column(JSON, default=dict)
    raw_response: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(24), default="success")
    error: Mapped[str] = mapped_column(Text, default="")
    review_reason: Mapped[str] = mapped_column(Text, default="")  # PIPL 敏感字段命中标记（pending_review 的补充说明）
    duration_ms: Mapped[float] = mapped_column(Float, default=0.0)
    model_name: Mapped[str] = mapped_column(String(128), default="")
    token_usage: Mapped[int] = mapped_column(Integer, default=0)
    saved_to_db: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)

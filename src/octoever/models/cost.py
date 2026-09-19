"""Cost models and cost records."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class CostModel(Base):
    __tablename__ = "cost_models"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), default="")
    identifier: Mapped[str] = mapped_column(String(64), unique=True, default="")
    provider: Mapped[str] = mapped_column(String(16), default="")
    pricing_mode: Mapped[str] = mapped_column(String(16), default="token")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    currency: Mapped[str] = mapped_column(String(8), default="CNY")
    input_price: Mapped[float] = mapped_column(Float, default=0.0)
    output_price: Mapped[float] = mapped_column(Float, default=0.0)
    image_price: Mapped[float] = mapped_column(Float, default=0.0)
    request_price: Mapped[float] = mapped_column(Float, default=0.0)
    duration_price: Mapped[float] = mapped_column(Float, default=0.0)
    periodic_cost: Mapped[float] = mapped_column(Float, default=0.0)
    price_unit: Mapped[str] = mapped_column(String(8), default="1M")
    context_limit: Mapped[int] = mapped_column(Integer, default=4096)
    max_output_tokens: Mapped[int] = mapped_column(Integer, default=8192)
    timeout: Mapped[int] = mapped_column(Integer, default=60)
    max_retries: Mapped[int] = mapped_column(Integer, default=3)
    remark: Mapped[str] = mapped_column(String(512), default="")
    budget_period: Mapped[str] = mapped_column(String(16), default="monthly")
    budget_limit: Mapped[float] = mapped_column(Float, default=0.0)
    warn_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    warn_type: Mapped[str] = mapped_column(String(16), default="percent")
    warn_value: Mapped[float] = mapped_column(Float, default=80.0)
    warn_channels: Mapped[list] = mapped_column(JSON, default=list)
    warn_template: Mapped[str] = mapped_column(Text, default="")
    limit_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    limit_type: Mapped[str] = mapped_column(String(16), default="percent")
    limit_value: Mapped[float] = mapped_column(Float, default=100.0)
    limit_action: Mapped[str] = mapped_column(String(16), default="alert")
    limit_channels: Mapped[list] = mapped_column(JSON, default=list)
    limit_template: Mapped[str] = mapped_column(Text, default="")
    # 受众闸门（预警与限额共用）：'tenant' = 只发租户级实例；'user' = 租户级基线 + 订阅者个人实例。
    # 默认 'user' —— 零订阅时与 'tenant' 等价（见 docs/notification-channels-plan.md §3.2）。
    audience: Mapped[str] = mapped_column(String(16), default="user")
    throttle_rps: Mapped[float] = mapped_column(Float, default=1.0)
    blocked_reason: Mapped[str] = mapped_column(String(64), default="")
    blocked_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    # deprecated fields kept for backward compat during migration
    monthly_budget: Mapped[float] = mapped_column(Float, default=0.0)
    alert_threshold_80: Mapped[bool] = mapped_column(Boolean, default=True)
    alert_threshold_100: Mapped[bool] = mapped_column(Boolean, default=True)
    overrun_action: Mapped[str] = mapped_column(String(16), default="alert")
    # runtime fields
    month_cost: Mapped[float] = mapped_column(Float, default=0.0)
    budget_usage_pct: Mapped[float] = mapped_column(Float, default=0.0)
    total_calls: Mapped[int] = mapped_column(Integer, default=0)
    today_calls: Mapped[int] = mapped_column(Integer, default=0)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class CostRecord(Base):
    __tablename__ = "cost_records"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    record_type: Mapped[str] = mapped_column(String(16), default="extraction")  # "extraction" | "nl2sql"
    model_id: Mapped[str] = mapped_column(String(64), default="")
    model_name: Mapped[str] = mapped_column(String(128), default="")
    task_id: Mapped[str] = mapped_column(String(64), default="")
    task_name: Mapped[str] = mapped_column(String(256), default="")
    username: Mapped[str] = mapped_column(String(64), default="")
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    image_count: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[float] = mapped_column(Float, default=0.0)
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    currency: Mapped[str] = mapped_column(String(8), default="CNY")
    status: Mapped[str] = mapped_column(String(16), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)

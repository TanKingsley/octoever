"""布控规则与命中（批 3）。

🔴 **站内研判提醒**，不是对外布控/卡口指令：只写元库，⛔ 下发警综/卡口，
也不自动改变人员状态。所有命中必须人工签收/处置。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean, DateTime, Index, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class ControlRule(Base):
    __tablename__ = "control_rules"
    __table_args__ = (
        Index("ix_control_rule_scope", "tenant_id", "datasource_id", "enabled"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    rule_type: Mapped[str] = mapped_column(String(32), nullable=False)
    config_json: Mapped[str] = mapped_column(Text, default="{}")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    cooldown_hours: Mapped[int] = mapped_column(Integer, default=24)
    note: Mapped[str] = mapped_column(String(255), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class ControlRuleRevision(Base):
    """布控规则的追加式变更历史。"""

    __tablename__ = "control_rule_revisions"
    __table_args__ = (
        Index("ix_control_rule_revision", "tenant_id", "datasource_id",
              "rule_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    rule_id: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    before_json: Mapped[str] = mapped_column(Text, default="{}")
    after_json: Mapped[str] = mapped_column(Text, default="{}")
    changed_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class ControlHit(Base):
    __tablename__ = "control_hits"
    __table_args__ = (
        UniqueConstraint("tenant_id", "datasource_id", "rule_id", "person_id",
                         name="uq_control_hit_rule_person"),
        Index("ix_control_hit_status", "tenant_id", "datasource_id", "status"),
        Index("ix_control_hit_person", "tenant_id", "datasource_id", "person_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    rule_id: Mapped[str] = mapped_column(String(32), nullable=False)
    person_id: Mapped[str] = mapped_column(String(32), nullable=False)
    person_name: Mapped[str] = mapped_column(String(128), default="")
    id_card_mask: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(16), default="new")
    risk_level: Mapped[str] = mapped_column(String(16), default="none")
    watch_status: Mapped[str] = mapped_column(String(16), default="none")
    evidence_json: Mapped[str] = mapped_column(Text, default="{}")
    case_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    hit_count: Mapped[int] = mapped_column(Integer, default=1)
    note: Mapped[str] = mapped_column(String(255), default="")
    #: 指派处理人；与 handled_by（实际处置人）分开，便于“先指派、后处理”。
    assigned_to: Mapped[str] = mapped_column(String(64), default="")
    handled_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


def ensure_control_tables(engine) -> list[str]:
    from sqlalchemy import inspect as sa_inspect

    existing = set(sa_inspect(engine).get_table_names())
    created = []
    for model in (ControlRule, ControlRuleRevision, ControlHit):
        if model.__tablename__ in existing:
            continue
        model.__table__.create(engine)
        created.append(model.__tablename__)
    return created


def ensure_control_hit_columns(engine) -> list[str]:
    """给已有 control_hits 补 assigned_to（启动兜底，幂等）。"""
    from sqlalchemy import inspect as sa_inspect, text

    inspector = sa_inspect(engine)
    if "control_hits" not in inspector.get_table_names():
        return []
    existing = {c["name"] for c in inspector.get_columns("control_hits")}
    if "assigned_to" in existing:
        return []
    with engine.begin() as conn:
        conn.execute(text(
            "ALTER TABLE control_hits ADD COLUMN assigned_to "
            "VARCHAR(64) NOT NULL DEFAULT ''"))
    return ["control_hits.assigned_to"]

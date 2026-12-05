"""重点人员主索引（批 1）。

🔴 **派生表，不是客户业务表**：事实仍在客户库 `case_suspect / case_victim`，
这里只存归并后的人员、案件关联、标识与关系。⛔ 回写客户库。
🔴 人员主索引按 `(tenant_id, datasource_id)` 隔离：暂不跨数据源自动合并，
避免两个库的“同名同生日”被误并。跨源合并要单独拍板。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime, Float, Index, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class PersonnelMaster(Base):
    """一人一档的主索引；同一 `id_card_hash` 在一个数据源内只应有一个。"""

    __tablename__ = "person_master"
    __table_args__ = (
        Index("ix_person_master_scope", "tenant_id", "datasource_id"),
        Index("ix_person_master_idcard", "tenant_id", "datasource_id",
              "id_card_hash"),
        Index("ix_person_master_last_case", "tenant_id", "datasource_id",
              "last_case_time"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    display_name: Mapped[str] = mapped_column(String(128), default="")
    aliases_json: Mapped[str] = mapped_column(Text, default="[]")
    id_card_hash: Mapped[str] = mapped_column(String(64), default="")
    id_card_mask: Mapped[str] = mapped_column(String(32), default="")
    birth: Mapped[str] = mapped_column(String(10), default="")
    #: 受害人表自带的年龄（`case_victim.age`）；没有 birth 时年龄分析用它。
    victim_age: Mapped[int] = mapped_column(Integer, default=0)
    gender: Mapped[int] = mapped_column(Integer, default=0)
    native_place: Mapped[str] = mapped_column(String(255), default="")
    current_address: Mapped[str] = mapped_column(String(255), default="")
    occupation: Mapped[str] = mapped_column(String(64), default="")
    industry: Mapped[str] = mapped_column(String(64), default="")
    work_status: Mapped[str] = mapped_column(String(64), default="")
    family_status: Mapped[str] = mapped_column(String(64), default="")
    prior_record: Mapped[int] = mapped_column(Integer, default=2)
    role_flags: Mapped[str] = mapped_column(String(32), default="")
    identity_status: Mapped[str] = mapped_column(String(16), default="unresolved")
    case_count: Mapped[int] = mapped_column(Integer, default=0)
    source_count: Mapped[int] = mapped_column(Integer, default=0)
    first_case_time: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    last_case_time: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    risk_tags_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class PersonnelCaseLink(Base):
    """人员 ↔ 案件来源行。`source_table/source_id` 是幂等键。"""

    __tablename__ = "person_case_links"
    __table_args__ = (
        UniqueConstraint("tenant_id", "datasource_id", "source_table", "source_id",
                         name="uq_person_case_source"),
        Index("ix_person_case_person", "person_id", "case_time"),
        Index("ix_person_case_case", "tenant_id", "datasource_id", "case_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    person_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    case_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_table: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[str] = mapped_column(String(64), nullable=False)
    role: Mapped[str] = mapped_column(String(16), default="")
    match_rule: Mapped[str] = mapped_column(String(32), default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    case_type: Mapped[str] = mapped_column(String(64), default="")
    case_name: Mapped[str] = mapped_column(String(255), default="")
    case_time: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    district: Mapped[str] = mapped_column(String(64), default="")
    amount: Mapped[float] = mapped_column(Float, default=0.0)
    arrest_status: Mapped[int] = mapped_column(Integer, default=-1)
    raw_name: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class PersonnelIdentifier(Base):
    """脱敏标识索引：只存哈希与掩码，⛔ 原值。"""

    __tablename__ = "person_identifiers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "datasource_id", "person_id", "kind",
                         "value_hash", name="uq_person_identifier"),
        Index("ix_person_identifier_person", "person_id", "kind"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    person_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    value_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    value_mask: Mapped[str] = mapped_column(String(64), default="")
    source_table: Mapped[str] = mapped_column(String(32), default="")
    source_id: Mapped[str] = mapped_column(String(64), default="")
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class PersonnelOverride(Base):
    """人工归并/拆分覆盖；重建索引时按稳定 person_id 应用，⛔ 不丢。

    - `merge`：`source_person_id` 的所有来源行归到 `target_person_id`
    - `split`：把 `source_table/source_id` 这一行从 `source_person_id` 拆到
      `target_person_id`（新人员）
    """

    __tablename__ = "person_overrides"
    __table_args__ = (
        UniqueConstraint("tenant_id", "datasource_id", "dedupe_key",
                         name="uq_person_override_dedupe"),
        Index("ix_person_override_scope", "tenant_id", "datasource_id", "kind"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(128), nullable=False)
    source_person_id: Mapped[str] = mapped_column(String(32), nullable=False)
    target_person_id: Mapped[str] = mapped_column(String(32), nullable=False)
    source_table: Mapped[str] = mapped_column(String(32), default="")
    source_id: Mapped[str] = mapped_column(String(64), default="")
    #: merge 时来源人员原有的人工关注态；撤销时恢复。
    source_watch_status: Mapped[str] = mapped_column(String(16), default="")
    source_watch_note: Mapped[str] = mapped_column(String(255), default="")
    #: merge 时来源人员的布控命中快照；撤销时回迁/恢复。
    source_hits_json: Mapped[str] = mapped_column(Text, default="[]")
    note: Mapped[str] = mapped_column(String(255), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class PersonnelCandidateDismissal(Base):
    """人工判定「不是同一人」；候选建议不再重复出现。"""

    __tablename__ = "person_candidate_dismissals"
    __table_args__ = (
        UniqueConstraint("tenant_id", "datasource_id", "person_id",
                         "candidate_person_id",
                         name="uq_person_candidate_dismiss"),
        Index("ix_person_candidate_dismiss_scope", "tenant_id",
              "datasource_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    person_id: Mapped[str] = mapped_column(String(32), nullable=False)
    candidate_person_id: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str] = mapped_column(String(255), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class PersonnelSyncState(Base):
    """人员索引增量检测状态：客户库签名变了才重建。"""

    __tablename__ = "personnel_sync_state"
    __table_args__ = (
        UniqueConstraint("tenant_id", "datasource_id",
                         name="uq_personnel_sync_scope"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    signature: Mapped[str] = mapped_column(String(64), default="")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    last_rebuilt_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    last_error: Mapped[str] = mapped_column(String(255), default="")
    last_counts_json: Mapped[str] = mapped_column(Text, default="{}")


class PersonnelWatch(Base):
    """人工确认/排除重点人员。按稳定 person_id 保存，重建索引不覆盖。

    `status=confirmed` 才是“重点人员”；`excluded` 表示人工核对后不是；
    没有记录 ⇒ 由规则候选决定（candidate）或普通（none）。
    """

    __tablename__ = "person_watches"
    __table_args__ = (
        UniqueConstraint("tenant_id", "datasource_id", "person_id",
                         name="uq_person_watch_scope"),
        Index("ix_person_watch_status", "tenant_id", "datasource_id", "status"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    person_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="confirmed")
    note: Mapped[str] = mapped_column(String(255), default="")
    #: 列管期限；到期后仍保留状态，界面提示续控/撤控。⛔ 别用 cron 自动删。
    valid_until: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class PersonnelWatchLog(Base):
    """人工关注态的追加式变更历史；`person_watches` 只留最新状态。"""

    __tablename__ = "person_watch_logs"
    __table_args__ = (
        Index("ix_person_watch_log_scope", "tenant_id", "datasource_id",
              "person_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    person_id: Mapped[str] = mapped_column(String(32), nullable=False)
    from_status: Mapped[str] = mapped_column(String(16), default="none")
    to_status: Mapped[str] = mapped_column(String(16), default="none")
    note: Mapped[str] = mapped_column(String(255), default="")
    changed_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class PersonnelVictimWatch(Base):
    """受害人保护态（与嫌疑人管控态分开；同一人可同时有两条记录）。"""

    __tablename__ = "person_victim_watches"
    __table_args__ = (
        UniqueConstraint("tenant_id", "datasource_id", "person_id",
                         name="uq_person_victim_watch_scope"),
        Index("ix_person_victim_watch_status", "tenant_id", "datasource_id",
              "status"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    person_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    #: pending=待保护 / contacted=已回访 / educated=已宣防 / excluded=已排除
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    note: Mapped[str] = mapped_column(String(255), default="")
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class PersonnelVictimWatchLog(Base):
    """受害人保护态的追加式变更历史；`person_victim_watches` 只留最新态。"""

    __tablename__ = "person_victim_watch_logs"
    __table_args__ = (
        Index("ix_person_victim_watch_log_scope", "tenant_id", "datasource_id",
              "person_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    person_id: Mapped[str] = mapped_column(String(32), nullable=False)
    from_status: Mapped[str] = mapped_column(String(16), default="none")
    to_status: Mapped[str] = mapped_column(String(16), default="none")
    note: Mapped[str] = mapped_column(String(255), default="")
    changed_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class PersonnelRelation(Base):
    """人员关系（来自 `case_suspect_relation`，两端都解析到人员后才落）。"""

    __tablename__ = "person_relations"
    __table_args__ = (
        Index("ix_person_relation_from", "tenant_id", "datasource_id",
              "from_person_id"),
        Index("ix_person_relation_to", "tenant_id", "datasource_id",
              "to_person_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    from_person_id: Mapped[str] = mapped_column(String(32), nullable=False)
    to_person_id: Mapped[str] = mapped_column(String(32), nullable=False)
    relation_type: Mapped[str] = mapped_column(String(32), default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    case_id: Mapped[str] = mapped_column(String(64), default="")
    source: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


def ensure_personnel_override_columns(engine) -> list[str]:
    """给已有 person_overrides 补来源关注态列（启动兜底，幂等）。"""
    from sqlalchemy import inspect as sa_inspect, text

    inspector = sa_inspect(engine)
    if "person_overrides" not in inspector.get_table_names():
        return []
    existing = {c["name"] for c in inspector.get_columns("person_overrides")}
    added = []
    for name, length in (("source_watch_status", 16),
                         ("source_watch_note", 255)):
        if name in existing:
            continue
        with engine.begin() as conn:
            conn.execute(text(
                f"ALTER TABLE person_overrides ADD COLUMN {name} "
                f"VARCHAR({length}) NOT NULL DEFAULT ''"))
        added.append(f"person_overrides.{name}")
    if "source_hits_json" not in existing:
        with engine.begin() as conn:
            conn.execute(text(
                "ALTER TABLE person_overrides ADD COLUMN source_hits_json "
                "TEXT NULL"))
        added.append("person_overrides.source_hits_json")
    return added


def ensure_personnel_watch_columns(engine) -> list[str]:
    """给已有 `person_watches` 补列管期限列（启动兜底，幂等）。"""
    from sqlalchemy import inspect as sa_inspect, text

    inspector = sa_inspect(engine)
    if "person_watches" not in inspector.get_table_names():
        return []
    existing = {c["name"] for c in inspector.get_columns("person_watches")}
    if "valid_until" in existing:
        return []
    with engine.begin() as conn:
        conn.execute(text(
            "ALTER TABLE person_watches ADD COLUMN valid_until DATETIME NULL"))
    return ["person_watches.valid_until"]


def ensure_personnel_victim_age_column(engine) -> list[str]:
    """给已有 `person_master` 补受害人年龄列（启动兜底，幂等）。"""
    from sqlalchemy import inspect as sa_inspect, text

    inspector = sa_inspect(engine)
    if "person_master" not in inspector.get_table_names():
        return []
    existing = {c["name"] for c in inspector.get_columns("person_master")}
    if "victim_age" in existing:
        return []
    with engine.begin() as conn:
        conn.execute(text(
            "ALTER TABLE person_master ADD COLUMN victim_age INTEGER "
            "NOT NULL DEFAULT 0"))
    return ["person_master.victim_age"]


def ensure_personnel_tables(engine) -> list[str]:
    """启动兜底建表，返回本次新建的表名；已存在则跳过。"""
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    existing = set(inspector.get_table_names())
    created: list[str] = []
    for model in (PersonnelMaster, PersonnelCaseLink,
                  PersonnelIdentifier, PersonnelRelation, PersonnelWatch,
                  PersonnelOverride, PersonnelSyncState,
                  PersonnelCandidateDismissal, PersonnelWatchLog,
                  PersonnelVictimWatch, PersonnelVictimWatchLog):
        if model.__tablename__ in existing:
            continue
        model.__table__.create(engine)
        created.append(model.__tablename__)
    return created

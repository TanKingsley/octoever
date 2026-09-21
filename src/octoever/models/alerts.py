"""Alert channels, rules, history."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class AlertChannel(Base):
    """通知渠道**实例**。

    主键是 `id`（实例），**不是** `type` —— 原先 `PRIMARY KEY (type)` 意味着全库每种渠道
    只能有一行，第二个租户必然 IntegrityError（见迁移 b1c2d3e4f5a6）。
    渠道的「类型」是平台常量，实例才是可配的东西。
    """

    __tablename__ = "alert_channels"
    __table_args__ = (
        # '' = 租户级（全租户兜底）；非空 = 该用户的个人渠道。**用空串而非 NULL** ——
        # MySQL 唯一索引里 NULL 互不相等，用 NULL 会让这条约束形同虚设。
        UniqueConstraint("tenant_id", "owner_user_id", "type", name="uq_alert_channels_scope"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_user_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(64), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    connected: Mapped[bool] = mapped_column(Boolean, default=False)
    status_msg: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class AlertRule(Base):
    __tablename__ = "alert_rules"
    __table_args__ = (
        # 读侧永远按「tenant + 作用域」取（`list_rules` 的三态过滤），复合索引比单列 tenant_id
        # 更贴合唯一真实的查询形状。**不建唯一约束** —— 不同用户可以各有一条同名规则，
        # id 里已拌进 owner（见 `store.create_rule`）。
        Index("ix_alert_rules_tenant_owner", "tenant_id", "owner_user_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # '' = 通用规则（全租户可见，analyst+ 维护）；非空 = 该用户的**个人规则**
    # （只有本人可见，且只投给他自己的个人渠道 —— 见 `store.resolve_instances` 的 owner 分支）。
    # **用空串而非 NULL**，理由同 AlertChannel：MySQL 唯一索引里 NULL 互不相等。
    # 存量行回填 '' 恰好就是「它们本来就是通用规则」，零语义变更。
    owner_user_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    name: Mapped[str] = mapped_column(String(64), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    trigger_type: Mapped[str] = mapped_column(String(32), default="task_status")
    trigger_config: Mapped[dict] = mapped_column(JSON, default=dict)
    channels: Mapped[list] = mapped_column(JSON, default=list)
    # 受众闸门：'tenant' = 只发租户级实例、**忽略全部订阅**；'user' = 租户级基线 + 订阅者/发起人的个人实例。
    # 默认 'user' —— 零订阅时两者等价，所以它不是静默行为变更（见设计 §3.2）。
    # ⚠️ **对个人规则（owner_user_id 非空）无意义**：收件人恒为规则所有者，两条分支都不走。
    # 保留该列只为不破坏契约与存量数据，编辑器里对个人规则隐藏这个下拉。
    audience: Mapped[str] = mapped_column(String(16), default="user")
    notification_template: Mapped[str] = mapped_column(Text, default="")
    conditions: Mapped[list] = mapped_column(JSON, default=list)
    condition_groups: Mapped[list] = mapped_column(JSON, default=list)
    scope_type: Mapped[str] = mapped_column(String(16), default="all")
    scope_config: Mapped[dict] = mapped_column(JSON, default=dict)
    suppress_interval: Mapped[int] = mapped_column(Integer, default=30)
    max_notifications: Mapped[int] = mapped_column(Integer, default=1)
    escalate_threshold: Mapped[int] = mapped_column(Integer, default=0)
    escalate_to: Mapped[str] = mapped_column(String(64), default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class AlertSubscription(Base):
    """「谁订阅了什么」—— 受众的唯一显式来源。

    受众 = 显式订阅 ∪ 发起人种子（发起人不落表：`task.created_by` 现取现用，
    等价于「建任务时自动插一行」，见设计 §3.1）。

    不建 `target_type='task'`：任务级订阅 ≡ 规则级 + 发起人种子，不值得多一个维度。
    """

    __tablename__ = "alert_subscriptions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "target_type", "target_id",
                         name="uq_alert_sub_user_target"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)   # rule | source | cost_model
    target_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class AlertHistory(Base):
    __tablename__ = "alert_history"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    rule_id: Mapped[str] = mapped_column(String(64), default="")
    rule_name: Mapped[str] = mapped_column(String(128), default="")
    task_id: Mapped[str] = mapped_column(String(64), default="")
    task_name: Mapped[str] = mapped_column(String(256), default="")
    triggered_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    channel: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(16), default="success")
    message: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)

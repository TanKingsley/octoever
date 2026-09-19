"""告警受众：新建 alert_subscriptions + alert_rules.audience，删 recipients

通知渠道分层 P2。全仓此前**没有任何「受众」概念** —— 6 个发送调用点全部只收
`channels: list[str]`（渠道类型），谁配了渠道谁就收，没有「发给谁」这一维。

本迁移落三件事：

1. 新建 `alert_subscriptions`（谁订阅了什么）—— 受众的**唯一显式来源**；
2. `alert_rules` / `cost_models` 各加 `audience`（'tenant' | 'user'，默认 'user'）—— 受众闸门；
3. `alert_rules` 删 `recipients` —— 空壳字段（库里全 `{}`、代码零引用），
   与订阅制并存会出现两个真相源（见设计 §6）。

**三类 DDL 的风险是不对称的**，所以守卫口径也不同：

- **加列 `audience`**：最危险 —— 迁移被跳过而代码先上，`session.query(AlertRule)`
  会带出 `audience` → 1054 缺列 → **整个告警页 / 成本模型页 500**。所以除了这里的自省守卫，
  还有运行期 `ensure_alert_rule_audience_column` / `ensure_cost_model_audience_column`
  （models/base.py 启动时调，两种模式都跑），与 boards / crawl_runs / favorites 等既有补列同模式。
- **建表**：运行期 `create_all` 会补建，迁移被跳过也不缺表。
- **删列 `recipients`**：被跳过**无害**（模型已不再引用该列）。

MySQL / SQLite 均可跑（无 `DROP PRIMARY KEY` 那类方言专有操作）。

Revision ID: c2d3e4f5a6b7
Revises: b1c2d3e4f5a6
Create Date: 2026-09-19 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c2d3e4f5a6b7'
down_revision: Union[str, Sequence[str], None] = 'b1c2d3e4f5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SUB_TABLE = "alert_subscriptions"
_RULE_TABLE = "alert_rules"
_COST_TABLE = "cost_models"
_UQ = "uq_alert_sub_user_target"
_DEFAULT_AUDIENCE = "user"


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    """建订阅表 + 规则加 audience + 删 recipients（三步各自幂等）。"""
    # ── 1. alert_subscriptions ──
    # 运行期 create_all 可能已建过 → 只补缺失。
    if not _has_table(_SUB_TABLE):
        op.create_table(
            _SUB_TABLE,
            sa.Column("id", sa.String(length=16), nullable=False),
            sa.Column("tenant_id", sa.String(length=64), nullable=False),
            sa.Column("user_id", sa.String(length=64), nullable=False),
            sa.Column("target_type", sa.String(length=16), nullable=False),
            sa.Column("target_id", sa.String(length=64), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "user_id", "target_type", "target_id", name=_UQ),
            mysql_engine="InnoDB", mysql_charset="utf8mb4",
        )
        op.create_index("ix_alert_subscriptions_tenant_id", _SUB_TABLE, ["tenant_id"])
        op.create_index("ix_alert_sub_target", _SUB_TABLE, ["tenant_id", "target_type", "target_id"])

    # ── 2. audience（alert_rules + cost_models）──
    # server_default 让存量行直接落到 'user'（零订阅 ⇒ 行为与今天一致，见设计 §3.2）；
    # 加完再摘掉 server_default，使「列默认值」只有模型一处事实源。
    for table in (_RULE_TABLE, _COST_TABLE):
        if not _has_table(table) or "audience" in _columns(table):
            continue
        op.add_column(table, sa.Column(
            "audience", sa.String(length=16), nullable=False,
            server_default=_DEFAULT_AUDIENCE))
        op.alter_column(table, "audience", server_default=None)

    # ── 3. alert_rules.recipients（空壳字段）──
    # 被跳过无害：模型已不引用，留着的列不会报错。
    if _has_table(_RULE_TABLE) and "recipients" in _columns(_RULE_TABLE):
        op.drop_column(_RULE_TABLE, "recipients")


def downgrade() -> None:
    """回退：恢复 recipients 列、删 audience、删订阅表。

    ⚠️ 回退会**丢掉受众数据**（订阅行 + 规则的 audience 取值），且 recipients 只能恢复
    成空 dict —— 它本来就没有内容（全 `{}`），所以这部分无损。
    """
    if _has_table(_RULE_TABLE):
        cols = _columns(_RULE_TABLE)
        if "recipients" not in cols:
            op.add_column(_RULE_TABLE, sa.Column("recipients", sa.JSON(), nullable=True))
    for table in (_RULE_TABLE, _COST_TABLE):
        if _has_table(table) and "audience" in _columns(table):
            op.drop_column(table, "audience")
    if _has_table(_SUB_TABLE):
        op.drop_table(_SUB_TABLE)

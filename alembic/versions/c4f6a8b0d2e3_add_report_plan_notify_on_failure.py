"""report_plans 补「失败时通知创建者」开关（notify_on_failure）—— 批 C②

🔴 默认 **1（开）**，存量计划也一起开：这一列要回答的正是"计划悄悄失败了、
创建者却不知道"——默认关等于把今天这个静默问题原样保留一遍。
它只写**站内铃铛**，不发信、不花钱，噪声上限是每次触发一条。

Revision ID: c4f6a8b0d2e3
Revises: b3e5f7a9c1d2
Create Date: 2026-10-30
"""

from alembic import op
import sqlalchemy as sa

revision = "c4f6a8b0d2e3"
down_revision = "b3e5f7a9c1d2"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    """幂等守卫：create_all 模式的部署里列可能已经在了（`ensure_*` 先跑过）。"""
    from alembic import context

    inspector = sa.inspect(context.get_bind())
    return column in {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    if not _has_column("report_plans", "notify_on_failure"):
        op.add_column("report_plans",
                      sa.Column("notify_on_failure", sa.Boolean(),
                                nullable=False, server_default=sa.text("1")))


def downgrade() -> None:
    if _has_column("report_plans", "notify_on_failure"):
        op.drop_column("report_plans", "notify_on_failure")

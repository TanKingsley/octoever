"""add `user_space_memberships`（按空间角色/部门）

Revision ID: d8e0f2a4b6c9
Revises: c7d9e1f3a5b7

🔴 权威：同一用户可在不同空间担任不同角色。`users.role` 只保留为兼容/回填来源。
🔴 `super_admin` 是平台级，不写成员表。
🔴 表可能已由启动兜底 `ensure_user_space_memberships_table` 建出 ⇒ 先自省，幂等。
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "d8e0f2a4b6c9"
down_revision = "c7d9e1f3a5b7"
branch_labels = None
depends_on = None

_TABLE = "user_space_memberships"


def upgrade() -> None:
    bind = op.get_bind()
    if _TABLE in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        _TABLE,
        sa.Column("username", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), primary_key=True),
        sa.Column("role", sa.String(32), nullable=False, server_default="viewer"),
        sa.Column("department", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Index("ix_usm_tenant", "tenant_id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )


def downgrade() -> None:
    bind = op.get_bind()
    if _TABLE in sa.inspect(bind).get_table_names():
        op.drop_table(_TABLE)

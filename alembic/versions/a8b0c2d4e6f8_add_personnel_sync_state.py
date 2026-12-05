"""add personnel_sync_state

Revision ID: a8b0c2d4e6f8
Revises: f7a9b1c3d5e7
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "a8b0c2d4e6f8"
down_revision = "f7a9b1c3d5e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "personnel_sync_state" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "personnel_sync_state",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("datasource_id", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("signature", sa.String(64), server_default=""),
        sa.Column("last_checked_at", sa.DateTime(), nullable=True),
        sa.Column("last_rebuilt_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.String(255), server_default=""),
        sa.Column("last_counts_json", sa.Text(), nullable=True),
        sa.UniqueConstraint("tenant_id", "datasource_id",
                            name="uq_personnel_sync_scope"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    if "personnel_sync_state" in sa.inspect(bind).get_table_names():
        op.drop_table("personnel_sync_state")

"""add person_victim_watch_logs

Revision ID: c7f9b1d3e5a8
Revises: b4d6f8a0c2e4
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c7f9b1d3e5a8"
down_revision = "b4d6f8a0c2e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "person_victim_watch_logs" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "person_victim_watch_logs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("datasource_id", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("person_id", sa.String(32), nullable=False),
        sa.Column("from_status", sa.String(16), server_default="none"),
        sa.Column("to_status", sa.String(16), server_default="none"),
        sa.Column("note", sa.String(255), server_default=""),
        sa.Column("changed_by", sa.String(64), server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_person_victim_watch_log_scope",
                    "person_victim_watch_logs",
                    ["tenant_id", "datasource_id", "person_id", "created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    if "person_victim_watch_logs" in sa.inspect(bind).get_table_names():
        op.drop_table("person_victim_watch_logs")

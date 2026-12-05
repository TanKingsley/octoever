"""add person_victim_watches

Revision ID: b4d6f8a0c2e4
Revises: a3c5e7f9b1d2
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "b4d6f8a0c2e4"
down_revision = "a3c5e7f9b1d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "person_victim_watches" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "person_victim_watches",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("datasource_id", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("person_id", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False,
                  server_default="pending"),
        sa.Column("note", sa.String(255), server_default=""),
        sa.Column("updated_by", sa.String(64), server_default=""),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("tenant_id", "datasource_id", "person_id",
                            name="uq_person_victim_watch_scope"),
    )
    op.create_index("ix_person_victim_watch_status", "person_victim_watches",
                    ["tenant_id", "datasource_id", "status"])


def downgrade() -> None:
    bind = op.get_bind()
    if "person_victim_watches" in sa.inspect(bind).get_table_names():
        op.drop_table("person_victim_watches")

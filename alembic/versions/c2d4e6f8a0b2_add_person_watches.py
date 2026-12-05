"""add person_watches for manual key-person confirmation

Revision ID: c2d4e6f8a0b2
Revises: b7e2a4c6d8f0
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c2d4e6f8a0b2"
down_revision = "b7e2a4c6d8f0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "person_watches" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "person_watches",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("datasource_id", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("person_id", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False,
                  server_default="confirmed"),
        sa.Column("note", sa.String(255), server_default=""),
        sa.Column("updated_by", sa.String(64), server_default=""),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("tenant_id", "datasource_id", "person_id",
                            name="uq_person_watch_scope"),
    )
    op.create_index("ix_person_watch_status", "person_watches",
                    ["tenant_id", "datasource_id", "status"])


def downgrade() -> None:
    bind = op.get_bind()
    if "person_watches" in sa.inspect(bind).get_table_names():
        op.drop_table("person_watches")

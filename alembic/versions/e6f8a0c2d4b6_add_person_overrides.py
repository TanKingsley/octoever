"""add person_overrides for manual merge/split

Revision ID: e6f8a0c2d4b6
Revises: d5e7a9b1c3f5
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "e6f8a0c2d4b6"
down_revision = "d5e7a9b1c3f5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "person_overrides" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "person_overrides",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("datasource_id", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("dedupe_key", sa.String(128), nullable=False),
        sa.Column("source_person_id", sa.String(32), nullable=False),
        sa.Column("target_person_id", sa.String(32), nullable=False),
        sa.Column("source_table", sa.String(32), server_default=""),
        sa.Column("source_id", sa.String(64), server_default=""),
        sa.Column("note", sa.String(255), server_default=""),
        sa.Column("created_by", sa.String(64), server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("tenant_id", "datasource_id", "dedupe_key",
                            name="uq_person_override_dedupe"),
    )
    op.create_index("ix_person_override_scope", "person_overrides",
                    ["tenant_id", "datasource_id", "kind"])


def downgrade() -> None:
    bind = op.get_bind()
    if "person_overrides" in sa.inspect(bind).get_table_names():
        op.drop_table("person_overrides")

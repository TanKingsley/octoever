"""add person_candidate_dismissals

Revision ID: d1f3a5c7e9b2
Revises: c0d2e4f6a8b1
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "d1f3a5c7e9b2"
down_revision = "c0d2e4f6a8b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "person_candidate_dismissals" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "person_candidate_dismissals",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("datasource_id", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("person_id", sa.String(32), nullable=False),
        sa.Column("candidate_person_id", sa.String(32), nullable=False),
        sa.Column("note", sa.String(255), server_default=""),
        sa.Column("created_by", sa.String(64), server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("tenant_id", "datasource_id", "person_id",
                            "candidate_person_id",
                            name="uq_person_candidate_dismiss"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    if "person_candidate_dismissals" in sa.inspect(bind).get_table_names():
        op.drop_table("person_candidate_dismissals")

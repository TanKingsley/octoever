"""add source hit snapshot to person_overrides

Revision ID: c0d2e4f6a8b1
Revises: b9c1d3e5f7a9
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c0d2e4f6a8b1"
down_revision = "b9c1d3e5f7a9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "person_overrides" not in insp.get_table_names():
        return
    if "source_hits_json" in {c["name"] for c in
                              insp.get_columns("person_overrides")}:
        return
    op.add_column("person_overrides",
                  sa.Column("source_hits_json", sa.Text(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "person_overrides" not in insp.get_table_names():
        return
    if "source_hits_json" in {c["name"] for c in
                              insp.get_columns("person_overrides")}:
        op.drop_column("person_overrides", "source_hits_json")

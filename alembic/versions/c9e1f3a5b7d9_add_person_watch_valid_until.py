"""add person_watches.valid_until

Revision ID: c9e1f3a5b7d9
Revises: c7f9b1d3e5a8
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c9e1f3a5b7d9"
down_revision = "c7f9b1d3e5a8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "person_watches" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("person_watches")}
    if "valid_until" in columns:
        return
    op.add_column("person_watches",
                  sa.Column("valid_until", sa.DateTime(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "person_watches" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("person_watches")}
    if "valid_until" in columns:
        op.drop_column("person_watches", "valid_until")

"""add person_master.victim_age

Revision ID: d4e6f8a0c2b4
Revises: c9e1f3a5b7d9
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "d4e6f8a0c2b4"
down_revision = "c9e1f3a5b7d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "person_master" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("person_master")}
    if "victim_age" in columns:
        return
    op.add_column("person_master",
                  sa.Column("victim_age", sa.Integer(), nullable=False,
                            server_default="0"))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "person_master" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("person_master")}
    if "victim_age" in columns:
        op.drop_column("person_master", "victim_age")

"""add assigned_to to control_hits

Revision ID: f7a9b1c3d5e7
Revises: e6f8a0c2d4b6
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "f7a9b1c3d5e7"
down_revision = "e6f8a0c2d4b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "control_hits" not in insp.get_table_names():
        return
    if "assigned_to" in {c["name"] for c in insp.get_columns("control_hits")}:
        return
    op.add_column("control_hits", sa.Column(
        "assigned_to", sa.String(64), nullable=False, server_default=""))


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "control_hits" not in insp.get_table_names():
        return
    if "assigned_to" in {c["name"] for c in insp.get_columns("control_hits")}:
        op.drop_column("control_hits", "assigned_to")

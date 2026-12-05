"""add source watch snapshot to person_overrides

Revision ID: b9c1d3e5f7a9
Revises: a8b0c2d4e6f8
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "b9c1d3e5f7a9"
down_revision = "a8b0c2d4e6f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "person_overrides" not in insp.get_table_names():
        return
    existing = {c["name"] for c in insp.get_columns("person_overrides")}
    if "source_watch_status" not in existing:
        op.add_column("person_overrides", sa.Column(
            "source_watch_status", sa.String(16), nullable=False,
            server_default=""))
    if "source_watch_note" not in existing:
        op.add_column("person_overrides", sa.Column(
            "source_watch_note", sa.String(255), nullable=False,
            server_default=""))


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "person_overrides" not in insp.get_table_names():
        return
    existing = {c["name"] for c in insp.get_columns("person_overrides")}
    for name in ("source_watch_note", "source_watch_status"):
        if name in existing:
            op.drop_column("person_overrides", name)

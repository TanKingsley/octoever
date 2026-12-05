"""add control_rule_revisions

Revision ID: e2f4a6c8b0d3
Revises: d1f3a5c7e9b2
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "e2f4a6c8b0d3"
down_revision = "d1f3a5c7e9b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "control_rule_revisions" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "control_rule_revisions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("datasource_id", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("rule_id", sa.String(32), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("before_json", sa.Text(), nullable=True),
        sa.Column("after_json", sa.Text(), nullable=True),
        sa.Column("changed_by", sa.String(64), server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_control_rule_revision", "control_rule_revisions",
                    ["tenant_id", "datasource_id", "rule_id", "created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    if "control_rule_revisions" in sa.inspect(bind).get_table_names():
        op.drop_table("control_rule_revisions")

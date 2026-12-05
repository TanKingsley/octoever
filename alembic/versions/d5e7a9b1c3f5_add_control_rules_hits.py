"""add control_rules / control_hits

Revision ID: d5e7a9b1c3f5
Revises: c2d4e6f8a0b2
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "d5e7a9b1c3f5"
down_revision = "c2d4e6f8a0b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "control_rules" not in tables:
        op.create_table(
            "control_rules",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("datasource_id", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("rule_type", sa.String(32), nullable=False),
            sa.Column("config_json", sa.Text(), nullable=True),
            sa.Column("enabled", sa.Boolean(), server_default="1"),
            sa.Column("priority", sa.Integer(), server_default="0"),
            sa.Column("cooldown_hours", sa.Integer(), server_default="24"),
            sa.Column("note", sa.String(255), server_default=""),
            sa.Column("created_by", sa.String(64), server_default=""),
            sa.Column("updated_by", sa.String(64), server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_control_rule_scope", "control_rules",
                        ["tenant_id", "datasource_id", "enabled"])
    if "control_hits" not in tables:
        op.create_table(
            "control_hits",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("datasource_id", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("rule_id", sa.String(32), nullable=False),
            sa.Column("person_id", sa.String(32), nullable=False),
            sa.Column("person_name", sa.String(128), server_default=""),
            sa.Column("id_card_mask", sa.String(32), server_default=""),
            sa.Column("status", sa.String(16), server_default="new"),
            sa.Column("risk_level", sa.String(16), server_default="none"),
            sa.Column("watch_status", sa.String(16), server_default="none"),
            sa.Column("evidence_json", sa.Text(), nullable=True),
            sa.Column("case_ids_json", sa.Text(), nullable=True),
            sa.Column("hit_count", sa.Integer(), server_default="1"),
            sa.Column("note", sa.String(255), server_default=""),
            sa.Column("handled_by", sa.String(64), server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("last_seen_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("tenant_id", "datasource_id", "rule_id",
                                "person_id", name="uq_control_hit_rule_person"),
        )
        op.create_index("ix_control_hit_status", "control_hits",
                        ["tenant_id", "datasource_id", "status"])
        op.create_index("ix_control_hit_person", "control_hits",
                        ["tenant_id", "datasource_id", "person_id"])


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for name in ("control_hits", "control_rules"):
        if name in tables:
            op.drop_table(name)

"""add `case_type_governance` (B0 类型治理)

Revision ID: c7d9e1f3a5b7
Revises: f9b2d4e6a8c1

客户 raw case_type → canonical_label / group_hint 的治理与审计。
🔴 只有 `status=approved` 才参与语义类型组；`pending` 是待审提议。
🔴 唯一键 `(tenant_id, datasource_id, raw_code)`：同一码在不同库可能含义不同。
🔴 表可能已由启动兜底 `ensure_case_type_governance_table` 建出 ⇒ 先自省，幂等。
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c7d9e1f3a5b7"
down_revision = "f9b2d4e6a8c1"
branch_labels = None
depends_on = None

_TABLE = "case_type_governance"


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if _TABLE in insp.get_table_names():
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("datasource_id", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("raw_code", sa.String(64), nullable=False),
        sa.Column("raw_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("canonical_label", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("group_hint", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("status", sa.String(16), nullable=False,
                  server_default="pending"),
        sa.Column("source", sa.String(16), nullable=False, server_default="scan"),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("case_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sample_case_ids", sa.Text(), nullable=False, server_default=""),
        sa.Column("reason", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("updated_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("tenant_id", "datasource_id", "raw_code",
                            name="uq_ct_gov_tenant_ds_code"),
        sa.Index("ix_ct_gov_tenant_id", "tenant_id"),
        sa.Index("ix_ct_gov_list", "tenant_id", "datasource_id", "status"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if _TABLE in insp.get_table_names():
        op.drop_table(_TABLE)

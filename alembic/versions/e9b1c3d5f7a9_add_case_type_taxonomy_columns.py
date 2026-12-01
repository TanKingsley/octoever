"""add taxonomy columns to `case_type_governance`

Revision ID: e9b1c3d5f7a9
Revises: d8e0f2a4b6c9

🆕 2026-12-01：警情类型主数据映射。表可能已由启动兜底建出，列也可能已由
`ensure_case_type_governance_taxonomy_columns()` 补出 ⇒ 两处都先自省，幂等。
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "e9b1c3d5f7a9"
down_revision = "d8e0f2a4b6c9"
branch_labels = None
depends_on = None

_TABLE = "case_type_governance"
_COLS = (
    ("taxonomy_id", sa.String(32), "''"),
    ("taxonomy_path", sa.String(255), "''"),
    ("taxonomy_level", sa.Integer(), "0"),
    ("behavior_key", sa.String(128), "''"),
    ("taxonomy_version", sa.String(32), "''"),
)


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if _TABLE not in insp.get_table_names():
        return
    existing = {c["name"] for c in insp.get_columns(_TABLE)}
    for name, typ, default in _COLS:
        if name in existing:
            continue
        op.add_column(_TABLE, sa.Column(name, typ, nullable=False,
                                        server_default=sa.text(default)))


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if _TABLE not in insp.get_table_names():
        return
    existing = {c["name"] for c in insp.get_columns(_TABLE)}
    for name, _typ, _default in reversed(_COLS):
        if name in existing:
            op.drop_column(_TABLE, name)

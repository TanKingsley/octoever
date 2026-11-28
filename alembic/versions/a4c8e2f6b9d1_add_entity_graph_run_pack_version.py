"""add `pack_version` to `entity_graph_runs`（研判驾驶舱按版本分组）

Revision ID: a4c8e2f6b9d1
Revises: e6a1c3d5f7b9

🔴 只加列、不回填：修复前写入的行版本未知（留空串），⛔ 从 `pack_id` 反推一个
「当前版本」—— 那会把历史运行硬说成跑在新包上。
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "a4c8e2f6b9d1"
down_revision = "e6a1c3d5f7b9"
branch_labels = None
depends_on = None

_TABLE = "entity_graph_runs"
_COL = "pack_version"


def _columns() -> set[str] | None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if _TABLE not in insp.get_table_names():
        return None
    return {c["name"] for c in insp.get_columns(_TABLE)}


def upgrade() -> None:
    cols = _columns()
    if cols is None or _COL in cols:
        return
    op.add_column(_TABLE, sa.Column(_COL, sa.String(length=32),
                                    nullable=False, server_default=""))


def downgrade() -> None:
    cols = _columns()
    if cols is None or _COL not in cols:
        return
    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_column(_COL)

"""add `trigger` / `plan_id` to `entity_graph_runs`（研判自动计划 A9）

Revision ID: b7d9e1c3a5f2
Revises: a4c8e2f6b9d1

🔴 只加列、不回填：修复前的行都是人点的 ⇒ `trigger` 默认 `'manual'` 语义正确，
`plan_id` 留空串（⛔ 不回填一个假计划 id —— 那会让每日上限把历史算进去）。

⚠️ `trigger` 是 MySQL 保留字：`sa.Column("trigger", …)` 在 `op.add_column` 里
由 SQLAlchemy 自动加反引号；⛔ 别手写裸 SQL。
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "b7d9e1c3a5f2"
down_revision = "a4c8e2f6b9d1"
branch_labels = None
depends_on = None

_TABLE = "entity_graph_runs"
_TRIGGER = "trigger"
_PLAN = "plan_id"
_INDEX = "ix_entity_graph_runs_plan_id"


def _columns() -> set[str] | None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if _TABLE not in insp.get_table_names():
        return None
    return {c["name"] for c in insp.get_columns(_TABLE)}


def upgrade() -> None:
    cols = _columns()
    if cols is None:
        return
    if _TRIGGER not in cols:
        op.add_column(_TABLE, sa.Column(_TRIGGER, sa.String(length=16),
                                        nullable=False, server_default="manual"))
    if _PLAN not in cols:
        op.add_column(_TABLE, sa.Column(_PLAN, sa.String(length=32),
                                        nullable=False, server_default=""))
        op.create_index(_INDEX, _TABLE, [_PLAN])


def downgrade() -> None:
    cols = _columns()
    if cols is None:
        return
    if _PLAN in cols:
        try:
            op.drop_index(_INDEX, table_name=_TABLE)
        except Exception:  # noqa: BLE001 —— 索引本就不在 = 目标状态已达成
            pass
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column(_PLAN)
    if _TRIGGER in cols:
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column(_TRIGGER)

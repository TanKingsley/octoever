"""add `similarity_payload` (slim candidate-cluster JSON) to `entity_graph_runs`

Revision ID: d3e5f7a9c1b2
Revises: c1e3f5a7b9d2

为什么要落这一列：串并屏要列出**上次运行的真候选簇**并就地处置，而结果图本来
不落库（`entity_graph_run_store` 的模块注释）。这一列是**唯一例外**，只存瘦身版
（簇 id / 成员案件 id / 依据 / 参数），⛔ 节点/边/行样本。

🔴 只加列、不回填：老行 = `NULL` = 没有候选簇（升级前从没存过）。
🔴 MySQL 用 `LONGTEXT`（`TEXT` 只 64KB，20 个簇可能超 ⇒ **静默截断**成坏 JSON）。
⚠️ 表可能不存在（旧库/半升级）：先自省，缺表就跳过（`ensure_*` 是另一条腿）。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import LONGTEXT

from alembic import op

revision = "d3e5f7a9c1b2"
down_revision = "c1e3f5a7b9d2"
branch_labels = None
depends_on = None

_RUNS = "entity_graph_runs"
_COL = "similarity_payload"


def _columns(bind, table: str) -> set[str] | None:
    insp = sa.inspect(bind)
    if table not in insp.get_table_names():
        return None
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    cols = _columns(bind, _RUNS)
    if cols is not None and _COL not in cols:
        op.add_column(_RUNS, sa.Column(
            _COL, sa.Text().with_variant(LONGTEXT, "mysql"), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    cols = _columns(bind, _RUNS) or set()
    if _COL in cols:
        with op.batch_alter_table(_RUNS) as batch:
            batch.drop_column(_COL)

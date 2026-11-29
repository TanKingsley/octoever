"""add `entity_graph_similarity_snapshots` (全库串并挖掘结果快照)

Revision ID: f9b2d4e6a8c1
Revises: e8a1c3d5f7b9

为什么要单独一张表：挖掘是「没有线索、定期扫全库」的任务，不建图、不调模型；
把它写成 `entity_graph_runs` 行会污染驾驶舱的运行数 / 步数 / 失败率三个分母。
这一张只给串并屏读（`latest_similarity`）。

🔴 `payload` 用 `LONGTEXT`（MySQL `TEXT` 只 64KB，簇多时**静默截断**成坏 JSON）。
🔴 表可能已由启动兜底 `ensure_entity_graph_similarity_snapshots_table` 建出
   （旧库 / 半升级）⇒ 先自省，存在就跳过（幂等）。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import LONGTEXT

from alembic import op

revision = "f9b2d4e6a8c1"
down_revision = "e8a1c3d5f7b9"
branch_labels = None
depends_on = None

_TABLE = "entity_graph_similarity_snapshots"


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if _TABLE in insp.get_table_names():
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("run_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("trigger", sa.String(16), nullable=False, server_default="mine"),
        sa.Column("evaluated", sa.Boolean(), nullable=True),
        sa.Column("degraded", sa.String(32), nullable=False, server_default=""),
        sa.Column("case_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("payload", sa.Text().with_variant(LONGTEXT, "mysql"),
                  nullable=True),
        sa.Index("ix_entity_graph_similarity_snapshots_tenant_id", "tenant_id"),
        sa.Index("ix_entity_graph_similarity_snapshots_created_at", "created_at"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if _TABLE in insp.get_table_names():
        op.drop_table(_TABLE)

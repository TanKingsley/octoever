"""semantic_terms.parent_id —— 术语层级（语义层 ③）

Revision ID: f5d8a2c4e6b9
Revises: e7a1c3d5f9b2
Create Date: 2026-11-13

🔴 **只加列、不回填**：存量行 `NULL` = 顶层，语义正确（与 `pack_id` 同一条纪律）。
⚠️ 服务器是 `create_all` 模式（`models/base.py` 的 ensure 腿），本迁移是本地/CI 的路径；
   两条腿必须同构，否则线上 `Unknown column`、本地绿。
"""

from alembic import op
import sqlalchemy as sa

revision = "f5d8a2c4e6b9"
down_revision = "e7a1c3d5f9b2"
branch_labels = None
depends_on = None

_TABLE = "semantic_terms"
_COL = "parent_id"


def _has_column() -> bool:
    insp = sa.inspect(op.get_bind())
    return _COL in {c["name"] for c in insp.get_columns(_TABLE)}


def upgrade() -> None:
    # create_all 腿可能已经先补过列 ⇒ 必须幂等（否则启动即炸）
    if _has_column():
        return
    op.add_column(_TABLE, sa.Column(_COL, sa.String(8), nullable=True))


def downgrade() -> None:
    if not _has_column():
        return
    op.drop_column(_TABLE, _COL)

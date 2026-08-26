"""boards 表加画廊元数据(description/sort_order)

Revision ID: c1a2b3c4d5e6
Revises: bb0c6ce0abcd
Create Date: 2026-08-25 12:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c1a2b3c4d5e6'
down_revision: Union[str, Sequence[str], None] = 'bb0c6ce0abcd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """看板画廊：描述 + 手动排序。"""
    op.add_column('boards', sa.Column('description', sa.Text(), nullable=True))
    op.add_column('boards', sa.Column('sort_order', sa.Integer(),
                                      nullable=False, server_default='0'))


def downgrade() -> None:
    op.drop_column('boards', 'sort_order')
    op.drop_column('boards', 'description')

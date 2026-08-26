"""boards 表加策展字段(owner/visibility/visible_roles/status)

Revision ID: bb0c6ce0abcd
Revises: a1b2c3d4e5f6
Create Date: 2026-08-25 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'bb0c6ce0abcd'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """看板升级为策展内容：owner / 可见范围 / 发布状态。"""
    op.add_column('boards', sa.Column('owner', sa.String(length=64), nullable=True))
    op.add_column('boards', sa.Column('visibility', sa.String(length=16),
                                      nullable=False, server_default='team'))
    op.add_column('boards', sa.Column('visible_roles', sa.JSON(), nullable=True))
    op.add_column('boards', sa.Column('status', sa.String(length=16),
                                      nullable=False, server_default='published'))


def downgrade() -> None:
    op.drop_column('boards', 'status')
    op.drop_column('boards', 'visible_roles')
    op.drop_column('boards', 'visibility')
    op.drop_column('boards', 'owner')

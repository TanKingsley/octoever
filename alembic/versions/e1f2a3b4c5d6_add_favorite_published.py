"""favorites 加问题库发布开关（published）

Revision ID: e1f2a3b4c5d6
Revises: d6e7f8a9b0c1
Create Date: 2026-08-30 14:00:00.000000

问题库 = 收藏表的「已发布」子集：收藏本就租户共享（无 owner），
editor+ 把 vetted 收藏打发布后，业务(viewer)在 board.html 问题库页
浏览并点击跳工作台执行。默认 published=0 = 策展准入制（存量不自动进库）。
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e1f2a3b4c5d6'
down_revision: Union[str, Sequence[str], None] = 'd6e7f8a9b0c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """默认 0（草稿）：存量收藏不自动进问题库，由 editor+ 显式发布策展。"""
    op.add_column('favorites', sa.Column('published', sa.Boolean(), nullable=False, server_default=sa.text('0')))


def downgrade() -> None:
    op.drop_column('favorites', 'published')

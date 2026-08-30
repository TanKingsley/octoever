"""semantic_metrics 加指标字典字段（definition 定义 + published 发布开关）

Revision ID: d6e7f8a9b0c1
Revises: c5d6e7f8a9b0
Create Date: 2026-08-30 12:00:00.000000

指标字典 = 语义层业务侧策展视图：数据团队在语义弹窗补人工定义 + 打发布，
业务(viewer)在 board.html 字典页只看已发布指标。复用 semantic_metrics 单一数据源。
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd6e7f8a9b0c1'
down_revision: Union[str, Sequence[str], None] = 'c5d6e7f8a9b0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """definition 用 Text 不能 server_default（MySQL error 1101），NULL 由 ORM default='' 兜底；
    published 布尔默认已发布，存量指标直接进字典。"""
    op.add_column('semantic_metrics', sa.Column('definition', sa.Text(), nullable=True))
    op.add_column('semantic_metrics', sa.Column('published', sa.Boolean(), nullable=False, server_default=sa.text('1')))


def downgrade() -> None:
    op.drop_column('semantic_metrics', 'published')
    op.drop_column('semantic_metrics', 'definition')

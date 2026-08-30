"""crawl_runs 加失败自动重试列（P0 生产加固：调度重试 + 终局告警）

Revision ID: a5b6c7d8e9f0
Revises: a4b5c6d7e8f9
Create Date: 2026-08-30 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a5b6c7d8e9f0'
down_revision: Union[str, Sequence[str], None] = 'a4b5c6d7e8f9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """retry_count 链式累计（新重试行继承原行值）；next_retry_at 到期由调度器捞起，NULL=终局失败。"""
    op.add_column('crawl_runs', sa.Column('retry_count', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('crawl_runs', sa.Column('next_retry_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('crawl_runs', 'next_retry_at')
    op.drop_column('crawl_runs', 'retry_count')

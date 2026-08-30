"""crawl_runs 加内容质量护栏列（P1 内容质量：空产出/全重复标注 + 告警）

Revision ID: b6c7d8e9f1a2
Revises: a5b6c7d8e9f0
Create Date: 2026-08-30 17:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b6c7d8e9f1a2'
down_revision: Union[str, Sequence[str], None] = 'a5b6c7d8e9f0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """quality_flags 存 JSON Text：{empty, low_text, dedup_ratio, ratio, fetched, produced}。"""
    op.add_column('crawl_runs', sa.Column('quality_flags', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('crawl_runs', 'quality_flags')

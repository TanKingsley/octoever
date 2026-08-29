"""crawl_runs 加失败 URL 样本列（任务手动终止 / 失败 URL 留存）

Revision ID: a2b3c4d5e6f7
Revises: f1d2e3f4a5b6
Create Date: 2026-08-29 15:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a2b3c4d5e6f7'
down_revision: Union[str, Sequence[str], None] = 'f1d2e3f4a5b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """失败 URL 样本 `[{url, reason}]` 以 JSON 字符串存 Text 列（≤20 条/任务，防大表膨胀）。"""
    op.add_column('crawl_runs', sa.Column('failed_urls', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('crawl_runs', 'failed_urls')

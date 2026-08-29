"""crawl_versions 加源配置快照列（脱敏后 config JSON）

Revision ID: a3b4c5d6e7f8
Revises: a2b3c4d5e6f7
Create Date: 2026-08-29 16:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3b4c5d6e7f8'
down_revision: Union[str, Sequence[str], None] = 'a2b3c4d5e6f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """脱敏后的采集源配置快照（fetch/parse/schedule/output；已剥离 cookies/login 等明文凭据）。"""
    op.add_column('crawl_versions', sa.Column('config', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('crawl_versions', 'config')

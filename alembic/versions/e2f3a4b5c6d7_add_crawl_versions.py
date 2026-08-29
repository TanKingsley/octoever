"""爬虫历史快照表 crawl_versions（P2-① 快照版本 + 时间回溯问答）

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
Create Date: 2026-08-29 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e2f3a4b5c6d7'
down_revision: Union[str, Sequence[str], None] = 'd1e2f3a4b5c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """每次 crawl 落库记录一条不可变快照（本次写入的行）。"""
    op.create_table(
        'crawl_versions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('source_id', sa.String(length=32), nullable=True),
        sa.Column('source_name', sa.String(length=128), nullable=True),
        sa.Column('target_table', sa.String(length=128), nullable=True),
        sa.Column('datasource_id', sa.String(length=64), nullable=True),
        sa.Column('task_id', sa.String(length=32), nullable=True),
        sa.Column('snapshot_at', sa.DateTime(), nullable=True),
        sa.Column('row_count', sa.Integer(), nullable=True),
        sa.Column('data', sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4',
    )
    op.create_index('ix_crawl_versions_tenant_id', 'crawl_versions', ['tenant_id'])
    op.create_index('ix_crawl_versions_source_id', 'crawl_versions', ['source_id'])


def downgrade() -> None:
    op.drop_index('ix_crawl_versions_source_id', table_name='crawl_versions')
    op.drop_index('ix_crawl_versions_tenant_id', table_name='crawl_versions')
    op.drop_table('crawl_versions')

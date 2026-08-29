"""爬虫运行任务表 crawl_runs（任务历史持久化）

Revision ID: f1d2e3f4a5b6
Revises: e2f3a4b5c6d7
Create Date: 2026-08-29 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f1d2e3f4a5b6'
down_revision: Union[str, Sequence[str], None] = 'e2f3a4b5c6d7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """一次「立即抓取」/定时调度 = 一条持久化任务行（任务历史页数据源）。"""
    op.create_table(
        'crawl_runs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('source_id', sa.String(length=32), nullable=True),
        sa.Column('source_name', sa.String(length=128), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=True),
        sa.Column('trigger', sa.String(length=20), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=True),
        sa.Column('finished_at', sa.DateTime(), nullable=True),
        sa.Column('fetched', sa.Integer(), nullable=True),
        sa.Column('produced', sa.Integer(), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('target_table', sa.String(length=128), nullable=True),
        sa.Column('datasource_id', sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4',
    )
    op.create_index('ix_crawl_runs_tenant_id', 'crawl_runs', ['tenant_id'])
    op.create_index('ix_crawl_runs_source_id', 'crawl_runs', ['source_id'])


def downgrade() -> None:
    op.drop_index('ix_crawl_runs_source_id', table_name='crawl_runs')
    op.drop_index('ix_crawl_runs_tenant_id', table_name='crawl_runs')
    op.drop_table('crawl_runs')

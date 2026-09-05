"""add continuous-task columns to crawl_runs + crawl_run_rounds ledger

真·单行持续任务（2026-09-05）：有定时的采集源，调度/重试轮次不再逐轮新建 crawl_runs
任务行，而是 find-or-reuse 一条 `continuous=1` 常驻父行（fetched/produced 单行累加、
rounds 计数、status/时间刷新为最近一轮）。每轮执行明细落 `crawl_run_rounds` 轮次账本
（仅统计不作"任务"暴露）：配额日用量 / 资源大盘日图 / 任务热力图 / 时间窗等 occurrences
消费方读账本 ∪ continuous=0 的 crawl_runs 行；连续父行不入统计，避免其累计值污染
「今日配额 / 按日抓取量」。

Revision ID: f4a5b6c7d8e9
Revises: f3a4b5c6d7e8
Create Date: 2026-09-05 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f4a5b6c7d8e9'
down_revision: Union[str, Sequence[str], None] = 'f3a4b5c6d7e8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """crawl_runs 加 continuous/rounds 列；建 crawl_run_rounds 轮次账本 + 索引。"""
    op.add_column('crawl_runs', sa.Column('continuous', sa.Integer(), nullable=False,
                                          server_default='0'))
    op.add_column('crawl_runs', sa.Column('rounds', sa.Integer(), nullable=False,
                                          server_default='0'))
    op.create_table(
        'crawl_run_rounds',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('tenant_id', sa.String(64), nullable=False),
        sa.Column('run_id', sa.Integer(), nullable=False),
        sa.Column('source_id', sa.String(32), nullable=False),
        sa.Column('source_name', sa.String(128), nullable=False, server_default=''),
        sa.Column('round_no', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('trigger', sa.String(20), nullable=False, server_default='schedule'),
        sa.Column('status', sa.String(20), nullable=False, server_default='running'),
        sa.Column('started_at', sa.DateTime(), nullable=True),
        sa.Column('finished_at', sa.DateTime(), nullable=True),
        sa.Column('fetched', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('produced', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('target_table', sa.String(128), nullable=False, server_default=''),
        sa.Column('datasource_id', sa.String(64), nullable=False, server_default=''),
        sa.Column('failed_urls', sa.Text(), nullable=True),
        sa.Column('quality_flags', sa.Text(), nullable=True),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4',
    )
    op.create_index('ix_crawl_rounds_tenant_started', 'crawl_run_rounds',
                    ['tenant_id', 'started_at', 'id'])
    op.create_index('ix_crawl_rounds_run', 'crawl_run_rounds', ['run_id'])
    op.create_index('ix_crawl_rounds_source_started', 'crawl_run_rounds',
                    ['tenant_id', 'source_id', 'started_at'])


def downgrade() -> None:
    op.drop_index('ix_crawl_rounds_source_started', table_name='crawl_run_rounds')
    op.drop_index('ix_crawl_rounds_run', table_name='crawl_run_rounds')
    op.drop_index('ix_crawl_rounds_tenant_started', table_name='crawl_run_rounds')
    op.drop_table('crawl_run_rounds')
    op.drop_column('crawl_runs', 'rounds')
    op.drop_column('crawl_runs', 'continuous')

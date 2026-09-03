"""add ordering composite indexes to crawl_versions / crawl_runs

MySQL 1038（Out of sort memory）修复：版本列表 `list_versions` 与任务历史列表按
(snapshot_at / started_at, id) 倒序，原本无复合索引 → 走 filesort；而 SELECT 里带了超大
JSON blob（crawl_versions.data 单格最大 ~382KB）时，filesort 临时排序内存溢出即报 1038。

解法两件套（本迁移 = 其一，代码侧再 defer data/config 避免列表 SELECT blob）：
给两张 append-only 表加「排序前缀 = 等值过滤前缀」的复合索引，让 ORDER BY 直接走索引
免 filesort。三条版本索引分别命中三种查询形态：
- (tenant_id, snapshot_at, id)        → list_versions 全局列表倒序
- (tenant_id, source_id, snapshot_at, id) → list_versions 按源过滤倒序
- (tenant_id, target_table, snapshot_at, id) → as-of latest_snapshot_before 最近回溯
crawl_runs 的 (tenant_id, started_at, id) 命中任务历史列表倒序（error/failed_urls 为
Text 列，同样可能在 filesort 中撑爆 sort buffer）。

Revision ID: f3a4b5c6d7e8
Revises: c4d5e6f7a8b9
Create Date: 2026-09-03 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'f3a4b5c6d7e8'
down_revision: Union[str, Sequence[str], None] = 'c4d5e6f7a8b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """加排序用复合索引（纯加索引，不加列不动数据）。"""
    op.create_index(
        'ix_crawl_versions_tenant_snapshot', 'crawl_versions',
        ['tenant_id', 'snapshot_at', 'id'],
    )
    op.create_index(
        'ix_crawl_versions_source_snapshot', 'crawl_versions',
        ['tenant_id', 'source_id', 'snapshot_at', 'id'],
    )
    op.create_index(
        'ix_crawl_versions_table_snapshot', 'crawl_versions',
        ['tenant_id', 'target_table', 'snapshot_at', 'id'],
    )
    op.create_index(
        'ix_crawl_runs_tenant_started', 'crawl_runs',
        ['tenant_id', 'started_at', 'id'],
    )


def downgrade() -> None:
    op.drop_index('ix_crawl_runs_tenant_started', table_name='crawl_runs')
    op.drop_index('ix_crawl_versions_table_snapshot', table_name='crawl_versions')
    op.drop_index('ix_crawl_versions_source_snapshot', table_name='crawl_versions')
    op.drop_index('ix_crawl_versions_tenant_snapshot', table_name='crawl_versions')

"""widen_alert_history_rule_id_to_varchar64

爬虫巡检 rule_id 长度超 VARCHAR(12)：crawl_failure=13 / crawl_anticrawl_pause=22 /
crawl_quota_warn=16 / crawl_disk_warn=15 / crawl_quality=13，仅 drift=5 装得下。
MySQL 严格模式下 DataError 被 background._send_patrol_alert 的 except 吞掉 → 误写去重键，
后续巡检轮次被静默抑制。加宽到 VARCHAR(64) 兼容现有 + 未来长 rule_id。

Revision ID: a7b8c9d0e1f2
Revises: a6b7c8d9e0f1
Create Date: 2026-08-31 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a7b8c9d0e1f2'
down_revision: Union[str, Sequence[str], None] = 'a6b7c8d9e0f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """widen alert_history.rule_id VARCHAR(12) -> VARCHAR(64)（保持原 nullable=False，仅改宽）。"""
    op.alter_column(
        'alert_history', 'rule_id',
        existing_type=sa.String(length=12),
        type_=sa.String(length=64),
        existing_nullable=False,
    )


def downgrade() -> None:
    """revert alert_history.rule_id VARCHAR(64) -> VARCHAR(12)."""
    op.alter_column(
        'alert_history', 'rule_id',
        existing_type=sa.String(length=64),
        type_=sa.String(length=12),
        existing_nullable=False,
    )

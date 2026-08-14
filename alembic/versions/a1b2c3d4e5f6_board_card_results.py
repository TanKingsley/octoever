"""board_card_results

Revision ID: a1b2c3d4e5f6
Revises: 461650d6ae07
Create Date: 2026-08-14 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = '461650d6ae07'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """卡片 SQL 结果缓存表（看板重开不重查）。"""
    op.create_table(
        'board_card_results',
        sa.Column('card_id', sa.String(length=8), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('columns', sa.JSON(), nullable=True),
        sa.Column('rows', sa.JSON(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['card_id'], ['board_cards.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('card_id'),
        mysql_charset='utf8mb4',
        mysql_engine='InnoDB',
    )
    op.create_index(
        op.f('ix_board_card_results_tenant_id'), 'board_card_results', ['tenant_id'], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_board_card_results_tenant_id'), table_name='board_card_results')
    op.drop_table('board_card_results')

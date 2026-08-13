"""widen_extraction_results_id_to_varchar16

Revision ID: 461650d6ae07
Revises: 29c7527092c6
Create Date: 2026-08-12 16:43:14.821270

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '461650d6ae07'
down_revision: Union[str, Sequence[str], None] = '29c7527092c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """widen extraction_results.id VARCHAR(12) -> VARCHAR(16)."""
    op.alter_column(
        'extraction_results', 'id',
        existing_type=sa.String(length=12),
        type_=sa.String(length=16),
        existing_nullable=False,
    )


def downgrade() -> None:
    """revert extraction_results.id VARCHAR(16) -> VARCHAR(12)."""
    op.alter_column(
        'extraction_results', 'id',
        existing_type=sa.String(length=16),
        type_=sa.String(length=12),
        existing_nullable=False,
    )

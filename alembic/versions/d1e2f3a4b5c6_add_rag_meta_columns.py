"""conversation_turns / query_history 加 rag_meta（RAG 召回证据 + 片段持久化）

Revision ID: d1e2f3a4b5c6
Revises: c1a2b3c4d5e6
Create Date: 2026-08-26 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd1e2f3a4b5c6'
down_revision: Union[str, Sequence[str], None] = 'c1a2b3c4d5e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """RAG 轮次落库召回证据：snippets / sources / reliability / self_check。"""
    op.add_column('conversation_turns', sa.Column('rag_meta', sa.JSON(), nullable=True))
    op.add_column('query_history', sa.Column('rag_meta', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('query_history', 'rag_meta')
    op.drop_column('conversation_turns', 'rag_meta')

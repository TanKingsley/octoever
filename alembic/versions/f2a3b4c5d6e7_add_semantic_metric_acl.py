"""semantic_metrics 加指标级 ACL 列（visible_roles 角色白名单）

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-08-30 15:00:00.000000

指标级 ACL = 在 published（发布/草稿）之上加角色维度：
visible_roles 存角色白名单（JSON 数组），空 = 全角色可见（一旦 published）。
默认空 = 与指标字典既有行为一致（存量发布指标全员可见，不做多余拦截）。
JSON 列 MySQL 不支持 server_default，用 ORM default=list 兜底（同 rag_meta 列）。
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f2a3b4c5d6e7'
down_revision: Union[str, Sequence[str], None] = 'e1f2a3b4c5d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('semantic_metrics', sa.Column('visible_roles', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('semantic_metrics', 'visible_roles')

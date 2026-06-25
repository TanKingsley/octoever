"""initial_baseline

NL2SQL 项目的初始基线迁移。
项目使用 SQLAlchemy schema introspection（非 ORM 模型），
此迁移标记数据库 schema 的初始状态，后续 DDL 变更在此之上叠加。

Revision ID: b199524569ca
Revises:
Create Date: 2026-06-23 18:28:46.712044
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b199524569ca'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """初始基线 —— 无 schema 变更。

    使用示例（后续迁移）:
        op.create_table(
            'query_logs',
            sa.Column('id', sa.Integer, primary_key=True),
            sa.Column('question', sa.String(500)),
            sa.Column('sql', sa.Text),
            sa.Column('created_at', sa.DateTime, server_default=sa.func.now()),
        )
        op.add_column('users', sa.Column('last_login', sa.DateTime))
        op.create_index('idx_users_email', 'users', ['email'])
    """
    pass


def downgrade() -> None:
    """回退到基线前状态。"""
    pass

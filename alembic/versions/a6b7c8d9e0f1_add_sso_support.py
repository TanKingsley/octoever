"""users 加 SSO 身份列 + 建 sso_flows 授权流程表

Revision ID: a6b7c8d9e0f1
Revises: f2a3b4c5d6e7
Create Date: 2026-08-30 16:00:00.000000

SSO/OIDC 单点登录（双受众路线第 4 项）：
- users.external_id / identity_provider：把本地账号绑定到 IdP 身份 (provider, sub)，
  供 get_by_identity 做 authoritative 命中（不按 username 瞎匹配）。
- sso_flows：state/nonce/ticket 一次性换 JWT 的中转表。ticket 唯一索引保证
  一次性（原子占票 = UPDATE ... WHERE used=0），state 主键防 CSRF 重放。
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a6b7c8d9e0f1'
down_revision: Union[str, Sequence[str], None] = 'f2a3b4c5d6e7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('external_id', sa.String(length=128), nullable=True))
    op.add_column('users', sa.Column('identity_provider', sa.String(length=32), nullable=True))
    # (provider, sub) 复合索引 —— SSO 登录走 get_by_identity 权威命中
    op.create_index('ix_users_identity', 'users', ['identity_provider', 'external_id'])

    op.create_table(
        'sso_flows',
        sa.Column('state', sa.String(length=64), primary_key=True),
        sa.Column('nonce', sa.String(length=64), nullable=True),
        sa.Column('provider', sa.String(length=32), nullable=True),
        sa.Column('ticket', sa.String(length=64), nullable=True),
        sa.Column('username', sa.String(length=64), nullable=True),
        sa.Column('redirect_uri', sa.String(length=512), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('used', sa.Boolean(), nullable=True),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4',
    )
    op.create_index('ix_sso_flows_ticket', 'sso_flows', ['ticket'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_sso_flows_ticket', table_name='sso_flows')
    op.drop_table('sso_flows')
    op.drop_index('ix_users_identity', table_name='users')
    op.drop_column('users', 'identity_provider')
    op.drop_column('users', 'external_id')

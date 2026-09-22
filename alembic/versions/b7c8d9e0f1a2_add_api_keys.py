"""对外集成凭据：新建 api_keys 表

② API Key —— 给外部 agent / 自动化脚本一把可签发、可吊销、可审计的钥匙。
一条 key 推导出 `(tenant_id, username, role)`，其中 username 对着真实的 User 行。

DDL 用自省守卫包住：运行期 `create_all` / `ensure_api_keys_table` 可能已经建过表
（「重启了新代码但没跑迁移」是常态）。裸 `op.create_table` 在这种情形下会撞
MySQL 1050 / SQLite「table already exists」。

Revision ID: b7c8d9e0f1a2
Revises: f5a6b7c8d9e0
Create Date: 2026-09-22 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7c8d9e0f1a2'
down_revision: Union[str, Sequence[str], None] = 'f5a6b7c8d9e0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "api_keys"


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    """建 api_keys 表（幂等：已存在则跳过）。"""
    if _TABLE in _tables():
        return

    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(12), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("key_hash", sa.String(128), nullable=False),
        sa.Column("key_prefix", sa.String(16), nullable=False, server_default=""),
        sa.Column("name", sa.String(64), nullable=False, server_default=""),
        sa.Column("scopes", sa.JSON(), nullable=True),
        sa.Column("created_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_by", sa.String(64), nullable=True),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index("ix_api_keys_key_hash", _TABLE, ["key_hash"], unique=True)
    op.create_index("ix_api_keys_tenant_id", _TABLE, ["tenant_id"])
    op.create_index("ix_api_keys_username", _TABLE, ["username"])


def downgrade() -> None:
    """⚠️ 删表 = **丢掉所有已签发的 key**，且无法恢复（库里只有 sha256，没有明文）。

    与 ① 的 features 列同理：回退版本时**只回代码**，表留着不碍事
    （`API_KEY_PREFIX` 分支删掉后，`oct_` 开头的 token 会走 `verify_token` 判定为无效，
    不会误放行）。真跑这个 downgrade 只应在**确认要彻底放弃该功能**时。
    """
    if _TABLE in _tables():
        op.drop_table(_TABLE)

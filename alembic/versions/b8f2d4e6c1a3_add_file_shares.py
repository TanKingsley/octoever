"""文件分享：`file_shares` 新表（匿名只读链接，sid 即凭证）

🔴 这是**新表**，不是补列 —— 本地元库由 Alembic 托管（有 `alembic_version` ⇒
`init_meta_db()` 跳过 `create_all`），不写这条迁移的话重启后新代码一碰这张表就是
`no such table`，而**启动本身是绿的**（2026-11-06 那次实测过的形状，见
`local-meta-db-alembic-managed`）。

字段口径：
- `expires_at` NULL = 永久；判过期只能比时间（⛔ 别把 NULL 当过期）；
- 只存附件**引用**（tenant / conversation / attachment / ext），⛔ 不复制字节；
- 建链接的人记在 `owner`，撤销只认他。

Revision ID: b8f2d4e6c1a3
Revises: a4d1b7c2e9f3
Create Date: 2026-11-07
"""

from alembic import op
import sqlalchemy as sa

revision = "b8f2d4e6c1a3"
down_revision = "a4d1b7c2e9f3"
branch_labels = None
depends_on = None


def _has_table(table: str) -> bool:
    """幂等守卫：非 Alembic 部署（create_all 腿）里表可能已经在了。"""
    from alembic import context

    return table in sa.inspect(context.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_table("file_shares"):
        op.create_table(
            "file_shares",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("owner", sa.String(64), nullable=False, server_default=""),
            sa.Column("conversation_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("attachment_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("filename", sa.String(255), nullable=False, server_default=""),
            sa.Column("ext", sa.String(16), nullable=False, server_default=""),
            sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("expires_at", sa.DateTime(), nullable=True),
            mysql_engine="InnoDB",
            mysql_charset="utf8mb4",
        )
    bind = sa.inspect(op.get_bind())
    indexes = {i["name"] for i in bind.get_indexes("file_shares")}
    for name, cols in (
        ("ix_file_shares_tenant_id", ["tenant_id"]),
        ("ix_file_shares_conversation_id", ["conversation_id"]),
        ("ix_file_shares_attachment_id", ["attachment_id"]),
    ):
        if name not in indexes:
            op.create_index(name, "file_shares", cols)


def downgrade() -> None:
    if _has_table("file_shares"):
        op.drop_table("file_shares")

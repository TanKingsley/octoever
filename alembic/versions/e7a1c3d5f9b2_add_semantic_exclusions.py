"""语义层：`semantic_exclusions` 新表（术语互斥约束 ②）

🔴 **新表**，不是补列。本地元库由 Alembic 托管（有 `alembic_version` ⇒ `init_meta_db()`
跳过 `create_all`），不写这条迁移的话重启后新代码一碰这张表就是 `no such table`，
而**启动本身是绿的**。用户服务器是 create_all 模式 ⇒ 靠
`models/semantic.py::ensure_semantic_exclusions_table` 那条腿兜，两条腿都要在。

字段口径：
- **成对只存一行**：写入侧按 id 字典序把小的放 `a_term_id`，`uq_semantic_exclusions_pair`
  是最后一道闸（允许两行并存 ⇒ 同一约束说两遍、删一条还剩一条）。
- `pack_id` NULL = 手工创建，卸载只按 `pack_id` 匹配 ⇒ 手工行永不被删。
- `reason` 会逐字进提示词，读侧要过列级权限那道扫。

Revision ID: e7a1c3d5f9b2
Revises: b8f2d4e6c1a3
Create Date: 2026-11-12
"""

from alembic import op
import sqlalchemy as sa

revision = "e7a1c3d5f9b2"
down_revision = "b8f2d4e6c1a3"
branch_labels = None
depends_on = None


def _has_table(table: str) -> bool:
    """幂等守卫：非 Alembic 部署（create_all 腿）里表可能已经在了。"""
    from alembic import context

    return table in sa.inspect(context.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_table("semantic_exclusions"):
        op.create_table(
            "semantic_exclusions",
            sa.Column("id", sa.String(8), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("a_term_id", sa.String(8), nullable=False),
            sa.Column("b_term_id", sa.String(8), nullable=False),
            sa.Column("reason", sa.String(256), nullable=False, server_default=""),
            sa.Column("pack_id", sa.String(64), nullable=True),
            sa.Column("pack_version", sa.String(16), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("tenant_id", "a_term_id", "b_term_id",
                                name="uq_semantic_exclusions_pair"),
            mysql_engine="InnoDB",
            mysql_charset="utf8mb4",
        )
    bind = sa.inspect(op.get_bind())
    indexes = {i["name"] for i in bind.get_indexes("semantic_exclusions")}
    for name, cols in (
        ("ix_semantic_exclusions_tenant_id", ["tenant_id"]),
        ("ix_semantic_exclusions_a_term_id", ["a_term_id"]),
        ("ix_semantic_exclusions_b_term_id", ["b_term_id"]),
    ):
        if name not in indexes:
            op.create_index(name, "semantic_exclusions", cols)


def downgrade() -> None:
    if _has_table("semantic_exclusions"):
        op.drop_table("semantic_exclusions")

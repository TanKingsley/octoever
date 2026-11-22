"""实体归一（E7）：`entity_graph_merges` 新表（人工确认 / 驳回 / 撤消的留痕）

🔴 这是**新表**，不是补列 —— 本地与用户服务器的元库都由 Alembic 托管
（有 `alembic_version` ⇒ `init_meta_db()` 跳过 `create_all`）。不写这条迁移，
重启后点「确认为同一人」就是 `(1146) Table ... doesn't exist`，而启动全绿。
`models/utilities.ensure_entity_graph_merges_table` 是另一条腿，两条都幂等。

字段口径：
- 候选**不改图**：这张表只记"人看过并做了判断"，⛔ 不合并节点、不改节点 id；
- `candidate_id` = sha1(节点对 + 规则) ⇒ 跨次研判稳定，下次还能对上；
- 🔴 唯一键 `(tenant_id, candidate_id)`：一个候选只留**最新一次**判断；
  撤消 = 删行（⛔ 不追加 "undone" 状态，否则"哪条有效"要靠猜）。
- `decision` 只有 `confirmed` / `rejected` 两档。

Revision ID: c3e5a7b9d1f2
Revises: 9a8b7c6d5e4f
Create Date: 2026-11-20
"""

from alembic import op
import sqlalchemy as sa

revision = "c3e5a7b9d1f2"
down_revision = "9a8b7c6d5e4f"
branch_labels = None
depends_on = None


def _has_table(table: str) -> bool:
    """幂等守卫：非 Alembic 部署（create_all / ensure_* 腿）里表可能已经在了。"""
    from alembic import context

    return table in sa.inspect(context.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_table("entity_graph_merges"):
        op.create_table(
            "entity_graph_merges",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("candidate_id", sa.String(64), nullable=False),
            sa.Column("rule", sa.String(32), nullable=False, server_default=""),
            sa.Column("node_a", sa.String(128), nullable=False, server_default=""),
            sa.Column("node_b", sa.String(128), nullable=False, server_default=""),
            sa.Column("decision", sa.String(16), nullable=False, server_default=""),
            sa.Column("username", sa.String(64), nullable=False, server_default=""),
            sa.Column("note", sa.String(255), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("tenant_id", "candidate_id",
                                name="uq_entity_graph_merges_tenant_cand"),
            mysql_engine="InnoDB",
            mysql_charset="utf8mb4",
        )
    bind = sa.inspect(op.get_bind())
    indexes = {i["name"] for i in bind.get_indexes("entity_graph_merges")}
    for name, cols in (
        ("ix_entity_graph_merges_tenant_id", ["tenant_id"]),
        ("ix_entity_graph_merges_candidate_id", ["candidate_id"]),
    ):
        if name not in indexes:
            op.create_index(name, "entity_graph_merges", cols)


def downgrade() -> None:
    if _has_table("entity_graph_merges"):
        op.drop_table("entity_graph_merges")

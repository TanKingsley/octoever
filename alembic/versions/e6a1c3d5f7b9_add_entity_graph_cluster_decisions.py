"""串并案处置（专题屏）：`entity_graph_cluster_decisions` 新表

🔴 新表：元库由 Alembic 托管（有 `alembic_version` ⇒ `init_meta_db()` 跳过
`create_all`）。不写这条迁移，点「确认并案」会当场 500（1146），而启动全绿。
`models/utilities.ensure_entity_graph_cluster_decisions_table` 是另一条腿。

字段口径（详见 `utils/entity_graph_cluster_store`）：
- 只记「哪个簇、谁、判了什么」；⛔ 不存成员载荷 / 不改变图；
- `decision` 只有 `confirmed` / `excluded`；「转待核」= 删行；
- 唯一键 `(tenant_id, cluster_id)`：同簇覆盖，⛔ 不追加历史行。

Revision ID: e6a1c3d5f7b9
Revises: d4f6a8b0c2e3
Create Date: 2026-11-22
"""

from alembic import op
import sqlalchemy as sa

revision = "e6a1c3d5f7b9"
down_revision = "d4f6a8b0c2e3"
branch_labels = None
depends_on = None


def _has_table(table: str) -> bool:
    """幂等守卫：非 Alembic 部署（create_all / ensure_* 腿）里表可能已经在了。"""
    from alembic import context

    return table in sa.inspect(context.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_table("entity_graph_cluster_decisions"):
        op.create_table(
            "entity_graph_cluster_decisions",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("cluster_id", sa.String(32), nullable=False),
            sa.Column("decision", sa.String(16), nullable=False, server_default=""),
            sa.Column("username", sa.String(64), nullable=False, server_default=""),
            sa.Column("note", sa.String(255), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("tenant_id", "cluster_id",
                                name="uq_eg_cluster_dec_tenant_cluster"),
            mysql_engine="InnoDB",
            mysql_charset="utf8mb4",
        )
    bind = sa.inspect(op.get_bind())
    indexes = {i["name"] for i in bind.get_indexes("entity_graph_cluster_decisions")}
    for name, cols in (
        ("ix_entity_graph_cluster_decisions_tenant_id", ["tenant_id"]),
        ("ix_entity_graph_cluster_decisions_cluster_id", ["cluster_id"]),
    ):
        if name not in indexes:
            op.create_index(name, "entity_graph_cluster_decisions", cols)


def downgrade() -> None:
    if _has_table("entity_graph_cluster_decisions"):
        op.drop_table("entity_graph_cluster_decisions")

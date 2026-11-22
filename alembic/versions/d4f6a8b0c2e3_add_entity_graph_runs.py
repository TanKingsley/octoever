"""研判图谱运行台账（E8）：`entity_graph_runs` 新表

🔴 新表：元库由 Alembic 托管（有 `alembic_version` ⇒ `init_meta_db()` 跳过
`create_all`）。不写这条迁移，台账会**静默为空**（写路径 fail-soft，只有日志里的
1146）—— 比报错更难查。`models/utilities.ensure_entity_graph_runs_table` 是另一条腿。

字段口径（详见 `utils/entity_graph_run_store`）：
- 只存统计 + 逐步骤摘要；⛔ 不存节点载荷 / 边 / 行样本 / 模型原文；
- SQL 原文默认不落（`entity_graph_run_keep_sql`，默认关）；
- `primary_cause` 是 E4 单主因，`""` = 这轮不是失败；
- `failure_counts` / `steps_summary` 是 JSON 文本，**可空无默认**（MySQL 的 TEXT
  不接受 `server_default`；ORM 侧默认空串）。

Revision ID: d4f6a8b0c2e3
Revises: c3e5a7b9d1f2
Create Date: 2026-11-20
"""

from alembic import op
import sqlalchemy as sa

revision = "d4f6a8b0c2e3"
down_revision = "c3e5a7b9d1f2"
branch_labels = None
depends_on = None


def _has_table(table: str) -> bool:
    """幂等守卫：非 Alembic 部署（create_all / ensure_* 腿）里表可能已经在了。"""
    from alembic import context

    return table in sa.inspect(context.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_table("entity_graph_runs"):
        op.create_table(
            "entity_graph_runs",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("run_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("username", sa.String(64), nullable=False, server_default=""),
            sa.Column("question", sa.String(500), nullable=False, server_default=""),
            sa.Column("datasource_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("db_name", sa.String(128), nullable=False, server_default=""),
            sa.Column("pack_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("termination", sa.String(32), nullable=False, server_default=""),
            sa.Column("termination_message", sa.String(255), nullable=False,
                      server_default=""),
            sa.Column("primary_cause", sa.String(32), nullable=False, server_default=""),
            sa.Column("failure_counts", sa.Text(), nullable=True),
            sa.Column("failed_steps", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("denied_steps", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("empty_steps", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("steps_used", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("steps_total", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("steps_dropped", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("nodes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("edges", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("elapsed_ms", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("llm_ms", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("truncated", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("prompt_version", sa.String(16), nullable=False, server_default=""),
            sa.Column("steps_summary", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            mysql_engine="InnoDB",
            mysql_charset="utf8mb4",
        )
    bind = sa.inspect(op.get_bind())
    indexes = {i["name"] for i in bind.get_indexes("entity_graph_runs")}
    for name, cols in (
        ("ix_entity_graph_runs_tenant_id", ["tenant_id"]),
        ("ix_entity_graph_runs_created_at", ["created_at"]),
    ):
        if name not in indexes:
            op.create_index(name, "entity_graph_runs", cols)


def downgrade() -> None:
    if _has_table("entity_graph_runs"):
        op.drop_table("entity_graph_runs")

"""semantic_metrics 补口径类型列（source_kind / sql_text）—— SQL 型指标

`source_kind`：`"table"`（单表 + 表达式）/ `"sql"`（一整条只读 SELECT）。
`sql_text`：`source_kind="sql"` 时的那条 SQL。

🔴 只加列、**不回填**：NULL / 空串一律读成 `"table"`（见 `models/semantic.py` 与
`semantic/store.py` 的 `_load`）。给它 `DEFAULT 'table'` 看着更整齐，但那样"存量行"
与"新建的表型行"在库里再也分不开 —— 而两者的语义从来没有区别，不值得为整齐付这个代价。

Revision ID: a1f3c5e7b9d2
Revises: c7e1f3a9b2d4
Create Date: 2026-10-30
"""

from alembic import op
import sqlalchemy as sa

revision = "a1f3c5e7b9d2"
down_revision = "c7e1f3a9b2d4"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    """幂等守卫：create_all 模式的部署里列可能已经在了（`ensure_*` 先跑过）。"""
    from alembic import context

    inspector = sa.inspect(context.get_bind())
    return column in {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    for name, ddl in (("source_kind", sa.String(16)), ("sql_text", sa.Text())):
        if not _has_column("semantic_metrics", name):
            op.add_column("semantic_metrics", sa.Column(name, ddl, nullable=True))


def downgrade() -> None:
    for name in ("sql_text", "source_kind"):
        if _has_column("semantic_metrics", name):
            op.drop_column("semantic_metrics", name)

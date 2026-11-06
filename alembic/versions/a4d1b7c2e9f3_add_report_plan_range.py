"""`report_plans` 加统计区间（`range_start` / `range_end`）

🔴 两列**同进同出**：都空 = 每次按 cron 推上一完整周期（历史行为，逐字节不变）；
都填 = 每次都用这一段（并作为取数窗口下发到每个指标自己的时间列）。

它不只是标题上的一句话 —— 只改标题不改取数就是"用排版说谎"，
所以运行时会把 `{field: 指标.time_column, start, end}` 放进槽位请求体。

Revision ID: a4d1b7c2e9f3
Revises: e1b2c3d4f5a6
Create Date: 2026-11-04
"""

from alembic import op
import sqlalchemy as sa

revision = "a4d1b7c2e9f3"
down_revision = "e1b2c3d4f5a6"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    """幂等守卫：create_all 模式的部署里列可能已经在了（`ensure_*` 先跑过）。"""
    from alembic import context

    inspector = sa.inspect(context.get_bind())
    return column in {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    for col in ("range_start", "range_end"):
        if not _has_column("report_plans", col):
            op.add_column("report_plans",
                          sa.Column(col, sa.String(10), nullable=False,
                                    server_default=sa.text("''")))


def downgrade() -> None:
    for col in ("range_end", "range_start"):
        if _has_column("report_plans", col):
            op.drop_column("report_plans", col)

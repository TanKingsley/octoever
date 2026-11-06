"""report_plans 补叙述口味列（tone）—— 叙述文风三档

存的是**键**（`""`=标准 / `简明` / `详实`），不是整段话术：话术只有一份，
在 `report/narrative.py::TONES` 里。

🔴 默认空串、**不回填**：空串 = 标准 = 只走平台红线，与这一列出现之前
**逐字节一致**。给已存在的行回填 `"标准"` 看着整齐，但那样库里会同时出现
`''` 与 `'标准'` 两种"一样的东西"，日后按列分组时凭空多出一档。

Revision ID: b3e5f7a9c1d2
Revises: a1f3c5e7b9d2
Create Date: 2026-10-30
"""

from alembic import op
import sqlalchemy as sa

revision = "b3e5f7a9c1d2"
down_revision = "a1f3c5e7b9d2"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    """幂等守卫：create_all 模式的部署里列可能已经在了（`ensure_*` 先跑过）。"""
    from alembic import context

    inspector = sa.inspect(context.get_bind())
    return column in {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    if not _has_column("report_plans", "tone"):
        op.add_column("report_plans",
                      sa.Column("tone", sa.String(16), nullable=False,
                                server_default=""))


def downgrade() -> None:
    if _has_column("report_plans", "tone"):
        op.drop_column("report_plans", "tone")

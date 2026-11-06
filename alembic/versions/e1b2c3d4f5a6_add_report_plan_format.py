"""`report_plans` 加 `format`（计划级导出格式，轴 C）

🔴 默认空串 = **跟随模板**（⛔ 不是"默认 docx"：模板自己是 pptx/md 时留空就该跟它）。
这一列出现之前的存量计划都读到 `""` ⇒ 与历史逐字节一致。

它只影响**文件格式**；版式 / 装帧仍由模板声明（`resolve_plan_spec` 会拦冲突）。

Revision ID: e1b2c3d4f5a6
Revises: d5a7b9c1e3f5
Create Date: 2026-11-03
"""

from alembic import op
import sqlalchemy as sa

revision = "e1b2c3d4f5a6"
down_revision = "d5a7b9c1e3f5"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    """幂等守卫：create_all 模式的部署里列可能已经在了（`ensure_*` 先跑过）。"""
    from alembic import context

    inspector = sa.inspect(context.get_bind())
    return column in {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    if not _has_column("report_plans", "format"):
        op.add_column("report_plans",
                      sa.Column("format", sa.String(16), nullable=False,
                                server_default=sa.text("''")))


def downgrade() -> None:
    if _has_column("report_plans", "format"):
        op.drop_column("report_plans", "format")

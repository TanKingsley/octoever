"""report_templates 补「可见范围」（visibility）—— 个人模板

🔴 server_default **必须是 `'space'`**：这一列出现之前的自定义模板都是**空间级**的
（全空间在选、在用）。默认成 `'private'` 会把存量模板从普通用户的列表里静默藏掉
（计划照跑，只是界面上看不见），而且**零报错**。

它只影响**列表**（`ReportTemplateStore.list`）；解析（`resolve_for_tenant`）不看这一列
—— 计划到点由调度器按 tenant 跑，按人过滤会让私有模板的定期计划下一期找不到模板。

Revision ID: d5a7b9c1e3f5
Revises: c4f6a8b0d2e3
Create Date: 2026-10-31
"""

from alembic import op
import sqlalchemy as sa

revision = "d5a7b9c1e3f5"
down_revision = "c4f6a8b0d2e3"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    """幂等守卫：create_all 模式的部署里列可能已经在了（`ensure_*` 先跑过）。"""
    from alembic import context

    inspector = sa.inspect(context.get_bind())
    return column in {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    if not _has_column("report_templates", "visibility"):
        op.add_column("report_templates",
                      sa.Column("visibility", sa.String(16), nullable=False,
                                server_default=sa.text("'space'")))


def downgrade() -> None:
    if _has_column("report_templates", "visibility"):
        op.drop_column("report_templates", "visibility")

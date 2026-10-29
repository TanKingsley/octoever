"""新建 `report_templates`（S4：报告模板另存为自定义模板）

📐 背景：`docs/report-pipeline-design.md` §11 / §5 S4。

出厂模板是代码常量（`report/spec.py::REPORTS`），**没有任何写入口**；本表存的是
本空间把某个出厂模板另存出来的**结构差量**（与计划里的 `spec_override` 同形）。

## 两条腿（与本目录其它报告表迁移同一条纪律）

- 本地元库 **alembic 托管** ⇒ 这条迁移建表；
- 服务器是 **create_all 模式** ⇒ `models/__init__.py` 把模型带进
  `Base.metadata`，已存在的库再靠
  `models/report_template.py::ensure_report_templates_table()` 启动兜底。

## 幂等

启动兜底可能先于迁移把表建好 ⇒ 建表前先自省表名（同 `f5c7d9e1a3b5`）。

Revision ID: a9c1e3f5b7d2
Revises: e6b8d0f2a4c6
Create Date: 2026-10-29 22:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a9c1e3f5b7d2'
down_revision: str | Sequence[str] | None = 'e6b8d0f2a4c6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "report_templates"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _TABLE in set(inspector.get_table_names()):
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("name", sa.String(120), nullable=False, server_default=""),
        sa.Column("base_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("structure_json", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index("ix_report_templates_tenant", _TABLE, ["tenant_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _TABLE not in set(inspector.get_table_names()):
        return
    op.drop_table(_TABLE)

"""新建 `report_plans`（定期报告计划，B1d）

📐 设计：`docs/report-definition-design.md` §5 / §6。

## 两条腿（缺一条就有一种部署永远是坏的）

- 本地元库是 **alembic 托管**（有 `alembic_version` ⇒ `create_all` 被跳过）
  ⇒ 这条迁移建表；
- 用户服务器是 **create_all 模式**（没有 `alembic_version`）⇒
  `models/__init__.py` 的 `from . import report_plan` 带进 `Base.metadata`；
  **已存在的库**再由 `models/report_plan.py::ensure_report_plans_table()` 兜底。

## 幂等

MySQL 没有跨方言保证的 `CREATE TABLE IF NOT EXISTS` ⇒ 先自省表名；
表已存在（全新库已由 create_all 建好）就直接跳过。

## 为什么 `last_fired_key` 是一列而不是另开历史表

抽取/爬虫的"本周期已跑过"靠 `schedule_history` 数组；报告计划不需要历史，
只需要"这一分钟跑过没有"。一列字符串即可，且 `UPDATE ... WHERE last_fired_key != ?`
本身就是跨实例的原子占坑。

Revision ID: f5c7d9e1a3b5
Revises: e4b6c8d0f2a4
Create Date: 2026-10-28 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f5c7d9e1a3b5'
down_revision: Union[str, Sequence[str], None] = 'e4b6c8d0f2a4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "report_plans"


def _has_table() -> bool:
    bind = op.get_bind()
    return _TABLE in set(sa.inspect(bind).get_table_names())


def upgrade() -> None:
    if _has_table():
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("report_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("name", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("cron", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("bindings_json", sa.Text(), nullable=True),
        sa.Column("recipients_json", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_fired_key", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("last_run_at", sa.DateTime(), nullable=True),
        sa.Column("last_status", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index("ix_report_plans_tenant_enabled", _TABLE, ["tenant_id", "enabled"])
    op.create_index("ix_report_plans_tenant_creator", _TABLE, ["tenant_id", "created_by"])


def downgrade() -> None:
    if not _has_table():
        return
    op.drop_index("ix_report_plans_tenant_creator", table_name=_TABLE)
    op.drop_index("ix_report_plans_tenant_enabled", table_name=_TABLE)
    op.drop_table(_TABLE)

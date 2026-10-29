"""新建 `report_runs`（报告证据链，B1a）

📐 设计：`docs/report-definition-design.md` §5。

## 两条腿（缺一条就有一种部署永远是坏的）

- 本地元库是 **alembic 托管**（有 `alembic_version` ⇒ `create_all` 被跳过）
  ⇒ 这条迁移建表；
- 用户服务器是 **create_all 模式**（没有 `alembic_version`）⇒
  `models/__init__.py` 的 `from . import report` 带进 `Base.metadata`；
  **已存在的库**再由 `models/report.py::ensure_report_runs_table()` 兜底。
  ⚠️ 三个模式都要成立，别只写一条。

## 幂等

MySQL 没有跨方言保证的 `CREATE TABLE IF NOT EXISTS` ⇒ 先自省表名；
表已存在（全新库已由 create_all 建好）就直接跳过。

## 为什么 `sections_json` 是 Text 而不是 JSON 列

只做"写进去、整体回读"，不需要在库里查 JSON 内部键。而 JSON 列在老版本 MySQL
上要 `mysql.JSON` 且不同方言行为有差异 —— 证据链的失败形态已经够静默了，
不值得再引入一层"这个方言支不支持"。

Revision ID: e4b6c8d0f2a4
Revises: a3c4d5e6f7b8
Create Date: 2026-10-27 16:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e4b6c8d0f2a4'
down_revision: Union[str, Sequence[str], None] = 'a3c4d5e6f7b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "report_runs"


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
        sa.Column("report_version", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("trigger", sa.String(length=16), nullable=False, server_default="chat"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("title", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("username", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("sections_json", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index("ix_report_runs_tenant_created", _TABLE, ["tenant_id", "created_at"])
    op.create_index("ix_report_runs_tenant_report", _TABLE, ["tenant_id", "report_id"])


def downgrade() -> None:
    if not _has_table():
        return
    op.drop_index("ix_report_runs_tenant_report", table_name=_TABLE)
    op.drop_index("ix_report_runs_tenant_created", table_name=_TABLE)
    op.drop_table(_TABLE)

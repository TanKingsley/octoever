"""`report_plans` 加 `spec_override_json`（计划级自定义结构，B2）

📐 设计：`docs/report-definition-design.md` §9.6。

## 两条腿

- 本地元库 **alembic 托管** ⇒ 这条迁移加列；
- 服务器是 **create_all 模式**（建表时会带上新列），**已存在的库**
  由 `models/report_plan.py::ensure_report_plans_table()` 自省后 `ALTER TABLE` 兜底。
  ⚠️ `create_all` 只建缺失的表、**不给已有表加列** —— 少了兜底那条腿，
  老库上这一列永远不存在。

## 幂等

MySQL 的 `ADD COLUMN` 没有跨方言的 `IF NOT EXISTS` ⇒ 先自省列名再决定加不加。

Revision ID: c7e1a4b9d2f6
Revises: f5c7d9e1a3b5
Create Date: 2026-10-28 15:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c7e1a4b9d2f6'
down_revision: Union[str, Sequence[str], None] = 'f5c7d9e1a3b5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "report_plans"
_COLUMN = "spec_override_json"


def _columns() -> set[str] | None:
    """表里的列名；**表不存在返回 `None`**（与"列表为空"区分开）。"""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _TABLE not in set(inspector.get_table_names()):
        return None
    return {c["name"] for c in inspector.get_columns(_TABLE)}


def upgrade() -> None:
    cols = _columns()
    if cols is None or _COLUMN in cols:
        return
    op.add_column(_TABLE, sa.Column(_COLUMN, sa.Text(), nullable=True))


def downgrade() -> None:
    cols = _columns()
    if cols is None or _COLUMN not in cols:
        return
    op.drop_column(_TABLE, _COLUMN)

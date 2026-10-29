"""提示词作用域列 + 计划钉提示词版本（批 3：报告提示词管理层）

📐 设计：`docs/report-wizard-design.md` §3.5。

## 加什么

- `prompt_templates.owner / scope / kind` —— 「任何用户都能建自己的提示词」的形状：
  没有 `owner/scope` 的话，谁建都是**空间公共**、`is_default` 一个空间只有一份 ⇒
  两个用户会抢同一个默认；没有 `kind` 的话，报告文风模板会混进问数的提示词下拉。
- `report_plans.prompt_id / prompt_version` —— 计划记住"当时用的哪一版"，
  运行时用**当前**版本并在回执里写漂移（改完看不到效果与悄悄换掉，两种都不能接受）。

## 两条腿（同其它加列迁移）

- 本地元库 **alembic 托管** ⇒ 这条迁移；
- 服务器 **create_all 模式**（建表带新列），**已存在的库**由
  `models/utilities.py::ensure_prompt_template_scope_columns()` 与
  `models/report_plan.py::ensure_report_plans_table()` 自省后 `ALTER TABLE` 兜底。

## 幂等

MySQL 的 `ADD COLUMN` 没有跨方言的 `IF NOT EXISTS` ⇒ 先自省列名再决定加不加。

Revision ID: d2f8a6c4b1e3
Revises: c7e1a4b9d2f6
Create Date: 2026-10-28 20:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd2f8a6c4b1e3'
down_revision: Union[str, Sequence[str], None] = 'c7e1a4b9d2f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

#: (表, 列, 类型, 服务端默认值)
_COLUMNS = [
    ("prompt_templates", "owner", sa.String(128), ""),
    ("prompt_templates", "scope", sa.String(16), "tenant"),
    ("prompt_templates", "kind", sa.String(32), "nl2sql"),
    ("report_plans", "prompt_id", sa.String(64), ""),
    ("report_plans", "prompt_version", sa.Integer(), "0"),
]


def _columns(table: str) -> set[str] | None:
    """表里的列名；**表不存在返回 `None`**（与"列表为空"区分开）。"""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if table not in set(inspector.get_table_names()):
        return None
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    for table, col, type_, default in _COLUMNS:
        cols = _columns(table)
        if cols is None or col in cols:
            continue
        op.add_column(table, sa.Column(
            col, type_, nullable=False, server_default=default))


def downgrade() -> None:
    for table, col, _type, _default in reversed(_COLUMNS):
        cols = _columns(table)
        if cols is None or col not in cols:
            continue
        op.drop_column(table, col)

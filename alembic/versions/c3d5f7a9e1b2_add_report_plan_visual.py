"""`report_plans` 加 `visual`（计划级视觉档，批 B）

📐 背景：`docs/report-wizard-design.md` §3.10 / `utils/doc_theme.py`。

视觉档（深蓝 / 深红）原先只能由**模板**声明。同一个人可能一个月度报要正式、
一份周报要朴素 ⇒ 风格得能按**计划**覆盖。`""` = 跟随模板
（⛔ 不是"不加视觉层"：模板自己声明了 business，计划留空就该继承它）。

## 两条腿（与本目录其它报告表迁移同一条纪律）

- 本地元库 **alembic 托管** ⇒ 这条迁移加列；
- 服务器是 **create_all 模式**，**已存在的库**由
  `models/report_plan.py::ensure_report_plans_table()` 自省后 `ALTER TABLE` 兜底。

## 幂等

MySQL 的 `ADD COLUMN` 没有跨方言的 `IF NOT EXISTS` ⇒ 先自省列名再决定加不加。
（本地元库上启动兜底会先把列补上，迁移随后跑也必须安全。）

Revision ID: c3d5f7a9e1b2
Revises: b8e3f1a5d6c2
Create Date: 2026-10-29 16:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c3d5f7a9e1b2'
down_revision: Union[str, Sequence[str], None] = 'b8e3f1a5d6c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "report_plans"
_COLUMN = "visual"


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
    # ⚠️ `server_default=''` 必须带：老行上是 NULL 会被 ORM 当成"跟随模板"，
    # 但 NOT NULL 列必须先给默认值才能加（MySQL 严格模式直接拒绝）。
    op.add_column(_TABLE, sa.Column(_COLUMN, sa.String(32), nullable=False,
                                    server_default=""))


def downgrade() -> None:
    cols = _columns()
    if cols is None or _COLUMN not in cols:
        return
    op.drop_column(_TABLE, _COLUMN)

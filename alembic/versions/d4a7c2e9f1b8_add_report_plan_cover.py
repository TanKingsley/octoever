"""`report_plans` 加 `cover`（计划级装帧开关，批 C）

📐 背景：`docs/report-wizard-design.md` §3.11 / `utils/doc_export.py` 的装帧那一节。

模板可以声明"要封面"（四份公文模板已开），但同一个人可能月度报送要封面、
内部周报不要 ⇒ 风格得能按**计划**覆盖。

## 为什么是**可空**布尔

- `NULL` = 跟随模板（⛔ 不是"关掉"）；
- `True` / `False` = 本条计划显式要/不要。

写成 `NOT NULL DEFAULT 0` 之后，"跟着模板走"就**永远表达不出来**了：
模板以后一改封面设置，那些"当初没表态"的计划会静默跟着变，
而用户以为自己钉死了。⚠️ DDL 里因此**必须**是 `NULL DEFAULT NULL`。

## 两条腿（与本目录其它报告表迁移同一条纪律）

- 本地元库 **alembic 托管** ⇒ 这条迁移加列；
- 服务器是 **create_all 模式**，**已存在的库**由
  `models/report_plan.py::ensure_report_plans_table()` 自省后 `ALTER TABLE` 兜底。

## 幂等

MySQL 的 `ADD COLUMN` 没有跨方言的 `IF NOT EXISTS` ⇒ 先自省列名再决定加不加。

Revision ID: d4a7c2e9f1b8
Revises: c3d5f7a9e1b2
Create Date: 2026-10-29 18:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd4a7c2e9f1b8'
down_revision: Union[str, Sequence[str], None] = 'c3d5f7a9e1b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "report_plans"
_COLUMN = "cover"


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
    op.add_column(_TABLE, sa.Column(_COLUMN, sa.Boolean(), nullable=True,
                                    server_default=None))


def downgrade() -> None:
    cols = _columns()
    if cols is None or _COLUMN not in cols:
        return
    op.drop_column(_TABLE, _COLUMN)

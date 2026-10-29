"""`report_plans` 加 `metric_snapshot_json`（保存计划时的口径快照，批 7）

📐 背景：`docs/report-wizard-design.md` / `report/bindings.py`。

绑定从"名字"改成"指标 id"之后，指标的**定义**（`expr` / `default_table`）仍可被改。
改了就出现"同一份计划两期数字不同、而报告完全正常"——这不是哪个数错了，
是**两期不是同一把尺子**。⇒ 保存计划时留一份口径快照，运行时逐槽位比对。

## 两条腿（与本目录其它报告表迁移同一条纪律）

- 本地元库 **alembic 托管** ⇒ 这条迁移加列；
- 服务器是 **create_all 模式**，**已存在的库**由
  `models/report_plan.py::ensure_report_plans_table()` 自省后 `ALTER TABLE` 兜底。
  🔴 少了兜底那条腿，老库上这一列永远不存在 ⇒ 漂移比对永远拿到空快照
  ⇒ **永远报"没漂移"**（比报错难发现得多）。

## 幂等

MySQL 的 `ADD COLUMN` 没有跨方言的 `IF NOT EXISTS` ⇒ 先自省列名再决定加不加。

Revision ID: b8e3f1a5d6c2
Revises: d2f8a6c4b1e3
Create Date: 2026-10-29 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b8e3f1a5d6c2'
down_revision: Union[str, Sequence[str], None] = 'd2f8a6c4b1e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "report_plans"
_COLUMN = "metric_snapshot_json"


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

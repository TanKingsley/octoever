"""`semantic_metrics` 增加 `time_column` / `group_columns`（A3 口径的时间与分组）

📐 设计：`docs/domain-capability-roadmap.md` §4.1（A3）。

## 为什么口径要声明时间列

执行器 `build_metric_sql` 的 `time_range` **必须点名一个时间列**，而 `Metric`
此前没有这个字段 ⇒「上个月事故起数」结构上表达不出来，只能回落让模型自由写
（同一个问题两次问，SQL 可以不一样）。声明后指标优先才能带上时间区间。

## 为什么分组是「列名白名单」而不是表达式

`group_columns` 只存**列名**，由执行器的 `col()` 逐项校验（必须落在
`default_table` 的列上，且该列已被列级权限裁过）。⛔ 别在这里存表达式或别名：
存表达式等于开出第二条 SQL 生成路径。

## 幂等

MySQL 没有 `ADD COLUMN IF NOT EXISTS` ⇒ 先自省现有列再决定加不加；
表不存在（全新库走 `create_all`）时直接跳过。

Revision ID: f0e1d2c3b4a5
Revises: b7c1d2e3f4a5
Create Date: 2026-10-25 21:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f0e1d2c3b4a5'
down_revision: Union[str, Sequence[str], None] = 'b7c1d2e3f4a5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "semantic_metrics"
#: ⚠️ 类型必须与 `models/semantic.py` 逐字一致（`test_both_legs_*` 类用例会比对列集合）。
_COLS = (
    ("time_column", sa.String(length=128)),
    ("group_columns", sa.JSON()),
)


def _existing_cols() -> set[str]:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if _TABLE not in set(insp.get_table_names()):
        return set()
    return {c["name"] for c in insp.get_columns(_TABLE)}


def upgrade() -> None:
    have = _existing_cols()
    if not have:  # 表还不存在 ⇒ 全新库，由模型 create_all 负责
        return
    with op.batch_alter_table(_TABLE) as batch:
        for name, type_ in _COLS:
            if name not in have:
                batch.add_column(sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    have = _existing_cols()
    with op.batch_alter_table(_TABLE) as batch:
        for name, _type in _COLS:
            if name in have:
                batch.drop_column(name)

"""`nl2sql_eval_items` 增加指标命中两列（A2 指标优先）

📐 设计：`docs/domain-capability-roadmap.md` §4.1 第 3 条。

## 为什么是两列而不是一列

- `metric_hit`：这条问题**命中**了语义指标吗（`pipeline` 的 `metric_hit` 非空）；
- `metric_first`：这条 SQL **由口径直接生成**了吗（未调用模型）。

「命中」与「采用」是两个不同的问题：命中率高但采用率低，说明判定闸门太严
（多半是时间表达或维度意图那两条把绝大多数问句挡在门外）；采用率高但正确率低，
说明口径本身有问题。合成一列就永远分不清这两件事。

## 🔴 两列都可空（三态）

旧批次没有这两列 ⇒ NULL。命中率的**分母只能是"记录过这一列"的条目**，
⛔ 别把 NULL 当 False —— 否则历史批次会把新指标拉成 0（与 `accuracy`
「分母 0 ⇒ None，不给 0」同一条纪律）。

## 幂等

MySQL 没有 `ADD COLUMN IF NOT EXISTS` ⇒ 先自省现有列再决定加不加；
表不存在（全新库走 `create_all`）时直接跳过。

Revision ID: b7c1d2e3f4a5
Revises: d2e3f4a5b6c8
Create Date: 2026-10-25 20:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b7c1d2e3f4a5'
down_revision: Union[str, Sequence[str], None] = 'd2e3f4a5b6c8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "nl2sql_eval_items"
_COLS = ("metric_hit", "metric_first")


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
        for col in _COLS:
            if col not in have:
                batch.add_column(sa.Column(col, sa.Boolean(), nullable=True))


def downgrade() -> None:
    have = _existing_cols()
    with op.batch_alter_table(_TABLE) as batch:
        for col in _COLS:
            if col in have:
                batch.drop_column(col)

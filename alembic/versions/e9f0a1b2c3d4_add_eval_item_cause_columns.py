"""`nl2sql_eval_items` 增加失败归因与术语命中三列（O-13 / O-10#4）

📐 设计：`docs/pending-worklist.md` §O-13（与 §O-10 第 4 条合并做）。

## 为什么归因要落库而不是临时算

评估的价值在于**跨批次比**：同一批用例今天归成 `hallucination`、改完字段标注后
应该变成正确。归因只在内存里算，历史批次就没有这一列 ⇒ 「改完到底有没有用」
永远答不出来（NULL 三态纪律：旧批次 = 未知，⛔ 别当「不是幻觉」）。

## 三列的语义

- `cause`：单归因，`recall_miss` / `hallucination` / `exec_error` /
  `result_mismatch` / `unknown`；`''`/NULL = 这条没失败或旧行。
  🔴 schema 内省降级时**必须** `unknown` —— 降级会让真表被判「不存在」，
  此时判 `recall_miss` 会把人引去加同义词（O-6 / O-13 的核心风险）。
- `cause_detail`：给人看的一句话（含降级原因 / 报错摘要）。
- `semantic_terms`：语义层术语命中数。**三态**：0 = 匹配不到（去看语义层）、
  >0 = 命中、NULL = 未知（解析失败或旧批次）。⛔ 别把 NULL 当 0。

## 幂等

MySQL 没有 `ADD COLUMN IF NOT EXISTS` ⇒ 先自省现有列再决定加不加；
表不存在（全新库走 `create_all`）时直接跳过。
create_all 模式的部署另有 `models/utilities.py::ensure_nl2sql_eval_tables` 兜底。

Revision ID: e9f0a1b2c3d4
Revises: f0e1d2c3b4a5
Create Date: 2026-10-26 05:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e9f0a1b2c3d4'
down_revision: Union[str, Sequence[str], None] = 'f0e1d2c3b4a5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "nl2sql_eval_items"
_COLS = (
    ("cause", sa.String(length=32)),
    ("cause_detail", sa.String(length=255)),
    ("semantic_terms", sa.Integer()),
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

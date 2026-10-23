"""口径治理（P1a）：`semantic_metrics` 加 `owner` / `version` 两列

📐 设计见 `docs/data-governance-product-design.md` §6：

- 只加两个台账字段（`owner` / `version`），**⛔ 不进提示词**；
- **可空、无默认值**：NULL = 没填，⛔ 不要 DEFAULT ''；
- 用户服务器是 **create_all 模式**（没有 `alembic_version`）⇒ 那边真正生效的是
  `models/semantic.py::ensure_semantic_metric_standard_columns`，本迁移只服务
  走了迁移路径的库。两处必须同批，漏一条就是「本地绿、服务器 500」。

## ⚠️ 幂等守卫

`init_meta_db()` 会先按模型把新列建好；这里必须先自省再 ALTER，否则升级撞
"duplicate column name"。

Revision ID: d1e2f3a4b5c7
Revises: c9d0e1f2a3b4
Create Date: 2026-10-23 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'd1e2f3a4b5c7'
down_revision: Union[str, Sequence[str], None] = 'c9d0e1f2a3b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "semantic_metrics"
_COLS = (("owner", sa.String(64)), ("version", sa.String(32)))


def _column_names(table: str) -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    existing = _column_names(_TABLE)
    for name, type_ in _COLS:
        if name not in existing:
            op.add_column(_TABLE, sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    # SQLite 不支持 DROP COLUMN（老版本）⇒ 尽量降级，失败不抛出会掩盖问题，所以照做。
    existing = _column_names(_TABLE)
    for name, _ in _COLS:
        if name in existing:
            op.drop_column(_TABLE, name)

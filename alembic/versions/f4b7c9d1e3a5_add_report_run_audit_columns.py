"""`report_runs` 补审计三列（批 A：「审计详情」弹窗的数据源）

📐 背景：PRD §5.7 / §8 —— 报告审计详情要能看「告警 & 缺口 / LLM 调用记录 / spec 快照」。
S1 只落了三列期次与 `sections_json`（逐槽位证据），这三块**从来没落过库**。

## 两条腿（与本目录其它报告表迁移同一条纪律）

- 本地元库 **alembic 托管** ⇒ 这条迁移加列；
- 服务器是 **create_all 模式**（`create_all` 不会给**已存在**的表加列）⇒
  `models/report.py::ensure_report_runs_columns()` 在启动时补，那个函数里同批加了这三列。
  只改一边 ⇒ 服务器上升级完只会得到「列不存在」的 500，而本地全绿。

## 为什么这三列**可空**（与期次三列的 `NOT NULL DEFAULT ''` 刻意不同）

`NULL` = 这一版之前跑的运行记录，当初就没有采；`'[]'` / `'{}'` = 跑了、采了、是空的。
两者在界面上是两句话（「本次未记录」vs「本次 0 条」），合成一个状态就是一句谎。

## 幂等

启动兜底可能先于迁移把列加好 ⇒ 加列前先自省列名。

Revision ID: f4b7c9d1e3a5
Revises: a9c1e3f5b7d2
Create Date: 2026-10-29 23:30:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f4b7c9d1e3a5'
down_revision: str | Sequence[str] | None = 'a9c1e3f5b7d2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "report_runs"

_COLUMNS = ("gaps_json", "llm_calls_json", "spec_snapshot_json")


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _TABLE not in set(inspector.get_table_names()):
        return
    existing = {c["name"] for c in inspector.get_columns(_TABLE)}
    for name in _COLUMNS:
        if name not in existing:
            op.add_column(_TABLE, sa.Column(name, sa.Text(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _TABLE not in set(inspector.get_table_names()):
        return
    existing = {c["name"] for c in inspector.get_columns(_TABLE)}
    for name in reversed(_COLUMNS):
        if name in existing:
            op.drop_column(_TABLE, name)

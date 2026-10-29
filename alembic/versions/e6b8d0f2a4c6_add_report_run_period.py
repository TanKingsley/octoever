"""`report_runs` 加期次三列（S1）

📐 背景：`docs/report-pipeline-design.md` §3 G3 / §5 S1。

`period` 原先只是一个字符串**直通标题**，且**只有 `/generate` 一条路传**
⇒ 定期任务与 Agent 工具都不传，标题恒落「本期」；正文与证据链里也没有任何一处
写明覆盖时间段。三列一起加：只存标签时「这一期覆盖哪段」仍要人换算，
只存起止时日志里那行又认不出是哪一期。

## 两条腿（与本目录其它报告表迁移同一条纪律）

- 本地元库 **alembic 托管** ⇒ 这条迁移加列；
- 服务器是 **create_all 模式**（`report_runs` 已存在时 `ensure_report_runs_table`
  直接返回，**不会**加列）⇒ 由 `models/report.py::ensure_report_runs_columns()`
  在启动期自省后 `ALTER TABLE` 兜底。
  🔴 只在迁移里加 = 服务器上升级完直接 500，而本地全绿。

## 幂等

MySQL 的 `ADD COLUMN` 没有跨方言的 `IF NOT EXISTS` ⇒ 先自省列名再决定加不加
（启动兜底会先把列补上，迁移随后跑也必须安全）。

Revision ID: e6b8d0f2a4c6
Revises: d4a7c2e9f1b8
Create Date: 2026-10-29 20:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e6b8d0f2a4c6'
down_revision: str | Sequence[str] | None = 'd4a7c2e9f1b8'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "report_runs"
_COLUMNS = (
    ("period_label", sa.String(64)),
    ("period_start", sa.String(10)),
    ("period_end", sa.String(10)),
)


def _columns() -> set[str] | None:
    """表里的列名；**表不存在返回 `None`**（与"列表为空"区分开）。"""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _TABLE not in set(inspector.get_table_names()):
        return None
    return {c["name"] for c in inspector.get_columns(_TABLE)}


def upgrade() -> None:
    have = _columns()
    if have is None:
        return
    for name, type_ in _COLUMNS:
        if name in have:
            continue
        # ⚠️ `server_default=''` 必须带：老行不能是 NULL（NOT NULL 列在 MySQL
        # 严格模式下不给默认值会被直接拒绝）。
        op.add_column(_TABLE, sa.Column(name, type_, nullable=False, server_default=""))


def downgrade() -> None:
    have = _columns()
    if have is None:
        return
    for name, _type in _COLUMNS:
        if name in have:
            op.drop_column(_TABLE, name)

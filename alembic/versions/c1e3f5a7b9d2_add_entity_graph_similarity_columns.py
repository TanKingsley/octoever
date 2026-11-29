"""add S5 similarity columns to `entity_graph_runs` + `members` to cluster decisions

Revision ID: c1e3f5a7b9d2
Revises: c2d4e6f8a0b1

🔴 只加列、不回填：
- `similarity_evaluated` 可空 —— 老行 = `NULL` = 没跑过串并（开关此前默认关），
  ⛔ 回填 `False`（那会把「没跑」读成「跑了但 0 个簇」）；
- `similarity_clusters/cases` 默认 0、`similarity_degraded` 默认空串，与"没跑"一致；
- 处置表 `members` 默认空串 = 没记成员（老的确认/排除行），⛔ 回填假成员。

⚠️ 两张表都可能不存在（旧库/半升级）：先自省，缺表就跳过（`ensure_*` 是另一条腿）。
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c1e3f5a7b9d2"
down_revision = "c2d4e6f8a0b1"
branch_labels = None
depends_on = None

_RUNS = "entity_graph_runs"
_DECISIONS = "entity_graph_cluster_decisions"
_RUN_COLS = [
    ("similarity_evaluated", sa.Boolean(), True),
    ("similarity_clusters", sa.Integer(), False),
    ("similarity_cases", sa.Integer(), False),
    ("similarity_degraded", sa.String(length=32), False),
]


def _columns(bind, table: str) -> set[str] | None:
    insp = sa.inspect(bind)
    if table not in insp.get_table_names():
        return None
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    cols = _columns(bind, _RUNS)
    if cols is not None:
        for name, col_type, nullable in _RUN_COLS:
            if name in cols:
                continue
            kwargs = {"nullable": True} if nullable else {
                "nullable": False,
                "server_default": "0" if isinstance(col_type, sa.Integer) else ""}
            op.add_column(_RUNS, sa.Column(name, col_type, **kwargs))
    dcols = _columns(bind, _DECISIONS)
    if dcols is not None and "members" not in dcols:
        op.add_column(_DECISIONS, sa.Column("members", sa.Text(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    cols = _columns(bind, _RUNS) or set()
    for name, _t, _n in _RUN_COLS:
        if name in cols:
            with op.batch_alter_table(_RUNS) as batch:
                batch.drop_column(name)
    dcols = _columns(bind, _DECISIONS) or set()
    if "members" in dcols:
        with op.batch_alter_table(_DECISIONS) as batch:
            batch.drop_column("members")

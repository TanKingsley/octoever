"""NL2SQL 标注队列：建 `nl2sql_eval_reviews` 表

📐 设计理由见 `models/nl2sql_eval.py`（「第五张表」一节）：只存**决定**，不复制候选。

## ⚠️ 幂等守卫

本仓库生产是 **create_all 模式**（无 `alembic_version` 表）：`init_meta_db()` 会先按模型
把表建出来。那时这里的 `op.create_table` 必须跳过，否则升级直接撞 "table already exists"。
索引单独幂等补（更早的建表路径可能缺索引）。

⚠️ 本表**没有 FK / 没有 CASCADE**（全仓一致）。

MySQL / SQLite 均可跑。

Revision ID: c9d0e1f2a3b4
Revises: f7a8b9c0d1e2
Create Date: 2026-10-23 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'c9d0e1f2a3b4'
down_revision: Union[str, Sequence[str], None] = 'f7a8b9c0d1e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_MYSQL_KW = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

_TABLE = "nl2sql_eval_reviews"
_INDEXES = (
    ("ix_nl2sql_eval_reviews_tenant", ["tenant_id", "source", "created_at"]),
    ("ix_nl2sql_eval_reviews_source", ["source", "source_id"]),
)


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _index_names(table: str) -> set:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def _create_index(table: str, name: str, cols: list) -> None:
    if name in _index_names(table):
        return
    op.create_index(name, table, cols)


def upgrade() -> None:
    if not _has_table(_TABLE):
        op.create_table(
            _TABLE,
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(32), nullable=False),
            sa.Column("source", sa.String(16), nullable=False),
            sa.Column("source_id", sa.String(32), nullable=False),
            sa.Column("decision", sa.String(16), nullable=False),
            sa.Column("case_id", sa.String(32), nullable=False),
            sa.Column("expected_sql", sa.Text(), nullable=False),
            sa.Column("note", sa.Text(), nullable=False),
            sa.Column("reviewed_by", sa.String(64), nullable=False),
            sa.Column("reviewed_at", sa.DateTime(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            **_MYSQL_KW,
        )
    for name, cols in _INDEXES:
        _create_index(_TABLE, name, cols)


def downgrade() -> None:
    if _has_table(_TABLE):
        op.drop_table(_TABLE)

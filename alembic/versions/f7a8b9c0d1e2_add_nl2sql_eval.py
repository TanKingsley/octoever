"""NL2SQL 效果评估：建 `nl2sql_eval_sets / cases / runs / items` 四张表

📐 设计理由见 `models/nl2sql_eval.py` 抬头（为什么另立四表、为什么不入 TTL）。

## ⚠️ 幂等守卫

本仓库生产是 **create_all 模式**（无 `alembic_version` 表）：`init_meta_db()` 会先按模型
把表建出来。那时这里的 `op.create_table` 必须跳过，否则升级直接撞 "table already exists"
（更早的版本还可能是 create_all 建表、索引缺一份 ⇒ 索引单独幂等补）。

⚠️ 四张表**没有 FK / 没有 CASCADE**（全仓一致）：删评估集走显式 DELETE。

MySQL / SQLite 均可跑。

Revision ID: f7a8b9c0d1e2
Revises: d1c2b3a4e5f6
Create Date: 2026-10-22 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'f7a8b9c0d1e2'
down_revision: Union[str, Sequence[str], None] = 'd1c2b3a4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_MYSQL_KW = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _index_names(table: str) -> set:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def _create_index(table: str, name: str, cols: list, unique: bool = False) -> None:
    if name in _index_names(table):
        return
    op.create_index(name, table, cols, unique=unique)


def upgrade() -> None:
    if not _has_table("nl2sql_eval_sets"):
        op.create_table(
            "nl2sql_eval_sets",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(32), nullable=False),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("note", sa.Text(), nullable=False),
            sa.Column("datasource_id", sa.String(64), nullable=True),
            sa.Column("db_name", sa.String(128), nullable=True),
            sa.Column("db_names", sa.JSON(), nullable=True),
            sa.Column("created_by", sa.String(64), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            **_MYSQL_KW,
        )
    _create_index("nl2sql_eval_sets", "ix_nl2sql_eval_sets_tenant",
                  ["tenant_id", "created_at"])

    if not _has_table("nl2sql_eval_cases"):
        op.create_table(
            "nl2sql_eval_cases",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(32), nullable=False),
            sa.Column("set_id", sa.String(32), nullable=False),
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("question", sa.Text(), nullable=False),
            sa.Column("expected_sql", sa.Text(), nullable=False),
            sa.Column("note", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            **_MYSQL_KW,
        )
    _create_index("nl2sql_eval_cases", "ix_nl2sql_eval_cases_set", ["set_id", "seq"])

    if not _has_table("nl2sql_eval_runs"):
        op.create_table(
            "nl2sql_eval_runs",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(32), nullable=False),
            sa.Column("set_id", sa.String(32), nullable=False),
            sa.Column("username", sa.String(64), nullable=False),
            sa.Column("label", sa.String(128), nullable=False),
            sa.Column("config_snapshot", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("total_items", sa.Integer(), nullable=False),
            sa.Column("done_items", sa.Integer(), nullable=False),
            sa.Column("summary", sa.JSON(), nullable=True),
            sa.Column("error", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("finished_at", sa.DateTime(), nullable=True),
            **_MYSQL_KW,
        )
    _create_index("nl2sql_eval_runs", "ix_nl2sql_eval_runs_set", ["set_id", "created_at"])
    _create_index("nl2sql_eval_runs", "ix_nl2sql_eval_runs_tenant",
                  ["tenant_id", "created_at"])

    if not _has_table("nl2sql_eval_items"):
        op.create_table(
            "nl2sql_eval_items",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(32), nullable=False),
            sa.Column("run_id", sa.String(32), nullable=False),
            sa.Column("case_id", sa.String(32), nullable=False),
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("question", sa.Text(), nullable=False),
            sa.Column("expected_sql", sa.Text(), nullable=False),
            sa.Column("sql", sa.Text(), nullable=False),
            sa.Column("validation_errors", sa.JSON(), nullable=True),
            sa.Column("exec_ok", sa.Boolean(), nullable=True),
            sa.Column("row_count", sa.Integer(), nullable=False),
            sa.Column("truncated", sa.Boolean(), nullable=False),
            sa.Column("from_cache", sa.Boolean(), nullable=False),
            sa.Column("expected_ok", sa.Boolean(), nullable=True),
            sa.Column("expected_row_count", sa.Integer(), nullable=False),
            sa.Column("result_match", sa.Boolean(), nullable=True),
            sa.Column("cols_match", sa.Boolean(), nullable=True),
            sa.Column("match_detail", sa.String(255), nullable=False),
            sa.Column("confidence", sa.Integer(), nullable=True),
            sa.Column("usage", sa.JSON(), nullable=True),
            sa.Column("elapsed_ms", sa.Integer(), nullable=False),
            sa.Column("error", sa.Text(), nullable=False),
            sa.Column("rating", sa.String(8), nullable=False),
            sa.Column("rated_by", sa.String(64), nullable=False),
            sa.Column("rated_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            **_MYSQL_KW,
        )
    _create_index("nl2sql_eval_items", "ix_nl2sql_eval_items_run",
                  ["run_id", "created_at"])


def downgrade() -> None:
    for table in ("nl2sql_eval_items", "nl2sql_eval_runs",
                  "nl2sql_eval_cases", "nl2sql_eval_sets"):
        if _has_table(table):
            op.drop_table(table)

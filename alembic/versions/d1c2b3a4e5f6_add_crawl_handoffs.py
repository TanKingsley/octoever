"""爬虫 → 提取联动事件：建 `crawl_handoffs` 一张表

📐 权威稿：`docs/archive/crawl-extraction-handoff-plan.md`（§1 表结构、§2 触发条件、§2.3 施工红线）。

## 🔴 唯一键里为什么是 `snapshot_id` 而不是 `round_id`

`persist_crawl_results(..., task_id=str(run_id))` 传的是连续任务的**常驻父行 id**，
同一父行下每一轮的 `run_id` 完全相同；而 `round_id` 虽然存在，**没有传给 persist**。
⇒ 能分开"这一轮"的只有每轮一份的版本快照 ⇒ 唯一键取
`(tenant_id, source_id, run_id, snapshot_id, extraction_task_id)`。

## ⚠️ 幂等守卫

运行期 `init_meta_db()` 在 **create_all 模式**（无 `alembic_version` 表）下会按模型建表，
本仓库用户服务器正是这种模式。那条腿先建过时，这里的 `op.create_table` 必须跳过，
否则升级直接撞 "table already exists"。

⚠️ 本表**没有 FK / 没有 CASCADE**（全仓一致）：事件按 TTL 自然过期，不参与删源级联。

MySQL / SQLite 均可跑。

Revision ID: d1c2b3a4e5f6
Revises: c0d1e2f3a4b5
Create Date: 2026-10-22 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'd1c2b3a4e5f6'
down_revision: Union[str, Sequence[str], None] = 'c0d1e2f3a4b5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_H = "crawl_handoffs"

_MYSQL_KW = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _index_names(table: str) -> set:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def _create_index(table: str, name: str, cols: list, unique: bool = False) -> None:
    """幂等建索引：表已存在但索引缺（create_all 早期版本建的）时这条腿要能补上。"""
    if name in _index_names(table):
        return
    op.create_index(name, table, cols, unique=unique)


def upgrade() -> None:
    if not _has_table(_H):
        op.create_table(
            _H,
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("source_id", sa.String(32)),
            sa.Column("source_name", sa.String(128)),
            # ⚠️ 连续任务：这里存的是**常驻父行 id**，⛔ 不是轮次游标
            sa.Column("run_id", sa.String(32)),
            sa.Column("snapshot_id", sa.Integer()),
            sa.Column("target_table", sa.String(128)),
            sa.Column("datasource_id", sa.String(64)),
            sa.Column("rows_new", sa.Integer()),
            sa.Column("rows_updated", sa.Integer()),
            sa.Column("rows_skipped", sa.Integer()),
            sa.Column("status", sa.String(20)),
            sa.Column("extraction_task_id", sa.String(32)),
            sa.Column("claim_token", sa.String(32)),
            sa.Column("attempts", sa.Integer(), server_default="0"),
            sa.Column("claimed_at", sa.DateTime()),
            sa.Column("finished_at", sa.DateTime()),
            sa.Column("reason", sa.String(255)),
            sa.Column("created_at", sa.DateTime()),
            sa.Column("updated_at", sa.DateTime()),
            **_MYSQL_KW,
        )
    _create_index(_H, "uq_crawl_handoff_unit",
                  ["tenant_id", "source_id", "run_id", "snapshot_id", "extraction_task_id"],
                  unique=True)
    _create_index(_H, "ix_crawl_handoff_tenant_status", ["tenant_id", "status", "id"])
    _create_index(_H, "ix_crawl_handoff_task_status",
                  ["tenant_id", "extraction_task_id", "status", "id"])


def downgrade() -> None:
    if _has_table(_H):
        op.drop_table(_H)

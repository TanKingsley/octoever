"""新建 `semantic_revisions`（语义层草稿 / 审核 / 快照 / 回滚，O-7 后半 + O-8）

📐 设计：`docs/semantic-change-review-design.md` §3.1。

## 为什么是**新表**而不是给正式三表加 `status` 列

加了 `status` 列之后，每条读路径（resolver 拼提示词、GET /semantic、导出、体检）
都必须记得过滤「草稿」；漏一处就是**草稿进了提示词且零报错**。独立表让待审改动
天然不可见：resolver 只遍历 `store.terms/metrics/relations`。

## 两条腿

- 本地元库是 **alembic 托管** ⇒ 这条迁移建表；
- 用户服务器是 **create_all 模式**（没有 `alembic_version`）⇒ 由
  `models/__init__.py` 的 `from . import semantic` 自动带进 `Base.metadata` 建表。
  ⚠️ 两个模式**都要**成立，别只写一条。

## 幂等

MySQL 没有 `CREATE TABLE IF NOT EXISTS` 的跨方言保证 ⇒ 先自省表名；
表已存在（全新库已由 create_all 建好）就直接跳过。

Revision ID: a3c4d5e6f7b8
Revises: e9f0a1b2c3d4
Create Date: 2026-10-26 15:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a3c4d5e6f7b8'
down_revision: Union[str, Sequence[str], None] = 'e9f0a1b2c3d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "semantic_revisions"


def _has_table() -> bool:
    bind = op.get_bind()
    return _TABLE in set(sa.inspect(bind).get_table_names())


def upgrade() -> None:
    if _has_table():
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("entity_kind", sa.String(length=16), nullable=False),
        sa.Column("entity_id", sa.String(length=8), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        # 目标全量（不是 diff）；delete 时是 {}，before 仍有旧值
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("before", sa.JSON(), nullable=True),
        sa.Column("batch_id", sa.String(length=32), nullable=True),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="ui"),
        sa.Column("note", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("submitted_by", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("submitted_at", sa.DateTime(), nullable=True),
        sa.Column("reviewed_by", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("review_note", sa.String(length=512), nullable=False, server_default=""),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index(f"ix_{_TABLE}_tenant_id", _TABLE, ["tenant_id"])
    op.create_index(f"ix_{_TABLE}_entity_id", _TABLE, ["entity_id"])
    op.create_index(f"ix_{_TABLE}_status", _TABLE, ["status"])


def downgrade() -> None:
    if not _has_table():
        return
    for name in (f"ix_{_TABLE}_tenant_id", f"ix_{_TABLE}_entity_id", f"ix_{_TABLE}_status"):
        op.drop_index(name, table_name=_TABLE)
    op.drop_table(_TABLE)

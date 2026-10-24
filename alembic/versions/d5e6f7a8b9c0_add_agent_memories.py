"""长期记忆（批 1）：建 `agent_memories` 一张表

📐 权威稿：`docs/archive/agent-long-term-memory-design.md`（§4.2 / §4.3 定形状，§4.4 定来源语义）。

## 🔴 幂等守卫：`ensure_agent_memory_table` 可能已经建过

运行期 `init_meta_db()` **无条件**跑那条兜底腿（「重启了新代码但没跑迁移」是常态），
那时这次 upgrade 必须**静默跳过**，否则 `op.create_table` 直接撞 "table already exists"。
⚠️ 这个场景在本表上**尤其容易发生**：记忆的读写两条路都是**fail-quiet**的
（§6.1：抽取失败不许冒泡），所以"表不存在"与"今天还没抽到记忆"在生产上**长得一样**
⇒ 这条迁移的报错会出现在**启动时**，而单跑迁移的开发机上永远看不到。

⚠️ **没有 FK / 没有 CASCADE**，理由与 `models/agent.py` 顶部**逐字相同**：
`ensure_*` 兜底是逐表 `__table__.create`，父表不存在时 MySQL 上 FK 直接报错；
且 SQLite 默认 `PRAGMA foreign_keys=OFF` ⇒ 依赖级联的用例是**空用例**。
🔴 本表还多一条自己的理由：`source_conversation_ids` 指向的会话行**会被 TTL 删掉**
（`agent/retention.py` 第 ③ 条）⇒ 它**本来就不该**是外键（见 `models/agent_memory.py`）。

📌 本表**不入 TTL**（与 `agent_eval_*` 同款）：`retention.py` 的清理是**逐表点名**的
（⛔ 不是按表名前缀扫），所以这里**不需要**任何"排除"代码；真正要防的是
「日后有人以为忘了加、顺手把它挂进第 ③ 条」—— 记忆是**长期资产**，
被 30 天口径清掉 = 这个功能归零。要清理必须**单独定口径**。

MySQL / SQLite 均可跑。

Revision ID: d5e6f7a8b9c0
Revises: c3d4e5f6a7b8
Create Date: 2026-10-06 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'd5e6f7a8b9c0'
down_revision: Union[str, Sequence[str], None] = 'c3d4e5f6a7b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_MEM = "agent_memories"

# 🔴 索引名**逐字**取自模型（`index=True` 一处 + `__table_args__` 两处）：
# 兜底腿走 `__table__.create`（自动建同名索引），这条腿手工建 ⇒ 两条腿必须同构。
# ⚠️ 照模型数，⛔ 别照 `__table_args__` 数 —— `tenant_id` 的索引来自列上的
# `index=True`，它**不在** `__table_args__` 里，漏掉就是两条腿分叉。
_IDX = (
    ("ix_agent_memories_tenant_id", ["tenant_id"]),
    ("ix_agent_memories_tenant_user", ["tenant_id", "username"]),
    ("ix_agent_memories_tenant_user_hash",
     ["tenant_id", "username", "content_hash"]),
)

_MYSQL_KW = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _index_names(table: str) -> set:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def _create_index(table: str, name: str, cols: list) -> None:
    """幂等建索引。⚠️ 表已存在但索引缺（早期版本建的）时这条腿要能补上。"""
    if name in _index_names(table):
        return
    op.create_index(name, table, cols)


def upgrade() -> None:
    if not _has_table(_MEM):
        op.create_table(
            _MEM,
            sa.Column("id", sa.String(12), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("username", sa.String(64), nullable=False),
            # 条目原文：一条**自包含的陈述句**（设计稿 §3），原样注入。
            sa.Column("content", sa.Text(), nullable=False),
            # 归一化哈希（§7 v1 去重）。🔴 **刻意不是唯一约束** ——
            # v2 的 `superseded_by` 下新旧两行哈希必然相同，唯一约束会把 v2 的路堵死。
            sa.Column("content_hash", sa.String(64), nullable=False),
            # 🔴 **列表**、**不是外键**（`source_conversation_ids` 指向的会话行会被
            # TTL 删掉，见本文件顶部）。⚠️ 可空 JSON，与模型 `mapped_column(JSON,
            # default=list)` 逐字同构 —— ⛔ 别写成 `nullable=False`：
            # `default=list` 是 **Python 侧**默认，DDL 上仍是可空列。
            sa.Column("source_conversation_ids", sa.JSON()),
            sa.Column("source_turn_seq", sa.Integer(), nullable=False),
            # v2 预留；v1 恒为 NULL。
            sa.Column("superseded_by", sa.String(12)),
            sa.Column("created_at", sa.DateTime()),
            sa.Column("updated_at", sa.DateTime()),
            **_MYSQL_KW,
        )
    _create_index(_MEM, "ix_agent_memories_tenant_id", ["tenant_id"])
    _create_index(_MEM, "ix_agent_memories_tenant_user", ["tenant_id", "username"])
    _create_index(_MEM, "ix_agent_memories_tenant_user_hash",
                  ["tenant_id", "username", "content_hash"])


def downgrade() -> None:
    if _has_table(_MEM):
        op.drop_table(_MEM)

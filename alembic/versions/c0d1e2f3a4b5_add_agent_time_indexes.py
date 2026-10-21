"""P1-8：给 agent_turns.created_at / agent_conversations.updated_at 加索引

两条查询形态各自缺索引，而**缺了不报错**，只随数据量单调变慢：

- `agent_turns` 是 append-only 的大表；按时间窗取数（保留清理、统计的「最近 N 天」）
  走 `created_at`，没有索引就是全表扫。
- `agent_conversations` 的「取当前线程」与会话列表都按
  `ORDER BY updated_at DESC, seq DESC, id DESC`（`AgentConversationStore.current`），
  没有索引就是全表 filesort。

🔴 三个落点必须**逐字同构**（本仓既有纪律，见 `models/agent.py` 里
`ix_agent_turns_conv_seq` 那段注释）：
  1. 模型 `index=True` ⇒ 新建表时自带；
  2. 本迁移 ⇒ Alembic 托管的库；
  3. `models/utilities.py::ensure_agent_time_indexes` ⇒ 「重启了新代码但没跑迁移」的库
     （`create_all` 从不给已有表补索引，那条路径**只能**靠运行期兜底）。

⚠️ 本迁移**不加列、不动数据**。DDL 用自省守卫包住：运行期兜底可能已经补过索引
（上面第 3 条），直接 `CREATE INDEX` 会撞 1061 Duplicate key name。

Revision ID: c0d1e2f3a4b5
Revises: a9b8c7d6e5f4
Create Date: 2026-10-21 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'c0d1e2f3a4b5'
down_revision: Union[str, Sequence[str], None] = 'a9b8c7d6e5f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_INDEXES = (
    ("agent_turns", "ix_agent_turns_created_at", "created_at"),
    ("agent_conversations", "ix_agent_conversations_updated_at", "updated_at"),
)


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    tables = set(insp.get_table_names())
    for table, idx, col in _INDEXES:
        if table not in tables:
            continue  # 该部署没有这张表：由建表那条腿带着索引一起建
        if idx in {i["name"] for i in insp.get_indexes(table)}:
            continue  # 运行期兜底已经补过（本仓常态：重启了新代码、迁移后跑）
        op.create_index(idx, table, [col])


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    tables = set(insp.get_table_names())
    for table, idx, _col in reversed(_INDEXES):
        if table in tables and idx in {i["name"] for i in insp.get_indexes(table)}:
            op.drop_index(idx, table_name=table)

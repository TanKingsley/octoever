"""agent_turns 补 graphs 列（这一轮 `entity_graph` 产出的**研判图**）。

## 为什么要有这一列

P2-① 把研判图谱**直接画在对话里**（`entity_graph` 工具 → SSE `entity_graph` 帧）。
实时那一遍的图来自帧；**刷新之后**只剩下 `agent_turns` 里的正文 —— 没有这一列，
刷新一次图就没了，只剩一行「查关系图谱」的工具卡，用户会以为检索失败过。

## 🔴 存整张图，⛔ 不是"存种子、刷新重跑"

列里每个对象就是工具在 `done` 帧里下发的那一份（`graph` / `legend` / `stats` /
`steps` / `brief` / `termination`）。存整张图 ⇒ 刷新前后画出来**是同一张图**；
重跑 ⇒ 多一次真实取数，两次之间数据可能已经变了，用户看到的就不是"他问那一刻"的图。

## 🔴 三态：`NULL` = 未知（不是 `[]`）

`NULL` = 没有这个信息（加这一列之前的存量行、手搓 `out` 的调用方）；
`[]` = 知道、且这一轮没有图（没调这个工具 / 调了但一帧 done 都没收到）。
⚠️ 与 `rounds` / `scenario_ids` / `skill_versions` / `charts` 逐字同款。

## 🔴 幂等守卫：`ensure_agent_turn_task_columns` 可能已经补过

运行期 `init_meta_db()` **无条件**跑那条 `ensure_*` 腿（「重启了新代码但没跑迁移」
是常态），那时这次 upgrade 必须**静默跳过** —— 否则撞 MySQL 1060 duplicate column。
⚠️ 表可能不存在（裸库上只跑迁移链）：那一列由 ORM 的 `create_all` 建出来
（两条腿同构），跳过是安全的。

MySQL / SQLite 均可跑。

Revision ID: 9a8b7c6d5e4f
Revises: f5d8a2c4e6b9
Create Date: 2026-11-15 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '9a8b7c6d5e4f'
down_revision: Union[str, Sequence[str], None] = 'f5d8a2c4e6b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "agent_turns"
# 与 `models/agent.py::AgentTurn.graphs` /
# `models/utilities.py::_TURN_GRAPHS_DDL` **逐字同构**（三处必须产出同样的 schema：
# `tests/test_alembic_agent_tasks_migration.py::test_both_legs_produce_the_same_schema`
# 钉的就是这条）。
_GRAPHS_DDL = ("graphs", "JSON")


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_table(_TABLE):
        return
    col, ddl = _GRAPHS_DDL
    # ← `ensure_agent_turn_task_columns` 可能已经补过
    if col not in _columns(_TABLE):
        op.execute(f"ALTER TABLE {_TABLE} ADD COLUMN {col} {ddl}")


def downgrade() -> None:
    """回退：删列。

    ⚠️ 本仓惯例：**回退版本时只回代码、别跑 downgrade** —— 这一列没有别处备份，
    删了就永久失去「那一轮的图长什么样」。
    """
    if not _has_table(_TABLE):
        return
    if "graphs" in _columns(_TABLE):
        op.execute(f"ALTER TABLE {_TABLE} DROP COLUMN graphs")

"""agent_turns 补 rounds 列（Trace 面板按轮显示「这一轮模型说了什么」）。

Trace 面板**早就**按轮分组了（标题 =「第 N 轮 · M 次调用 · 成功/失败」），但那只说得出
这一轮**干了什么**：`trace` 每行只有 `tool/iter/args/ok/elapsed_ms/summary`，
而 `summary` 是**工具输出**的摘要。**想干什么**只有模型那一轮的正文能回答，
而在此之前它**不落库** ⇒ 刷新后「为什么又开了一轮」永远无从还原。
2026-09-26 用户拍板：正文落库并在面板每轮分组里显示。

## 形状与语义（定义处 = `agent/loop.py::run_agent` 的 `rounds` 列表）

`[{"iter": 0, "text": "知识库里没查到，我改去业务库看看。"}]`

- `iter` **0 基**，与 `trace` 每行的 `iter` 同源同值（面板里 `+1` 显示）；
- **只收「要了工具的轮」**：最后那个退化轮（没要工具）的正文就是答案本身，没有轮分组可挂；
- 空正文**不入表**。

## 🔴 `NULL`（可空、无默认）而不是 `0` / `'[]'`

`max_iters` / `total_timeout_ms` 那两列用 `DEFAULT 0` 当「未知」哨兵；这一列**不沿用**：
JSON 列加不上跨库一致的 DEFAULT，而更根本的是**存量行「当时模型说了什么」本来就不存在**。
编一个 `'[]'` 会让复盘读到「每一轮模型都没说话」这个**看起来是事实**的错结论
（与那两列要消灭的「看起来精确的错数」是同一类东西）。
⇒ 读侧必须 `list(row.rounds or [])` 兜 NULL，且 `NULL`（没有这个信息）与 `[]`
（有这个信息、但每轮都没说话）是**两件事**。

⚠️ 相应地 `models/agent.py` 里那一列写成 `Mapped[list | None]` —— 写成 `Mapped[list]`
会被推导成 `NOT NULL`，而这条腿和 `ensure_*` 腿只能加出**可空**列
⇒ 两条腿不同构，且今天的用例只比**列名**，这种分歧会静默出货。

## 🔴 幂等守卫：`ensure_agent_turn_task_columns` 可能已经补过

运行期 `init_meta_db()` **无条件**跑那条 `ensure_*` 腿（「重启了新代码但没跑迁移」
是常态），那时这次 upgrade 必须**静默跳过** —— 否则撞 MySQL 1060 duplicate column。
⚠️ 本仓存量的三个补列迁移用的是**无保护**的 `op.add_column`，同样场景下会失败；
本文件不重复那个写法，存量那三个已是**登记的待办**，⛔ 不在本迁移里顺手动它们（越界）。

⚠️ 表可能不存在（裸库上只跑迁移链）：那一列由 ORM 的 `create_all` 建出来，
模型自己就带着它（两条腿同构），跳过是安全的 —— 照 `e5f6a7b8c9d0` 的写法。

MySQL / SQLite 均可跑。

Revision ID: f1a2b3c4d5e6
Revises: b8c9d0e1f2a3
Create Date: 2026-09-26 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'f1a2b3c4d5e6'
down_revision: Union[str, Sequence[str], None] = 'b8c9d0e1f2a3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "agent_turns"
# 与 `models/agent.py::AgentTurn.rounds` /
# `models/utilities.py::_TURN_ROUNDS_DDL` **逐字同构**
# （两条腿必须产出同样的 schema：`tests/test_alembic_agent_tasks_migration.py`
#  的 `test_both_legs_produce_the_same_schema` 就是在钉这条）。
_ROUNDS_DDL = ("rounds", "JSON")


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_table(_TABLE):
        return
    col, ddl = _ROUNDS_DDL
    if col not in _columns(_TABLE):     # ← `ensure_agent_turn_task_columns` 可能已经补过
        op.execute(f"ALTER TABLE {_TABLE} ADD COLUMN {col} {ddl}")


def downgrade() -> None:
    """回退：删列。

    ⚠️ 本仓惯例：**回退版本时只回代码、别跑 downgrade** —— 这一列没有别处备份，
    删了就永久失去「那一轮模型为什么又走了一步」的观测（删列后连"未知"都表达不了）。
    """
    if not _has_table(_TABLE):
        return
    if "rounds" in _columns(_TABLE):
        op.execute(f"ALTER TABLE {_TABLE} DROP COLUMN rounds")

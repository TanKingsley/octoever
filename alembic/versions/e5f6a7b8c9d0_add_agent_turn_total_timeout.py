"""agent_turns 补 total_timeout_ms 列（统计侧的「超时」判据改为按每行落库的预算）。

`max_iters` 那条腿（迁移 `bb22cc33dd44`）的**孪生列**，理由逐字相同：

`agent/stats.py` 的 `cross_check.timeout` 判据是 `elapsed_ms >= 本轮总预算`，
而在加这一列之前那个预算是**读时**从 `settings.agent_total_timeout` 取的 ⇒
管理员改一次配置，**历史行的判定语义就整体漂移**：昨天真超时的行今天变成"没超时"。
这两种结论的处置方向**相反**（一个是「预算给少了 / 该查为什么这么慢」，
一个是「正常完成」）⇒ 必须随行落库，读侧不再碰 `settings`。

## ⚠️ `0` = 未知，**刻意不回填**

加这一列之前的所有行（含「重启了新代码但没跑迁移」期间写的行）这一列是 `0`。
**不回填**是按当前配置替它们**编**一个值 —— 那会让复盘拿到一个**看起来精确的错数**，
正是这列要消灭的东西。⇒ 读侧必须把 `<= 0` 当**未知**处理：不参与比较，
并把判不了的行数报在新增的 `timeout_unknown` 里（与 `iters_unknown` 同款）。

## 🔴 幂等守卫：`ensure_agent_turn_task_columns` 可能已经补过

运行期 `init_meta_db()` **无条件**跑那条 `ensure_*` 腿（「重启了新代码但没跑迁移」
是常态），那时这次 upgrade 必须**静默跳过** —— 否则撞 MySQL 1060 duplicate column。
⚠️ 本仓存量的三个补列迁移用的是**无保护**的 `op.add_column`，同样场景下会失败；
本文件不重复那个写法，存量那三个已是**登记的待办**，⛔ 不在本迁移里顺手动它们（越界）。

⚠️ 表可能不存在（裸库上只跑迁移链）：那这一列由 ORM 的 `create_all` 建出来，
模型自己就带着它（两条腿同构），跳过是安全的 —— 照 `d4e5f6a7b8c9` 的写法。

MySQL / SQLite 均可跑。

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-09-26 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'e5f6a7b8c9d0'
down_revision: Union[str, Sequence[str], None] = 'd4e5f6a7b8c9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "agent_turns"
# 与 `models/agent.py::AgentTurn.total_timeout_ms` /
# `models/utilities.py::_TURN_TOTAL_TIMEOUT_DDL` **逐字同构**
# （两条腿必须产出同样的 schema：`tests/test_alembic_agent_tasks_migration.py`
#  的 `test_both_legs_produce_the_same_schema` 就是在钉这条）。
_TOTAL_TIMEOUT_DDL = ("total_timeout_ms", "INT NOT NULL DEFAULT 0")


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_table(_TABLE):
        return
    col, ddl = _TOTAL_TIMEOUT_DDL
    if col not in _columns(_TABLE):     # ← `ensure_agent_turn_task_columns` 可能已经补过
        op.execute(f"ALTER TABLE {_TABLE} ADD COLUMN {col} {ddl}")


def downgrade() -> None:
    """回退：删列。

    ⚠️ 本仓惯例：**回退版本时只回代码、别跑 downgrade** —— 这一列没有别处备份，
    删了就永久失去「那一轮当时的预算是多少」的观测，而那正是复盘「是不是预算给少了」
    唯一依据（删列后连"未知"都表达不了）。
    """
    if not _has_table(_TABLE):
        return
    if "total_timeout_ms" in _columns(_TABLE):
        op.execute(f"ALTER TABLE {_TABLE} DROP COLUMN total_timeout_ms")

"""agent_turns 补 charts 列（这一轮答案里那些 ```chart 围栏的**已建成 ECharts option**）。

## 为什么要有这一列

对话屏要把 ```` ```chart ```` 围栏**就地**画成图（S10b-B2）。实时那一遍的数据
来自 SSE `done` 帧；**刷新之后**那一遍只剩 `agent_turns` 里的正文 ——
没有这一列，刷新一次图就退回成一段 JSON 源码，而界面看起来"只是没画出来"。

## 🔴 存的是 option，⛔ 不是结果集

图上的每个数都出自同一次 run 里 `sql_query` 的**真实行**，而 option 是平台用
`utils/chart_spec.build_option()` 拼的（模型只给了列名映射 `{"type","x","series"}`）。
存 option ⇒ 刷新前后**画出来是同一张图**；存结果集 ⇒ 服务端每次刷新都要重算一遍，
而且多了一份"看起来像答案"的数据副本，迟早会有人把它当事实读。

## 🔴 三态：`NULL` = 未知（不是 `[]`）

`NULL` = 没有这个信息（加这一列之前的存量行、手搓 `out` 的调用方）；
`[]` = 知道、且这一轮没有可画的图（没写围栏 / 写了但画不出来）。
⚠️ 与 `rounds` / `scenario_ids` / `skill_versions` 逐字同款。

🔴 与 `scenario_ids` **不同的一点**：那一列"只采集不读"（没有生产消费者），
本列**当下就有读面**（前端内联渲染）⇒ `_turn_dict` 里**必须有它**。

## 🔴 幂等守卫：`ensure_agent_turn_task_columns` 可能已经补过

运行期 `init_meta_db()` **无条件**跑那条 `ensure_*` 腿（「重启了新代码但没跑迁移」
是常态），那时这次 upgrade 必须**静默跳过** —— 否则撞 MySQL 1060 duplicate column。
⚠️ 表可能不存在（裸库上只跑迁移链）：那一列由 ORM 的 `create_all` 建出来
（两条腿同构），跳过是安全的。

MySQL / SQLite 均可跑。

Revision ID: e3f4a5b6c7d8
Revises: d1e2f3a4b5c7
Create Date: 2026-10-23 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'e3f4a5b6c7d8'
down_revision: Union[str, Sequence[str], None] = 'd1e2f3a4b5c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "agent_turns"
# 与 `models/agent.py::AgentTurn.charts` /
# `models/utilities.py::_TURN_CHARTS_DDL` **逐字同构**（三处必须产出同样的 schema：
# `tests/test_alembic_agent_tasks_migration.py::test_both_legs_produce_the_same_schema`
# 钉的就是这条）。
_CHARTS_DDL = ("charts", "JSON")


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_table(_TABLE):
        return
    col, ddl = _CHARTS_DDL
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
    if "charts" in _columns(_TABLE):
        op.execute(f"ALTER TABLE {_TABLE} DROP COLUMN charts")

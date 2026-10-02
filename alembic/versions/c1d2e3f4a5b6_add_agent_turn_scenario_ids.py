"""agent_turns 补 scenario_ids 列（**归因列**：这一轮模型实际看见了哪几条「方案」）。

## 为什么要有这一列

「这条方案到底好不好用」这个问题，在今天**答不出来** —— 不是评估口径没写，
而是**分组的键不存在**：`scenario_ids` 在此之前只活在租户配置
（`agent_config["scenario_ids"]`）里，而那是**读时解析**的（`loop.py` 每轮现读）。
⇒ 管理员改一次勾选，**所有历史任务都会被按新配置解释**，等于给过去编一个归因。
统计面能给出窗口内的完成率 / 轮次 / 耗时，却分不出哪些轮次装了方案 A。

⇒ 随行落库，读侧不再碰配置。**这是「效果评估」那条链路的硬前置**，
且它**不依赖运行期钩子**（路线图 §3.4）—— 越早落越好，因为
**样本是从有这一列那天才开始积累的**，晚一天就少一天，且补不回来。

## 🔴 记的是「挂上了哪几条」，不是「管理员勾了哪几条」

取 `scenarios.mounted_ids`（与 `mount_block` **共用同一个 `_resolve`**），
⛔ 不是 `enabled_ids`：一条方案可能被模块开关、或"它引用的工具一个都没装配"
整条挡掉 ⇒ 它的指令**一个字都没进提示词**。拿意图去归因会把"根本没生效"
记成"生效了但没用"，而这两者的处置方向**相反**（一个去查装配，一个去改指令）。

## 🔴 三态：`NULL` = 未知（不是 `[]`）

`NULL` = 没有这个信息：加这一列**之前**的存量行、`run_agent` 读配置那一步炸了、
以及**从旧快照恢复**的轮次（快照里没这个键，而恢复**不重读**配置）。
`[]` = 有这个信息、且这一轮一条方案都没挂上。
⇒ 读侧必须把 `NULL` **排除**在分组之外，⛔ 不许当 `[]` 混进"没装方案"那一桶
（同 `max_iters = 0` 那条「未知 ≠ 零」的纪律：把一次读配置失败记成"没装方案"
正是这一列要消灭的那类错结论）。

⚠️ 相应地 `models/agent.py` 里那一列写成 `Mapped[list | None]` —— 写成 `Mapped[list]`
会被推导成 `NOT NULL`，而这条腿与 `ensure_*` 腿只能加出**可空**列
⇒ 两条腿不同构，且今天的用例只比**列名**，这种分歧会静默出货。

## 🔴 幂等守卫：`ensure_agent_turn_task_columns` 可能已经补过

运行期 `init_meta_db()` **无条件**跑那条 `ensure_*` 腿（「重启了新代码但没跑迁移」
是常态），那时这次 upgrade 必须**静默跳过** —— 否则撞 MySQL 1060 duplicate column。
⚠️ 本仓存量的三个补列迁移用的是**无保护**的 `op.add_column`，同样场景下会失败；
本文件不重复那个写法（存量那三个已是**登记的待办**，⛔ 不在本迁移里顺手动它们）。

⚠️ 表可能不存在（裸库上只跑迁移链）：那一列由 ORM 的 `create_all` 建出来，
模型自己就带着它（两条腿同构），跳过是安全的 —— 照 `f1a2b3c4d5e6` 的写法。

MySQL / SQLite 均可跑。

Revision ID: c1d2e3f4a5b6
Revises: b9c0d1e2f3a4
Create Date: 2026-10-02 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'c1d2e3f4a5b6'
down_revision: Union[str, Sequence[str], None] = 'b9c0d1e2f3a4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "agent_turns"
# 与 `models/agent.py::AgentTurn.scenario_ids` /
# `models/utilities.py::_TURN_SCENARIO_IDS_DDL` **逐字同构**
# （三处必须产出同样的 schema：`tests/test_alembic_agent_tasks_migration.py`
#  的 `test_both_legs_produce_the_same_schema` 就是在钉这条）。
_SCENARIO_IDS_DDL = ("scenario_ids", "JSON")


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_table(_TABLE):
        return
    col, ddl = _SCENARIO_IDS_DDL
    # ← `ensure_agent_turn_task_columns` 可能已经补过
    if col not in _columns(_TABLE):
        op.execute(f"ALTER TABLE {_TABLE} ADD COLUMN {col} {ddl}")


def downgrade() -> None:
    """回退：删列。

    ⚠️ 本仓惯例：**回退版本时只回代码、别跑 downgrade** —— 这一列没有别处备份，
    删了就永久失去「那一轮模型看见了哪几条方案」的观测。而且它是**只能向前积累**的：
    删掉之后重新加回来，中间这段时间的轮次**永远补不回来**（它们生成时没被记过）。
    """
    if not _has_table(_TABLE):
        return
    if "scenario_ids" in _columns(_TABLE):
        op.execute(f"ALTER TABLE {_TABLE} DROP COLUMN scenario_ids")

"""agent_turns 补 skill_versions 列（**版本列**：这一轮跑的是哪一版技能）。

## 为什么要有这一列

「这次改动让 Agent 变好了还是变坏了」这个问题，在今天**答不出来**——不是评估口径
没写，而是**分组的键不存在**：`agent_turns.scenario_ids`（`c1d2e3f4a5b6` 那条迁移）
只记了"挂了**哪几条**技能"，没记"**哪一版**"。

⇒ 管理员改一次技能的正文，**历史样本与新样本混在同一个 id 下**，而两件事**长得
一模一样**：改一次指令，之前的成功/失败率就再也分不出来是哪一版跑出来的。
这正是路线图 §5.1 那句「**没有版本 ⇒ 评估样本跨不了改动**」的字面含义，
也是"② 批 13 版本/分发"必须排在"③ 批 12 效果评估"**之前**的原因（依赖链不可换序）。

⚠️ **平台技能**的版本写在**代码**里 ⇒ 加一条 = 一次发版，天然有摩擦；
🔴 而**上传技能**的版本写在 `SKILL.md` 的 frontmatter、**由上传者手写** ⇒
"改了正文忘了升版本"是这一列**独有的**失效形态。挡它的闸门在**装卸侧**
（同 `(id, version)` 的内容必须一致），⛔ 不在这一列上——本列只如实记录**跑的是哪一版**。
详见 `docs/archive/agent-version-distribution-design.md` §4.2。

## 🔴 形状是 map，⛔ 不是 list

`{"<技能 id>": "<版本>"}`。`scenario_ids` 是**有序列表**、且只是"挂上的"一个子集
⇒ 若版本也存 list，两个列表的对应关系**只能靠顺序**，顺序一变（或将来任何一处重排）
**版本就串到别的技能头上**，而形状上看不出来。map 让这个错**结构上不可能**。

## 🔴 三态：`NULL` = 未知（不是 `{}`）

`NULL` = 没有这个信息：加这一列**之前**的存量行、`run_agent` 读配置那一步炸了、
以及**从旧快照恢复**的轮次（快照里没这个键，而恢复**不重读**配置）。
`{}` = 有这个信息、且这一轮一条技能都没挂上。
⇒ 读侧必须把 `NULL` **排除**在分组之外，⛔ 不许当 `{}` 混进"没挂技能"那一桶。

⚠️ **恢复路径上多一种"真实的部分未知"**：老快照里有 `scenario_ids`、没有
`skill_versions` ⇒ 这一列 `NULL` **而上一列有值**。那不是自相矛盾，是如实记录
"知道挂了哪几条、不知道它们的版本"。⛔ 别为了让两列"看起来一致"去编一个版本。

⚠️ 相应地 `models/agent.py` 里那一列写成 `Mapped[dict | None]` —— 写成 `Mapped[dict]`
会被推导成 `NOT NULL`，而这条腿与 `ensure_*` 腿只能加出**可空**列
⇒ 两条腿不同构，且今天的用例只比**列名**，这种分歧会静默出货。

## 🔴 幂等守卫：`ensure_agent_turn_task_columns` 可能已经补过

运行期 `init_meta_db()` **无条件**跑那条 `ensure_*` 腿（「重启了新代码但没跑迁移」
是常态），那时这次 upgrade 必须**静默跳过** —— 否则撞 MySQL 1060 duplicate column。
⚠️ 本仓存量的三个补列迁移用的是**无保护**的 `op.add_column`，同样场景下会失败；
本文件不重复那个写法（照 `c1d2e3f4a5b6` 那支）。

⚠️ 表可能不存在（裸库上只跑迁移链）：那一列由 ORM 的 `create_all` 建出来，
模型自己就带着它（两条腿同构），跳过是安全的 —— 照 `f1a2b3c4d5e6` 的写法。

MySQL / SQLite 均可跑。

Revision ID: d2e3f4a5b6c7
Revises: c1d2e3f4a5b6
Create Date: 2026-10-04 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'd2e3f4a5b6c7'
down_revision: Union[str, Sequence[str], None] = 'c1d2e3f4a5b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "agent_turns"
# 与 `models/agent.py::AgentTurn.skill_versions` /
# `models/utilities.py::_TURN_SKILL_VERSIONS_DDL` **逐字同构**
# （三处必须产出同样的 schema：`tests/test_alembic_agent_tasks_migration.py`
#  的 `test_both_legs_produce_the_same_schema` 就是在钉这条）。
_SKILL_VERSIONS_DDL = ("skill_versions", "JSON")


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_table(_TABLE):
        return
    col, ddl = _SKILL_VERSIONS_DDL
    # ← `ensure_agent_turn_task_columns` 可能已经补过
    if col not in _columns(_TABLE):
        op.execute(f"ALTER TABLE {_TABLE} ADD COLUMN {col} {ddl}")


def downgrade() -> None:
    """回退：删列。

    ⚠️ 本仓惯例：**回退版本时只回代码、别跑 downgrade** —— 这一列没有别处备份，
    删了就永久失去「那一轮跑的是哪一版技能」的观测。而且它是**只能向前积累**的：
    删掉之后重新加回来，中间这段时间的轮次**永远补不回来**（它们生成时没被记过）。
    """
    if not _has_table(_TABLE):
        return
    if "skill_versions" in _columns(_TABLE):
        op.execute(f"ALTER TABLE {_TABLE} DROP COLUMN skill_versions")

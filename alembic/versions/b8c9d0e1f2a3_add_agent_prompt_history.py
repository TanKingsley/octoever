"""工作台「提示词」：建 agent_prompt_history 表（快照 / 回滚）

智能调度的系统提示词是**每个空间一份**（`api/deps.py::get_aux_prompt` 用
`agent_default_<md5(tenant)[:6]>` 当模板 id），用户在调试工作台里编辑它 ——
而在加这张表之前，**编辑是不可撤销的**：`PromptTemplateStore.update()` 直接覆写
`system_prompt`，旧值不留档。提示词是"改坏了整条链路的中文语气/工具使用纪律都变"
的那种配置，一改就是全空间生效 ⇒ 必须有回滚。

## 为什么单开一张表（⛔ 不是给 `prompt_templates` 加列）

`prompt_templates` 是**问数模板库**（"当前值"语义：用户建 N 个、选一个默认）；
历史版本是**一对多**的时间序列。塞进去要么 JSON 列（没法按版本排序/分页/保留上限），
要么自链表（一张表两份语义）。⛔ 也别加 FK：删模板时历史**不该跟着消失**
（历史是审计物证，让它随被审计对象一起走是反的）。

## ⚠️ 存的是**被替换掉的旧值**，不是新值

「每次保存先给旧值留档」⇒ 回滚 = 把某一条写回去，而**回滚本身也走同一条留档路径**
（回滚可撤销，不会把当前值凭空丢掉）。⛔ 别改成存新值：那样最新一条与当前值永远重复，
而**当前值反而没有留档** —— 它才是要保护的那一个。

## 🔴 幂等守卫：`ensure_agent_prompt_history_table` 可能已经建过

运行期 `init_meta_db()` **无条件**跑那条兜底腿（「重启了新代码但没跑迁移」是常态），
那时这次 upgrade 必须**静默跳过** —— 否则 `op.create_table` 直接撞 "table already exists"。
⚠️ 注意与补列迁移的差别：这里守卫的是**整张表**，所以只需 `_has_table` 一个前置；
建表时**顺手建列上索引**（模型里 `index=True` 的两个），两条腿才同构
（`tests/test_alembic_agent_prompt_history_migration.py` 用集合比较钉这条）。

MySQL / SQLite 均可跑。

Revision ID: b8c9d0e1f2a3
Revises: e5f6a7b8c9d0
Create Date: 2026-09-26 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b8c9d0e1f2a3'
down_revision: Union[str, Sequence[str], None] = 'e5f6a7b8c9d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "agent_prompt_history"
# 🔴 与 `models/nl2sql.py::AgentPromptHistory` 的列定义**逐字同构**：
# `tpl_id` 是查询主键（历史一律按模板 id 取）、`tenant_id` 冗余存一份（`tpl_id` 里的
# 哈希**不能反解**，没有它就答不出"这行属于谁" ⇒ 不能清理、不能审计）。
# `index=True` 的两个索引由 `create_all` / `__table__.create` 建，这里手工补上同名索引。
_IDX_TPL = "ix_agent_prompt_history_tpl_id"
_IDX_TENANT = "ix_agent_prompt_history_tenant_id"


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _indexes(table: str) -> set[str]:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    """建表 + 两个列索引（各自幂等）。

    ⚠️ 两条腿**不是二选一**：兜底腿建过表时这里整段跳过；兜底腿**没**建过（裸库只跑
    迁移链）时这里建全。不存在"表在、索引缺"的中间态 —— 两种建法都在建表那一刻
    一并建索引，所以这里不必像 `ensure_agent_turn_task_columns` 那样单独补索引。
    """
    if not _has_table(_TABLE):
        op.create_table(
            _TABLE,
            sa.Column("id", sa.String(length=12), nullable=False),
            sa.Column("tpl_id", sa.String(length=64), nullable=False),
            sa.Column("tenant_id", sa.String(length=64), nullable=False),
            sa.Column("system_prompt", sa.Text(), nullable=True),
            sa.Column("author", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            mysql_engine="InnoDB", mysql_charset="utf8mb4",
        )
        op.create_index(_IDX_TPL, _TABLE, ["tpl_id"])
        op.create_index(_IDX_TENANT, _TABLE, ["tenant_id"])
        return
    # 表在但这张表是更早版本建的（理论上不存在，防守一下 —— 与补列腿同款姿势）
    existing = _indexes(_TABLE)
    if _IDX_TPL not in existing:
        op.create_index(_IDX_TPL, _TABLE, ["tpl_id"])
    if _IDX_TENANT not in existing:
        op.create_index(_IDX_TENANT, _TABLE, ["tenant_id"])


def downgrade() -> None:
    """回退：删表。

    ⚠️ 本仓惯例：**回退版本时只回代码、别跑 downgrade** —— 这张表里是提示词的唯一
    历史副本，删了就永久失去「上一版是什么」（当前值本身在 `prompt_templates` 里，
    所以删表**不会**让提示词丢失，只是再也回不去）。
    """
    if _has_table(_TABLE):
        op.drop_table(_TABLE)

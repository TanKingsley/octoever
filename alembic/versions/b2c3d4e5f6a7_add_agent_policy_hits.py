"""批 11：建 `agent_policy_hits` 一张表（政策命中计数台账 = 「它在试探吗」的唯一依据）

📐 权威稿：`docs/archive/agent-policy-termination-design.md` §10 ③④。

## 这张表为什么存在

`POLICY_SEVERITY` 只说"这一条该拒"，**说不了"这是第几次"**。而单次越界多半是模型
笔误（⇒ 拒绝就够），**同一任务内重复捶**才是它在试探（⇒ 该停下来问人）。
计数落在 **任务 × 码** 这一格上，正是为了答后者。

## 🔴 不复用批 10 的 `_ToolBreaker`

处置方向相反（熔断=这个**服务**坏了吗 / 政策=这个**模型**在试探吗）。
⚠️ 设计稿 §10 ④ 的原话是"不复用批 10 **熔断表**"，但 `_ToolBreaker` **不是表**
（`loop.py:619`，进程内对象）⇒ 那句话里"表"字是虚的；决策本身（另开一份）不变。

## 🔴 幂等守卫：`ensure_agent_task_tables` 可能已经建过

运行期 `init_meta_db()` **无条件**跑那条兜底腿（"重启了新代码但没跑迁移"是常态），
那时这次 upgrade 必须**静默跳过**，否则 `op.create_table` 直接撞
"table already exists"。⇒ 与 `e7f8a9b0c1d2` / `f1b2c3d4e5a6` **同款**逐表守卫 + 索引补建。

⚠️ 两条腿必须产出**同构** schema：索引名**逐字**取自模型的 `__table_args__`
（兜底腿走 `__table__.create`，自动建同名索引）。

⚠️ **没有 FK / 没有 CASCADE**，理由与 `models/agent.py` 顶部逐字相同（见上一个迁移）。

⚠️ **本表不入 TTL**（`agent/retention.py` §5.4 那张动作表里没有它）—— 与
`agent_tasks`、`agent_eval_*` 同一处境：不清理是**有意的**，不是遗漏。

MySQL / SQLite 均可跑。

Revision ID: b2c3d4e5f6a7
Revises: f1b2c3d4e5a6
Create Date: 2026-10-04 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, Sequence[str], None] = 'f1b2c3d4e5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_HITS = "agent_policy_hits"

# 🔴 索引**逐字**取自模型（两条腿必须同构，见抬头）。这里**必须列全** ——
# `__table__.create`（兜底腿）会照着模型把**每一个**索引都建出来，包括列上
# `index=True` 自动生成的那个；迁移这边少写一个，两条腿的索引集合就漂开了。
#
# ⚠️ 这行注释的第一版写的是「只有这一个索引」（只想到 `__table_args__` 里那个复合索引），
#    漏了模型上 `tenant_id` 的 `index=True` —— 是**两腿对比用例**把它抓出来的。
#    ⇒ 加索引时照模型数，⛔ 别照 `__table_args__` 数。
# 台账那种「本空间最近 N 条」**今天没有读者** ⇒ ⛔ 不预先造（造了没人用，照样是漂）。
_IDX = (
    # (名字, 列, unique)
    ("ix_agent_policy_hits_task_code", ["task_id", "code"], True),
    ("ix_agent_policy_hits_tenant_id", ["tenant_id"], False),
)

_MYSQL_KW = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _index_names(table: str) -> set:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def _create_index(table: str, name: str, cols: list, *, unique: bool = False) -> None:
    """幂等建索引。⚠️ 表已存在但索引缺（早期版本建的）时这条腿要能补上。"""
    if name in _index_names(table):
        return
    op.create_index(name, table, cols, unique=unique)


def upgrade() -> None:
    if not _has_table(_HITS):
        op.create_table(
            _HITS,
            sa.Column("id", sa.String(12), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            # ⚠️ `task_id` 与 `agent_tasks.id` **同宽**（12），但**刻意没有 FK** ——
            # 与 `models/agent.py` 顶部那段逐字相同：本仓的 agent 表之间不成环、
            # 也不靠数据库级联，删任务由应用层负责。
            sa.Column("task_id", sa.String(12), nullable=False),
            # `policy.py` 的 `CODE_*` 之一；宽度按最长那个码留余量（见模型那段）。
            sa.Column("code", sa.String(48), nullable=False),
            # ≥1；⚠️ **不是** `count(*)` 的缓存（一次命中自增一次，行数 ≠ 次数）。
            # 与模型一致：Python 侧 `default=1`，⛔ 不给 `server_default`
            # （给了两条腿的 DDL 就不同构）。
            sa.Column("hits", sa.Integer(), nullable=False),
            sa.Column("first_seen_at", sa.DateTime()),
            sa.Column("last_seen_at", sa.DateTime()),
            **_MYSQL_KW,
        )
    # ══ 索引：**逐条**来自 `_IDX`（= 模型那一份）══════════════════════════════
    # 🔴 `unique=True` **是这张表的正确性锚**（⛔ 不是性能优化）：计数是"先查后写"，
    # 唯一索引让"并发下也不会落两行"由数据库兜住。⇒ 这一处与模型**必须逐字同构**，
    # 漏了 `unique` 会让"两条腿产出同一 schema"这句话变成假的。
    # 🔴 表**已存在**（兜底腿先跑过）时这两条也不能跳过：早期版本建的库可能缺索引，
    # 而 `_create_index` 自己就是幂等的（按名判在不在）。
    for name, cols, unique in _IDX:
        _create_index(_HITS, name, cols, unique=unique)


def downgrade() -> None:
    if _has_table(_HITS):
        op.drop_table(_HITS)

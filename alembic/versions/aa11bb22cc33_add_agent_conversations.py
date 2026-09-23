"""智能调度会话：建 agent_conversations / agent_turns 两张表

给第 4 个模块「智能调度」（`/agent`）补上**多轮上下文**与**对话持久化**。

## 为什么是新表，不是复用 NL2SQL 的 `conversations`

那两张表有四个读者面（数据问答左栏会话列表 / 点开重建消息流 / 导出 / 进页面自动跳转），
**没有一个会区分来源** —— agent 轮写进去会变成「空 SQL 的结果卡」「导出里空的 ```sql 代码块」，
甚至**顶掉用户上次真正在用的问答会话**（见 `models/agent.py` 的抬头）。
要复用就得在前后端四处都加过滤，所以单独建表。

## 建表本身低风险（新表，没有存量数据要动）

但仍按本仓惯例用自省守卫包住：运行期的 `create_all` / `ensure_agent_conversation_tables`
可能已经建过这两张表（**重启了新代码但没跑迁移**的库），那时这次 upgrade 必须静默跳过。

🔴 **两条腿必须产出同构 schema**：复合索引 `ix_agent_turns_conv_seq` 定义在**模型**的
`__table_args__` 里（`AgentTurn`），所以 `__table__.create` 那条腿自带它；这里由
`create_all` / `__table__.create` 建的**单列索引**（`index=True` 声明的）
**不由迁移重复创建**，迁移只在守卫下补建 —— 两处命名必须一致，否则同一个索引名
会在 MySQL 上报 duplicate key name。

⚠️ `agent_turns.conversation_id` **刻意不是外键**：`ensure_*` 兜底是逐表 `__table__.create`，
父表不存在时 FK 会直接报错；且 SQLite 默认 `PRAGMA foreign_keys=OFF`，
CASCADE 静默失效 ⇒ 依赖级联的用例是空用例。没有删除端点，FK 纯装饰。

MySQL / SQLite 均可跑。

Revision ID: aa11bb22cc33
Revises: e0f1a2b3c4d5
Create Date: 2026-09-23 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'aa11bb22cc33'
down_revision: Union[str, Sequence[str], None] = 'e0f1a2b3c4d5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CONV = "agent_conversations"
_TURN = "agent_turns"


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _indexes(table: str) -> set[str]:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def _create_index(name: str, table: str, cols: list[str]) -> None:
    """幂等建索引 —— 单列索引可能已被 `create_all` / `__table__.create` 那条腿建过。"""
    if name not in _indexes(table):
        op.create_index(name, table, cols)


def upgrade() -> None:
    """建两张表（各自幂等）+ 五个索引（各自幂等）。

    🔴 **先父表、后子表**：这里的建表是逐条 `op.create_table`，不像 `create_all` 会拓扑排序。
    """
    if not _has_table(_CONV):
        op.create_table(
            _CONV,
            sa.Column("id", sa.String(length=12), nullable=False),
            sa.Column("tenant_id", sa.String(length=64), nullable=False),
            # 会话归属到**人**（端点层保证非空：取不到用户名一律 400，绝不回落空串）
            sa.Column("username", sa.String(length=64), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=True),
            # 该用户的第几条线程：`updated_at` 是秒级，同秒刷新会让「哪条是当前线程」随机
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            mysql_engine="InnoDB", mysql_charset="utf8mb4",
        )

    _create_index("ix_agent_conversations_tenant_id", _CONV, ["tenant_id"])
    _create_index("ix_agent_conversations_username", _CONV, ["username"])

    if not _has_table(_TURN):
        op.create_table(
            _TURN,
            sa.Column("id", sa.String(length=12), nullable=False),
            sa.Column("tenant_id", sa.String(length=64), nullable=False),
            sa.Column("conversation_id", sa.String(length=12), nullable=False),
            # 🔴 线程内自增，**排序的唯一依据**（created_at 是秒级，同秒并列时顺序不确定）
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("question", sa.Text(), nullable=True),
            sa.Column("answer", sa.Text(), nullable=True),
            # 工具轨迹 JSON：前端按它重绘过程卡，字段名与 SSE `tool_result` 逐字一致
            sa.Column("trace", sa.JSON(), nullable=True),
            # 触顶/超时原因**文本**（不是 bool）；非空的轮次不进下一轮历史
            sa.Column("unfinished", sa.String(length=512), nullable=True),
            sa.Column("iters", sa.Integer(), nullable=True),
            sa.Column("elapsed_ms", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            mysql_engine="InnoDB", mysql_charset="utf8mb4",
        )

    _create_index("ix_agent_turns_tenant_id", _TURN, ["tenant_id"])
    _create_index("ix_agent_turns_conversation_id", _TURN, ["conversation_id"])
    # 模型侧在 `__table_args__` 里也声明了这一个（两条腿同构）
    _create_index("ix_agent_turns_conv_seq", _TURN, ["conversation_id", "seq"])


def downgrade() -> None:
    """回退：先删子表再删父表。

    ⚠️ 本仓惯例：**回退版本时只回代码、别跑 downgrade** —— 这会连带删掉用户已有的
    智能调度对话记录，而它们没有别处备份。
    """
    if _has_table(_TURN):
        op.drop_table(_TURN)
    if _has_table(_CONV):
        op.drop_table(_CONV)

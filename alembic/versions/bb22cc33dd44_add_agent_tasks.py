"""阶段 2 智能体驾驶舱地基：建 agent_tasks / agent_task_checkpoints / agent_task_decisions
三张表，并给 agent_turns 补 task_id / max_iters 两列。

## 为什么需要这三张表

阶段 1（观测，v0.116.0）只做事后回看：`agent_turns` 记下每一轮。阶段 2 要补的是**事中**
—— 让一次提问成为一个**有生命周期、可暂停、可恢复、可被人中途插话**的任务。
`agent_turns` 是「一轮问答的结果」，`agent_tasks` 是「这次提问的执行过程」，职责不同。

🔴 **为什么「可暂停」需要一张表，而不是进程内的 `asyncio.Event`**（本仓已有反例）：
`crawl/runner.py::request_signal` 用进程内 Event，拿不到就 409「多副本部署暂不支持跨进程收手」
（`crawl/routes.py:1931-1948`），`docs/deploy.md` 也因此写着「请勿扩多副本」。
agent 任务**明确要求支持多副本** ⇒ 控制信号只能走 **DB 列 + 执行体边界轮询**
（`agent_tasks.control_req`），否则那句「支持多副本」当场变假。

## 🔴 断点快照为什么**不**塞进 `agent_turns`

`models/agent.py` 有一条刻意的建模决定：`AgentTurn` **只存最终答案，不存工具轮次的中间消息**，
理由是「历史里若出现 `ToolMessage` 或带 `tool_calls` 的 `AIMessage`，就会有**没有对应请求的
工具结果**混进上下文，模型会把它当成事实」—— 而 `conversation_store.history()` 正是把
`AgentTurn` **回灌给模型**的地方。快照一旦进 `agent_turns`，那条决定立刻失效。
⇒ 另立 `agent_task_checkpoints`（每任务至多一条，`task_id` 唯一），`history()` 一字不改。

## `agent_turns` 的两列

- `task_id` —— 子链接（可空/`''`），**不是外键**，理由同 `conversation_id`
- `max_iters` —— 🔴 **`0` = 未知，且刻意不回填**。阶段 1 的存量行生成时的
  `agent_max_iters` 是多少，今天已不可知；按当前配置**编一个**会让复盘拿到一个
  「看起来精确的错数」，而这一列存在的全部意义就是消灭这种错数。
  读侧必须把 `<= 0` 当未知、不参与「触顶 / 轮次不够」的分桶。
  （关掉的是阶段 2 准入闸门第三个子项那个「结构上判不了」——`stats.py:171` 原来读的是
  **读时**的 `settings`，配置一改历史分桶全错，而「该加轮次」与「模型有故障」的处置方向**相反**。）

## 建表/补列本身低风险，但仍按惯例用自省守卫包住

运行期的 `create_all` / `ensure_agent_task_tables` / `ensure_agent_turn_task_columns`
可能**已经**建过表、补过列（「重启了新代码但没跑迁移」是常态，不是异常），
那时这次 upgrade 必须静默跳过。

🔴 **两条腿必须产出同构 schema**：复合/唯一索引写在**模型**的 `__table_args__` 里
⇒ `__table__.create` 那条腿自带它；这里由迁移补建，**索引名必须与模型逐字一致**，
否则同名索引会在 MySQL 上报 duplicate key name。

🔴 **补列必须带 `DEFAULT`**：`ALTER TABLE … ADD COLUMN … NOT NULL` 在已有行的表上
需要默认值来回填（`_ensure_columns` 那条腿也是这么写的）。

MySQL / SQLite 均可跑。

Revision ID: bb22cc33dd44
Revises: a1b2c3d4e5f7
Create Date: 2026-09-24 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'bb22cc33dd44'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TASK = "agent_tasks"
_CHK = "agent_task_checkpoints"
_DEC = "agent_task_decisions"
_TURN = "agent_turns"

# 与 `models/utilities.py::_ensure_columns` 那条腿**逐字一致**（两条腿同构）
_TURN_TASK_ID_DDL = ("task_id", "VARCHAR(12) NOT NULL DEFAULT ''")
_TURN_MAX_ITERS_DDL = ("max_iters", "INT NOT NULL DEFAULT 0")
# 🔴 给**已存在**的 agent_tasks 补心跳列用（见 `upgrade()` 第 1.b 步）。
# 新表走 `create_table` 那条路已经带上它了，这个 DDL 只服务于
# 「表已被运行期 `ensure_*` 或本迁移的早期版本建过、但还没有这一列」的库。
_TASK_HEARTBEAT_DDL = ("heartbeat_at", "DATETIME NULL")


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _indexes(table: str) -> set[str]:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def _create_index(name: str, table: str, cols: list[str], unique: bool = False) -> None:
    """幂等建索引 —— 单列索引可能已被 `create_all` / `__table__.create` 那条腿建过。"""
    if name not in _indexes(table):
        op.create_index(name, table, cols, unique=unique)


def upgrade() -> None:
    """建三张表（各自幂等）+ 各索引（各自幂等）+ 给 agent_turns 补两列。"""
    # ── 1. agent_tasks：任务父行（五态 + 控制信道） ──
    if not _has_table(_TASK):
        op.create_table(
            _TASK,
            sa.Column("id", sa.String(length=12), nullable=False),
            sa.Column("tenant_id", sa.String(length=64), nullable=False),
            sa.Column("username", sa.String(length=64), nullable=False),
            sa.Column("conversation_id", sa.String(length=12), nullable=False),
            sa.Column("question", sa.Text(), nullable=True),
            # running / waiting_human / paused / completed / failed
            sa.Column("status", sa.String(length=16), nullable=False),
            # 🔴 跨进程控制信道本体（'' / 'pause' / 'stop'）：端点写、执行体边界轮询
            sa.Column("control_req", sa.String(length=16), nullable=False),
            # 抢到执行权的副本标识；所有终态写入都 CAS 在它上面
            sa.Column("owner_instance", sa.String(length=64), nullable=False),
            sa.Column("answer", sa.Text(), nullable=True),
            sa.Column("unfinished", sa.String(length=512), nullable=True),
            sa.Column("iters", sa.Integer(), nullable=True),
            sa.Column("resume_count", sa.Integer(), nullable=True),
            # 🔴 执行体心跳：半开 TCP 连接下 advisory lock 探针恒说「有人持着」，
            # 心跳是那个场景里唯一还看得见的活性信号（见 `models/agent.py` 该列）。
            sa.Column("heartbeat_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            mysql_engine="InnoDB", mysql_charset="utf8mb4",
        )

    # 1.b 已经存在的 agent_tasks 补心跳列（幂等）。
    # 场景：本迁移的**早期版本**已经跑过（那时还没有心跳列），或运行期 `ensure_*` 先建了表。
    # ⚠️ 这两条路都不会自己长出这一列（`__table__.create` / `create_table` 都不改已有表）。
    _existing_task_cols = _columns(_TASK)
    for col, ddl in (_TASK_HEARTBEAT_DDL,):
        if col not in _existing_task_cols:
            op.execute(f"ALTER TABLE {_TASK} ADD COLUMN {col} {ddl}")

    _create_index("ix_agent_tasks_tenant_id", _TASK, ["tenant_id"])
    _create_index("ix_agent_tasks_username", _TASK, ["username"])
    _create_index("ix_agent_tasks_conversation_id", _TASK, ["conversation_id"])
    _create_index("ix_agent_tasks_status", _TASK, ["status"])
    # 「某人的活跃任务」列表走它（模型 `__table_args__` 里也声明了这一个，两条腿同构）
    _create_index("ix_agent_tasks_owner_status", _TASK, ["tenant_id", "username", "status"])

    # ── 2. agent_task_checkpoints：断点快照（每任务至多一条） ──
    if not _has_table(_CHK):
        op.create_table(
            _CHK,
            sa.Column("id", sa.String(length=12), nullable=False),
            sa.Column("tenant_id", sa.String(length=64), nullable=False),
            sa.Column("task_id", sa.String(length=12), nullable=False),
            # {"messages": [...], "steps": [...], "tool_names": [...]}
            sa.Column("payload", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            mysql_engine="InnoDB", mysql_charset="utf8mb4",
        )

    _create_index("ix_agent_task_checkpoints_tenant_id", _CHK, ["tenant_id"])
    # 🔴 唯一：恢复只认最新断点，多写一条就是「哪条有效」的歧义
    _create_index("ix_agent_task_checkpoints_task", _CHK, ["task_id"], unique=True)

    # ── 3. agent_task_decisions：HITL 待决/已决（形状照 approvals） ──
    if not _has_table(_DEC):
        op.create_table(
            _DEC,
            sa.Column("id", sa.String(length=12), nullable=False),
            sa.Column("tenant_id", sa.String(length=64), nullable=False),
            sa.Column("task_id", sa.String(length=12), nullable=False),
            # 🔴 服务端签发的一次性授权令牌（只出现在响应里，绝不在请求体里被接受）
            sa.Column("grant_id", sa.String(length=32), nullable=False),
            sa.Column("tool", sa.String(length=128), nullable=True),
            sa.Column("args", sa.JSON(), nullable=True),
            # pending / approved / rejected
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("decided_by", sa.String(length=64), nullable=True),
            sa.Column("decided_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            mysql_engine="InnoDB", mysql_charset="utf8mb4",
        )

    _create_index("ix_agent_task_decisions_tenant_id", _DEC, ["tenant_id"])
    _create_index("ix_agent_task_decisions_task_id", _DEC, ["task_id"])
    _create_index("ix_agent_task_decisions_status", _DEC, ["status"])
    _create_index("ix_agent_task_decisions_task_status", _DEC, ["task_id", "status"])

    # ── 4. agent_turns 补两列 ──
    # 🔴 **表可能不存在，必须整体跳过**（两条腿：ORM 的 `create_all` /
    # `ensure_agent_turn_task_columns`）。这不是理论 —— 本仓的迁移测试库是**裸 SQLite**
    # （只跑迁移链，没有 ORM 建表），`sa.inspect(...).get_columns` 会抛
    # `NoSuchTableError`，让一次与它**毫无关系**的 `alembic upgrade` 整个失败。
    # 跳过是**安全**的：那时表还没建，随后由 ORM 那条腿建出来，
    # 而模型自己就带着这两列与索引（两条腿同构，见本文件头）。
    if _has_table(_TURN):
        # ⚠️ 幂等：走 `ensure_agent_turn_task_columns` 那条腿的库可能已经有这两列。
        existing = _columns(_TURN)
        for col, ddl in (_TURN_TASK_ID_DDL, _TURN_MAX_ITERS_DDL):
            if col not in existing:
                op.execute(f"ALTER TABLE {_TURN} ADD COLUMN {col} {ddl}")
        _create_index("ix_agent_turns_task_id", _TURN, ["task_id"])


def downgrade() -> None:
    """回退：删三张新表 + agent_turns 的两列。

    ⚠️ 本仓惯例：**回退版本时只回代码、别跑 downgrade** —— 这会连带删掉所有任务记录、
    断点快照与人工决定，而它们没有别处备份（断点尤其：删了就再也恢复不了被暂停的任务）。
    删列还会连带丢掉 `max_iters`，让阶段 1 的统计永久失去可判性。
    """
    if _has_table(_DEC):
        op.drop_table(_DEC)
    if _has_table(_CHK):
        op.drop_table(_CHK)
    if _has_table(_TASK):
        op.drop_table(_TASK)
    # ⚠️ 同 upgrade 第 4 步：表不存在时整体跳过（裸库/未建表的库上 downgrade 也要能跑完）
    if not _has_table(_TURN):
        return
    # 🔴 **必须先删索引、再删列**：SQLite 与 MySQL 都不允许删掉仍被索引引用的列
    # （SQLite 报 `error in index ix_agent_turns_task_id after drop column`，
    #  MySQL 报 1553）。这个顺序反了在两边都是硬报错，不是警告。
    if "ix_agent_turns_task_id" in _indexes(_TURN):
        op.drop_index("ix_agent_turns_task_id", _TURN)
    # SQLite 从 3.35 起支持 DROP COLUMN；更老的版本会报错 —— 这也是「别跑 downgrade」的理由之一
    existing = _columns(_TURN)
    if "max_iters" in existing:
        op.execute(f"ALTER TABLE {_TURN} DROP COLUMN max_iters")
    if "task_id" in existing:
        op.execute(f"ALTER TABLE {_TURN} DROP COLUMN task_id")

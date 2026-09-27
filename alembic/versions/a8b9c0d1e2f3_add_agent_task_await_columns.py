"""agent_tasks 补四列：等外部事件（`waiting_event`）与「在场」时间戳。

## 为什么需要这四列

**等待**：`crawl_run` 工具是**秒回**的（返回一个 `run_id`），采集在后台跑几分钟
（`agent/tools.py` 的返回语逐字写着「抓取在**后台**进行、不等它抓完」）。于是
「拿到采集数据再分析」这件事今天结构上做不到 —— 不是模型不肯等，是本仓根本没有
「等」这个动作：`run_id` 只作为字符串进模型上下文，**不落任何列**。

`waiting_event` 这个第六态就是那个动作的载体，而「在等什么」落成 `await_kind` +
`await_ref` + `await_deadline` 三列（⛔ 不塞 `agent_task_checkpoints.payload`：
收敛器必须**跨租户、跨用户**扫出所有等待中的任务，而 store 的每个查询都过
`_scoped()` ⇒ 塞快照要么读很大的 payload、要么失明）。

**在场**：通知要判「用户还在不在看」，但服务端**查不到**这件事 —— uvicorn 的
`send()` 遇到断连是静默丢弃（`return`，不抛），连接断了也**不取消**任务 ⇒
SSE 生成器永远不知道自己已被抛下。「有人在看」必须由客户端主动落库，`last_viewed_at`
是它的**唯一载体**。

## 形状

| 列 | DDL | 语义 |
|---|---|---|
| `await_kind` | `VARCHAR(32) NOT NULL DEFAULT ''` | `''` = 没在等；今天只有 `'crawl_run'` |
| `await_ref` | `VARCHAR(64) NOT NULL DEFAULT ''` | 等的那个东西的 id（crawl `run_id`） |
| `await_deadline` | `DATETIME NULL` | 等待截止；`NULL` = 无截止（⚠️ 落库时一定会给值） |
| `last_viewed_at` | `DATETIME NULL` | 最后一次有人看着这条任务（对话屏心跳写） |

🔴 **两个字符串列带 `NOT NULL DEFAULT ''`，不是可空**：与模型一致，且
`ALTER TABLE ... ADD COLUMN ... NOT NULL` 在 MySQL 严格模式下**必须**带默认值
（否则 1364），存量行回填成 `''` 恰好就是它们本来的语义（那时没有等待、没有在场）。

🔴 **两个时间列刻意可空、无默认**：`NULL` 本身就是有意义的取值
（「从未心跳/从未被看过」），编一个 `'1970-01-01'` 会让读侧拿到一个**看起来是事实**的
错结论。这与 `agent_turns.rounds` 那条「可空无默认」是同一条纪律。

⚠️ 与 `models/utilities.py::ensure_agent_task_tables` 里那四个 DDL 常量**逐字一致**
（两条腿同构）。迁移与运行期兜底**各管一半**：这条管「先 upgrade 再重启」，
那条管「先重启再 upgrade」（生产库的 alembic stamp 长期落后实际 schema，
见 `docs/server-upgrade-runbook.md` §4.6）—— 两边都带自省守卫，先跑哪个都幂等。

Revision ID: a8b9c0d1e2f3
Revises: f1a2b3c4d5e6
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a8b9c0d1e2f3'
down_revision: Union[str, Sequence[str], None] = 'f1a2b3c4d5e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TASK = "agent_tasks"

# 与 `models/utilities.py` 那四条**逐字一致**（两条腿同构）
_AWAIT_KIND_DDL = ("await_kind", "VARCHAR(32) NOT NULL DEFAULT ''")
_AWAIT_REF_DDL = ("await_ref", "VARCHAR(64) NOT NULL DEFAULT ''")
_AWAIT_DEADLINE_DDL = ("await_deadline", "DATETIME NULL")
_LAST_VIEWED_DDL = ("last_viewed_at", "DATETIME NULL")


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    """给 agent_tasks 补四列（幂等）。

    ⚠️ 表不存在时**整体跳过**：裸库/未建表的库上这条也要能跑完（本迁移只管加列，
    建表是 `bb22cc33dd44` 或运行期 `ensure_agent_task_tables` 的事）。
    """
    if not _has_table(_TASK):
        return
    existing = _columns(_TASK)
    for col, ddl in (_AWAIT_KIND_DDL, _AWAIT_REF_DDL, _AWAIT_DEADLINE_DDL,
                     _LAST_VIEWED_DDL):
        if col not in existing:
            op.execute(f"ALTER TABLE {_TASK} ADD COLUMN {col} {ddl}")


def downgrade() -> None:
    """回退：删四列。

    ⚠️ 本仓惯例：**回退版本时只回代码、别跑 downgrade** —— 删掉 `await_ref` 会让
    「那一刻在等哪条采集」永久失去可判性（等待中的任务再也接不回去），
    而 `last_viewed_at` 没有别处备份。
    """
    if not _has_table(_TASK):
        return
    existing = _columns(_TASK)
    for col in ("last_viewed_at", "await_deadline", "await_ref", "await_kind"):
        if col in existing:
            op.execute(f"ALTER TABLE {_TASK} DROP COLUMN {col}")

"""批 11：`agent_task_decisions` 补两列 —— 待决行为什么轮到人来批

📐 权威稿：`docs/archive/agent-policy-termination-design.md` §7 **V3**。

## 为什么需要这两列

批 11 之前只有一条路能产生待决行：工具自己声明了 `needs_approval`（`K1′` 闸门），
**理由就是工具本身**。批 11 起多了**政策升级**这条路（`loop._apply_policy_deny` 的
`escalate` 档）⇒ 同一个待决界面上，用户看到的可能是：

- 一个 `ssrf_internal` 被拦下 ⇒ 停下来问人；
- 同一个码在**同一个任务里第 3 次**命中 ⇒ 才升上来问人。

⛔ 两者在界面上**长得一模一样** —— 而"为什么轮到你"正是审批人要判的东西。

## 形状

| 列 | DDL | 语义 |
|---|---|---|
| `reason_code` | `VARCHAR(48) NOT NULL DEFAULT ''` | `policy.CODE_*` 之一；`''` = 不是政策升级 |
| `reason` | `VARCHAR(512) NOT NULL DEFAULT ''` | 闸门里那句人写的拒绝原文，逐字存 |

🔴 **两列都在、⛔ 不是冗余**：`reason` 给人看、`reason_code` 给机器判。
⛔ 别只留码让前端按码拼文案 —— `policy.py` 明写「`code` 只用来**判**，不来**生成**文案」。
⛔ 也别只留文案：那样"这一行是政策升级出来的吗"就只剩文本比对，
而那正是 `policy.py` 这个模块存在的理由。见模型那段 docstring。

## 🔴 `NOT NULL DEFAULT ''` 是**如实**的，不是"编一个像事实的默认值"

`ALTER TABLE ... ADD COLUMN ... NOT NULL` 在 MySQL 严格模式下**必须**带默认值（否则 1364）。
存量行回填成 `''` = 「不是政策升级出来的」—— 而那是**真的**：政策升级这条路在批 11
之前**不存在**。⇒ 与 `rounds` / `total_timeout_ms` 那两条「拒绝给**未知**编一个**像已知**的
值」不矛盾：这里 `''` 表达的是**确定的无**。⚠️ 别改成可空 + `NULL`：那会凭空造出第三个
状态（"不知道是不是政策升级"），而它在今天**不可达**。

## 🔴 幂等守卫：`ensure_agent_task_decision_columns` 可能已经补过

运行期那条兜底腿无条件跑（"重启了新代码但没跑迁移"是常态）⇒ 那时这次 upgrade 必须
**静默跳过**，否则撞 `duplicate column`。两条腿的 DDL 字符串**逐字一致**
（`models/utilities.py` 那两个常量）。

⚠️ 表不存在时**整体跳过**：裸库/未建表的库上这条也要跑得完（建表是 `bb22cc33dd44`
或运行期 `ensure_agent_task_tables` 的事）。

MySQL / SQLite 均可跑。

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-10-04 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, Sequence[str], None] = 'b2c3d4e5f6a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DEC = "agent_task_decisions"

# ⚠️ 与 `models/utilities.py` 那两个常量**逐字一致**（两条腿同构）。
# 🔴 48 与 `agent_policy_hits.code` **同宽**：两处存的是同一个枚举。
_REASON_CODE_DDL = ("reason_code", "VARCHAR(48) NOT NULL DEFAULT ''")
_REASON_DDL = ("reason", "VARCHAR(512) NOT NULL DEFAULT ''")


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_table(_DEC):
        return
    existing = _columns(_DEC)
    for col, ddl in (_REASON_CODE_DDL, _REASON_DDL):
        if col not in existing:
            op.execute(f"ALTER TABLE {_DEC} ADD COLUMN {col} {ddl}")


def downgrade() -> None:
    """回退：删两列。

    ⚠️ 本仓惯例：**回退版本时只回代码、别跑 downgrade** —— 删掉这两列会让
    「这一行为什么要人批」永久失去可判性（历史待决行只剩工具与入参），
    而审批记录是审计材料，没有别处备份。
    """
    if not _has_table(_DEC):
        return
    existing = _columns(_DEC)
    for col in ("reason", "reason_code"):
        if col in existing:
            op.execute(f"ALTER TABLE {_DEC} DROP COLUMN {col}")

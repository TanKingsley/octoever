"""`agent_eval_items` 补人工评分三列（好 / 一般 / 差 + 谁评的 + 何时评的）。

效果评估此前只能看出**流程**对不对（正常答完 / 触顶 / 超时 / 工具被拦），
答得**对不对**完全没人判。设计稿 §5.4 早就写明「哪边好由人看」——
这三列就是那句"由人看"的落点：**平台存人的判断，⛔ 不据此算胜负**。

## 形状与语义

- `rating`：`good` / `fair` / `bad`；**空串 = 还没评**（⛔ 不是"评了差"）。
- `rated_by`：打分人的用户名**快照**（⛔ 不是外键，同 `created_by` 口径）。
- `rated_at`：打分时间；清除评分时与 `rated_by` 一起置空。

🔴 **三列同进同退**：只清 `rating` 会留下一条"有评分人、但没有评分"的幽灵记录。

## 🔴 为什么是 `NOT NULL DEFAULT ''`，而不是像 `rounds` 那样可空

`rounds` 可空是因为「当时模型说了什么」这个信息**本来就不存在**，编一个 `[]`
会让人读到"每一轮都没说话"这个假结论。这里相反：存量行的正确语义**就是**
"还没评" —— 空串精确地表达了它，不需要 NULL 来区分"不知道"与"没评"。

## 幂等守卫

运行期 `init_meta_db()` 会无条件跑 `ensure_agent_eval_tables`
（「重启了新代码但没跑迁移」是常态），它在建表之后用 `_ensure_columns` 补这三列。
那时这次 upgrade 必须**静默跳过**，否则撞 MySQL 1060 duplicate column。
表可能不存在（裸库上只跑迁移链）：跳过是安全的，ORM 建表时自带这三列。

MySQL / SQLite 均可跑。

Revision ID: a9b8c7d6e5f4
Revises: e8f9a0b1c2d3
Create Date: 2026-10-21 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a9b8c7d6e5f4'
down_revision: Union[str, Sequence[str], None] = 'e8f9a0b1c2d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "agent_eval_items"
#: 与 `models/agent_eval.py::AgentEvalItem` /
#: `models/utilities.py::_EVAL_ITEM_RATING_COLS` **逐字同构**。
_COLS = (
    ("rating", "VARCHAR(8) NOT NULL DEFAULT ''"),
    ("rated_by", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ("rated_at", "DATETIME"),
)


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_table(_TABLE):
        return
    existing = _columns(_TABLE)
    for col, ddl in _COLS:
        if col not in existing:      # ← `ensure_agent_eval_tables` 可能已经补过
            op.execute(f"ALTER TABLE {_TABLE} ADD COLUMN {col} {ddl}")


def downgrade() -> None:
    """回退：删三列。

    ⚠️ 本仓惯例：**回退版本时只回代码、别跑 downgrade** —— 删了列，
    所有人工判断永久消失，而且连"未评"都表达不了。
    """
    if not _has_table(_TABLE):
        return
    existing = _columns(_TABLE)
    for col, _ in reversed(_COLS):
        if col in existing:
            op.execute(f"ALTER TABLE {_TABLE} DROP COLUMN {col}")

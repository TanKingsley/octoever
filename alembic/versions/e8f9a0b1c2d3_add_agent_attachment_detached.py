"""会话附件（A1a 补列）：`agent_attachments` 加 `detached_at` —— 「卸下」

📐 权威稿：`docs/archive/agent-attachment-design.md`（§4 D3 定作用域，§6 定生命周期）。

## 🔴 这一列解决的是什么（用户 2026-10-07 报的那件事）

对话屏输入框上方那一排附件 chip 上的「清空」，**点下去把文件真删了** —— 行没了、
字节被 `rmtree` 了、「文件」屏里那份也跟着没了。而那个位置（每轮都会重画的一排
chip）在用户读来是"把这些收起来、别再占着输入框"，⛔ **不是**"永久删除"。

根因是**缺一个状态**：附件的取数范围只有 `(租户, 用户, 会话)` 三个维度（§4 D3），
**没有**"这一轮挂哪几份"。⇒ 前端想做到"只是不显示"也做不到 —— 藏起来的话
`load()` 照旧取到它、模型照旧读着用户以为已经清掉的文件，而**界面上没有任何东西
能显示出这件事**（本仓最忌讳的"界面说假话"，同族：解析失败被渲染成"没传"）。

`detached_at` 就是这个缺失的维度：`NULL` = 挂着，非空 = 卸下（并记下**什么时候**）。
卸下**不删任何东西**：行在、字节在、解析产物在、「文件」屏照列、照下载、向量照留
（重新挂回不必重建索引）—— 只是**这一条对话**不再把它喂给模型。

## ⚠️ 幂等守卫：`ensure_agent_attachment_columns` 可能已经补过

运行期 `init_meta_db()` **无条件**跑那条兜底腿（「重启了新代码但没跑迁移」在本仓是
常态 —— 现场 `alembic_version` 停在 `e7f8a9b0c1d2`，而 head 已是 `e6f7a8b9c0d1`，
中间压着 5 条），那时这次 upgrade 必须**静默跳过**，否则
`ALTER TABLE ... ADD COLUMN` 直接撞 1060 "duplicate column"。

🔴 **两条腿的 DDL 逐字一致**（含"可空、**无 `DEFAULT`**"）——
`tests/test_alembic_agent_attachment_migration.py` 用集合比较钉这条。

🔴 **可空、无 `DEFAULT` 是刻意的**（⛔ 不是 `NOT NULL DEFAULT 0` 那种"未知"哨兵）：
`NULL` = 挂着 —— 那**恰好就是存量行的语义**（这一列之前不存在 ⇒ 每一份都是挂着的）
⇒ 零回填、零行为变更。而本列**没有"未知"这一档**：`DEFAULT 0` 在 `DateTime` 列上
会造出一个**假的**时间点，读侧再也分不出"从没卸过"与"卸于 1970"。

⚠️ **`down_revision` 是 `e6f7a8b9c0d1`**（当时 script directory 的 head）。
⚠️ 现场库落后 head 5 条，`alembic upgrade head` 会把那 5 条一起跑 —— 它们各自
带幂等守卫（见 `e6f7a8b9c0d1` 头部那段），所以是安全的，⛔ 别为了"只跑这一条"去手工 stamp。

MySQL / SQLite 均可跑。

Revision ID: e8f9a0b1c2d3
Revises: e6f7a8b9c0d1
Create Date: 2026-10-07 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'e8f9a0b1c2d3'
down_revision: Union[str, Sequence[str], None] = 'e6f7a8b9c0d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "agent_attachments"

# ⚠️ 与 `models/utilities.py::_ATT_DETACHED_DDL` **逐字一致**（两条腿同构）。
_ATT_DETACHED_DDL = ("detached_at", "DATETIME NULL")


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_table(_TABLE):
        # 表本身还不存在 ⇒ 由 `e6f7a8b9c0d1`（本条的父提交，建表那条腿）或运行期兜底腿
        # 负责建。⚠️ 这里 `return` 而**不是**顺手建一张：那条腿的列清单是它当时的快照
        # （不含本列），两条腿各管各的 —— 复制一份建表语句进来就等于让它们分叉。
        return
    col, ddl = _ATT_DETACHED_DDL
    if col not in _columns(_TABLE):   # ← `ensure_agent_attachment_columns` 可能已经补过
        op.execute(f"ALTER TABLE {_TABLE} ADD COLUMN {col} {ddl}")


def downgrade() -> None:
    """回退：删列。

    ⚠️ 本仓惯例：**回退版本时只回代码、别跑 downgrade** —— 这一列没有别处备份，
    删了就永久失去「用户当时有没有把这份文件从那条对话上卸下来」这个事实
    （删列之后连"未知"都表达不了，同 `f1a2b3c4d5e6` 的 `rounds`）。
    """
    if not _has_table(_TABLE):
        return
    if "detached_at" in _columns(_TABLE):
        op.execute(f"ALTER TABLE {_TABLE} DROP COLUMN detached_at")

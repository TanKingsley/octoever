"""审计按集成方聚合：audit_log 加 api_key_id

② P1。P0 上线后 key 名只写在 `detail` 自由文本里，SQL 答不出「哪个集成方调了多少次」——
能按 key 聚合才是审计对集成方有意义的**唯一**形态（人眼扫 detail 不是聚合）。

`''` = 不是某个集成方发起的（JWT 浏览器用户 / 匿名 / 后台任务）。这不是「数据缺失」，
而是事实本身，所以空串而非 NULL —— 与 `alert_rules.owner_user_id`（d3e4f5a6b7c8）、
`alert_channels.owner_user_id`（b1c2d3e4f5a6）同一口径。

**存量行不回填**：那些行的「谁在调用」这个信息本来就丢了。编一个 id 进去比空着更糟 ——
聚合时会凭空造出一个不存在的集成方，而那种错误没人会去核。

**加列是本迁移唯一有风险的动作**，且这里的失败模式比爬虫/告警那几处**更隐蔽**：
`AuditLog.log()` 无条件写这一列，而它的调用方 `audit()` **把异常全吞**（审计不能影响业务）。
所以缺列的现场**不报错**，只是审计**静默地少行**。因此除这里的自省守卫外，另有运行期
`ensure_audit_log_api_key_column`（models/base.py 启动时调），与既有补列同模式。

MySQL / SQLite 均可跑。

Revision ID: c8d9e0f1a2b3
Revises: b7c8d9e0f1a2
Create Date: 2026-09-22 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c8d9e0f1a2b3'
down_revision: Union[str, Sequence[str], None] = 'b7c8d9e0f1a2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "audit_log"
_COLUMN = "api_key_id"


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    """audit_log 加 api_key_id（幂等）。"""
    # 表都没有就先不建 —— audit_log 由 create_all / 迁移链的更早环节负责建，
    # 这里只负责「加一列」，凭空建表会把列定义从那条链上分叉出去。
    if not _has_table(_TABLE):
        return

    if _COLUMN not in _columns(_TABLE):
        # 宽度对齐 `ApiKey.id` 的 String(12)。server_default='' 让存量行直接落成
        # 「非集成方发起」；加完再摘掉 server_default，使列默认值只有模型一处事实源。
        op.add_column(_TABLE, sa.Column(
            _COLUMN, sa.String(length=12), nullable=False, server_default=""))
        # ⚠️ SQLite 不支持 `ALTER COLUMN … DROP DEFAULT`（语法直接报错），只有 MySQL 能摘。
        # 留着在 SQLite 上无害：它恰好就是我们想要的默认值 ''。
        if op.get_bind().dialect.name != "sqlite":
            op.alter_column(_TABLE, _COLUMN, server_default=None)


def downgrade() -> None:
    """回退：删列。

    ⚠️ **有损**：删掉后「哪个集成方调用的」全部丢失，且不可能重建（key 明文只出现一次，
    历史行上也没有别的字段能反推）。与 ② 的 api_keys 表同理 —— 回退版本时**只回代码**，
    这一列留着不碍事（代码不写它时它就是空串）。
    """
    if not _has_table(_TABLE):
        return
    if _COLUMN in _columns(_TABLE):
        op.drop_column(_TABLE, _COLUMN)

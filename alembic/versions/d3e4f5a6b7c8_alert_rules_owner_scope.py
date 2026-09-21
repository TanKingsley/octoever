"""告警规则作用域：alert_rules 加 owner_user_id

个人告警规则（v0.99）。此前 `alert_rules` **只有 tenant_id** —— 规则是**租户级资产**，
结构上表达不了「这条规则是我的」。三处后果同时存在：编辑者建不了（`/rules` 全组 analyst+）、
`GET /rules` 与 `/alerts/targets` 会把私有规则的名字泄给全租户、以及发送侧
`resolve_instances` 只有「租户级基线」和「订阅者 ∪ 发起人」两条路，**都表达不了
「只发所有者本人」**（`audience='tenant'` 反而更宽地发基线）。

加一列即可承载全部三处的判据：

- `''`  = 通用规则（全租户可见，analyst+ 维护）；
- 非空 = 该用户的**个人规则**（只有本人可见，且只投给他自己的个人渠道）。

**为什么是空串不是 NULL**：与 `alert_channels.owner_user_id`（迁移 b1c2d3e4f5a6）同一理由，
MySQL 唯一索引里 NULL 互不相等。且存量行回填 `''` **恰好就是它们本来的语义**
（改版前不存在个人规则），零数据迁移、零行为变更。

**加列是本迁移唯一有风险的动作**：迁移被跳过而代码先上 → `session.query(AlertRule)`
带出 `owner_user_id` → 1054 缺列 → **整个告警页 500**。所以除这里的自省守卫外，
另有运行期 `ensure_alert_rule_owner_column`（models/base.py 启动时调，两种模式都跑），
与 audience / boards / crawl_runs 等既有补列同模式。

MySQL / SQLite 均可跑。

Revision ID: d3e4f5a6b7c8
Revises: c2d3e4f5a6b7
Create Date: 2026-09-21 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd3e4f5a6b7c8'
down_revision: Union[str, Sequence[str], None] = 'c2d3e4f5a6b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RULE_TABLE = "alert_rules"
_INDEX = "ix_alert_rules_tenant_owner"


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _indexes(table: str) -> set[str]:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    """alert_rules 加 owner_user_id + 复合索引（各自幂等）。"""
    if not _has_table(_RULE_TABLE):
        return

    if "owner_user_id" not in _columns(_RULE_TABLE):
        # server_default='' 让存量行直接落成「通用规则」；加完再摘掉 server_default，
        # 使「列默认值」只有模型一处事实源（同 audience 段的口径）。
        op.add_column(_RULE_TABLE, sa.Column(
            "owner_user_id", sa.String(length=64), nullable=False, server_default=""))
        # ⚠️ SQLite 不支持 `ALTER COLUMN … DROP DEFAULT`（语法直接报错），只有 MySQL 能摘。
        # 留着 server_default 在 SQLite 上**无害**：它恰好就是我们想要的默认值 ''。
        # 加这道分叉是为了让本迁移能在 SQLite 上被真跑一遍（见
        # tests/test_alembic_alert_rule_owner_migration.py），而不是只靠肉眼审。
        if op.get_bind().dialect.name != "sqlite":
            op.alter_column(_RULE_TABLE, "owner_user_id", server_default=None)

    if _INDEX not in _indexes(_RULE_TABLE):
        op.create_index(_INDEX, _RULE_TABLE, ["tenant_id", "owner_user_id"])


def downgrade() -> None:
    """回退：删索引 + 删列。

    ⚠️ 回退会**丢掉全部个人规则**（连同它们的归属），且这些行会退回成「通用规则」
    之外的东西 —— 因为列没了，它们就是普通规则了。属于有损回退，仅用于开发环境。
    """
    if not _has_table(_RULE_TABLE):
        return
    if _INDEX in _indexes(_RULE_TABLE):
        op.drop_index(_INDEX, table_name=_RULE_TABLE)
    if "owner_user_id" in _columns(_RULE_TABLE):
        op.drop_column(_RULE_TABLE, "owner_user_id")

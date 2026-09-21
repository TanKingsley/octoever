"""规则模板库：建 alert_rule_templates 表

v0.99 后半段。「预设一些通用的规则」不能靠复用租户级 `alert_rules`（那会把预设变成
**真会发消息的规则**，而且删不掉），所以单开一张**纯草稿**表：模板不参与求值，
只在「从模板新建」时变成一份前端草稿，用户确认后另存成**自己的个人规则**。

一个 `payload` JSON 列装整条规则草稿，而不是把表单摊成 15 列 —— 模板字段将来跟着
规则表单长，摊平等于每加一个表单字段就加一次迁移（口径同 `sds_*` 的 JSON config）。

建表本身低风险（新表，没有存量数据要动），但仍用自省守卫包住：运行期
`create_all` / `ensure_alert_rule_templates_table` 可能已经建过。

MySQL / SQLite 均可跑。

Revision ID: e4f5a6b7c8d9
Revises: d3e4f5a6b7c8
Create Date: 2026-09-21 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e4f5a6b7c8d9'
down_revision: Union[str, Sequence[str], None] = 'd3e4f5a6b7c8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "alert_rule_templates"
_INDEX = "ix_alert_rule_templates_tenant"


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _indexes(table: str) -> set[str]:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    """建表 + (tenant_id, sort_order) 复合索引（各自幂等）。

    ⚠️ `tenant_id` 上另有模型声明的单列 `index=True`（`ix_alert_rule_templates_tenant_id`），
    由 `create_all` / `__table__.create` 建；这里只补模型里显式命名的那个复合索引，
    两条各有用途：单列给「按租户全取」，复合给「按租户取且已排序」。
    """
    if not _has_table(_TABLE):
        op.create_table(
            _TABLE,
            sa.Column("id", sa.String(length=12), nullable=False),
            sa.Column("tenant_id", sa.String(length=64), nullable=False),
            sa.Column("name", sa.String(length=64), nullable=True),
            sa.Column("description", sa.String(length=255), nullable=True),
            sa.Column("enabled", sa.Boolean(), nullable=True),
            sa.Column("sort_order", sa.Integer(), nullable=True),
            sa.Column("payload", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            mysql_engine="InnoDB", mysql_charset="utf8mb4",
        )
        op.create_index("ix_alert_rule_templates_tenant_id", _TABLE, ["tenant_id"])

    if _INDEX not in _indexes(_TABLE):
        op.create_index(_INDEX, _TABLE, ["tenant_id", "sort_order"])


def downgrade() -> None:
    """回退：删表（模板是纯草稿，没有别处引用它，删除无损 —— 用户已建的规则不受影响）。"""
    if _has_table(_TABLE):
        op.drop_table(_TABLE)

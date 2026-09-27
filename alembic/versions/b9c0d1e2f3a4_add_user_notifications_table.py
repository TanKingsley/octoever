"""站内通知中心：新建 user_notifications 表

给智能调度任务的终局与「需要你确认」各留一条**发给具体用户**的站内通知。
它是唯一一条**不需要用户配任何渠道**的通道 —— 站外推送（`alerts/task_notice.py`）
只在用户不在场时发，且没配个人渠道的用户是**实际收不到**的。

DDL 用自省守卫包住：运行期 `create_all` / `ensure_user_notifications_table` 可能
已经建过表（「重启了新代码但没跑迁移」是**常态**）。裸 `op.create_table` 在这种
情形下会撞 MySQL 1050 / SQLite「table already exists」。
（同 `b7c8d9e0f1a2_add_api_keys.py` 的形状。）

⚠️ 本表**不存在租户级行**（`owner_user_id` 空串在构造层被 `NotificationInbox` 拒绝）；
`''` 默认值只是给 DDL 一个确定的形状 —— **不能用 NULL**：MySQL 唯一索引里 NULL
互不相等 ⇒ `uq_user_notifications_dedupe` 会形同虚设。

Revision ID: b9c0d1e2f3a4
Revises: a8b9c0d1e2f3
Create Date: 2026-09-28 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b9c0d1e2f3a4'
down_revision: Union[str, Sequence[str], None] = 'a8b9c0d1e2f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "user_notifications"
_UNIQUE_NAME = "uq_user_notifications_dedupe"
_INDEX_NAME = "ix_user_notifications_owner_created"


def _has_table() -> bool:
    return _TABLE in set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    """建 user_notifications 表（幂等：已存在则整体跳过）。"""
    if _has_table():
        return

    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(12), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("owner_user_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("task_id", sa.String(12), nullable=False, server_default=""),
        sa.Column("ref_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("title", sa.String(256), nullable=False, server_default=""),
        # 🔴 `body` 是 NOT NULL（`Mapped[str]`，与同族的 `title`/`ref_id` 一致）。
        #    第一版这里写成了可空 ⇒ 被「两条腿同构」那条用例当场逮住：
        #    模型腿（`create_all`，也就是**运行期守卫**建出来的那张表）是 NOT NULL。
        #    ⚠️ 这个漂移是**静默**的 —— 两条腿在不同部署上各建一种形状，谁都不会报错。
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("dedupe_key", sa.String(64), nullable=False),
        sa.Column("read_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("tenant_id", "owner_user_id", "dedupe_key",
                            name=_UNIQUE_NAME),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index("ix_user_notifications_tenant_id", _TABLE, ["tenant_id"])
    op.create_index("ix_user_notifications_kind", _TABLE, ["kind"])
    op.create_index(_INDEX_NAME, _TABLE,
                    ["tenant_id", "owner_user_id", "created_at"])


def downgrade() -> None:
    """丢表（幂等：不存在则整体跳过）。"""
    if not _has_table():
        return
    op.drop_table(_TABLE)

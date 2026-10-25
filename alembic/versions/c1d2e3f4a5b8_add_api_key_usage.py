"""批 1 收尾：建 `api_key_usage`（API Key 按天用量——「近 7 天调用 / 失败」）

📐 数据形状与口径见 `models/core.py::ApiKeyUsage` 的 docstring。

## 为什么建表，而不是给 `api_keys` 加列

1. 用户部署是 **create_all 模式**（没有 `alembic_version`）—— `create_all` 只建缺失的
   **表**，不会给已有表补列；加列在这条升级路径上会静默缺列。
2. 计数按天滚动，与 key 行是 1:N；塞进 key 行等于每天把昨天的数覆盖掉。

## 🔴 幂等守卫

与 `d9e8f7a6b5c4` 同款：运行期 `create_all` 是常态，那时这次 upgrade 必须**静默跳过**，
否则 `op.create_table` 直接撞 "table already exists"。

Revision ID: c1d2e3f4a5b8
Revises: e7c8d9f0a1b2
Create Date: 2026-10-25 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c1d2e3f4a5b8'
down_revision: Union[str, Sequence[str], None] = 'e7c8d9f0a1b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_USAGE = "api_key_usage"

_MYSQL_KW = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table(_USAGE):
        return
    op.create_table(
        _USAGE,
        sa.Column("key_id", sa.String(12), primary_key=True),
        # `YYYYMMDD`：字符串排序 = 时间排序，跨库不必依赖日期类型
        sa.Column("day", sa.String(8), primary_key=True),
        sa.Column("calls", sa.Integer(), nullable=False),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("last_at", sa.DateTime(), nullable=True),
        **_MYSQL_KW,
    )


def downgrade() -> None:
    if _has_table(_USAGE):
        op.drop_table(_USAGE)

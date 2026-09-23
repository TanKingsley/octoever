"""⑤ P1 外部工具：新建 mcp_ext_calls（硬配额的计数载体）

一行 = 一次**真的拨号出去**的外部工具调用。理由见 `models/mcp_ext.py` 的模块 docstring：
crawl 的配额能"聚合"是因为它本来就有运行历史表可 `SUM`，而外部调用一张都没有。

⚠️ **没有数据迁移段** —— 新建表，不存在需要回填的存量语义。
（也刻意**不回填历史**：P0 起就没记过调用，「今天已经调了多少」从本迁移生效那刻起算，
回填一个假的历史只会让配额在升级当天突然超限。）

🔴 索引**同时**写在模型里（`models/mcp_ext.py::__table_args__`）与本迁移里：
运行期 `ensure_*` 那条腿走 `__table__.create`，「重启了新代码但没跑迁移」是常态，
两条腿必须产出**同构**的 schema。

DDL 用自省守卫包住（同 ⑤ `f6a7b8c9d0e1` 的写法）：表已存在则跳过。

Revision ID: a1b2c3d4e5f7
Revises: f6a7b8c9d0e1
Create Date: 2026-09-23 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f7'
down_revision: Union[str, Sequence[str], None] = 'f6a7b8c9d0e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "mcp_ext_calls"

#: 两条索引 —— 与 `models/mcp_ext.py::__table_args__` **逐字对应**（名字也必须一样）。
#: 🔴 第一条供「按空间算今日用量」（配额查询），第二条供「按空间+服务」（per-server 上限与排障）。
_INDEXES = (
    ("ix_mcp_ext_calls_tenant_started", ("tenant_id", "started_at", "id")),
    ("ix_mcp_ext_calls_tenant_server_started",
     ("tenant_id", "server_id", "started_at", "id")),
)


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _indexes(table: str) -> set[str]:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    """建表（幂等：已存在则跳过，不报错、不动已有数据）。"""
    if _TABLE not in _tables():
        op.create_table(
            _TABLE,
            sa.Column("id", sa.String(length=12), primary_key=True),
            sa.Column("tenant_id", sa.String(length=64), nullable=False),
            sa.Column("server_id", sa.String(length=24), nullable=False),
            sa.Column("tool", sa.String(length=128), nullable=True),
            sa.Column("ok", sa.Boolean(), nullable=True),
            sa.Column("elapsed_ms", sa.Integer(), nullable=True),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            mysql_engine="InnoDB",
            mysql_charset="utf8mb4",
        )
    # 🔴 索引**单独**判存在：表可能是运行期 `ensure_*` 建的（那条路径会连索引一起建），
    # 也可能是本迁移上一次执行到一半留下的。只看表存在就跳过会漏掉索引。
    existing = _indexes(_TABLE)
    for name, cols in _INDEXES:
        if name not in existing:
            op.create_index(name, _TABLE, list(cols))
    # 单列索引（模型里 `index=True` 的那两个）同样补齐
    for name, col in (("ix_mcp_ext_calls_tenant_id", "tenant_id"),
                      ("ix_mcp_ext_calls_server_id", "server_id")):
        if name not in existing:
            op.create_index(name, _TABLE, [col])


def downgrade() -> None:
    """⚠️ 删表 = 丢掉所有调用记录 ⇒ **今日配额计数归零**（会瞬间"恢复额度"）。

    与 ⑤ 的加列不同，这次**没有"只回代码"的等价路径** —— 表没了，配额就没了依据
    （`used_today` 读不到表会走 fail-open，等于当日无限）。要回退时知道这一点即可。
    """
    if _TABLE in _tables():
        op.drop_table(_TABLE)

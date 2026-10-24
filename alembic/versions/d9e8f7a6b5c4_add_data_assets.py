"""批 1：建 `data_assets`（资产台账 = 数据地图的登记面）

📐 权威稿：`docs/archive/platform-capability-batch1-design.md` §1。

## 为什么建表

数据地图今天是**只读派生**（每次打开现拼内省结果，不落任何存储）⇒ 没有责任人、
没有描述、没有生命周期，资产大屏也没有统计底座。台账把"人工维护的那一面"落下来。

## 🔴 幂等守卫：`init_meta_db()` 可能已经建过这张表

运行期 `create_all` 是常态（用户服务器就是 create_all 模式），那时这次 upgrade
必须**静默跳过**，否则 `op.create_table` 直接撞 "table already exists"。
⇒ 与 `b2c3d4e5f6a7` 同款逐表守卫 + 索引补建。

⚠️ 两条腿必须产出**同构** schema：索引名**逐字**取自模型的 `__table_args__`。
模型里列上**没有** `index=True`，所以这里的索引就是那两条，不多不少。

Revision ID: d9e8f7a6b5c4
Revises: f6b7c8d9e0a1
Create Date: 2026-10-25 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd9e8f7a6b5c4'
down_revision: Union[str, Sequence[str], None] = 'f6b7c8d9e0a1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ASSETS = "data_assets"

# 逐字取自 `models/catalog.py::DataAsset.__table_args__`
_IDX = (
    ("ux_data_assets_identity", ["tenant_id", "datasource_id", "db_name", "table_name"], True),
    ("ix_data_assets_tenant_ds", ["tenant_id", "datasource_id"], False),
)

_MYSQL_KW = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _index_names(table: str) -> set:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def _create_index(table: str, name: str, cols: list, *, unique: bool = False) -> None:
    """幂等建索引：表已存在（兜底腿先跑过）时也要能补齐。"""
    if name in _index_names(table):
        return
    op.create_index(name, table, cols, unique=unique)


def upgrade() -> None:
    if not _has_table(_ASSETS):
        op.create_table(
            _ASSETS,
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            # 空串 = 空间生成库；非空 = datasources 里的源 id
            sa.Column("datasource_id", sa.String(64), nullable=False),
            sa.Column("db_name", sa.String(128), nullable=False),
            sa.Column("table_name", sa.String(255), nullable=False),
            sa.Column("asset_type", sa.String(16), nullable=False),
            # 内省侧（自动维护）
            sa.Column("display_name", sa.String(255), nullable=False),
            sa.Column("first_seen_at", sa.DateTime()),
            sa.Column("last_seen_at", sa.DateTime()),
            # 人工侧（内省绝不覆盖）
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("owner", sa.String(128), nullable=False),
            sa.Column("tags", sa.String(255), nullable=False),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("created_at", sa.DateTime()),
            sa.Column("updated_at", sa.DateTime()),
            **_MYSQL_KW,
        )
    for name, cols, unique in _IDX:
        _create_index(_ASSETS, name, cols, unique=unique)


def downgrade() -> None:
    if _has_table(_ASSETS):
        op.drop_table(_ASSETS)

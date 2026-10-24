"""批 1-2：建 `data_lineage_edges`（任务级血缘边）

📐 权威稿：`docs/archive/platform-capability-batch1-design.md` §2。

## 为什么建表

数据地图的「引用」只答"谁在用它"（指标/术语/收藏…），答不了"数据从哪来、到哪去"。
而这件事的数据**已经在库里**：抽取任务知道 source 与 target，爬虫知道落地表。
缺的只是一张可查询的边表。

## 🔴 幂等守卫：`init_meta_db()` 可能已经建过这张表

与 `d9e8f7a6b5c4` 同款逐表守卫 + 索引补建（用户服务器就是 create_all 模式）。
⚠️ 两条腿必须产出**同构** schema：索引名**逐字**取自模型的 `__table_args__`。

Revision ID: e7c8d9f0a1b2
Revises: d9e8f7a6b5c4
Create Date: 2026-10-25 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e7c8d9f0a1b2'
down_revision: Union[str, Sequence[str], None] = 'd9e8f7a6b5c4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_EDGES = "data_lineage_edges"

# 逐字取自 `models/catalog.py::DataLineageEdge.__table_args__`
_IDX = (
    ("ux_data_lineage_identity",
     ["tenant_id", "edge_kind", "from_ref", "to_ref", "task_id"], True),
    ("ix_data_lineage_from", ["tenant_id", "from_ref"], False),
    ("ix_data_lineage_to", ["tenant_id", "to_ref"], False),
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
    if not _has_table(_EDGES):
        op.create_table(
            _EDGES,
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            # kind:identifier（crawl: / asset: / file:）
            sa.Column("from_ref", sa.String(512), nullable=False),
            sa.Column("to_ref", sa.String(512), nullable=False),
            sa.Column("edge_kind", sa.String(32), nullable=False),
            sa.Column("task_id", sa.String(64), nullable=False),
            sa.Column("run_id", sa.String(64), nullable=False),
            sa.Column("column_map", sa.Text(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("created_at", sa.DateTime()),
            sa.Column("updated_at", sa.DateTime()),
            **_MYSQL_KW,
        )
    for name, cols, unique in _IDX:
        _create_index(_EDGES, name, cols, unique=unique)


def downgrade() -> None:
    if _has_table(_EDGES):
        op.drop_table(_EDGES)

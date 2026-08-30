"""doc_folders / knowledge_bases 建表 + docs 补知识库列（幂等）

Revision ID: c5d6e7f8a9b0
Revises: b6c7d8e9f1a2
Create Date: 2026-08-30 12:00:00.000000

补全评估 P1-3 迁移缺口：生产 `alembic upgrade head` 后
- doc_folders / knowledge_bases 两张知识库表缺失（此前只由 kb/migrate 运行期 create_all 建）
- docs.kb_id/override/text_chars 列缺失（此前只由运行期幂等 ALTER 补）

本迁移全部带存在性守卫（inspector 自省），兼容两种存量：
- 全新库：alembic 升级即建全
- 已被运行期 create_all / ALTER 改过的库：逐表逐列跳过，不重复建导致 1050/1060 报错

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c5d6e7f8a9b0'
down_revision: Union[str, Sequence[str], None] = 'b6c7d8e9f1a2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _column_names(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _index_names(table: str) -> set[str]:
    return {ix["name"] for ix in sa.inspect(op.get_bind()).get_indexes(table)}


def _create_index(index_name: str, table: str, column: str) -> None:
    """仅当表缺该索引时创建（兼容 create_all 已建好的存量库）。"""
    if not _has_table(table) or index_name in _index_names(table):
        return
    op.create_index(op.f(index_name), table, [column], unique=False)


def upgrade() -> None:
    """知识库二级层级建表 + docs 补知识库列。"""
    # ── doc_folders ──
    if not _has_table("doc_folders"):
        op.create_table(
            "doc_folders",
            sa.Column("id", sa.String(length=12), nullable=False),
            sa.Column("tenant_id", sa.String(length=64), nullable=False),
            sa.Column("name", sa.String(length=128), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            mysql_charset="utf8mb4",
            mysql_engine="InnoDB",
        )
    _create_index("ix_doc_folders_tenant_id", "doc_folders", "tenant_id")

    # ── knowledge_bases ──
    if not _has_table("knowledge_bases"):
        op.create_table(
            "knowledge_bases",
            sa.Column("id", sa.String(length=12), nullable=False),
            sa.Column("tenant_id", sa.String(length=64), nullable=False),
            sa.Column("name", sa.String(length=128), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("folder_id", sa.String(length=12), nullable=True),
            sa.Column("strategy", sa.String(length=32), nullable=False),
            sa.Column("search_method", sa.String(length=32), nullable=False),
            sa.Column("chunk_size", sa.Integer(), nullable=False),
            sa.Column("chunk_overlap", sa.Integer(), nullable=False),
            sa.Column("top_k", sa.Integer(), nullable=False),
            sa.Column("delimiter", sa.String(length=16), nullable=False),
            sa.Column("parse_method", sa.String(length=32), nullable=False),
            sa.Column("parse_model", sa.String(length=32), nullable=False),
            sa.Column("embed_model", sa.String(length=64), nullable=False),
            sa.Column("rerank_enabled", sa.Boolean(), nullable=False),
            sa.Column("rerank_model", sa.String(length=64), nullable=False),
            sa.Column("rerank_threshold", sa.Float(), nullable=False),
            sa.Column("rerank_min", sa.Integer(), nullable=False),
            sa.Column("min_score", sa.Float(), nullable=False),
            sa.Column("hybrid_weight", sa.Float(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            mysql_charset="utf8mb4",
            mysql_engine="InnoDB",
        )
    _create_index("ix_knowledge_bases_tenant_id", "knowledge_bases", "tenant_id")
    _create_index("ix_knowledge_bases_folder_id", "knowledge_bases", "folder_id")

    # ── docs 补列（与运行期 kb/migrate._ensure_schema 同口径，幂等）──
    if _has_table("docs"):
        cols = _column_names("docs")
        if "kb_id" not in cols:
            op.add_column("docs", sa.Column("kb_id", sa.String(length=12), nullable=True))
        if "override" not in cols:
            op.add_column("docs", sa.Column("override", sa.JSON(), nullable=True))
        if "text_chars" not in cols:
            op.add_column("docs", sa.Column("text_chars", sa.Integer(), nullable=True))
        _create_index("ix_docs_kb_id", "docs", "kb_id")


def downgrade() -> None:
    """逆向：删 docs 补列 + 删两张知识库表（均带存在性守卫）。"""
    if _has_table("docs"):
        cols = _column_names("docs")
        if "kb_id" in cols:
            op.drop_index(op.f("ix_docs_kb_id"), table_name="docs")
            op.drop_column("docs", "kb_id")
        if "override" in cols:
            op.drop_column("docs", "override")
        if "text_chars" in cols:
            op.drop_column("docs", "text_chars")
    if _has_table("knowledge_bases"):
        op.drop_table("knowledge_bases")
    if _has_table("doc_folders"):
        op.drop_table("doc_folders")

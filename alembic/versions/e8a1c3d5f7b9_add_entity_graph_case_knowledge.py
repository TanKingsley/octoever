"""add `entity_graph_case_knowledge` (S8a case-knowledge metadata index)

Revision ID: e8a1c3d5f7b9
Revises: d3e5f7a9c1b2

为什么是新表：案例知识条目要能回到「哪次处置、哪几起案件、谁审的」，KB 文档
只有上传/就绪/失败，没有绑定也没有 `draft → active → retired`。正文**不在**这张
表里（真值 = 专用 KB 的 Markdown，`doc_id` 指过去），这张表只存索引。

🔴 表可能不存在（旧库/半升级）：`ensure_entity_graph_case_knowledge_table`
是另一条腿；这里仍先自省，缺表才建。
🔴 唯一键 `(tenant_id, dedupe_key)`：去重键是**成员集合哈希**（⛔ cluster_id，
簇 id 只在成员完全一样时稳定）。
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "e8a1c3d5f7b9"
down_revision = "d3e5f7a9c1b2"
branch_labels = None
depends_on = None

_TABLE = "entity_graph_case_knowledge"


def upgrade() -> None:
    bind = op.get_bind()
    if _TABLE in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("source_kind", sa.String(16), nullable=True),
        sa.Column("source_refs", sa.Text(), nullable=True),
        sa.Column("title", sa.String(200), nullable=True),
        sa.Column("tags", sa.Text(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("playbook", sa.Text(), nullable=True),
        sa.Column("doc_id", sa.String(64), nullable=True),
        sa.Column("kb_id", sa.String(12), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("dedupe_key", sa.String(64), nullable=True),
        sa.Column("created_by", sa.String(64), nullable=True),
        sa.Column("reviewed_by", sa.String(64), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("tenant_id", "dedupe_key",
                            name="uq_eg_case_knowledge_tenant_dedupe"),
        mysql_engine="InnoDB", mysql_charset="utf8mb4",
    )
    op.create_index("ix_eg_case_knowledge_tenant", _TABLE, ["tenant_id"])
    op.create_index("ix_eg_case_knowledge_status", _TABLE, ["status"])
    op.create_index("ix_eg_case_knowledge_doc", _TABLE, ["doc_id"])
    op.create_index("ix_eg_case_knowledge_dedupe", _TABLE, ["dedupe_key"])


def downgrade() -> None:
    bind = op.get_bind()
    if _TABLE in sa.inspect(bind).get_table_names():
        op.drop_table(_TABLE)

"""add personnel master index tables

Revision ID: b7e2a4c6d8f0
Revises: e9b1c3d5f7a9

批 1：重点人员主索引派生表。表可能已由启动兜底
`models/personnel.py::ensure_personnel_tables()` 建出 ⇒ 迁移逐表自省、幂等。
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "b7e2a4c6d8f0"
down_revision = "e9b1c3d5f7a9"
branch_labels = None
depends_on = None


def _create(name: str, columns: list[sa.Column], *,
            constraints: list | None = None,
            indexes: list[tuple[str, list[str]]] | None = None) -> None:
    bind = op.get_bind()
    if name in sa.inspect(bind).get_table_names():
        return
    op.create_table(name, *columns, *(constraints or []))
    for idx_name, cols in (indexes or []):
        op.create_index(idx_name, name, cols)


def upgrade() -> None:
    _create(
        "person_master",
        [
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("datasource_id", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("display_name", sa.String(128), server_default=""),
            sa.Column("aliases_json", sa.Text(), nullable=True),
            sa.Column("id_card_hash", sa.String(64), server_default=""),
            sa.Column("id_card_mask", sa.String(32), server_default=""),
            sa.Column("birth", sa.String(10), server_default=""),
            sa.Column("gender", sa.Integer(), server_default="0"),
            sa.Column("native_place", sa.String(255), server_default=""),
            sa.Column("current_address", sa.String(255), server_default=""),
            sa.Column("occupation", sa.String(64), server_default=""),
            sa.Column("industry", sa.String(64), server_default=""),
            sa.Column("work_status", sa.String(64), server_default=""),
            sa.Column("family_status", sa.String(64), server_default=""),
            sa.Column("prior_record", sa.Integer(), server_default="2"),
            sa.Column("role_flags", sa.String(32), server_default=""),
            sa.Column("identity_status", sa.String(16),
                      server_default="unresolved"),
            sa.Column("case_count", sa.Integer(), server_default="0"),
            sa.Column("source_count", sa.Integer(), server_default="0"),
            sa.Column("first_case_time", sa.DateTime(), nullable=True),
            sa.Column("last_case_time", sa.DateTime(), nullable=True),
            sa.Column("risk_tags_json", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        ],
        indexes=[
            ("ix_person_master_scope", ["tenant_id", "datasource_id"]),
            ("ix_person_master_idcard",
             ["tenant_id", "datasource_id", "id_card_hash"]),
            ("ix_person_master_last_case",
             ["tenant_id", "datasource_id", "last_case_time"]),
        ],
    )
    _create(
        "person_case_links",
        [
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("datasource_id", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("person_id", sa.String(32), nullable=False),
            sa.Column("case_id", sa.String(64), nullable=False),
            sa.Column("source_table", sa.String(32), nullable=False),
            sa.Column("source_id", sa.String(64), nullable=False),
            sa.Column("role", sa.String(16), server_default=""),
            sa.Column("match_rule", sa.String(32), server_default=""),
            sa.Column("confidence", sa.Float(), server_default="0"),
            sa.Column("case_type", sa.String(64), server_default=""),
            sa.Column("case_name", sa.String(255), server_default=""),
            sa.Column("case_time", sa.DateTime(), nullable=True),
            sa.Column("district", sa.String(64), server_default=""),
            sa.Column("amount", sa.Float(), server_default="0"),
            sa.Column("arrest_status", sa.Integer(), server_default="-1"),
            sa.Column("raw_name", sa.String(128), server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        ],
        constraints=[sa.UniqueConstraint(
            "tenant_id", "datasource_id", "source_table", "source_id",
            name="uq_person_case_source")],
        indexes=[
            ("ix_person_case_person", ["person_id", "case_time"]),
            ("ix_person_case_case", ["tenant_id", "datasource_id", "case_id"]),
        ],
    )
    _create(
        "person_identifiers",
        [
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("datasource_id", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("person_id", sa.String(32), nullable=False),
            sa.Column("kind", sa.String(16), nullable=False),
            sa.Column("value_hash", sa.String(64), nullable=False),
            sa.Column("value_mask", sa.String(64), server_default=""),
            sa.Column("source_table", sa.String(32), server_default=""),
            sa.Column("source_id", sa.String(64), server_default=""),
            sa.Column("confidence", sa.Float(), server_default="1"),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        ],
        constraints=[sa.UniqueConstraint(
            "tenant_id", "datasource_id", "person_id", "kind", "value_hash",
            name="uq_person_identifier")],
        indexes=[("ix_person_identifier_person", ["person_id", "kind"])],
    )
    _create(
        "person_relations",
        [
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("datasource_id", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("from_person_id", sa.String(32), nullable=False),
            sa.Column("to_person_id", sa.String(32), nullable=False),
            sa.Column("relation_type", sa.String(32), server_default=""),
            sa.Column("confidence", sa.Float(), server_default="0"),
            sa.Column("case_id", sa.String(64), server_default=""),
            sa.Column("source", sa.String(64), server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        ],
        indexes=[
            ("ix_person_relation_from",
             ["tenant_id", "datasource_id", "from_person_id"]),
            ("ix_person_relation_to",
             ["tenant_id", "datasource_id", "to_person_id"]),
        ],
    )


def downgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for name in ("person_relations", "person_identifiers",
                 "person_case_links", "person_master"):
        if name in existing:
            op.drop_table(name)

"""add `inv_alerts` / `inv_alert_hits` / `inv_ds_probes` + run `labels_evaluated`

Revision ID: c2d4e6f8a0b1
Revises: b7d9e1c3a5f2

🔴 三张新表是**研判预警流**与**数据源探测史**的唯一落库面：
`inv_alerts`（预警本体，按 `(tenant_id, dedupe_key)` 去重）、
`inv_alert_hits`（每次触发明细）、`inv_ds_probes`（心跳流水）。

🔴 台账补 `labels_evaluated` / `labels_reason`：预警流读面靠它区分
「最近一次没判标签」与「判了 0 命中」。**两列可空/默认空串 = 未知**，
⛔ 回填成 False（那会把升级前的运行读成「没判」）。

⚠️ 每一段都有存在性守卫：生产元库有 `alembic_version` 但停在旧版，
这三张表实际由 `models/base.py` 的 `ensure_*` 启动腿创建；迁移只是另一条腿。
两条腿必须同构（`tests/test_alembic_inv_alerts_migration.py` 钉住）。
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c2d4e6f8a0b1"
down_revision = "b7d9e1c3a5f2"
branch_labels = None
depends_on = None

_RUNS = "entity_graph_runs"
_ALERTS = "inv_alerts"
_HITS = "inv_alert_hits"
_PROBES = "inv_ds_probes"

_MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4",
          "mysql_collate": "utf8mb4_unicode_ci"}


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> set[str] | None:
    insp = sa.inspect(op.get_bind())
    if table not in insp.get_table_names():
        return None
    return {c["name"] for c in insp.get_columns(table)}


def _create_alerts() -> None:
    if _ALERTS in _tables():
        return
    op.create_table(
        _ALERTS,
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("source", sa.String(16), nullable=False, server_default=""),
        sa.Column("category", sa.String(32), nullable=False, server_default=""),
        sa.Column("category_label", sa.String(64), nullable=False, server_default=""),
        sa.Column("title", sa.String(200), nullable=False, server_default=""),
        sa.Column("entity_type", sa.String(32), nullable=False, server_default=""),
        sa.Column("entity_value", sa.String(128), nullable=False, server_default=""),
        sa.Column("entity_id", sa.String(192), nullable=False, server_default=""),
        sa.Column("members", sa.Text(), nullable=True),
        sa.Column("member_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("threshold", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(16), nullable=False, server_default=""),
        sa.Column("dedupe_key", sa.String(64), nullable=False, server_default=""),
        sa.Column("hits", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("acked_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("acked_at", sa.DateTime(), nullable=True),
        sa.Column("run_id", sa.String(32), nullable=False, server_default=""),
        sa.Column("plan_id", sa.String(32), nullable=False, server_default=""),
        sa.Column("first_seen_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("tenant_id", "dedupe_key", name="uq_inv_alerts_dedupe"),
        **_MYSQL,
    )
    op.create_index("ix_inv_alerts_tenant_id", _ALERTS, ["tenant_id"])
    op.create_index("ix_inv_alerts_feed", _ALERTS,
                    ["tenant_id", "status", "last_seen_at"])
    op.create_index("ix_inv_alerts_entity", _ALERTS, ["tenant_id", "entity_id"])


def _create_hits() -> None:
    if _HITS in _tables():
        return
    op.create_table(
        _HITS,
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("alert_id", sa.String(32), nullable=False),
        sa.Column("run_id", sa.String(32), nullable=False, server_default=""),
        sa.Column("plan_id", sa.String(32), nullable=False, server_default=""),
        sa.Column("source", sa.String(16), nullable=False, server_default=""),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("threshold", sa.Float(), nullable=True),
        sa.Column("fired_at", sa.DateTime(), nullable=True),
        **_MYSQL,
    )
    op.create_index("ix_inv_alert_hits_tenant_id", _HITS, ["tenant_id"])
    op.create_index("ix_inv_alert_hits_alert_id", _HITS, ["alert_id"])
    op.create_index("ix_inv_alert_hits_alert", _HITS,
                    ["tenant_id", "alert_id", "fired_at"])


def _create_probes() -> None:
    if _PROBES in _tables():
        return
    op.create_table(
        _PROBES,
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("datasource_id", sa.String(64), nullable=False),
        sa.Column("checked_at", sa.DateTime(), nullable=True),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(200), nullable=False, server_default=""),
        **_MYSQL,
    )
    op.create_index("ix_inv_ds_probes_tenant_id", _PROBES, ["tenant_id"])
    op.create_index("ix_inv_ds_probes_datasource_id", _PROBES, ["datasource_id"])
    op.create_index("ix_inv_ds_probes_ds", _PROBES,
                    ["tenant_id", "datasource_id", "checked_at"])


def upgrade() -> None:
    _create_alerts()
    _create_hits()
    _create_probes()
    cols = _columns(_RUNS)
    if cols is not None:
        if "labels_evaluated" not in cols:
            op.add_column(_RUNS, sa.Column("labels_evaluated", sa.Boolean(),
                                           nullable=True))
        if "labels_reason" not in cols:
            op.add_column(_RUNS, sa.Column("labels_reason", sa.String(200),
                                           nullable=False, server_default=""))


def downgrade() -> None:
    cols = _columns(_RUNS)
    if cols is not None:
        with op.batch_alter_table(_RUNS) as batch:
            if "labels_reason" in cols:
                batch.drop_column("labels_reason")
            if "labels_evaluated" in cols:
                batch.drop_column("labels_evaluated")
    tables = _tables()
    for name in (_PROBES, _HITS, _ALERTS):
        if name in tables:
            op.drop_table(name)

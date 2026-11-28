"""`c2d4e6f8a0b1` —— 预警流三表 + 台账 labels 两列（2026-11-29）。

与 `test_alembic_entity_graph_runs_migration.py` 同姿势的六条判据：

1. 🔴 冒烟升级后**列集合与模型逐字一致**（两条腿分叉只有线上静默空表）；
2. 🔴 三个查询形状的索引必须在（流按租户+状态+时间、明细按预警、探测按库+时间）；
3. 🔴 兜底腿（`ensure_*`）与迁移同构，且二次调用是 no-op；
4. 🔴 三条建表腿**必须接在 `init_meta_db` 里**（不接线 = 生产永远不建表）；
5. 表已存在时 upgrade 幂等、downgrade 删表并去掉台账两列；
6. 接在上一任 head（`b7d9e1c3a5f2`）后面 + 全局单 head。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from octoever.models.utilities import InvAlert, InvAlertHit, InvDsProbe

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "b7d9e1c3a5f2"
_NEW_REV = "c2d4e6f8a0b1"


def _stamp(url: str) -> None:
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(
                "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
            ))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                         {"v": _DOWN_REV})
    finally:
        eng.dispose()


def _cols(url: str, table: str) -> set[str] | None:
    eng = create_engine(url)
    try:
        insp = inspect(eng)
        if table not in insp.get_table_names():
            return None
        return {c["name"] for c in insp.get_columns(table)}
    finally:
        eng.dispose()


def _run(url: str, direction: str, target: str = _NEW_REV) -> None:
    from octoever.config import settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        if direction == "up":
            command.upgrade(cfg, target)
        else:
            command.downgrade(cfg, target)
    finally:
        settings.meta_database_url = old


def test_upgrade_creates_tables_matching_the_models():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        _run(url, "up", "heads")

        for model, table in ((InvAlert, "inv_alerts"),
                             (InvAlertHit, "inv_alert_hits"),
                             (InvDsProbe, "inv_ds_probes")):
            got = _cols(url, table)
            assert got is not None, f"{table} 没被建出来"
            model_cols = {c.name for c in model.__table__.columns}
            assert got == model_cols, (
                f"{table} 与模型分叉：多 {sorted(got - model_cols)} "
                f"少 {sorted(model_cols - got)}")

        eng = create_engine(url)
        try:
            insp = inspect(eng)
            feed = {i["name"] for i in insp.get_indexes("inv_alerts")}
            assert {"ix_inv_alerts_feed", "ix_inv_alerts_entity"} <= feed, feed
            hits = {i["name"] for i in insp.get_indexes("inv_alert_hits")}
            assert "ix_inv_alert_hits_alert" in hits, hits
            probes = {i["name"] for i in insp.get_indexes("inv_ds_probes")}
            assert "ix_inv_ds_probes_ds" in probes, probes
        finally:
            eng.dispose()


def test_upgrade_is_idempotent_when_tables_already_exist():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        _run(url, "up")
        _run(url, "up")      # 不抛错
        for model, table in ((InvAlert, "inv_alerts"),
                             (InvAlertHit, "inv_alert_hits"),
                             (InvDsProbe, "inv_ds_probes")):
            assert _cols(url, table) == {c.name for c in model.__table__.columns}


def test_ensure_legs_are_idempotent_and_match_the_migration():
    from octoever.models.utilities import (
        ensure_entity_graph_run_labels_columns, ensure_inv_alert_hits_table,
        ensure_inv_alerts_table, ensure_inv_ds_probes_table)

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        eng = create_engine(url)
        try:
            assert ensure_inv_alerts_table(eng) is True
            assert ensure_inv_alert_hits_table(eng) is True
            assert ensure_inv_ds_probes_table(eng) is True
            assert ensure_inv_alerts_table(eng) is False, "二次调用应是 no-op"
            assert ensure_inv_alert_hits_table(eng) is False
            assert ensure_inv_ds_probes_table(eng) is False
        finally:
            eng.dispose()
        for model, table in ((InvAlert, "inv_alerts"),
                             (InvAlertHit, "inv_alert_hits"),
                             (InvDsProbe, "inv_ds_probes")):
            assert _cols(url, table) == {c.name for c in model.__table__.columns}


def test_labels_ensure_leg_is_idempotent_and_needs_the_run_table():
    """台账两列：表在才补；二次调用 no-op；表不在返回 False（不炸启动）。"""
    from octoever.models.utilities import ensure_entity_graph_run_labels_columns

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        eng = create_engine(url)
        try:
            assert ensure_entity_graph_run_labels_columns(eng) is False
        finally:
            eng.dispose()

        # 老形状的台账：只建最小列集（ORM 的表现在**已经带**这两列，
        # 拿它建表测不出 ALTER 腿）。
        eng = create_engine(url)
        try:
            with eng.begin() as conn:
                conn.execute(text(
                    "CREATE TABLE entity_graph_runs ("
                    "id VARCHAR(32) NOT NULL PRIMARY KEY,"
                    "tenant_id VARCHAR(64) NOT NULL,"
                    "created_at DATETIME)"))
            assert ensure_entity_graph_run_labels_columns(eng) is True
            assert ensure_entity_graph_run_labels_columns(eng) is False
        finally:
            eng.dispose()
        assert {"labels_evaluated", "labels_reason"} <= _cols(url, "entity_graph_runs")


def test_ensure_legs_are_wired_into_init_meta_db():
    """🔴 建表腿没接线 = 服务器上永远不建表（只在日志里留一句 warning）。"""
    src = (ROOT / "src/octoever/models/base.py").read_text(encoding="utf-8")
    for name in ("ensure_inv_alerts_table", "ensure_inv_alert_hits_table",
                 "ensure_inv_ds_probes_table",
                 "ensure_entity_graph_run_labels_columns"):
        assert f"from .utilities import" in src
        assert name in src, f"{name} 没接在 init_meta_db 里"


def test_downgrade_drops_tables_and_labels_columns():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        # 老形状台账（带两列，模拟「已经升级过」的库）⇒ downgrade 要把它们去掉。
        eng = create_engine(url)
        try:
            with eng.begin() as conn:
                conn.execute(text(
                    "CREATE TABLE entity_graph_runs ("
                    "id VARCHAR(32) NOT NULL PRIMARY KEY,"
                    "tenant_id VARCHAR(64) NOT NULL,"
                    "labels_evaluated BOOLEAN,"
                    "labels_reason VARCHAR(200) NOT NULL DEFAULT '',"
                    "created_at DATETIME)"))
        finally:
            eng.dispose()
        _run(url, "up", "heads")
        _run(url, "down", _DOWN_REV)
        eng = create_engine(url)
        try:
            names = set(inspect(eng).get_table_names())
            assert not ({"inv_alerts", "inv_alert_hits", "inv_ds_probes"} & names)
        finally:
            eng.dispose()
        run_cols = _cols(url, "entity_graph_runs") or set()
        assert "labels_evaluated" not in run_cols
        assert "labels_reason" not in run_cols


def test_it_is_chained_onto_the_previous_head_and_keeps_a_single_head():
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    script = ScriptDirectory.from_config(cfg)

    rev = script.get_revision(_NEW_REV)
    assert rev.down_revision == _DOWN_REV, "接错位置 ⇒ 迁移会乱序跑"
    heads = script.get_heads()
    assert len(heads) == 1, f"分叉了：{heads}"
    chain = {r.revision for r in script.iterate_revisions(heads[0], "base")}
    assert _NEW_REV in chain, f"{_NEW_REV} 不在主线上：{sorted(chain)}"

"""`d4f6a8b0c2e3` —— `entity_graph_runs` 新表（研判运行台账 E8）。

六条判据（与 `test_alembic_entity_graph_merges_migration.py` 同姿势）：

1. 🔴 裸库升级后**列集合与模型逐字一致**（两条腿分叉只有线上静默空台账）；
2. 🔴 两个索引必须在（租户过滤 / 时间倒序都靠它们）；
3. 🔴 兜底腿（`ensure_entity_graph_runs_table`）与迁移同构，且二次调用是 no-op；
4. 🔴 兜底腿**必须接在 `init_meta_db` 里** —— 没接线 = 服务器上永远不建表；
5. 表已存在时 upgrade 幂等、downgrade 删表；
6. 接在上一任 head（`c3e5a7b9d1f2`）后面 + 全局单 head。

⚠️ 本文件**不整链重放**（链上有 MySQL-only 语法）。
⚠️ `alembic/env.py` 会**无条件**覆盖 URL ⇒ 必须改 `settings` 本身。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from octoever.models.utilities import EntityGraphRun

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "c3e5a7b9d1f2"        # entity_graph_merges（上一任 head）
_NEW_REV = "d4f6a8b0c2e3"
_TABLE = "entity_graph_runs"


def _stamp(url: str, create_table: bool = False) -> None:
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(
                "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
            ))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                         {"v": _DOWN_REV})
        if create_table:
            EntityGraphRun.__table__.create(eng)
    finally:
        eng.dispose()


def _cols(url: str, table: str = _TABLE) -> set[str]:
    eng = create_engine(url)
    try:
        return {c["name"] for c in inspect(eng).get_columns(table)}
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


def test_upgrade_creates_table_matching_the_model():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        # ⚠️ 升到**当前 head**（不是只升到本文件的新版本）：模型后来又加了
        #    `pack_version`（`a4c8e2f6b9d1`），只升一格必然与模型分叉。
        _run(url, "up", "heads")

        got = _cols(url)
        model_cols = {c.name for c in EntityGraphRun.__table__.columns}
        assert got == model_cols, (
            f"与模型分叉：多 {sorted(got - model_cols)} 少 {sorted(model_cols - got)}")

        eng = create_engine(url)
        try:
            idx = {i["name"] for i in inspect(eng).get_indexes(_TABLE)}
            assert {"ix_entity_graph_runs_tenant_id",
                    "ix_entity_graph_runs_created_at"} <= idx, idx
        finally:
            eng.dispose()


def test_upgrade_is_idempotent_when_table_already_exists():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url, create_table=True)
        _run(url, "up")      # 不抛错
        model_cols = {c.name for c in EntityGraphRun.__table__.columns}
        assert _cols(url) == model_cols


def test_ensure_leg_is_idempotent_and_matches_the_migration():
    from octoever.models.utilities import ensure_entity_graph_runs_table

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        eng = create_engine(url)
        try:
            assert ensure_entity_graph_runs_table(eng) is True
            assert ensure_entity_graph_runs_table(eng) is False, "二次调用应是 no-op"
        finally:
            eng.dispose()
        model_cols = {c.name for c in EntityGraphRun.__table__.columns}
        assert _cols(url) == model_cols


def test_ensure_leg_is_wired_into_init_meta_db():
    """🔴 建表腿没接线 = 服务器上永远不建表（只在日志里留一句 warning）。"""
    src = (ROOT / "src/octoever/models/base.py").read_text(encoding="utf-8")
    assert "ensure_entity_graph_runs_table" in src
    assert "from .utilities import ensure_entity_graph_runs_table" in src


def test_downgrade_drops_the_table():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        _run(url, "up")
        _run(url, "down", _DOWN_REV)
        eng = create_engine(url)
        try:
            assert _TABLE not in inspect(eng).get_table_names()
        finally:
            eng.dispose()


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

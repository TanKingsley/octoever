"""`f9b2d4e6a8c1` —— 全库串并挖掘快照表。

判据（与 `test_alembic_entity_graph_similarity_migration.py` 同姿势）：

1. 🔴 升级后表在，且 `payload` / 三态列 / `tenant_id` 都在（缺列 ⇒ 写入或读取静默失败）；
2. 🔴 幂等：表已在时再 up 不抛（启动兜底可能已建表）；
3. 🔴 启动兜底腿接在 `init_meta_db` 里 —— 没接线 = 旧元库（alembic 托管、`create_all`
   跳过）重启后挖出的快照无处可写，串并屏永远停在「还没挖过」；
4. 兜底函数本身在空库上建表、二次调用 no-op；
5. 接在上一任 head 后面，全局单 head；downgrade 能去掉这张表。

⚠️ `alembic/env.py` 会**无条件**覆盖 URL ⇒ 必须改 `settings` 本身。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "e8a1c3d5f7b9"
_NEW_REV = "f9b2d4e6a8c1"
_TABLE = "entity_graph_similarity_snapshots"
_COLS = {"id", "tenant_id", "created_at", "run_by", "trigger", "evaluated",
         "degraded", "case_count", "payload"}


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


def _tables(url: str) -> set[str]:
    eng = create_engine(url)
    try:
        return set(inspect(eng).get_table_names())
    finally:
        eng.dispose()


def _cols(url: str, table: str) -> set[str]:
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


def test_upgrade_creates_table_and_is_idempotent():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        _run(url, "up")
        assert _TABLE in _tables(url)
        assert _COLS <= _cols(url, _TABLE)
        _run(url, "up")  # 不抛错
        assert _TABLE in _tables(url)


def test_downgrade_drops_the_table():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        _run(url, "up")
        _run(url, "down", _DOWN_REV)
        assert _TABLE not in _tables(url)


def test_ensure_leg_is_wired_and_creates_table():
    """🔴 兜底腿没接线 ⇒ 旧元库重启后快照写不进去，界面上只像「还没挖过」。"""
    src = (ROOT / "src/octoever/models/base.py").read_text(encoding="utf-8")
    assert "ensure_entity_graph_similarity_snapshots_table(" in src, (
        "启动兜底腿没有接进 init_meta_db")

    from octoever.models.utilities import (
        ensure_entity_graph_similarity_snapshots_table,
    )

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        eng = create_engine(url)
        try:
            assert ensure_entity_graph_similarity_snapshots_table(eng) is True
            assert _TABLE in set(inspect(eng).get_table_names())
            assert ensure_entity_graph_similarity_snapshots_table(eng) is False
        finally:
            eng.dispose()


def test_chained_onto_previous_head_single_head():
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_revision(_NEW_REV).down_revision == _DOWN_REV
    heads = script.get_heads()
    assert heads == [_NEW_REV], f"分叉了：{heads}"


MUTATIONS = [
    ("F1 启动兜底腿没接线（旧元库重启后快照无处可写，界面只像「还没挖过」）",
     "src/octoever/models/base.py",
     "        ensure_entity_graph_similarity_snapshots_table(engine)\n",
     "",
     ("tests/test_alembic_entity_graph_similarity_snapshots_migration.py::"
      "test_ensure_leg_is_wired_and_creates_table")),

    ("F2 兜底腿不判表是否存在（每次启动都重跑 DDL）",
     "src/octoever/models/utilities.py",
     ('    if "entity_graph_similarity_snapshots" in inspector.get_table_names():\n'
      "        return False"),
     ('    if False:\n'
      "        return False"),
     ("tests/test_alembic_entity_graph_similarity_snapshots_migration.py::"
      "test_ensure_leg_is_wired_and_creates_table")),

    ("F3 downgrade 不删表（回退后残留一张无人读的表）",
     "alembic/versions/f9b2d4e6a8c1_add_entity_graph_similarity_snapshots.py",
     "        op.drop_table(_TABLE)",
     "        pass",
     ("tests/test_alembic_entity_graph_similarity_snapshots_migration.py::"
      "test_downgrade_drops_the_table")),
]

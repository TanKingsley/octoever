"""`c1e3f5a7b9d2` / `d3e5f7a9c1b2` —— 台账 S5 四列 + 处置 `members` + 候选簇 JSON。

判据（与 `test_alembic_entity_graph_run_trigger_migration.py` 同姿势）：

1. 🔴 升级后台账四列 + 处置 `members` 都在；
2. 🔴 幂等：列已在时不重复加；
3. 🔴 兜底两腿同构且二次调用 no-op；
4. 🔴 兜底两腿**必须接在 `init_meta_db` 里** —— 没接线 = 旧元库重启后读台账 500；
5. 接在上一任 head 后面 + 全局单 head，且 downgrade 能去掉列；
6. 🆕 候选簇 JSON 列（`d3e5f7a9c1b2`）落在 head 上、可单独回退。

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

_DOWN_REV = "c2d4e6f8a0b1"
_NEW_REV = "c1e3f5a7b9d2"
_HEAD_REV = "d3e5f7a9c1b2"
_RUNS = "entity_graph_runs"
_DECISIONS = "entity_graph_cluster_decisions"
_RUN_COLS = {"similarity_evaluated", "similarity_clusters",
             "similarity_cases", "similarity_degraded"}


def _stamp(url: str) -> None:
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(
                "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
            ))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                         {"v": _DOWN_REV})
            # 老形状（没有新列）：迁移只依赖「表存在 + 列名」。
            conn.execute(text(
                "CREATE TABLE entity_graph_runs ("
                "id VARCHAR(32) PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL, "
                "created_at DATETIME)"))
            conn.execute(text(
                "CREATE TABLE entity_graph_cluster_decisions ("
                "id VARCHAR(64) PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL)"))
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


def test_upgrade_adds_columns_and_is_idempotent():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        _run(url, "up")
        assert _RUN_COLS <= _cols(url, _RUNS)
        assert "members" in _cols(url, _DECISIONS)
        _run(url, "up")  # 不抛错
        assert _RUN_COLS <= _cols(url, _RUNS)


def test_downgrade_removes_columns():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        _run(url, "up")
        _run(url, "down", _DOWN_REV)
        assert not (_RUN_COLS & _cols(url, _RUNS))
        assert "members" not in _cols(url, _DECISIONS)


def test_ensure_legs_are_wired_into_init_meta_db():
    src = (ROOT / "src/octoever/models/base.py").read_text(encoding="utf-8")
    assert "ensure_entity_graph_run_similarity_columns(" in src
    assert "ensure_entity_graph_cluster_decision_members_column(" in src


def test_payload_column_lands_and_downgrades_alone():
    """候选簇 JSON 列：上到 head 才有；重复 up 不抛；回退一跳只去掉这一列。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        _run(url, "up", _HEAD_REV)
        assert "similarity_payload" in _cols(url, _RUNS)
        _run(url, "up", _HEAD_REV)  # 幂等
        _run(url, "down", _NEW_REV)  # 只回退 d3e5 这一跳
        assert "similarity_payload" not in _cols(url, _RUNS)
        assert _RUN_COLS <= _cols(url, _RUNS), "四列不该被一起回退"


def test_chained_onto_previous_head_single_head():
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_revision(_NEW_REV).down_revision == _DOWN_REV
    assert script.get_revision(_HEAD_REV).down_revision == _NEW_REV
    heads = script.get_heads()
    assert len(heads) == 1, f"分叉了：{heads}"

"""`b7d9e1c3a5f2` —— `entity_graph_runs.trigger` / `plan_id` 补列（自动研判 A9）。

五条判据（与 `test_alembic_entity_graph_run_pack_version_migration.py` 同姿势）：

1. 🔴 升级后**两列都在**（少 `plan_id` ⇒ 每日上限永远数到 0；少 `trigger` ⇒ 总览 500）；
2. 🔴 幂等：列已在时不重复加；
3. 🔴 兜底腿（`ensure_entity_graph_run_trigger_columns`）同构且二次调用 no-op；
4. 🔴 兜底腿**必须接在 `init_meta_db` 里** —— 没接线 = 旧元库重启后读台账 500；
5. 接在上一任 head 后面 + 全局单 head，且 downgrade 能去掉两列。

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

_DOWN_REV = "a4c8e2f6b9d1"
_NEW_REV = "b7d9e1c3a5f2"
_TABLE = "entity_graph_runs"


def _stamp(url: str) -> None:
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(
                "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
            ))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                         {"v": _DOWN_REV})
            # 老形状（没有 trigger / plan_id）：迁移只依赖「表存在 + 列名」。
            conn.execute(text(
                "CREATE TABLE entity_graph_runs ("
                "id VARCHAR(32) PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL, "
                "created_at DATETIME)"))
    finally:
        eng.dispose()


def _cols(url: str) -> set[str]:
    eng = create_engine(url)
    try:
        return {c["name"] for c in inspect(eng).get_columns(_TABLE)}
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


def test_upgrade_adds_both_columns_and_is_idempotent():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        _run(url, "up")
        cols = _cols(url)
        assert {"trigger", "plan_id"} <= cols
        _run(url, "up")      # 不抛错
        assert {"trigger", "plan_id"} <= _cols(url)


def test_downgrade_removes_both_columns():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        _run(url, "up")
        _run(url, "down", _DOWN_REV)
        assert not ({"trigger", "plan_id"} & _cols(url))


def test_ensure_leg_is_idempotent():
    from octoever.models.utilities import ensure_entity_graph_run_trigger_columns

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        eng = create_engine(url)
        try:
            assert ensure_entity_graph_run_trigger_columns(eng) is True
            assert ensure_entity_graph_run_trigger_columns(eng) is False
        finally:
            eng.dispose()
        assert {"trigger", "plan_id"} <= _cols(url)


def test_ensure_leg_is_wired_into_init_meta_db():
    src = (ROOT / "src/octoever/models/base.py").read_text(encoding="utf-8")
    assert "ensure_entity_graph_run_trigger_columns" in src
    assert ("from .utilities import ensure_entity_graph_run_trigger_columns" in src)


def test_it_is_chained_onto_the_previous_head_and_keeps_a_single_head():
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    script = ScriptDirectory.from_config(cfg)

    rev = script.get_revision(_NEW_REV)
    assert rev.down_revision == _DOWN_REV
    heads = script.get_heads()
    assert len(heads) == 1, f"分叉了：{heads}"
    chain = {r.revision for r in script.iterate_revisions(heads[0], "base")}
    assert _NEW_REV in chain

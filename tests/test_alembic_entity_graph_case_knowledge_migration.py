"""`e8a1c3d5f7b9` —— S8a 案例知识条目表。

判据：

1. 接在上一任 head `d3e5f7a9c1b2` 后面，且全局单 head；
2. 升级后表在、关键列在，`ensure_*` 兜底腿二次调用 no-op；
3. 回退一步后表消失（downgrade 可单独回退）。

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

_DOWN_REV = "d3e5f7a9c1b2"
_HEAD_REV = "e8a1c3d5f7b9"
_TABLE = "entity_graph_case_knowledge"
_COLS = {"id", "tenant_id", "source_kind", "source_refs", "title", "tags",
         "summary", "playbook", "doc_id", "kb_id", "status", "dedupe_key",
         "created_by", "reviewed_by", "reviewed_at", "created_at", "updated_at"}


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


def _run(url: str, direction: str, target: str) -> None:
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


def test_迁移_建表_兜底幂等_可回退():
    from octoever.models.base import get_meta_engine
    from octoever.models.utilities import ensure_entity_graph_case_knowledge_table

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        _run(url, "up", _HEAD_REV)
        eng = create_engine(url)
        try:
            insp = inspect(eng)
            assert _TABLE in insp.get_table_names()
            assert {c["name"] for c in insp.get_columns(_TABLE)} == _COLS
            uniques = {u["name"] for u in insp.get_unique_constraints(_TABLE)}
            assert "uq_eg_case_knowledge_tenant_dedupe" in uniques
            assert ensure_entity_graph_case_knowledge_table(eng) is False
        finally:
            eng.dispose()
        _run(url, "down", _DOWN_REV)
        eng = create_engine(url)
        try:
            assert _TABLE not in inspect(eng).get_table_names()
        finally:
            eng.dispose()

    # 兜底腿必须接线到 init_meta_db，且与迁移同一张表
    import inspect as pyinspect

    import octoever.models.base as mb

    assert "ensure_entity_graph_case_knowledge_table" in pyinspect.getsource(mb)
    assert get_meta_engine is not None


def test_迁移_链上单head():
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))
    assert script.get_heads() == [_HEAD_REV]
    rev = script.get_revision(_HEAD_REV)
    assert rev is not None and rev.down_revision == _DOWN_REV

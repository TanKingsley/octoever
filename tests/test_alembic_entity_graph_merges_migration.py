"""`c3e5a7b9d1f2` —— `entity_graph_merges` 新表（实体归一留痕 E7）。

五条判据（与 `test_alembic_semantic_exclusions_migration.py` 同姿势）：

1. 🔴 裸库升级后**列集合与模型逐字一致**（两条腿分叉只有线上 1146，没有红灯）；
2. 🔴 唯一键 `(tenant_id, candidate_id)` 必须在 —— 它是"同一候选只留一次判断"的
   最后一道闸，少了它并发能写出两行、界面就要猜哪条有效；
3. 🔴 兜底腿（`ensure_entity_graph_merges_table`）与迁移同构，且二次调用是 no-op；
4. 表已存在时 upgrade 幂等、downgrade 删表；
5. 接在上一任 head（`9a8b7c6d5e4f`）后面 + 全局单 head。

⚠️ 本文件**不整链重放**（链上有 MySQL-only 语法）。
⚠️ `alembic/env.py` 会**无条件**覆盖 URL ⇒ 必须改 `settings` 本身。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from octoever.models.utilities import EntityGraphMerge

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "9a8b7c6d5e4f"        # agent_turns graphs（上一任 head）
_NEW_REV = "c3e5a7b9d1f2"
_TABLE = "entity_graph_merges"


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
            EntityGraphMerge.__table__.create(eng)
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
        _run(url, "up")

        got = _cols(url)
        model_cols = {c.name for c in EntityGraphMerge.__table__.columns}
        assert got == model_cols, (
            f"与模型分叉：多 {sorted(got - model_cols)} 少 {sorted(model_cols - got)}")

        eng = create_engine(url)
        try:
            insp = inspect(eng)
            names = {u["name"] for u in insp.get_unique_constraints(_TABLE)}
            assert "uq_entity_graph_merges_tenant_cand" in names, \
                "少了唯一键 (tenant_id, candidate_id)"
            idx = {i["name"] for i in insp.get_indexes(_TABLE)}
            assert {"ix_entity_graph_merges_tenant_id",
                    "ix_entity_graph_merges_candidate_id"} <= idx, idx
        finally:
            eng.dispose()


def test_upgrade_is_idempotent_when_table_already_exists():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url, create_table=True)
        _run(url, "up")      # 不抛错
        model_cols = {c.name for c in EntityGraphMerge.__table__.columns}
        assert _cols(url) == model_cols


def test_ensure_leg_is_idempotent_and_matches_the_migration():
    from octoever.models.utilities import ensure_entity_graph_merges_table

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        eng = create_engine(url)
        try:
            assert ensure_entity_graph_merges_table(eng) is True
            assert ensure_entity_graph_merges_table(eng) is False, "二次调用应是 no-op"
        finally:
            eng.dispose()
        model_cols = {c.name for c in EntityGraphMerge.__table__.columns}
        assert _cols(url) == model_cols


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

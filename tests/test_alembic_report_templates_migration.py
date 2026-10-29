"""`a9c1e3f5b7d2` —— 建自定义报告模板 `report_templates`（S4）。

四个场景（照 `test_alembic_agent_attachment_migration.py` 的同款姿势）：

1. **裸库** ⇒ upgrade 后表在，列集合与索引名集合都与模型逐字一致。
2. 🔴 **「重启了新代码但没跑迁移」**（常态）：`ensure_report_templates_table`
   已经建过 ⇒ 再跑迁移必须**静默跳过**，不许撞 "table already exists"。
3. **downgrade 能跑**。
4. **接在上一任 head 后面**（单 head 只证明没分叉，证明不了接对位置）。

⚠️ 本文件**不整链重放**：链上有 MySQL-only 语法（见 memory「隔离验证 alembic 迁移」）。
所以只把临时库造在 `down_revision` 上、单跑这一条。
⚠️ `alembic/env.py` 会**无条件**把 URL 覆盖成 `settings.meta_database_url`
⇒ 必须改 `settings` 本身，光给 `Config` 设 URL 没用。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from octoever.models.report_template import ReportTemplate

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "e6b8d0f2a4c6"        # S1 的期次三列（上一任 head）
_NEW_REV = "a9c1e3f5b7d2"

_TABLE = ReportTemplate.__tablename__


def _stamp_at(url: str) -> None:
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


def _indexes(url: str, table: str) -> set[str]:
    eng = create_engine(url)
    try:
        return {i["name"] for i in inspect(eng).get_indexes(table)}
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


# ═══════════════════════════════════════════════════════════
# 1. 裸库建表（列 + 索引都与模型同构）
# ═══════════════════════════════════════════════════════════

def test_upgrade_creates_the_table_with_the_model_columns_and_indexes():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        assert _tables(url) == {"alembic_version"}, "夹具本身就不该有这张表"

        _run(url, "up")

        assert _TABLE in _tables(url), f"{_TABLE} 没建出来"
        assert _cols(url, _TABLE) == {c.name for c in ReportTemplate.__table__.columns}, (
            "迁移那条腿的列集合与模型不一致 —— 两条腿分叉，而**没有任何红灯**")
        assert _indexes(url, _TABLE) == {
            i.name for i in ReportTemplate.__table__.indexes}, (
            "索引名分叉：本地（alembic）与服务器（create_all）会长得不一样")


# ═══════════════════════════════════════════════════════════
# 2. 「重启了新代码但没跑迁移」⇒ 必须静默跳过
# ═══════════════════════════════════════════════════════════

def test_upgrade_skips_when_the_ensure_leg_already_created_it():
    """🔴 这条兜底腿**每次启动都在跑**（`init_meta_db()` 无条件调），所以是常态。"""
    from octoever.models.report_template import ensure_report_templates_table

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)

        eng = create_engine(url)
        try:
            assert ensure_report_templates_table(eng) == [_TABLE]
            assert ensure_report_templates_table(eng) == [], "二次调用应是 no-op"
        finally:
            eng.dispose()

        _run(url, "up")                       # 哨兵就是"它没抛"
        assert _TABLE in _tables(url)


# ═══════════════════════════════════════════════════════════
# 3. downgrade
# ═══════════════════════════════════════════════════════════

def test_downgrade_drops_the_table():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _run(url, "up")
        _run(url, "down", _DOWN_REV)
        assert _TABLE not in _tables(url)


# ═══════════════════════════════════════════════════════════
# 4. 接在上一任 head 后面（而不是分叉）
# ═══════════════════════════════════════════════════════════

def test_it_is_chained_onto_the_previous_head_and_keeps_a_single_head():
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    script = ScriptDirectory.from_config(cfg)

    rev = script.get_revision(_NEW_REV)
    assert rev.down_revision == _DOWN_REV, "接错位置 ⇒ 别人的迁移会在本表之前/之后乱序跑"
    # ⚠️ 这里判的是「**这条**在主线里、且全局只有一个 head」，⛔ 不是「这条就是 head」——
    # 后者每加一条迁移都要改一次，改到第 N 次就没人看了（而分叉恰恰要在那时发现）。
    heads = script.get_heads()
    assert len(heads) == 1, f"分叉了：{heads}"
    chain = {r.revision for r in script.iterate_revisions(heads[0], "base")}
    assert _NEW_REV in chain, f"{_NEW_REV} 不在主线上：{sorted(chain)}"

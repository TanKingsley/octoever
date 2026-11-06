"""`a4d1b7c2e9f3` —— `report_plans` 加统计区间两列（批 3d）。

用户 2026-11-04：「（未识别时间区间）目前也没有指定时间区间的地方啊」⇒
区间写进计划、每期都用。它是**加列**，所以照 `test_alembic_report_run_file_migration.py`
的同款姿势：

1. 🔴 **表已存在、但缺这两列**（本地元库 alembic 托管，升级完不跑迁移就是这样）
   ⇒ 迁移必须把列加上，且加完之后**列集合与模型逐字一致**。
2. 🔴 **兜底腿（`ensure_report_plans_table`）与迁移同构**：服务器是 `create_all` 模式，
   那条腿才是它唯一的加列路径；分叉 ⇒ 本地全绿、线上计划页 500。
3. 兜底腿幂等（二次调用不再改列集合）。
4. downgrade 删掉这两列、**别碰别列**。
5. 接在上一任 head 后面 + 全局单 head。

⚠️ 本文件**不整链重放**（链上有 MySQL-only 语法）。
⚠️ `alembic/env.py` 会**无条件**覆盖 URL ⇒ 改 `settings` 本身。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from octoever.models.report_plan import ReportPlan

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "e1b2c3d4f5a6"        # 上一任 head
_NEW_REV = "a4d1b7c2e9f3"

_TABLE = "report_plans"
_NEW_COLS = {"range_start", "range_end"}


def _stamp(url: str) -> None:
    """造出「升级前」：按**模型**建表，再把这两列删掉。

    🔴 不手写最小表：那样「加完列与模型逐字一致」这条判据就测不了
    （缺的永远不止这两列）。
    """
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(
                "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
            ))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                         {"v": _DOWN_REV})
        ReportPlan.__table__.create(eng)
        with eng.begin() as conn:
            for name in sorted(_NEW_COLS):
                conn.execute(text(f"ALTER TABLE {_TABLE} DROP COLUMN {name}"))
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


def test_upgrade_adds_the_two_columns_on_an_existing_table():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        assert not (_NEW_COLS & _cols(url)), "夹具本身就不该已经有这两列"

        _run(url, "up")

        got = _cols(url)
        assert _NEW_COLS <= got, f"迁移没把两列加上：缺 {sorted(_NEW_COLS - got)}"
        model_cols = {c.name for c in ReportPlan.__table__.columns}
        assert got == model_cols, f"与模型分叉：多 {sorted(got - model_cols)} 少 {sorted(model_cols - got)}"


def test_downgrade_drops_only_the_two_columns():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        _run(url, "up")
        _run(url, "down", _DOWN_REV)

        got = _cols(url)
        assert not (_NEW_COLS & got), "downgrade 之后这两列应该没有"
        assert {"id", "tenant_id", "cron", "created_by"} <= got, "⛔ 别把别的列一起删了"


def test_ensure_leg_adds_the_same_columns_and_is_idempotent():
    """服务器那条腿（`create_all` 模式）唯一的加列路径。"""
    from octoever.models.report_plan import ensure_report_plans_table

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        eng = create_engine(url)
        try:
            ensure_report_plans_table(eng)
            assert _NEW_COLS <= _cols(url), "兜底腿没补上统计区间两列"
            before = _cols(url)
            ensure_report_plans_table(eng)
            assert _cols(url) == before, "二次调用不该再改列集合（幂等）"
        finally:
            eng.dispose()
        assert _NEW_COLS <= _cols(url)


def test_it_is_chained_onto_the_previous_head_and_keeps_a_single_head():
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    script = ScriptDirectory.from_config(cfg)

    rev = script.get_revision(_NEW_REV)
    assert rev.down_revision == _DOWN_REV, "接错位置 ⇒ 别人的迁移会乱序跑"
    heads = script.get_heads()
    assert len(heads) == 1, f"分叉了：{heads}"
    chain = {r.revision for r in script.iterate_revisions(heads[0], "base")}
    assert _NEW_REV in chain, f"{_NEW_REV} 不在主线上：{sorted(chain)}"


MUTATIONS = [
    (
        "B3d-5 迁移跳过加列（本地元库升级后统计区间永远存不进去、计划页 500）",
        "alembic/versions/a4d1b7c2e9f3_add_report_plan_range.py",
        '        if not _has_column("report_plans", col):\n',
        "        if False:\n",
        "tests/test_alembic_report_plan_range_migration.py"
        "::test_upgrade_adds_the_two_columns_on_an_existing_table",
    ),
]

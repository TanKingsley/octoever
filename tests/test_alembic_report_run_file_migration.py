"""`b5d9e2f7a1c3` —— `report_runs` 补产物位置三列（BR-5）。

照 `test_alembic_report_templates_migration.py` 的同款姿势，但这一条是**加列**，
所以「裸库」这个场景没有意义（表不存在时迁移按设计直接返回）—— 真正常态是：

1. 🔴 **表已存在、但缺这三列**（本地元库是 alembic 托管的，升级完不跑迁移就是这样）
   ⇒ 迁移必须把列加上，且加完之后**列集合与模型逐字一致**。
2. 🔴 **兜底腿（`ensure_report_runs_columns`）与迁移同构**：服务器是 `create_all` 模式，
   那条腿才是它唯一的加列路径；两条腿分叉 ⇒ 本地全绿、线上 500。
3. 兜底腿幂等（二次调用 no-op）。
4. downgrade 删掉这三列、**别碰别列**。
5. 接在上一任 head 后面 + 全局单 head。

⚠️ 本文件**不整链重放**：链上有 MySQL-only 语法（见 memory「隔离验证 alembic 迁移」）。
⚠️ `alembic/env.py` 会**无条件**把 URL 覆盖成 `settings.meta_database_url`
⇒ 必须改 `settings` 本身，光给 `Config` 设 URL 没用。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from octoever.models.report import ReportRun

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "f4b7c9d1e3a5"        # 批 A 的审计三列（上一任 head）
_NEW_REV = "b5d9e2f7a1c3"

_TABLE = "report_runs"
_NEW_COLS = {"attachment_id", "conversation_id", "plan_id"}
def _stamp(url: str) -> None:
    """造出「上一任 head 的样子」：先按**模型**建表，再把 BR-5 那三列删掉。

    🔴 为什么不手写一张最小表：那样「加完列之后与模型逐字一致」这条判据就**测不了**
    （缺的永远不止这三列）。用模型自己建、再删三列，起点才是真正的"升级前"。
    """
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(
                "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
            ))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                         {"v": _DOWN_REV})
        ReportRun.__table__.create(eng)
        with eng.begin() as conn:
            for name in sorted(_NEW_COLS):
                conn.execute(text(f"ALTER TABLE {_TABLE} DROP COLUMN {name}"))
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


def test_upgrade_adds_the_three_columns_on_an_existing_table():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        assert not (_NEW_COLS & _cols(url, _TABLE)), "夹具本身就不该已经有这三列"

        _run(url, "up")

        got = _cols(url, _TABLE)
        assert _NEW_COLS <= got, f"迁移没把三列加上：缺 {sorted(_NEW_COLS - got)}"
        # 🔴 加完之后必须与模型逐字一致 —— 两条腿分叉时**没有任何红灯**，
        #    只有线上 INSERT 报"列不存在"。
        model_cols = {c.name for c in ReportRun.__table__.columns}
        assert got == model_cols, f"与模型分叉：多 {sorted(got - model_cols)} 少 {sorted(model_cols - got)}"


def test_downgrade_drops_only_the_three_columns():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        _run(url, "up")
        _run(url, "down", _DOWN_REV)

        got = _cols(url, _TABLE)
        assert not (_NEW_COLS & got), "downgrade 之后这三列应该没有"
        assert {"id", "tenant_id", "title"} <= got, "⛔ 别把别的列一起删了"


def test_ensure_leg_is_idempotent_and_matches_the_migration():
    """服务器那条腿（`create_all` 模式）唯一的加列路径。"""
    from octoever.models.report import ensure_report_runs_columns

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp(url)
        eng = create_engine(url)
        try:
            added = ensure_report_runs_columns(eng)
            assert _NEW_COLS <= set(added), f"兜底腿没补全：{added}"
            assert ensure_report_runs_columns(eng) == [], "二次调用应是 no-op"
        finally:
            eng.dispose()
        assert _NEW_COLS <= _cols(url, _TABLE)


def test_it_is_chained_onto_the_previous_head_and_keeps_a_single_head():
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    script = ScriptDirectory.from_config(cfg)

    rev = script.get_revision(_NEW_REV)
    assert rev.down_revision == _DOWN_REV, "接错位置 ⇒ 别人的迁移会在本表之前/之后乱序跑"
    heads = script.get_heads()
    assert len(heads) == 1, f"分叉了：{heads}"
    chain = {r.revision for r in script.iterate_revisions(heads[0], "base")}
    assert _NEW_REV in chain, f"{_NEW_REV} 不在主线上：{sorted(chain)}"

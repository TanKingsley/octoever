"""`f7a8b9c0d1e2` + `c9d0e1f2a3b4` —— 建 NL2SQL 评估/标注五张表。

四个场景（照 `test_alembic_agent_eval_migration.py` 的同款姿势）：

1. **裸库** ⇒ upgrade 后五张表都在。
2. 🔴 **「重启了新代码但没跑迁移」**（本仓常态）：兜底腿 `ensure_nl2sql_eval_tables`
   已经建过 ⇒ 再跑迁移必须**静默跳过**，不许撞 "table already exists"。
3. **两条腿 schema 同构**（逐表比列集合 + 索引名集合）—— 否则"有没有跑迁移"
   会让两个库形状不同，而没有任何红灯能查出来。
4. **downgrade 能跑**（五张表都删掉）。

⚠️ 只把临时库造在 `down_revision` 上、单跑这两条（链上有 MySQL-only 语法）。
⚠️ `alembic/env.py` 会**无条件**把 URL 覆盖成 `settings.meta_database_url`
⇒ 必须改 `settings` 本身，光给 `Config` 设 URL 没用。
⚠️ 五张表**没有外键** ⇒ 夹具不需要预建任何邻居表。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from octoever.models.nl2sql_eval import (
    NL2SQLEvalCase,
    NL2SQLEvalItem,
    NL2SQLEvalReview,
    NL2SQLEvalRun,
    NL2SQLEvalSet,
)

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "d1c2b3a4e5f6"
_NEW_REV = "c9d0e1f2a3b4"

#: A2：`nl2sql_eval_items` 加 `metric_hit` / `metric_first` 的独立迁移。
MIG_METRIC_COLUMNS_REV = "b7c1d2e3f4a5"
MIG_METRIC_COLUMNS_REV_DOWN = "d2e3f4a5b6c8"

_MODELS = (NL2SQLEvalSet, NL2SQLEvalCase, NL2SQLEvalRun, NL2SQLEvalItem,
           NL2SQLEvalReview)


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


def _alembic(url: str, action: str, target: str) -> None:
    from octoever.config import settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        getattr(command, action)(cfg, target)
    finally:
        settings.meta_database_url = old


def test_upgrade_creates_all_five_tables():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        assert _tables(url) == {"alembic_version"}

        _alembic(url, "upgrade", _NEW_REV)

        missing = {m.__tablename__ for m in _MODELS} - _tables(url)
        assert not missing, f"这些表没建出来：{sorted(missing)}"


def test_upgrade_skips_when_the_ensure_leg_already_created_them():
    from octoever.models.utilities import ensure_nl2sql_eval_tables

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)

        eng = create_engine(url)
        try:
            created = ensure_nl2sql_eval_tables(eng)
            assert set(created) == {m.__tablename__ for m in _MODELS}
            assert ensure_nl2sql_eval_tables(eng) == [], "二次调用应是 no-op"
        finally:
            eng.dispose()

        _alembic(url, "upgrade", _NEW_REV)  # 哨兵 = 它没抛
        assert _tables(url) >= {m.__tablename__ for m in _MODELS}


def test_both_legs_produce_the_same_schema():
    from octoever.models.utilities import ensure_nl2sql_eval_tables

    with tempfile.TemporaryDirectory() as tmp:
        mig_url = f"sqlite:///{Path(tmp) / 'mig.db'}"
        ens_url = f"sqlite:///{Path(tmp) / 'ens.db'}"
        _stamp_at(mig_url)
        _stamp_at(ens_url)
        _alembic(mig_url, "upgrade", _NEW_REV)
        eng = create_engine(ens_url)
        try:
            ensure_nl2sql_eval_tables(eng)
        finally:
            eng.dispose()

        # 🔴 A2 的两个指标列由**更晚的一条迁移**（`b7c1d2e3f4a5`）加，不在本文件
        # 这两条里（⚠️ 本文件刻意只跑到 `_NEW_REV`：链上有 MySQL-only 语法，
        # 往上跑会炸）。所以这里**只放行恰好这两列**，其余列仍逐字相等 ——
        # 放宽成"忽略差异"就再也拦不住新漂移了。这两列本身的迁移见
        # `test_metric_columns_migration_is_isolated`。
        _LATER = {"metric_hit", "metric_first"}
        for m in _MODELS:
            name = m.__tablename__
            mig_cols, ens_cols = _cols(mig_url, name), _cols(ens_url, name)
            if m is NL2SQLEvalItem:
                assert mig_cols | _LATER == ens_cols, f"{name} 列不一致"
                assert mig_cols <= ens_cols, f"{name} 迁移腿多出了列"
            else:
                assert mig_cols == ens_cols, f"{name} 列不一致"
            assert _indexes(mig_url, name) == _indexes(ens_url, name), f"{name} 索引不一致"


def test_metric_columns_migration_is_isolated():
    """A2 的新列：**只跑这一条**（临时库造在它的 `down_revision` 上）。

    为什么不像上面那样升级到本文件的两条：链上还有别的迁移，而本文件的前提是
    "库里只有评估五张表"。把库 stamp 在我这条的 down_revision（`d2e3f4a5b6c8`）上，
    alembic 就只会跑 `b7c1d2e3f4a5` 这一条。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        eng = create_engine(url)
        try:
            with eng.begin() as conn:
                conn.execute(text(
                    "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
                ))
                conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                             {"v": MIG_METRIC_COLUMNS_REV_DOWN})
                conn.execute(text(
                    "CREATE TABLE nl2sql_eval_items (id VARCHAR(32) PRIMARY KEY, run_id VARCHAR(32))"
                ))
        finally:
            eng.dispose()

        _alembic(url, "upgrade", MIG_METRIC_COLUMNS_REV)
        assert {"metric_hit", "metric_first"} <= _cols(url, "nl2sql_eval_items")
        # 幂等：再跑一次不许撞 "duplicate column"
        _alembic(url, "upgrade", MIG_METRIC_COLUMNS_REV)


def test_downgrade_drops_all_five_tables():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _alembic(url, "upgrade", _NEW_REV)
        _alembic(url, "downgrade", _DOWN_REV)
        assert _tables(url) == {"alembic_version"}

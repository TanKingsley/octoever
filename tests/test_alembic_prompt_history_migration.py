"""`f6b7c8d9e0a1` —— 建 `prompt_template_history`（P1-1 模板版本历史）。

四个场景（照 `test_alembic_nl2sql_eval_migration.py` 的同款姿势）：

1. **裸库** ⇒ upgrade 后表在、列与索引齐。
2. 🔴 **「重启了新代码但没跑迁移」**（本仓常态）：兜底腿
   `ensure_prompt_template_history_table` 已经建过 ⇒ 再跑迁移必须**静默跳过**。
3. **两条腿 schema 同构**（列集合 + 索引名集合）—— 否则"有没有跑迁移"会让两个库形状不同。
4. **downgrade 能跑**（表删掉）。

⚠️ 只把临时库造在 `down_revision` 上、单跑这一条（链上有 MySQL-only 语法）。
⚠️ `alembic/env.py` 会**无条件**把 URL 覆盖成 `settings.meta_database_url`
⇒ 必须改 `settings` 本身，光给 `Config` 设 URL 没用。
⚠️ 本表**没有外键** ⇒ 夹具不需要预建任何邻居表。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from octoever.models.nl2sql import PromptTemplateHistory

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "e3f4a5b6c7d8"
_NEW_REV = "f6b7c8d9e0a1"
_TBL = PromptTemplateHistory.__tablename__

_COLS = {"id", "template_id", "tenant_id", "version", "name", "description",
         "system_prompt", "user_prompt", "author", "created_at"}
_IDX = {"ix_prompt_template_history_template_id", "ix_prompt_template_history_tenant_id"}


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


def _cols(url: str) -> set[str]:
    eng = create_engine(url)
    try:
        return {c["name"] for c in inspect(eng).get_columns(_TBL)}
    finally:
        eng.dispose()


def _indexes(url: str) -> set[str]:
    eng = create_engine(url)
    try:
        return {i["name"] for i in inspect(eng).get_indexes(_TBL)}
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


def test_upgrade_creates_table_with_columns_and_indexes():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        assert _TBL not in _tables(url)

        _alembic(url, "upgrade", _NEW_REV)

        assert _TBL in _tables(url)
        assert _cols(url) == _COLS
        assert _indexes(url) == _IDX


def test_upgrade_skips_when_the_ensure_leg_already_created_it():
    from octoever.models.utilities import ensure_prompt_template_history_table

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)

        eng = create_engine(url)
        try:
            assert ensure_prompt_template_history_table(eng) is True
            assert ensure_prompt_template_history_table(eng) is False, "二次调用应是 no-op"
        finally:
            eng.dispose()

        _alembic(url, "upgrade", _NEW_REV)  # 哨兵 = 它没抛
        assert _TBL in _tables(url)


def test_both_legs_produce_the_same_schema():
    from octoever.models.utilities import ensure_prompt_template_history_table

    with tempfile.TemporaryDirectory() as tmp:
        mig_url = f"sqlite:///{Path(tmp) / 'mig.db'}"
        ens_url = f"sqlite:///{Path(tmp) / 'ens.db'}"
        _stamp_at(mig_url)
        _alembic(mig_url, "upgrade", _NEW_REV)
        eng = create_engine(ens_url)
        try:
            ensure_prompt_template_history_table(eng)
        finally:
            eng.dispose()

        assert _cols(mig_url) == _cols(ens_url), "列不一致"
        assert _indexes(mig_url) == _indexes(ens_url), "索引不一致"


def test_downgrade_drops_table():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _alembic(url, "upgrade", _NEW_REV)
        _alembic(url, "downgrade", _DOWN_REV)
        assert _TBL not in _tables(url)

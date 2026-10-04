"""`f1b2c3d4e5a6` —— 建 `agent_config_changes` 一张表（批 14b）。

四个场景（照 `test_alembic_agent_eval_migration.py` 的同款姿势）：

1. **裸库** ⇒ upgrade 后表在，且**列集合与索引名集合**都与模型逐字一致
   （索引写在模型 `__table_args__` 里 ⇒ 兜底腿会带上，迁移那条腿必须同构，
   否则"走兜底的库"与"走迁移的库"结构不一致，而**没有任何红灯**）。
2. 🔴 **「重启了新代码但没跑迁移」**（常态）：`ensure_agent_eval_tables` 已经建过
   ⇒ 再跑迁移必须**静默跳过**，不许撞 "table already exists"。
   ⚠️ 本表**不在 `agent_eval_*` 前缀下** —— 这条用例同时也是"它到底有没有被挂进
   那条兜底腿"的**行为**判据（⛔ 不是去 grep 那行源码）。
3. **两条腿 schema 同构**（列集合 + 索引名集合）。
4. **downgrade 能跑**（表删掉）。

🔴 **本表不入 TTL**（`agent/retention.py`）：它是评估时间线的尾端，与评估集同一生命周期。
本文件不测 TTL（那是 TTL 自己那批的用例），只在此记一笔。

⚠️ 本文件**不整链重放**：链上有 MySQL-only 语法（见 memory「隔离验证 alembic 迁移」）。
所以只把临时库造在 `down_revision`（`e7f8a9b0c1d2`）上、单跑这一条，⛔ 不写 `upgrade head`。
⚠️ 本表**没有外键** ⇒ 夹具不需要预建任何邻居表。

⚠️ `alembic/env.py` 会**无条件**把 URL 覆盖成 `settings.meta_database_url`
⇒ 必须改 `settings` 本身，光给 `Config` 设 URL 没用。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from octoever.models.agent_eval import AgentConfigChange

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "e7f8a9b0c1d2"
_NEW_REV = "f1b2c3d4e5a6"

_TABLE = AgentConfigChange.__tablename__
#: 🔴 **逐字**取自模型：两条腿必须同名（兜底腿走 `__table__.create` 自动建索引）。
_IDX = "ix_agent_config_changes_tenant_created"


def _stamp_at(url: str) -> None:
    """预建一个真的停在 `e7f8a9b0c1d2` 的库（只放 `alembic_version`）。

    本迁移建的表**没有外键** ⇒ 不需要任何邻居表。
    """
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


def _upgrade(url: str, target: str = _NEW_REV) -> None:
    from octoever.config import settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        command.upgrade(cfg, target)
    finally:
        settings.meta_database_url = old


def _downgrade(url: str, target: str) -> None:
    from octoever.config import settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        command.downgrade(cfg, target)
    finally:
        settings.meta_database_url = old


# ═══════════════════════════════════════════════════════════
# 1. 裸库建表（列 + 索引都与模型同构）
# ═══════════════════════════════════════════════════════════

def test_upgrade_creates_the_table():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        assert _tables(url) == {"alembic_version"}, "夹具本身就不该有这张表"

        _upgrade(url)

        assert _TABLE in _tables(url)
        model_cols = {c.name for c in AgentConfigChange.__table__.columns}
        assert _cols(url, _TABLE) == model_cols, "列集合与模型不一致"
        assert _IDX in _indexes(url, _TABLE), "迁移这条腿没建那个复合索引"


# ═══════════════════════════════════════════════════════════
# 2. 「重启了新代码但没跑迁移」⇒ 必须静默跳过
# ═══════════════════════════════════════════════════════════

def test_upgrade_skips_when_the_ensure_leg_already_created_it():
    """🔴 这条兜底腿**每天都在跑**（`init_meta_db()` 无条件调），所以这个场景是常态。

    ⚠️ 顺带钉住**它有没有被挂进那条兜底腿**：本表的名字**不带** `agent_eval_` 前缀，
    所以"照着前缀看对不对"这个直觉在这里是错的 —— 而漏挂的症状是
    **生产上重启新代码却不建表**（表不存在时读面只是空、写面 500）。
    """
    from octoever.models.utilities import ensure_agent_eval_tables

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)

        eng = create_engine(url)
        try:
            created = ensure_agent_eval_tables(eng)
        finally:
            eng.dispose()
        assert _TABLE in created, "兜底腿没把这张表算进去"

        # 再跑迁移：必须静默跳过（⛔ 不许 `table already exists`）
        _upgrade(url)
        assert _TABLE in _tables(url)


# ═══════════════════════════════════════════════════════════
# 3. 两条腿 schema 同构
# ═══════════════════════════════════════════════════════════

def test_both_legs_produce_the_same_schema():
    """🔴 迁移腿 vs 兜底腿，**列集合 + 索引名集合**都要逐字相同。

    两条腿产出不同 schema 的失效形态是**静默**的：走兜底的库（"重启了新代码
    但没跑迁移"的那些）少一个索引 ⇒ 查询全表扫，而**只是慢**。
    """
    from octoever.models.utilities import ensure_agent_eval_tables

    with tempfile.TemporaryDirectory() as tmp:
        url_a = f"sqlite:///{Path(tmp) / 'a.db'}"
        url_b = f"sqlite:///{Path(tmp) / 'b.db'}"
        _stamp_at(url_a)
        _upgrade(url_a)

        # b 走兜底腿：把**别的**表先建出来，独独留下这一张给 `ensure_*`
        eng = create_engine(url_b)
        try:
            from octoever.models.base import Base

            for t in Base.metadata.sorted_tables:
                if t.name != _TABLE:
                    t.create(eng)
        finally:
            eng.dispose()
        eng = create_engine(url_b)
        try:
            assert _TABLE in ensure_agent_eval_tables(eng)
        finally:
            eng.dispose()

        assert _cols(url_a, _TABLE) == _cols(url_b, _TABLE)
        assert _indexes(url_a, _TABLE) == _indexes(url_b, _TABLE)


# ═══════════════════════════════════════════════════════════
# 4. downgrade
# ═══════════════════════════════════════════════════════════

def test_downgrade_drops_the_table():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _upgrade(url)
        assert _TABLE in _tables(url)

        _downgrade(url, _DOWN_REV)
        assert _TABLE not in _tables(url)

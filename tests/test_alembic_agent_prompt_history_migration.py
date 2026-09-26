"""`b8c9d0e1f2a3` —— 建 `agent_prompt_history`（工作台提示词的快照 / 回滚）。

四个场景：

1. **裸库**（停在 `e5f6a7b8c9d0`、**没有**这张表）⇒ upgrade 后表在，且**两个列索引都在**
   （索引写在模型列定义里 ⇒ 兜底腿会带上，迁移那条腿必须逐一同构，否则
   "走兜底的库"与"走迁移的库"性能与结构不一致，而没有任何红灯）。
2. 🔴 **「重启了新代码但没跑迁移」**（常态）：`ensure_agent_prompt_history_table`
   已经建过 ⇒ 再跑迁移必须**静默跳过**，不许撞 "table already exists"。
3. **两条腿 schema 同构**（列集合 + 索引名集合）—— 与
   `test_alembic_agent_turn_timeout_migration.py` 第 4 个场景同款。
4. **downgrade 能跑**（删表；⚠️ 本仓惯例是回退只回代码，⛔ 别真去 downgrade）。

⚠️ 本文件**不整链重放**：链上的 `461650d6ae07` 用了 MySQL-only 语法，SQLite 上跑不通
（见 memory「隔离验证 alembic 迁移」）。所以只把临时库造在 `down_revision` 上、单跑这一条。

⚠️ `alembic/env.py` 会**无条件**把 URL 覆盖成 `settings.meta_database_url`
⇒ 必须改 `settings` 本身，光给 `Config` 设 URL 没用（`_upgrade` 里那两行）。
"""

from __future__ import annotations

import importlib.util
import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "e5f6a7b8c9d0"
_NEW_REV = "b8c9d0e1f2a3"
_MIGRATION_FILE = ALEMBIC_DIR / "versions" / "b8c9d0e1f2a3_add_agent_prompt_history.py"

_TABLE = "agent_prompt_history"

#: 与 `models/nl2sql.py::AgentPromptHistory` **逐字对应**。
_EXPECTED_COLS = {"id", "tpl_id", "tenant_id", "system_prompt", "author", "created_at"}
#: 模型里 `index=True` 的两个列索引 + 主键。
_EXPECTED_INDEXES = {
    "ix_agent_prompt_history_tpl_id",
    "ix_agent_prompt_history_tenant_id",
}

_DOWN_MIN_TABLES = (
    "CREATE TABLE tenants ("
    "tenant_id VARCHAR(64) NOT NULL PRIMARY KEY, name VARCHAR(128) NOT NULL DEFAULT '', "
    "description VARCHAR(512) NOT NULL DEFAULT '', database_url VARCHAR(512) NOT NULL DEFAULT '', "
    "config JSON, features JSON, skill_packs JSON, mcp_ext JSON, "
    "created_at DATETIME, updated_at DATETIME)"
)
_PROMPT_TEMPLATES_DDL = (
    "CREATE TABLE prompt_templates ("
    "id VARCHAR(24) NOT NULL PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL, "
    "name VARCHAR(128), description VARCHAR(512), system_prompt TEXT, user_prompt TEXT, "
    "is_default BOOLEAN, created_at DATETIME, updated_at DATETIME)"
)


def _stamp_at(url: str) -> None:
    """预建一个真的停在 `e5f6a7b8c9d0` 的库。

    ⚠️ 只预建**本迁移会碰到的邻居**（`tenants` 与 `prompt_templates`）：这张新表
    **没有 FK**（`tpl_id` 刻意不是外键，见模型 docstring），所以严格说建表不需要它们；
    预建是为了让"迁移能在一个像样的库里跑"这条断言成立（照两条同款迁移测试的姿势）。
    """
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text(_DOWN_MIN_TABLES))
        conn.execute(text(_PROMPT_TEMPLATES_DDL))
        conn.execute(text(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
        ))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                     {"v": _DOWN_REV})
    eng.dispose()


def _tables(url: str) -> set[str]:
    return set(inspect(create_engine(url)).get_table_names())


def _cols(url: str, table: str = _TABLE) -> set[str]:
    return {c["name"] for c in inspect(create_engine(url)).get_columns(table)}


def _indexes(url: str, table: str = _TABLE) -> set[str]:
    return {i["name"] for i in inspect(create_engine(url)).get_indexes(table)}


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


def _migration_module():
    """按**文件路径**导入这条迁移（`versions/` 不是包，没有 `__init__.py`）。"""
    spec = importlib.util.spec_from_file_location("_mig_b8c9d0e1f2a3", _MIGRATION_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ═══════════════════════════════════════════════════════════
# 1. 裸库建表（含两个列索引）
# ═══════════════════════════════════════════════════════════

def test_upgrade_creates_the_table_with_its_indexes():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        assert _TABLE not in _tables(url), "夹具本身就不该有这张表"

        _upgrade(url)

        assert _TABLE in _tables(url)
        assert _cols(url) == _EXPECTED_COLS
        assert _indexes(url) == _EXPECTED_INDEXES, (
            "索引与模型不一致 —— 模型里 `index=True` 的两列经 `__table__.create` "
            "会带上索引，迁移那条腿必须逐一同构（否则走兜底的库缺索引，没有任何红灯）")


# ═══════════════════════════════════════════════════════════
# 2. 「重启了新代码但没跑迁移」⇒ 必须静默跳过
# ═══════════════════════════════════════════════════════════

def test_upgrade_skips_when_the_ensure_leg_already_created_it():
    """🔴 这条兜底腿**每天都在跑**（`init_meta_db()` 无条件调），所以这个场景是常态。

    失败形态很响（`table already exists`）但**发生在生产启动时**，
    而单跑迁移的开发机上永远看不到。
    """
    from octoever.models.utilities import ensure_agent_prompt_history_table

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)

        eng = create_engine(url)
        try:
            assert ensure_agent_prompt_history_table(eng) is True
            assert ensure_agent_prompt_history_table(eng) is False, "二次调用应是 no-op"
        finally:
            eng.dispose()
        before = (_cols(url), _indexes(url))

        _upgrade(url)  # 不应抛

        assert (_cols(url), _indexes(url)) == before


# ═══════════════════════════════════════════════════════════
# 3. 两条腿 schema 同构
# ═══════════════════════════════════════════════════════════

def test_both_legs_produce_the_same_schema():
    """腿 A = 运行时 `ensure_*`（真实启动路径）；腿 B = 迁移。列与索引都必须一致。

    ⚠️ 与下一条**不重复**：这条比的是"最终结构"，读不出"模型里到底声明了哪几个
    索引"以外的信息 —— 下一条钉的是**表名**这个字面量（`_TABLE` 写错一个字，
    兜底腿会在库里建出**第二张**同义表，而两条腿各自的断言都可能仍然通过）。
    """
    from octoever.models.nl2sql import AgentPromptHistory
    from octoever.models.utilities import ensure_agent_prompt_history_table

    assert {c.name for c in AgentPromptHistory.__table__.columns} == _EXPECTED_COLS, (
        "ORM 模型与夹具的期望列集合不同 —— 两条腿不同步")

    with tempfile.TemporaryDirectory() as tmp:
        url_a = f"sqlite:///{Path(tmp) / 'a.db'}"
        _stamp_at(url_a)
        eng_a = create_engine(url_a)
        try:
            ensure_agent_prompt_history_table(eng_a)
        finally:
            eng_a.dispose()

        url_b = f"sqlite:///{Path(tmp) / 'b.db'}"
        _stamp_at(url_b)
        _upgrade(url_b)

        assert _cols(url_a) == _cols(url_b), (
            f"两条腿的列不一致：仅兜底有 {_cols(url_a) - _cols(url_b)}，"
            f"仅迁移有 {_cols(url_b) - _cols(url_a)}")
        assert _indexes(url_a) == _indexes(url_b)


def test_the_migration_and_the_ensure_leg_target_the_same_table_name():
    """两条腿的**表名字面量**必须一致（`_TABLE` vs 模型的 `__tablename__`）。"""
    from octoever.models.nl2sql import AgentPromptHistory

    assert _migration_module()._TABLE == AgentPromptHistory.__tablename__ == _TABLE


# ═══════════════════════════════════════════════════════════
# 4. 兜底腿确实接在启动路径上（否则"重启即自愈"是假的）
# ═══════════════════════════════════════════════════════════

def test_the_ensure_leg_is_wired_into_init_meta_db():
    """🔴 **接线**这条单独钉一次：函数写好了但没人调 = 最典型的漏点。

    判据是**源码里的调用**（`init_meta_db` 的函数体里出现这个名字），
    因为"重启即自愈"整条论证都建立在"无条件跑"之上 —— 挪进
    `if not alembic_managed:` 里就等于没有（那正是本仓反复踩的坑）。
    """
    import inspect

    from octoever.models import base as base_mod

    src = inspect.getsource(base_mod.init_meta_db)
    assert "ensure_agent_prompt_history_table" in src
    assert "if not alembic_managed" in src, "自检：基线形状变了，这条断言的前提要重新看"


# ═══════════════════════════════════════════════════════════
# 5. downgrade 能跑
# ═══════════════════════════════════════════════════════════

def test_downgrade_drops_the_table():
    """⚠️ 本仓惯例：回退版本时**只回代码、别跑 downgrade**。

    这条只证明迁移链是双向闭合的（删表**不会**丢掉当前提示词 —— 它在
    `prompt_templates` 里；丢掉的只是"回得去"的能力），⛔ 不是叫人去跑它。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _upgrade(url)
        assert _TABLE in _tables(url)

        _downgrade(url, _DOWN_REV)

        assert _TABLE not in _tables(url)

"""`a9b8c7d6e5f4` —— `agent_eval_items` 补人工评分三列（好 / 一般 / 差）。

四个场景：

1. **存量库**（停在父版本 `e8f9a0b1c2d3`、items 表还没有这三列）⇒ upgrade 后三列都在。
2. 🔴 **`rating` 的缺省值是空串，不是 NULL**：空串 = "还没评"这个**已知状态**。
   （⚠️ 与 `rounds` 那条可空列正好相反 —— 那边 NULL 才 = "信息不存在"。）
3. **「重启了新代码但没跑迁移」**（常态）：`ensure_agent_eval_tables` 已经补过，
   再跑迁移必须**静默跳过**，不许撞 duplicate column。
4. **两条腿（运行时兜底 / 迁移）列集合一致**，且 `rating` / `rated_by` 都 NOT NULL。

⚠️ 本文件**不整链重放**：临时库造在父版本形状上，只跑这一条迁移。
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

_BOOT_REV = "d2e3f4a5b6c7"       # 建评估表的迁移的**父**
_PARENT_REV = "e8f9a0b1c2d3"     # 本迁移的父（= 本批落地时的 head）
_NEW_REV = "a9b8c7d6e5f4"
_TABLE = "agent_eval_items"
_COLS = ("rating", "rated_by", "rated_at")


def _stamp_at(url: str, rev: str) -> None:
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(
                "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
            ))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                         {"v": rev})
    finally:
        eng.dispose()


def _upgrade(url: str, target: str) -> None:
    from octoever.config import settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        command.upgrade(cfg, target)
    finally:
        settings.meta_database_url = old


def _columns(url: str) -> set[str]:
    eng = create_engine(url)
    try:
        return {c["name"] for c in inspect(eng).get_columns(_TABLE)}
    finally:
        eng.dispose()


def _not_null(url: str, col: str) -> bool:
    eng = create_engine(url)
    try:
        for c in inspect(eng).get_columns(_TABLE):
            if c["name"] == col:
                return not bool(c["nullable"])
        raise AssertionError(f"{_TABLE} 没有 {col} 这一列")
    finally:
        eng.dispose()


def _parent_shaped(url: str) -> None:
    """造一个真的停在父版本、且表已存在的库（= 线上升级前的样子）。"""
    _stamp_at(url, _BOOT_REV)
    _upgrade(url, _PARENT_REV)


# ═══════════════════════════════════════════════════════════
# 1 / 2. 存量库补列；缺省值是空串（= 还没评）
# ═══════════════════════════════════════════════════════════

def test_upgrade_adds_the_three_columns_to_an_existing_table():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _parent_shaped(url)
        assert not (set(_COLS) & _columns(url)), "夹具本身就不该有这三列"

        _upgrade(url, _NEW_REV)

        assert set(_COLS) <= _columns(url)


def test_rating_defaults_to_empty_string_meaning_unrated():
    """🔴 存量行读出来是 `''`，**不是 NULL** —— "还没评"是一个已知状态。

    变异：DDL 写成 `VARCHAR(8)`（可空无默认）⇒ 存量行是 NULL ⇒ 红；
    写成 `DEFAULT NULL` ⇒ 同样红。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _parent_shaped(url)
        eng = create_engine(url)
        try:
            with eng.begin() as conn:
                conn.execute(text(
                    "INSERT INTO agent_eval_items (id, run_id, tenant_id, case_id, repeat_idx, "
                    "unfinished, iters, elapsed_ms, rounds, trace, answer, skill_versions, "
                    "usage, denied_tools, error) VALUES "
                    "('i00000000001', 'r1', 'default', 'c1', 0, '', 1, 10, '[]', '[]', "
                    "'答', '{}', '{}', '[]', '')"
                ))
        finally:
            eng.dispose()

        _upgrade(url, _NEW_REV)

        eng = create_engine(url)
        try:
            with eng.connect() as conn:
                row = conn.execute(text(
                    f"SELECT {', '.join(_COLS)} FROM {_TABLE} WHERE id = 'i00000000001'"
                )).one()
        finally:
            eng.dispose()
        assert row[0] == "", f"存量行的 rating 应是空串，实得 {row[0]!r}"
        assert row[1] == "", f"存量行的 rated_by 应是空串，实得 {row[1]!r}"
        assert row[2] is None, f"存量行的 rated_at 应是 NULL，实得 {row[2]!r}"
        assert _not_null(url, "rating") is True, "rating 必须是 NOT NULL DEFAULT ''"
        assert _not_null(url, "rated_by") is True, "rated_by 必须是 NOT NULL DEFAULT ''"


# ═══════════════════════════════════════════════════════════
# 3. 「重启了新代码但没跑迁移」⇒ 必须静默跳过
# ═══════════════════════════════════════════════════════════

def test_upgrade_skips_when_ensure_already_added_them():
    """兜底腿每天都在跑（`init_meta_db()` 无条件调），所以这是**常态**。

    失败形态很响（MySQL 1060 duplicate column）但发生在生产启动时。
    """
    from octoever.models.utilities import ensure_agent_eval_tables

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _parent_shaped(url)

        eng = create_engine(url)
        try:
            ensure_agent_eval_tables(eng)
        finally:
            eng.dispose()
        before = _columns(url)
        assert set(_COLS) <= before, "兜底腿没补上这三列"

        _upgrade(url, _NEW_REV)  # 不应抛「duplicate column」

        assert _columns(url) == before


# ═══════════════════════════════════════════════════════════
# 4. 两条腿 schema 同构
# ═══════════════════════════════════════════════════════════

def test_both_legs_produce_the_same_column_set():
    from octoever.models.agent_eval import AgentEvalItem
    from octoever.models.utilities import ensure_agent_eval_tables

    model_cols = {c.name for c in AgentEvalItem.__table__.columns}
    assert set(_COLS) <= model_cols, "ORM 模型没声明这三列 —— 两条腿不同步"

    with tempfile.TemporaryDirectory() as tmp:
        mig_url = f"sqlite:///{Path(tmp) / 'mig.db'}"
        ens_url = f"sqlite:///{Path(tmp) / 'ens.db'}"
        _parent_shaped(mig_url)
        _upgrade(mig_url, _NEW_REV)

        eng = create_engine(ens_url)
        try:
            ensure_agent_eval_tables(eng)
        finally:
            eng.dispose()

        assert _columns(mig_url) == _columns(ens_url), (
            f"{_TABLE} 两条腿的列不一致")

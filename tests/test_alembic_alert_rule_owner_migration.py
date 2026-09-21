"""alembic 迁移 d3e4f5a6b7c8 —— alert_rules 加 owner_user_id。

两个场景（同 `test_alembic_kb_migration.py` 的口径）：

- **存量库**（本迁移唯一真实面对的形状）：`alert_rules` 已存在且有数据、没有 owner 列 →
  加列 + **存量行回填 `''`**（回填成「通用规则」恰好就是它们本来的语义）+ 建复合索引；
- **已被运行期兜底改过的库**：列已存在 → 跳过不报 1060/duplicate column。

隔离测本迁移：临时 SQLite 预建 `alert_rules` 后 stamp 到 `down_revision`（c2d3e4f5a6b7），
再 `upgrade head` —— 全链路在 SQLite 跑不动（链中有 MySQL 专有 ALTER）。
"""

import tempfile
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "c2d3e4f5a6b7"
_INDEX = "ix_alert_rules_tenant_owner"

# 与迁移前真实 schema 同形的最小表（只列本迁移关心的部分）
_RULES_DDL = (
    "CREATE TABLE alert_rules ("
    "id VARCHAR(12) NOT NULL PRIMARY KEY, "
    "tenant_id VARCHAR(64) NOT NULL, "
    "name VARCHAR(64), "
    "enabled BOOLEAN, "
    "created_at DATETIME)"
)


def _stamp_at(url: str, *, pre_create_column: bool = False) -> str:
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text(_RULES_DDL))
        conn.execute(text(
            "INSERT INTO alert_rules (id, tenant_id, name, enabled) "
            "VALUES ('old1', 'default', '存量规则甲', 1), ('old2', 'default', '存量规则乙', 1)"))
        conn.execute(text(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                     {"v": _DOWN_REV})
        if pre_create_column:
            # 模拟「运行期 ensure_alert_rule_owner_column 已经补过列」的库（§ 运行期幂等兜底）
            conn.execute(text(
                "ALTER TABLE alert_rules ADD COLUMN owner_user_id VARCHAR(64) NOT NULL DEFAULT ''"))
    eng.dispose()
    return url


def _run_upgrade(url: str) -> None:
    from octoever.config import settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        command.upgrade(cfg, "head")
    finally:
        settings.meta_database_url = old


def test_upgrade_adds_owner_column_and_backfills_existing_rows():
    """存量行回填 `''` —— 也就是「它们本来就是通用规则」，零语义变更。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _run_upgrade(url)

        insp = inspect(create_engine(url))
        assert "owner_user_id" in {c["name"] for c in insp.get_columns("alert_rules")}
        assert _INDEX in {i["name"] for i in insp.get_indexes("alert_rules")}

        eng = create_engine(url)
        with eng.begin() as conn:
            rows = conn.execute(text("SELECT id, owner_user_id FROM alert_rules ORDER BY id")).fetchall()
        eng.dispose()
        assert rows == [("old1", ""), ("old2", "")], "存量行必须回填空串（= 通用规则）"


def test_upgrade_is_idempotent_when_runtime_fallback_already_added_it():
    """🔴 列已存在（运行期 `ensure_alert_rule_owner_column` 先跑过）→ 跳过，不报 duplicate column。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url, pre_create_column=True)
        _run_upgrade(url)          # 不应抛错

        insp = inspect(create_engine(url))
        assert "owner_user_id" in {c["name"] for c in insp.get_columns("alert_rules")}
        assert _INDEX in {i["name"] for i in insp.get_indexes("alert_rules")}


def test_upgrade_is_a_noop_when_table_absent():
    """表都没有的库（极早期/自建）→ 静默跳过，别把整条迁移链炸掉。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        eng = create_engine(url)
        with eng.begin() as conn:
            conn.execute(text(
                "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                         {"v": _DOWN_REV})
        eng.dispose()

        _run_upgrade(url)          # 不应抛错
        assert not inspect(create_engine(url)).has_table("alert_rules")


def test_downgrade_drops_index_and_column():
    """回退把两样都摘掉（有损：会丢掉全部个人规则的归属）。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _run_upgrade(url)

        from octoever.config import settings

        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(ALEMBIC_DIR))
        old = settings.meta_database_url
        settings.meta_database_url = url
        try:
            command.downgrade(cfg, f"{_DOWN_REV}")
        finally:
            settings.meta_database_url = old

        insp = inspect(create_engine(url))
        assert "owner_user_id" not in {c["name"] for c in insp.get_columns("alert_rules")}
        assert _INDEX not in {i["name"] for i in insp.get_indexes("alert_rules")}

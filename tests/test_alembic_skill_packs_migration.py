"""④ 的 alembic 迁移 —— `tenants.skill_packs` + 三张语义表的 `pack_id`/`pack_version`。

两个场景，对应两种真实部署顺序：

1. **全新升级**：从 `c8d9e0f1a2b3` 升到 **`d9e0f1a2b3c4`** ⇒ 五列齐全，且**存量行一条不丢**。
2. **「重启了新代码但没跑迁移」**（这是常态，不是异常）：运行期的 `create_all` /
   `ensure_tenant_feature_columns` / `ensure_semantic_pack_columns` 已经补过列了，
   此时再跑迁移 ⇒ 必须**跳过**而不是撞 `duplicate column name`。
   第 2 条正是 `upgrade()` 里那圈自省守卫存在的理由。

🔴 **只造 `down_revision` 上的库，不重放整链**，且升级**只跑到本迁移**（`_TARGET_REV`）
—— ⛔ **不是 `upgrade("head")`**（2026-09-27 修）。这条原先写的是 `head`，当时 head 恰好
就是本迁移；但**链会继续长**，每长一笔都会顺手多跑一段，撞上这个最小库里没有的表
（`tests/test_alembic_kb_migration.py` / `_api_keys_` / `_alert_rule_owner_` 三个文件
就是这么整片红的）。本文件当时**侥幸还绿**，但形状完全一样 ⇒ 一起收掉。
「这一笔仍挂在通向 head 的链上」这个原意图由 `_assert_target_is_on_path_to_head` 承担，
那条断言不碰数据库。
本仓整链在 SQLite 上跑不通（`461650d6ae07` 用了 MySQL-only 的
`ALTER TABLE ... ALTER COLUMN ... TYPE VARCHAR(16)`），从空库重放必炸在无关的地方。
详见 [[alembic-isolated-migration-verification]]。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

#: 本迁移的 `down_revision`（② P1 的迁移）。
_DOWN_REV = "c8d9e0f1a2b3"

#: 本迁移自己的 revision（`_DOWN_REV` 的**子**）。升级只跑到这里，⛔ 不跑 head。
_TARGET_REV = "d9e0f1a2b3c4"

_SEMANTIC_TABLES = ("semantic_terms", "semantic_metrics", "semantic_relations")
_PACK_COLS = {"pack_id", "pack_version"}

#: 与迁移前的存量 schema 逐列镜像（只列本迁移会碰的列）。
_LEGACY_DDL = (
    "CREATE TABLE tenants ("
    "tenant_id VARCHAR(64) NOT NULL PRIMARY KEY, name VARCHAR(128) NOT NULL DEFAULT '', "
    "description VARCHAR(512) NOT NULL DEFAULT '', database_url VARCHAR(512) NOT NULL DEFAULT '', "
    "config JSON, features JSON, created_at DATETIME, updated_at DATETIME)",
    "CREATE TABLE semantic_terms ("
    "id VARCHAR(8) NOT NULL PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL, "
    "name VARCHAR(128) DEFAULT '', aliases VARCHAR(512) DEFAULT '', definition TEXT, "
    "sql_fragment TEXT, tags VARCHAR(256) DEFAULT '', category VARCHAR(64) DEFAULT '', "
    "created_at DATETIME)",
    "CREATE TABLE semantic_metrics ("
    "id VARCHAR(8) NOT NULL PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL, "
    "name VARCHAR(128) DEFAULT '', aliases VARCHAR(512) DEFAULT '', expr TEXT, "
    "default_table VARCHAR(128) DEFAULT '', default_filter VARCHAR(256) DEFAULT '', "
    "format VARCHAR(32) DEFAULT '', target VARCHAR(64) DEFAULT '', category VARCHAR(64) DEFAULT '', "
    "definition TEXT, published BOOLEAN, visible_roles JSON, created_at DATETIME)",
    "CREATE TABLE semantic_relations ("
    "id VARCHAR(8) NOT NULL PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL, "
    "from_col VARCHAR(256) DEFAULT '', to_col VARCHAR(256) DEFAULT '', "
    "join_type VARCHAR(16) DEFAULT 'LEFT JOIN', description VARCHAR(512) DEFAULT '', "
    "created_at DATETIME)",
)

#: 存量行 —— 迁移后必须**逐字不变**，且 `pack_id` 必须是 NULL（= 手工行，R5）。
_TERM = ("t0000001", "default", "存量术语", "旧别名", "旧定义", "", "", "旧分组", None)
_METRIC = ("m0000001", "default", "存量指标", "", "SUM(x)", "orders", "", "number", "", "旧分组",
           "旧定义", 1, None, None)
_REL = ("r0000001", "default", "a.x", "b.y", "LEFT JOIN", "旧关联", None)


def _stamp_at(url: str) -> None:
    """预建存量 schema + alembic_version，并 stamp 到 down_revision。"""
    eng = create_engine(url)
    with eng.begin() as conn:
        for ddl in _LEGACY_DDL:
            conn.execute(text(ddl))
        conn.execute(text(
            "INSERT INTO tenants (tenant_id, name, features) VALUES ('default', '默认空间', '{}')"))
        for table, row in (("semantic_terms", _TERM),
                           ("semantic_metrics", _METRIC),
                           ("semantic_relations", _REL)):
            keys = [f"c{i}" for i in range(len(row))]
            conn.execute(text(f"INSERT INTO {table} VALUES ({','.join(':' + k for k in keys)})"),
                         dict(zip(keys, row)))
        conn.execute(text(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        conn.execute(text("INSERT INTO alembic_version VALUES (:v)"), {"v": _DOWN_REV})
    eng.dispose()


def _assert_target_is_on_path_to_head(cfg: Config) -> None:
    """`_TARGET_REV` 必须仍在「base → head」这条链上（理由同 kb 那个文件）。"""
    from alembic.script import ScriptDirectory

    on_path = {r.revision for r in ScriptDirectory.from_config(cfg).walk_revisions("base", "heads")}
    assert _TARGET_REV in on_path, (
        f"{_TARGET_REV} 不在通向 head 的链上 —— 这一笔要么被摘掉了、要么链分叉了：{sorted(on_path)}")


def _upgrade(url: str) -> None:
    """🔴 必须改 `settings.meta_database_url` —— `env.py:26-31` 会**无条件覆盖**
    通过 `Config.set_main_option` 传进去的 URL（只传配置的话，DDL 会打进真实 MySQL）。

    ⚠️ 升级目标是 `_TARGET_REV`（本迁移自己），⛔ **不是 `head`**。
    """
    from octoever.config import settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    _assert_target_is_on_path_to_head(cfg)
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        command.upgrade(cfg, _TARGET_REV)
    finally:
        settings.meta_database_url = old


def _downgrade(url: str) -> None:
    from octoever.config import settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        command.downgrade(cfg, _DOWN_REV)
    finally:
        settings.meta_database_url = old


def _cols(url: str, table: str) -> set[str]:
    eng = create_engine(url)
    try:
        return {c["name"] for c in inspect(eng).get_columns(table)}
    finally:
        eng.dispose()


def _rows(url: str, sql: str) -> list[tuple]:
    eng = create_engine(url)
    try:
        with eng.connect() as conn:
            return list(conn.execute(text(sql)))
    finally:
        eng.dispose()


@pytest.fixture
def db_url(tmp_path):
    url = f"sqlite:///{tmp_path / 'mig.db'}"
    _stamp_at(url)
    return url


def test_upgrade_adds_all_five_columns(db_url):
    _upgrade(db_url)

    assert "skill_packs" in _cols(db_url, "tenants")
    for table in _SEMANTIC_TABLES:
        got = _cols(db_url, table)
        assert _PACK_COLS <= got, f"{table} 缺列：{sorted(_PACK_COLS - got)}"


def test_upgrade_preserves_existing_rows_and_leaves_pack_id_null(db_url):
    """🔴 R5：**只加列，绝不回填**。存量行必须原文不动，且 `pack_id IS NULL`。"""
    _upgrade(db_url)

    term = _rows(db_url, "SELECT id, name, aliases, definition, category, pack_id, pack_version "
                         "FROM semantic_terms")[0]
    assert tuple(term[:5]) == (_TERM[0], _TERM[2], _TERM[3], _TERM[4], _TERM[7])
    assert term[5] is None and term[6] is None, "存量行被回填成了「包行」⇒ 卸载会删掉用户数据"

    assert _rows(db_url, "SELECT pack_id FROM semantic_metrics")[0][0] is None
    assert _rows(db_url, "SELECT pack_id FROM semantic_relations")[0][0] is None
    assert _rows(db_url, "SELECT tenant_id, features FROM tenants")[0] == ("default", "{}")


def test_upgrade_is_idempotent_when_runtime_guard_already_added_columns(db_url):
    """「重启了新代码但没跑迁移」是常态：守卫先补了列，迁移必须跳过而不是撞重复列。"""
    from octoever.models.utilities import ensure_tenant_feature_columns
    from octoever.models.semantic import ensure_semantic_pack_columns

    eng = create_engine(db_url)
    try:
        ensure_tenant_feature_columns(eng)
        ensure_semantic_pack_columns(eng)
    finally:
        eng.dispose()

    _upgrade(db_url)          # 不许抛

    assert "skill_packs" in _cols(db_url, "tenants")
    for table in _SEMANTIC_TABLES:
        assert _PACK_COLS <= _cols(db_url, table)
    # 存量行仍在（守卫与迁移都只 ALTER，不碰数据）
    assert _rows(db_url, "SELECT COUNT(*) FROM semantic_terms")[0][0] == 1


def test_downgrade_drops_the_five_columns(db_url):
    _upgrade(db_url)
    _downgrade(db_url)

    assert "skill_packs" not in _cols(db_url, "tenants")
    for table in _SEMANTIC_TABLES:
        assert not (_PACK_COLS & _cols(db_url, table))


def test_upgrade_again_after_downgrade(db_url):
    """降级再升回来：列回来了，且**存量行一条不丢**。"""
    _upgrade(db_url)
    _downgrade(db_url)
    _upgrade(db_url)

    assert "skill_packs" in _cols(db_url, "tenants")
    assert _rows(db_url, "SELECT COUNT(*) FROM semantic_terms")[0][0] == 1
    assert _rows(db_url, "SELECT pack_id FROM semantic_terms")[0][0] is None


# ══ 守卫函数本身 ═══════════════════════════════════════════════════════

def test_guard_returns_added_column_names_and_is_idempotent(db_url):
    from octoever.models.semantic import ensure_semantic_pack_columns

    eng = create_engine(db_url)
    try:
        first = ensure_semantic_pack_columns(eng)
        second = ensure_semantic_pack_columns(eng)
    finally:
        eng.dispose()

    assert set(first) == {f"{t}.{c}" for t in _SEMANTIC_TABLES for c in _PACK_COLS}
    assert second == [], "守卫不是幂等的（第二次还想加列）"

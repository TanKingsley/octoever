"""⑤ P1 `mcp_ext_calls` 表 —— 隔离验证这条迁移。

## 🔴 本文件真正要钉死的东西

**1. 升级后表必须是空的（不许回填）。** P0 起就没记过任何调用，所以"今天的调用量"
只能从本迁移生效那刻起算。回填一个假的历史（比如按现有工具数 × 天数估一个）会让
配额在升级当天**直接超限**，而管理员完全不知道为什么。

**2. 模型与迁移两条腿必须产出同构的 schema。** `ensure_*`（运行期）走
`__table__.create`、迁移走 `op.create_index` —— 只写在一边的话，那个
「重启了新代码但没跑迁移」的库会缺索引，而配额查询正好走它就全表扫。
这条用**集合比较**断言，不是逐个数索引名。

## 夹具

照 `test_alembic_tenant_mcp_ext_migration.py`：只把临时库造在 `down_revision`
（`f6a7b8c9d0e1` = ⑤ 的 tenants.mcp_ext 那条）上，**不整链重放**
（链上的 `461650d6ae07` 用了 MySQL-only 语法）。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

#: 本迁移的 `down_revision`（⑤ 的 tenants.mcp_ext 那条）。
_DOWN_REV = "f6a7b8c9d0e1"
_TABLE = "mcp_ext_calls"

_LEGACY_DDL = (
    "CREATE TABLE tenants ("
    "tenant_id VARCHAR(64) NOT NULL PRIMARY KEY, name VARCHAR(128) NOT NULL DEFAULT '', "
    "config JSON, features JSON, skill_packs JSON, mcp_ext JSON, "
    "created_at DATETIME, updated_at DATETIME)",
)
_MCP_EXT_VALUE = '{"enabled": false}'


def _stamp_at(url: str) -> None:
    eng = create_engine(url)
    with eng.begin() as conn:
        for ddl in _LEGACY_DDL:
            conn.execute(text(ddl))
        conn.execute(text(
            "INSERT INTO tenants (tenant_id, name, mcp_ext) "
            "VALUES ('default', '默认空间', :m)"), {"m": _MCP_EXT_VALUE})
        conn.execute(text(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        conn.execute(text("INSERT INTO alembic_version VALUES (:v)"), {"v": _DOWN_REV})
    eng.dispose()


def _alembic(url: str, op_name: str, target: str = "head") -> None:
    """🔴 必须改 `settings.meta_database_url` —— `env.py:26-31` 会**无条件覆盖**
    通过 `Config.set_main_option` 传进去的 URL（只传配置的话，DDL 会打进真实 MySQL）。"""
    from octoever.config import settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        getattr(command, op_name)(cfg, target)
    finally:
        settings.meta_database_url = old


def _upgrade(url: str) -> None:
    _alembic(url, "upgrade")


def _downgrade(url: str) -> None:
    _alembic(url, "downgrade", _DOWN_REV)


def _tables(url: str) -> set[str]:
    eng = create_engine(url)
    try:
        return set(inspect(eng).get_table_names())
    finally:
        eng.dispose()


def _indexes(url: str, table: str) -> set[str]:
    eng = create_engine(url)
    try:
        return {i["name"] for i in inspect(eng).get_indexes(table)}
    finally:
        eng.dispose()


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


# ══ DDL ═══════════════════════════════════════════════════════════════

def test_upgrade_creates_the_table(db_url):
    _upgrade(db_url)
    assert _TABLE in _tables(db_url)
    assert {"id", "tenant_id", "server_id", "tool", "ok", "elapsed_ms",
            "started_at"} <= _cols(db_url, _TABLE)


def test_downgrade_drops_the_table(db_url):
    _upgrade(db_url)
    _downgrade(db_url)
    assert _TABLE not in _tables(db_url)


def test_upgrade_again_after_downgrade_keeps_tenants_intact(db_url):
    """降级再升回来：表回来了，**tenants 一行不丢、取值没被改**。

    ⚠️ `mcp_ext_calls` 自己的行**是**会丢的（`drop_table` 的语义）——
    这正是本迁移 `downgrade` docstring 里写的"删表 = 今日配额计数归零"，
    是已知代价，不是 bug。
    """
    _upgrade(db_url)
    _downgrade(db_url)
    _upgrade(db_url)

    assert _TABLE in _tables(db_url)
    rows = _rows(db_url, "SELECT tenant_id, mcp_ext FROM tenants")
    assert len(rows) == 1, "存量租户行丢了"
    assert rows[0][0] == "default"
    assert rows[0][1] == _MCP_EXT_VALUE, "本迁移碰了 tenants.mcp_ext（它只该建新表）"


def test_upgrade_is_idempotent(db_url):
    """跑两次不许撞「表已存在」。`ensure_*` 那条腿或半途失败都会造成这种状态。"""
    _upgrade(db_url)
    _upgrade(db_url)          # 不许抛
    assert _TABLE in _tables(db_url)


# ══ 🔴 语义一：升级后必须是空的（不回填假历史） ═══════════════════════════

def test_upgrade_does_not_backfill_any_calls(db_url):
    """🔴 **本文件存在的理由之一**。

    建表时插任何行 = 凭空造出一段"今天的调用量" ⇒ 配额在升级当天就可能直接超限，
    而管理员看到的只是"我没调那么多啊"。

    变异：在 `upgrade()` 里插一行 ⇒ 变红。
    """
    _upgrade(db_url)
    assert _rows(db_url, f"SELECT COUNT(*) FROM {_TABLE}")[0][0] == 0


# ══ 🔴 语义二：模型与迁移两条腿同构 ═════════════════════════════════════

def test_migration_indexes_match_the_model(db_url):
    """🔴 **本文件存在的理由之二**。

    `ensure_*`（运行期 `__table__.create`）与迁移（`op.create_index`）必须产出
    **同一组**索引。只写一边的话，「重启了新代码但没跑迁移」的那个库会缺索引，
    而配额查询（`WHERE tenant_id = ? AND started_at >= ?`）正好走它 ⇒ 全表扫，
    且**没有任何报错**，只是越来越慢。

    ⚠️ 断言用**集合**：逐个数名字的话，多一个少一个都可能碰巧对上。
    """
    _upgrade(db_url)
    from_migration = _indexes(db_url, _TABLE)

    # 另造一个库，让模型自己建表（`ensure_*` 走的就是这条路）
    other = db_url.replace("mig.db", "model.db")
    from octoever.models.base import Base
    import octoever.models  # noqa: F401 —— 注册全部模型

    eng = create_engine(other)
    try:
        Base.metadata.tables[_TABLE].create(eng)
    finally:
        eng.dispose()

    from_model = _indexes(other, _TABLE)
    assert from_migration == from_model, (
        f"迁移与模型的索引不一致：\n  迁移={sorted(from_migration)}\n"
        f"  模型={sorted(from_model)}")


def test_quota_query_has_a_supporting_index(db_url):
    """配额的两个查询形状各要有一条索引托底（`used_today` / `used_today_by_server`）。"""
    _upgrade(db_url)
    idx = _indexes(db_url, _TABLE)
    assert "ix_mcp_ext_calls_tenant_started" in idx
    assert "ix_mcp_ext_calls_tenant_server_started" in idx


# ══ 🔴 语义三：懒兜底（`ensure_mcp_ext_calls_table`） ════════════════════════

def test_lazy_ensure_creates_the_same_schema(tmp_path):
    """🔴 「重启了新代码但没跑迁移」的那个库 —— 兜底那条腿必须建出**同构**的表。

    这张表的失败形态是**什么都不发生**（读失败 fail-open ⇒ 配额恒 0），
    所以它不像别的 `ensure_*` 那样有"页面报错"来提醒人 —— 兜底不是可选项。

    断言用**同一组**索引（集合比较），与上面 `test_migration_indexes_match_the_model` 同口径：
    两条腿（迁移 / 运行时兜底）产出同一套 schema，比对才有意义。
    """
    from sqlalchemy import create_engine

    from octoever.models.utilities import ensure_mcp_ext_calls_table

    fresh = f"sqlite:///{tmp_path / 'lazy.db'}"
    eng = create_engine(fresh)
    try:
        assert ensure_mcp_ext_calls_table(eng) is True         # 首次：建了
        assert ensure_mcp_ext_calls_table(eng) is False        # 幂等：no-op
    finally:
        eng.dispose()

    assert _TABLE in _tables(fresh)
    assert {"id", "tenant_id", "server_id", "tool", "ok", "elapsed_ms",
            "started_at"} <= _cols(fresh, _TABLE)

    mig_url = f"sqlite:///{tmp_path / 'mig2.db'}"
    _stamp_at(mig_url)
    _upgrade(mig_url)

    assert _indexes(fresh, _TABLE) == _indexes(mig_url, _TABLE), "兜底那条腿与迁移的索引不一致"


def test_lazy_ensure_does_not_touch_existing_data(tmp_path):
    """兜底**只在缺表时建表** —— 已存在时绝不能 DROP/重建（那会清空今日计数）。"""
    from sqlalchemy import create_engine

    from octoever.models.utilities import ensure_mcp_ext_calls_table

    url = f"sqlite:///{tmp_path / 'keep.db'}"
    eng = create_engine(url)
    try:
        ensure_mcp_ext_calls_table(eng)
        with eng.begin() as conn:
            conn.execute(text(
                f"INSERT INTO {_TABLE} (id, tenant_id, server_id, tool, ok, elapsed_ms, started_at) "
                "VALUES ('x1', 't1', 's1', 'tool_a', 1, 5, '2026-09-23 10:00:00')"))
        assert ensure_mcp_ext_calls_table(eng) is False        # 幂等：不动它
        with eng.begin() as conn:
            assert conn.execute(text(f"SELECT COUNT(*) FROM {_TABLE}")).scalar() == 1
    finally:
        eng.dispose()

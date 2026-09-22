"""`tenants.skills` 列的 alembic 迁移（`e0f1a2b3c4d5`）。

两个场景，对应两种真实部署顺序：

1. **全新升级**：从 `d9e0f1a2b3c4`（④ 的 skill_packs 迁移）升到 head ⇒ 列出现，
   且**存量行一条不丢**、`skills` 为 NULL。
2. **「重启了新代码但没跑迁移」**（这是常态，不是异常）：运行期的
   `ensure_tenant_feature_columns` 已经补过列了，此时再跑迁移 ⇒ 必须**跳过**
   而不是撞 `duplicate column name`。第 2 条正是 `upgrade()` 里那圈自省守卫存在的理由。

🔴 **只造 `down_revision` 上的库，不重放整链。**
本仓整链在 SQLite 上跑不通（`461650d6ae07` 用了 MySQL-only 的
`ALTER TABLE ... ALTER COLUMN ... TYPE VARCHAR(16)`），从空库重放必炸在无关的地方。
详见 [[alembic-isolated-migration-verification]]。

🔴 **别写死 head 的哈希**：本用例只关心「升到 head 之后有这一列」，
所以 `upgrade(cfg, "head")` —— 将来再有新迁移叠上来，本文件不需要跟着改。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

#: 本迁移的 `down_revision`（④ 的 skill_packs 迁移）。
_DOWN_REV = "d9e0f1a2b3c4"

#: 与迁移前的存量 schema 逐列镜像（只列本迁移会碰的表/列；
#: `skill_packs` 已经在 —— 它就是 `_DOWN_REV` 那次加的）。
_LEGACY_DDL = (
    "CREATE TABLE tenants ("
    "tenant_id VARCHAR(64) NOT NULL PRIMARY KEY, name VARCHAR(128) NOT NULL DEFAULT '', "
    "description VARCHAR(512) NOT NULL DEFAULT '', database_url VARCHAR(512) NOT NULL DEFAULT '', "
    "config JSON, features JSON, skill_packs JSON, created_at DATETIME, updated_at DATETIME)",
)


def _stamp_at(url: str) -> None:
    """预建存量 schema + alembic_version，并 stamp 到 down_revision。"""
    eng = create_engine(url)
    with eng.begin() as conn:
        for ddl in _LEGACY_DDL:
            conn.execute(text(ddl))
        conn.execute(text(
            "INSERT INTO tenants (tenant_id, name, features, skill_packs) "
            "VALUES ('default', '默认空间', '{\"crawl\": false}', '{\"anti-fraud\": {}}')"))
        conn.execute(text(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        conn.execute(text("INSERT INTO alembic_version VALUES (:v)"), {"v": _DOWN_REV})
    eng.dispose()


def _run(url: str, direction: str, target: str) -> None:
    """🔴 必须改 `settings.meta_database_url` —— `env.py:26-31` 会**无条件覆盖**
    通过 `Config.set_main_option` 传进去的 URL（只传配置的话，DDL 会打进真实 MySQL）。"""
    from octoever.config import settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        getattr(command, direction)(cfg, target)
    finally:
        settings.meta_database_url = old


def _upgrade(url: str) -> None:
    _run(url, "upgrade", "head")


def _downgrade(url: str) -> None:
    _run(url, "downgrade", _DOWN_REV)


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


def test_upgrade_adds_the_skills_column(db_url):
    assert "skills" not in _cols(db_url, "tenants"), "前提不成立：存量库不该已有该列"
    _upgrade(db_url)
    assert "skills" in _cols(db_url, "tenants")


def test_upgrade_preserves_existing_rows_and_leaves_skills_null(db_url):
    """🔴 **只加列，绝不回填**。

    存量行必须原文不动，且 `skills IS NULL` ——
    回填成 `{}` 也还算「空集」，但回填成**任何非空值**就等于升级即给所有租户灌入技能，
    而技能只活在提示词里、答案里看不见 ⇒ 静默故障（R1）。
    """
    _upgrade(db_url)

    row = _rows(db_url, "SELECT tenant_id, name, features, skill_packs, skills FROM tenants")[0]
    assert row[0] == "default" and row[1] == "默认空间"
    assert row[2] == '{"crawl": false}', "存量 features 被改动了"
    assert row[3] == '{"anti-fraud": {}}', "存量 skill_packs 被改动了"
    assert row[4] is None, f"存量行的 skills 被回填了：{row[4]!r}"


def test_upgrade_is_idempotent_when_runtime_guard_already_added_the_column(db_url):
    """「重启了新代码但没跑迁移」是常态：守卫先补了列，迁移必须跳过而不是撞重复列。"""
    from octoever.models.utilities import ensure_tenant_feature_columns

    eng = create_engine(db_url)
    try:
        ensure_tenant_feature_columns(eng)
    finally:
        eng.dispose()
    assert "skills" in _cols(db_url, "tenants")

    _upgrade(db_url)          # 不许抛

    assert "skills" in _cols(db_url, "tenants")
    assert _rows(db_url, "SELECT COUNT(*) FROM tenants")[0][0] == 1   # 守卫与迁移都只 ALTER


def test_downgrade_drops_the_column(db_url):
    _upgrade(db_url)
    _downgrade(db_url)
    assert "skills" not in _cols(db_url, "tenants")


def test_upgrade_again_after_downgrade(db_url):
    """降级再升回来：列回来了，且**存量行一条不丢**。"""
    _upgrade(db_url)
    _downgrade(db_url)
    _upgrade(db_url)

    assert "skills" in _cols(db_url, "tenants")
    assert _rows(db_url, "SELECT COUNT(*) FROM tenants")[0][0] == 1
    assert _rows(db_url, "SELECT skills FROM tenants")[0][0] is None


# ══ 行级守卫本身 ═══════════════════════════════════════════════════════

def test_guard_is_idempotent_and_reports_what_it_added(db_url):
    """🔴 守卫第二次必须是 no-op（返回空列表）。

    变异：去掉 `_TENANT_NEW_COLS` 里的存在性检查 ⇒ 第二次还想加列 ⇒ 红。
    守卫与迁移是**两条独立的补列路径**，启动时守卫先跑、迁移后跑（或反之），
    两边都必须能容忍「列已经在了」。
    """
    from octoever.models.utilities import ensure_tenant_feature_columns

    eng = create_engine(db_url)
    try:
        first = ensure_tenant_feature_columns(eng)
        second = ensure_tenant_feature_columns(eng)
    finally:
        eng.dispose()

    # 存量库里 features / skill_packs 已有 ⇒ 守卫这次只该补 skills 一列
    assert first == ["skills"], f"守卫补的列不对：{sorted(first)}"
    assert second == [], "守卫不是幂等的（第二次还想加列）"

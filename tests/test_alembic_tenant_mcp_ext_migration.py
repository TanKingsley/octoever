"""⑤ 外部工具的 `tenants.mcp_ext` 列 —— 隔离验证这条迁移。

## 🔴 本文件真正要钉死的东西，不是"列加上了"

那太容易了。本列是全仓**唯一**「默认给全 = 安全事故」的授权面列：
`features` 缺键 = **开**（① 商业分层），`skill_packs` 缺键 = 未安装（④），
而 `mcp_ext` 管的是「**允不允许把本租户的数据发给平台外的第三方**」——
缺键按"开"处理 = 给所有存量空间**静默开通**一个第三方工具面，没有任何人点过同意（设计稿 R4）。

所以关键断言是**语义的**：迁移跑完之后，一个**存量**租户
① `mcp_ext IS NULL`（不是 `{"enabled": true}`，也**不做任何回填**）；
② `mcp_ext_enabled(...)` 读出来是 **False**。
只断言"列存在"的话，一个把存量行回填成 `{"enabled": true}` 的实现照样绿。

## 夹具

照 `test_alembic_skill_packs_migration.py`：只把临时库造在 `down_revision`
（`aa11bb22cc33`）上，**不整链重放**（链上的 `461650d6ae07` 用了 MySQL-only 语法）。
存量 schema 逐列镜像该 revision 的真实形态 —— 含 `features` 与 `skill_packs` 两列。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

#: 本迁移的 `down_revision`（④ 智能调度会话表那条）。
_DOWN_REV = "aa11bb22cc33"

#: 停在 `_DOWN_REV` 时的 `tenants` —— 只列本迁移可能碰到的列。
_LEGACY_DDL = (
    "CREATE TABLE tenants ("
    "tenant_id VARCHAR(64) NOT NULL PRIMARY KEY, name VARCHAR(128) NOT NULL DEFAULT '', "
    "description VARCHAR(512) NOT NULL DEFAULT '', database_url VARCHAR(512) NOT NULL DEFAULT '', "
    "config JSON, features JSON, skill_packs JSON, created_at DATETIME, updated_at DATETIME)",
)

_FEATURES = '{"nl2sql": true, "crawl": false}'


def _stamp_at(url: str) -> None:
    eng = create_engine(url)
    with eng.begin() as conn:
        for ddl in _LEGACY_DDL:
            conn.execute(text(ddl))
        # 存量租户：features 有值、skill_packs 为 NULL（④ 落地前的真实形态）。
        conn.execute(text(
            "INSERT INTO tenants (tenant_id, name, features, skill_packs) "
            "VALUES ('default', '默认空间', :f, NULL)"), {"f": _FEATURES})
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

def test_upgrade_adds_the_column(db_url):
    _upgrade(db_url)
    assert "mcp_ext" in _cols(db_url, "tenants")


def test_downgrade_drops_the_column(db_url):
    _upgrade(db_url)
    _downgrade(db_url)
    assert "mcp_ext" not in _cols(db_url, "tenants")


def test_upgrade_again_after_downgrade_keeps_existing_rows(db_url):
    """降级再升回来：列回来了，**存量行一条不丢、且仍没有被回填**。"""
    _upgrade(db_url)
    _downgrade(db_url)
    _upgrade(db_url)

    assert "mcp_ext" in _cols(db_url, "tenants")
    rows = _rows(db_url, "SELECT tenant_id, features, skill_packs, mcp_ext FROM tenants")
    assert len(rows) == 1, "存量租户行丢了"
    assert rows[0][0] == "default"
    assert rows[0][1] == _FEATURES, "迁移改动了 features（本迁移只该加列）"
    assert rows[0][2] is None
    assert rows[0][3] is None


def test_upgrade_is_idempotent_when_runtime_guard_already_added_the_column(db_url):
    """「重启了新代码但没跑迁移」是**常态**：`ensure_tenant_feature_columns` 先补了列，
    迁移必须跳过而不是撞重复列（MySQL 1060 / SQLite duplicate column）。"""
    from octoever.models.utilities import ensure_tenant_feature_columns

    eng = create_engine(db_url)
    try:
        assert "mcp_ext" in ensure_tenant_feature_columns(eng)
    finally:
        eng.dispose()

    _upgrade(db_url)          # 不许抛

    assert "mcp_ext" in _cols(db_url, "tenants")
    assert _rows(db_url, "SELECT COUNT(*) FROM tenants")[0][0] == 1


# ══ 🔴 语义：存量租户必须仍是「未开通」 ═══════════════════════════════════

def test_existing_tenant_is_not_backfilled_into_enabled(db_url):
    """🔴 **本文件存在的理由**。

    迁移**绝不回填**。把存量行写成 `{"enabled": true}` ⇒ 所有老空间被静默开通
    第三方数据出境面（设计稿 R4，这是全案唯一「写错就变成安全事故」的地方）。

    变异：在 `upgrade()` 里加一句 UPDATE 把 `mcp_ext` 置为 `'{"enabled": true}'` ⇒ 变红。
    """
    _upgrade(db_url)

    got = _rows(db_url, "SELECT mcp_ext FROM tenants WHERE tenant_id = 'default'")[0][0]
    assert got is None, f"迁移回填了存量租户的 mcp_ext：{got!r}"


def test_upgrade_does_not_backfill_even_when_features_are_all_on(tmp_path):
    """🔴 换一种错法：**"看 `features` 全开就顺手把 mcp_ext 也开上"**。

    这是最容易自己骗自己的一种实现 —— "客户都开了全部模块，那显然也想用外部工具吧"。
    不显然：`features` 全开是**模块能力**（多给几个模块用户立刻看得见），
    而本列是**数据出境的同意**。两者的默认值方向在全仓都是刻意相反的（① vs ④/⑤），
    迁移里按前者的值去推后者 = 把那条区分一次性抹掉。

    变异：在 `upgrade()` 里按 `features` 是否全真来 UPDATE `mcp_ext` ⇒ 变红。
    """
    all_on = '{"nl2sql": true, "crawl": true, "extraction": true, "agent": true}'
    url = f"sqlite:///{tmp_path / 'all_on.db'}"
    eng = create_engine(url)
    with eng.begin() as conn:
        for ddl in _LEGACY_DDL:
            conn.execute(text(ddl))
        conn.execute(text(
            "INSERT INTO tenants (tenant_id, name, features, skill_packs) "
            "VALUES ('vip', '全模块空间', :f, NULL)"), {"f": all_on})
        conn.execute(text(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        conn.execute(text("INSERT INTO alembic_version VALUES (:v)"), {"v": _DOWN_REV})
    eng.dispose()

    _upgrade(url)

    got = _rows(url, "SELECT features, mcp_ext FROM tenants WHERE tenant_id = 'vip'")[0]
    assert got[0] == all_on
    assert got[1] is None, (
        f"迁移按 features 推了 mcp_ext（{got[1]!r}）—— 模块全开 ≠ 同意把数据发给第三方")

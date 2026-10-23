"""`d1e2f3a4b5c6` —— `semantic_metrics` 补口径治理两列（`owner` / `version`）。

四个场景：

1. **存量库**（停在父版本 `c9d0e1f2a3b4`、表还没有这两列）⇒ upgrade 后都在；
2. 🔴 **可空、无缺省值**：NULL = 没填（与「空串」同义，写入侧归一），⛔ 不能 NOT NULL；
3. **「重启了新代码但没跑迁移」**（create_all 已补列）：再跑迁移必须**静默跳过**；
4. **两条腿（`ensure_semantic_metric_standard_columns` / 迁移）列集合一致** ——
   用户服务器只走 ensure，漏一条就是「本地绿、服务器 500」。

⚠️ 本文件**不整链重放**：临时库造在父版本形状上，只跑这一条迁移。
⚠️ `alembic/env.py` 会**无条件**覆盖 URL ⇒ 必须改 `settings` 本身。
"""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_PARENT_REV = "c9d0e1f2a3b4"     # 本迁移的父（= 本批落地时的 head）
_NEW_REV = "d1e2f3a4b5c7"
_TABLE = "semantic_metrics"
_COLS = ("owner", "version")


def _make_parent_shaped(url: str) -> None:
    """父版本形状：表存在，但还没有口径治理列（线上升级前的样子）。"""
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(
                "CREATE TABLE semantic_metrics ("
                " id VARCHAR(8) NOT NULL PRIMARY KEY,"
                " tenant_id VARCHAR(64) NOT NULL,"
                " name VARCHAR(128), expr TEXT, default_table VARCHAR(128),"
                " published BOOLEAN, visible_roles JSON)"))
            conn.execute(text(
                "CREATE TABLE alembic_version "
                "(version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                         {"v": _PARENT_REV})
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


def _columns(url: str) -> dict[str, dict]:
    eng = create_engine(url)
    try:
        return {c["name"]: c for c in inspect(eng).get_columns(_TABLE)}
    finally:
        eng.dispose()


def test_upgrade_adds_nullable_columns(tmp_path):
    url = f"sqlite:///{tmp_path / 'legacy.db'}"
    _make_parent_shaped(url)
    assert not set(_COLS) & set(_columns(url))

    _upgrade(url, _NEW_REV)
    cols = _columns(url)
    assert set(_COLS) <= set(cols)
    for name in _COLS:
        assert cols[name]["nullable"] is True, f"{name} 必须可空（NULL = 没填）"

    # 存量行不受影响
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(
                "INSERT INTO semantic_metrics (id, tenant_id, name) VALUES ('old1','t','老指标')"))
            row = conn.execute(text(
                "SELECT owner, version FROM semantic_metrics WHERE id='old1'")).one()
            assert row == (None, None)
    finally:
        eng.dispose()


def test_upgrade_is_idempotent_when_create_all_already_added(tmp_path):
    """create_all 先按模型加过列 ⇒ 迁移必须静默跳过，⛔ 不撞 duplicate column。"""
    url = f"sqlite:///{tmp_path / 'fresh.db'}"
    _make_parent_shaped(url)
    _upgrade(url, _NEW_REV)

    from sqlalchemy import create_engine as _ce

    from octoever.models.semantic import ensure_semantic_metric_standard_columns

    eng = _ce(url)
    try:
        assert ensure_semantic_metric_standard_columns(eng) == []
    finally:
        eng.dispose()

    _upgrade(url, _NEW_REV)          # 再跑一遍也不抛
    assert set(_COLS) <= set(_columns(url))


def test_two_legs_agree(tmp_path):
    """运行时兜底与迁移这两条腿，加出来的列集合必须一致。"""
    from sqlalchemy import create_engine as _ce

    from octoever.models.semantic import ensure_semantic_metric_standard_columns

    run_url = f"sqlite:///{tmp_path / 'run.db'}"
    mig_url = f"sqlite:///{tmp_path / 'mig.db'}"
    for url in (run_url, mig_url):
        _make_parent_shaped(url)

    eng = _ce(run_url)
    try:
        ensure_semantic_metric_standard_columns(eng)
    finally:
        eng.dispose()
    _upgrade(mig_url, _NEW_REV)

    assert set(_columns(run_url)) == set(_columns(mig_url))

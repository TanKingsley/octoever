"""`c1d2e3f4a5b8` —— 建 `api_key_usage`（API Key 按天用量）。

三个场景（与 `test_alembic_data_assets_migration.py` 同款）：

1. **存量库**（停在父版本、没有这张表）⇒ upgrade 后表与复合主键都在；
2. 🔴 **create_all 已经建过**（用户服务器就是 create_all 模式）⇒ 再跑迁移必须**静默跳过**
   （⛔ 不撞 table already exists）；
3. **两条腿同构** —— `create_all` 与迁移产出的列集合 / 可空性 / 主键必须一致。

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

_PARENT_REV = "e7c8d9f0a1b2"     # 本迁移落地时的 head
_NEW_REV = "c1d2e3f4a5b8"
_TABLE = "api_key_usage"

#: `Mapped[str]` / `Mapped[int]` ⇒ NOT NULL；只有 `last_at` 是 Optional
_NOT_NULL = {"key_id", "day", "calls", "failures"}
_NULLABLE = {"last_at"}
_PK = {"key_id", "day"}


def _make_parent_shaped(url: str) -> None:
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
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


def _shape(url: str) -> tuple[dict[str, bool], set]:
    """(列名 → 是否可空, 主键列集合)。本表没有二级索引。"""
    eng = create_engine(url)
    try:
        insp = inspect(eng)
        cols = {c["name"]: bool(c["nullable"]) for c in insp.get_columns(_TABLE)}
        pk = set(insp.get_pk_constraint(_TABLE).get("constrained_columns") or [])
        return cols, pk
    finally:
        eng.dispose()


def test_upgrade_creates_table_with_composite_pk(tmp_path):
    url = f"sqlite:///{tmp_path / 'legacy.db'}"
    _make_parent_shaped(url)

    _upgrade(url, _NEW_REV)

    cols, pk = _shape(url)
    assert set(cols) == _NOT_NULL | _NULLABLE
    for name in _NOT_NULL:
        assert cols[name] is False, f"{name} 必须 NOT NULL（非 Optional 的 Mapped）"
    # 复合主键 = (key_id, day)：同一个 key 每天一行，⛔ 不能只有 key_id
    assert pk == _PK, f"主键不符：{pk}"


def test_upgrade_is_idempotent_when_create_all_already_did_it(tmp_path):
    """create_all 先建过表 ⇒ 迁移必须静默跳过（⛔ 不撞 table already exists）。"""
    url = f"sqlite:///{tmp_path / 'fresh.db'}"
    _make_parent_shaped(url)

    eng = create_engine(url)
    try:
        from octoever.models.base import Base

        Base.metadata.create_all(eng)
    finally:
        eng.dispose()

    _upgrade(url, _NEW_REV)          # 不抛
    cols, pk = _shape(url)
    assert set(cols) == _NOT_NULL | _NULLABLE
    assert pk == _PK


def test_two_legs_agree(tmp_path):
    """`create_all` 与迁移这两条腿产出的形状必须一致。"""
    run_url = f"sqlite:///{tmp_path / 'run.db'}"
    mig_url = f"sqlite:///{tmp_path / 'mig.db'}"
    for url in (run_url, mig_url):
        _make_parent_shaped(url)

    eng = create_engine(run_url)
    try:
        from octoever.models.base import Base

        Base.metadata.create_all(eng)
    finally:
        eng.dispose()
    _upgrade(mig_url, _NEW_REV)

    assert _shape(run_url) == _shape(mig_url)

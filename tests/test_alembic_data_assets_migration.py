"""`d9e8f7a6b5c4` —— 建 `data_assets`（资产台账，批 1）。

三个场景：

1. **存量库**（停在父版本 `f6b7c8d9e0a1`、没有这张表）⇒ upgrade 后表与两条索引都在；
2. 🔴 **create_all 已经建过**（用户服务器就是 create_all 模式）⇒ 再跑迁移必须**静默跳过**
   （表不撞已存在、索引按名补齐）；
3. **两条腿同构** —— `create_all` 与迁移产出的**列集合 + 索引名 + 唯一性**必须一致，
   否则「本地绿、服务器形状另一样」。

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

_PARENT_REV = "f6b7c8d9e0a1"     # 本迁移的父（= 本批落地时的 head）
_NEW_REV = "d9e8f7a6b5c4"
_TABLE = "data_assets"

#: 逐字取自 `models/catalog.py::DataAsset.__table_args__`
_IDX = {
    "ux_data_assets_identity": (["tenant_id", "datasource_id", "db_name", "table_name"], True),
    "ix_data_assets_tenant_ds": (["tenant_id", "datasource_id"], False),
}

#: `Mapped[str]` ⇒ NOT NULL；只有 `*_at` 时间列可空
_NOT_NULL = {
    "id", "tenant_id", "datasource_id", "db_name", "table_name", "asset_type",
    "display_name", "description", "owner", "tags", "status",
}
_NULLABLE = {"first_seen_at", "last_seen_at", "created_at", "updated_at"}


def _make_parent_shaped(url: str) -> None:
    """父版本形状：没有 `data_assets`，只有版本表。"""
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


def _shape(url: str) -> tuple[dict[str, bool], dict[str, tuple[list, bool]]]:
    """(列名 → 是否可空, 索引名 → (列, 是否唯一))。"""
    eng = create_engine(url)
    try:
        insp = inspect(eng)
        cols = {c["name"]: bool(c["nullable"]) for c in insp.get_columns(_TABLE)}
        idx = {i["name"]: (list(i["column_names"]), bool(i["unique"]))
               for i in insp.get_indexes(_TABLE)}
        return cols, idx
    finally:
        eng.dispose()


def test_upgrade_creates_table_and_indexes(tmp_path):
    url = f"sqlite:///{tmp_path / 'legacy.db'}"
    _make_parent_shaped(url)

    _upgrade(url, _NEW_REV)

    cols, idx = _shape(url)
    assert set(cols) == _NOT_NULL | _NULLABLE
    for name in _NOT_NULL:
        assert cols[name] is False, f"{name} 必须 NOT NULL（`Mapped[str]` 无 Optional）"
    for name in _NULLABLE:
        assert cols[name] is True, f"{name} 必须可空"

    assert set(idx) == set(_IDX)
    for name, (idx_cols, unique) in _IDX.items():
        assert idx[name] == (idx_cols, unique), f"索引 {name} 形状不符"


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
    cols, idx = _shape(url)
    assert set(cols) == _NOT_NULL | _NULLABLE
    assert set(idx) == set(_IDX)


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


def test_model_has_no_extra_indexes(tmp_path):
    """模型 `__table_args__` 与迁移里手抄的索引名单必须一致（防手抄漂移）。"""
    from octoever.models.catalog import DataAsset

    model_idx = {i.name: (list(i.columns.keys()), bool(i.unique))
                 for i in DataAsset.__table__.indexes}
    assert model_idx == _IDX

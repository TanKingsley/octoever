"""`e7c8d9f0a1b2` —— 建 `data_lineage_edges`（任务级血缘，批 1-2）。

三个场景（与 `test_alembic_data_assets_migration.py` 同构）：

1. 存量库（停在父版本 `d9e8f7a6b5c4`、没有这张表）⇒ upgrade 后表与三条索引都在；
2. 🔴 create_all 已经建过 ⇒ 再跑迁移必须**静默跳过**；
3. 两条腿（`create_all` / 迁移）的列集合 + 索引名 + 唯一性必须一致。

⚠️ `alembic/env.py` 会**无条件**覆盖 URL ⇒ 必须改 `settings` 本身。
"""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_PARENT_REV = "d9e8f7a6b5c4"
_NEW_REV = "e7c8d9f0a1b2"
_TABLE = "data_lineage_edges"

#: 逐字取自 `models/catalog.py::DataLineageEdge.__table_args__`
_IDX = {
    "ux_data_lineage_identity":
        (["tenant_id", "edge_kind", "from_ref", "to_ref", "task_id"], True),
    "ix_data_lineage_from": (["tenant_id", "from_ref"], False),
    "ix_data_lineage_to": (["tenant_id", "to_ref"], False),
}

#: `Mapped[str]` ⇒ NOT NULL；只有两个时间列可空
_NOT_NULL = {
    "id", "tenant_id", "from_ref", "to_ref", "edge_kind",
    "task_id", "run_id", "column_map", "status",
}
_NULLABLE = {"created_at", "updated_at"}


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


def _shape(url: str) -> tuple[dict[str, bool], dict[str, tuple[list, bool]]]:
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
        assert cols[name] is False, f"{name} 必须 NOT NULL"
    for name in _NULLABLE:
        assert cols[name] is True, f"{name} 必须可空"
    assert set(idx) == set(_IDX)
    for name, shape in _IDX.items():
        assert idx[name] == shape, f"索引 {name} 形状不符"


def test_upgrade_is_idempotent_when_create_all_already_did_it(tmp_path):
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


def test_model_has_no_extra_indexes():
    from octoever.models.catalog import DataLineageEdge

    model_idx = {i.name: (list(i.columns.keys()), bool(i.unique))
                 for i in DataLineageEdge.__table__.indexes}
    assert model_idx == _IDX

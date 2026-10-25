"""`e7c8d9f0a1b2` + `d2e3f4a5b6c8` —— `data_lineage_edges` 的形状与唯一键。

历史背景（**改动前先读**）：`e7c8d9f0a1b2` 原本对五列建唯一索引，
`tenant_id(64) + edge_kind(32) + from_ref(512) + to_ref(512) + task_id(64)`
在 MySQL/utf8mb4 下是 **4736 字节** > InnoDB 3072 上限 ⇒ `ERROR 1071`，
**索引在 MySQL 上从来没建出来过**；SQLite 不限制 ⇒ 下面这些用例当时全绿。
`d2e3f4a5b6c8` 把唯一键搬到 sha256 的 `ref_key` 上。

四个场景：

1. **本版（`e7c8d9f0a1b2`）**：建表 + 两条普通索引，**没有** `ref_key`、**没有**唯一索引；
2. 🔴 `create_all` 已经建过（用户服务器就是 create_all 模式）⇒ 跑到 head 必须**静默跳过**；
3. **两条腿到 head 同构** —— `create_all` 与整链迁移的列集合 / 可空性 / 索引形状一致；
4. 模型索引 == head 期望（防"模型改了、迁移没跟"）。

⚠️ 临时库造在父版本形状上，只跑这两条迁移。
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
_NEW_REV = "e7c8d9f0a1b2"      # 建表
_HEAD_REV = "d2e3f4a5b6c8"     # 补 ref_key + 唯一索引
_TABLE = "data_lineage_edges"

#: 本版（历史形状）：只有两条普通索引。唯一索引在 MySQL 上建不出来，见模块 docstring。
_LEGACY_IDX = {
    "ix_data_lineage_from": (["tenant_id", "from_ref"], False),
    "ix_data_lineage_to": (["tenant_id", "to_ref"], False),
}

#: head：唯一键落在 `(tenant_id, ref_key)`，逐字取自 `models/catalog.py::__table_args__`
_HEAD_IDX = {
    "ux_data_lineage_identity": (["tenant_id", "ref_key"], True),
    **_LEGACY_IDX,
}

#: `Mapped[str]` ⇒ NOT NULL；只有两个时间列可空
_LEGACY_NOT_NULL = {
    "id", "tenant_id", "from_ref", "to_ref", "edge_kind",
    "task_id", "run_id", "column_map", "status",
}
_HEAD_NOT_NULL = _LEGACY_NOT_NULL | {"ref_key"}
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


def _create_all(url: str) -> None:
    eng = create_engine(url)
    try:
        from octoever.models.base import Base

        Base.metadata.create_all(eng)
    finally:
        eng.dispose()


def test_legacy_upgrade_creates_table_without_ref_key(tmp_path):
    """本版只建表 + 两条索引；`ref_key` 与唯一索引由后一条迁移补。"""
    url = f"sqlite:///{tmp_path / 'legacy.db'}"
    _make_parent_shaped(url)

    _upgrade(url, _NEW_REV)

    cols, idx = _shape(url)
    assert set(cols) == _LEGACY_NOT_NULL | _NULLABLE
    for name in _LEGACY_NOT_NULL:
        assert cols[name] is False, f"{name} 必须 NOT NULL"
    for name in _NULLABLE:
        assert cols[name] is True, f"{name} 必须可空"
    # 🔴 这一版必须没有 ref_key：它是 d2e3f4a5b6c8 才加的
    assert "ref_key" not in cols
    assert idx == _LEGACY_IDX, f"本版索引不符：{idx}"


def test_upgrade_is_idempotent_when_create_all_already_did_it(tmp_path):
    """create_all 先建过（含 ref_key 与唯一索引）⇒ 整链跑到 head 必须静默跳过。"""
    url = f"sqlite:///{tmp_path / 'fresh.db'}"
    _make_parent_shaped(url)
    _create_all(url)

    _upgrade(url, _HEAD_REV)          # 不抛

    cols, idx = _shape(url)
    assert set(cols) == _HEAD_NOT_NULL | _NULLABLE
    assert idx == _HEAD_IDX


def test_two_legs_agree(tmp_path):
    """`create_all` 与整链迁移（到 head）产出的形状必须一致。"""
    run_url = f"sqlite:///{tmp_path / 'run.db'}"
    mig_url = f"sqlite:///{tmp_path / 'mig.db'}"
    for url in (run_url, mig_url):
        _make_parent_shaped(url)

    _create_all(run_url)
    _upgrade(mig_url, _HEAD_REV)

    assert _shape(run_url) == _shape(mig_url)


def test_model_matches_final_indexes():
    from octoever.models.catalog import DataLineageEdge

    model_idx = {i.name: (list(i.columns.keys()), bool(i.unique))
                 for i in DataLineageEdge.__table__.indexes}
    assert model_idx == _HEAD_IDX

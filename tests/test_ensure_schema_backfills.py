"""运行期兜底：4 张表 + 2 列 —— 2026-11-06 那次部署事故的回归用例。

## 为什么要专门钉这一组

用户服务器的 meta 库里有 `alembic_version`（停在 3 个月前的 `a1b2c3d4e5f6`），
而线上一直靠 `init_meta_db()` 的 `ensure_*` 补列活着 ⇒

- `create_all` 被 `alembic_version` 跳过（那条分支假定"你跑过迁移"）
- 迁移又没人跑（`ensure_*` 把**列**兜住了，看起来一切正常）
- ⇒ **新表一张都不会建**

本文件钉的就是这条缝。这 4 张表 / 2 列过去**没有**运行期兜底，于是部署后第一次
打开数据地图就是 `Table 'octoever_meta.data_assets' doesn't exist`。

## 断言的都是幂等契约

`ensure_*` 的返回值是调用方的判据：`False` / `[]` = 「这次什么都没动」。
改掉返回值不会有任何报错，只会让 `init_meta_db` 的日志失准、让"到底建没建"
再也查不清 —— 和 `ensure_api_keys_table` 那条用例同一个理由。
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, inspect, text

from octoever.models import utilities as U
from octoever.models.semantic import (
    ensure_semantic_metric_dict_columns,
    ensure_semantic_revisions_table,
)


def _engine(tmp_path):
    return create_engine(f"sqlite:///{tmp_path / 'meta.db'}")


# ── 建表五条 ──────────────────────────────────────────────────────────


def test_api_key_usage_table_created_and_idempotent(tmp_path):
    """缺表就建；第二次调用返回 `False`（`False` 是契约，见模块 docstring）。"""
    eng = _engine(tmp_path)
    try:
        assert U.ensure_api_key_usage_table(eng) is True
        assert U.ensure_api_key_usage_table(eng) is False

        insp = inspect(eng)
        assert "api_key_usage" in insp.get_table_names()
        # 复合主键 (key_id, day)：同一个 key 每天一行，⛔ 不能只有 key_id
        assert set(insp.get_pk_constraint("api_key_usage")["constrained_columns"]) == {
            "key_id", "day"}
    finally:
        eng.dispose()


def test_file_shares_table_created_and_idempotent(tmp_path):
    """🔴 2026-11-08 服务器实测：点「分享」⇒ 500，
    `(1146, "Table 'octoever_meta.file_shares' doesn't exist")`。

    形状与文件头那段完全一样：元库有 `alembic_version`（停在三个月前）⇒
    `create_all` 跳过、迁移没人跑 ⇒ 2026-11-07 加的新表一张都没建出来。
    """
    eng = _engine(tmp_path)
    try:
        assert U.ensure_file_shares_table(eng) is True
        assert U.ensure_file_shares_table(eng) is False

        insp = inspect(eng)
        assert "file_shares" in insp.get_table_names()
        # 列集合与模型逐列一致（ORM 映射列**必定**进 SELECT ⇒ 分叉就是 1054）
        assert {c["name"] for c in insp.get_columns("file_shares")} == {
            c.name for c in U.FileShare.__table__.columns}
        assert insp.get_pk_constraint("file_shares")["constrained_columns"] == ["id"]
        assert {"ix_file_shares_tenant_id", "ix_file_shares_conversation_id",
                "ix_file_shares_attachment_id"} <= {
            ix["name"] for ix in insp.get_indexes("file_shares")}
    finally:
        eng.dispose()


def test_init_meta_db_calls_the_file_shares_leg(tmp_path, monkeypatch):
    """「写了 ensure 却没接线」是这类事故的第二种死法，而且**零报错**。

    只有真走一遍 `init_meta_db()` 才能把接线钉住：函数本身绿、服务器照样 1146。
    """
    from octoever.models import base as B

    eng = _engine(tmp_path)
    try:
        with eng.begin() as conn:
            conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
        called = []
        monkeypatch.setattr(B, "get_meta_engine", lambda: eng)
        real = U.ensure_file_shares_table
        monkeypatch.setattr(U, "ensure_file_shares_table",
                            lambda e: called.append(e) or real(e))

        B.init_meta_db()

        assert called, "init_meta_db 没调 ensure_file_shares_table ⇒ 服务器上永远建不出来"
        assert "file_shares" in inspect(eng).get_table_names()
    finally:
        eng.dispose()


def test_catalog_tables_created_with_model_indexes(tmp_path):
    """`data_assets` / `data_lineage_edges` 建出来，且索引随模型一起（含唯一索引）。

    🔴 唯一索引是**正确性锚**：内省并发两次也不该落两行。缺了它不报错，
    只是幂等写入退化成追加（同 `ensure_lineage_ref_key` 的那条教训）。
    """
    eng = _engine(tmp_path)
    try:
        assert set(U.ensure_catalog_tables(eng)) == {"data_assets", "data_lineage_edges"}
        assert U.ensure_catalog_tables(eng) == []

        insp = inspect(eng)
        assert {"data_assets", "data_lineage_edges"} <= set(insp.get_table_names())

        ux_assets = {ix["name"] for ix in insp.get_indexes("data_assets") if ix["unique"]}
        assert "ux_data_assets_identity" in ux_assets
        ux_lineage = {ix["name"] for ix in insp.get_indexes("data_lineage_edges") if ix["unique"]}
        # 🔴 必须落在 ref_key 上：五列在 MySQL/utf8mb4 下 4736B > InnoDB 3072 上限（ERROR 1071）
        assert "ux_data_lineage_identity" in ux_lineage
        ref_key_cols = next(ix["column_names"] for ix in insp.get_indexes("data_lineage_edges")
                            if ix["name"] == "ux_data_lineage_identity")
        assert list(ref_key_cols) == ["tenant_id", "ref_key"]
    finally:
        eng.dispose()


def test_semantic_revisions_table_created_and_idempotent(tmp_path):
    eng = _engine(tmp_path)
    try:
        assert ensure_semantic_revisions_table(eng) is True
        assert ensure_semantic_revisions_table(eng) is False
        insp = inspect(eng)
        assert "semantic_revisions" in insp.get_table_names()
        cols = {c["name"] for c in insp.get_columns("semantic_revisions")}
        # 草稿/审核判据三列：少了任何一列，GET /semantic 里那句 count 就是 1054
        assert {"tenant_id", "entity_kind", "entity_id", "action", "status"} <= cols
    finally:
        eng.dispose()


# ── 补列两条 ──────────────────────────────────────────────────────────


def _legacy_metrics_table(eng) -> None:
    """造一张"指标字典之前"的 semantic_metrics：只有 id/name，且**已有一行**。"""
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE semantic_metrics (id VARCHAR(8) PRIMARY KEY, "
                          "name VARCHAR(64) NOT NULL DEFAULT '')"))
        conn.execute(text("INSERT INTO semantic_metrics (id, name) VALUES ('m1', '旧指标')"))


def test_metric_dict_columns_added_with_published_default(tmp_path):
    """补 `definition` / `published`，且**存量行必须是 published=1**。

    🔴 `DEFAULT 0` 是一次没人要求的全量下架：补列前这些指标对业务字典是可见的。
    """
    eng = _engine(tmp_path)
    try:
        _legacy_metrics_table(eng)

        assert set(ensure_semantic_metric_dict_columns(eng)) == {
            "semantic_metrics.definition", "semantic_metrics.published"}
        assert ensure_semantic_metric_dict_columns(eng) == [], "不幂等（会撞 MySQL 1060）"

        insp = inspect(eng)
        cols = {c["name"]: c for c in insp.get_columns("semantic_metrics")}
        assert "definition" in cols and "published" in cols
        # definition 可空（与迁移 `d6e7f8a9b0c1` 一致；读侧 `or ""` 已归一）
        assert cols["definition"]["nullable"] is True
        assert cols["published"]["nullable"] is False

        with eng.connect() as conn:
            value = conn.execute(
                text("SELECT published FROM semantic_metrics WHERE id = 'm1'")).scalar()
        assert value in (1, True), f"存量行 published={value!r}，必须是 1（可见）"
    finally:
        eng.dispose()


def test_metric_dict_columns_idempotent_when_create_all_already_did_it(tmp_path):
    """create_all 已按模型建过 ⇒ 两列都在，补列腿必须一次都不动。"""
    from octoever.models.base import Base
    from octoever.models.semantic import SemanticMetric

    eng = _engine(tmp_path)
    try:
        Base.metadata.create_all(bind=eng, checkfirst=True)
        assert SemanticMetric.__tablename__ in inspect(eng).get_table_names()
        assert ensure_semantic_metric_dict_columns(eng) == []
    finally:
        eng.dispose()


def test_mysql_only_alert_backfills_are_noops_on_sqlite(tmp_path):
    """两条 MySQL 专有结构修复在 SQLite 上**必须直接返回 `[]`**（方言闸门）。

    🔴 SQLite 不支持 `DROP PRIMARY KEY` / `MODIFY COLUMN` ⇒ 没有闸门的话，
    本地与 CI 的每一次 `init_meta_db()` 都会落一条 warning，真正需要修的 MySQL 库
    反而被埋在噪音里。也钉住「SQLite 的测试库由 create_all 建表、形状本来就对」。

    ⚠️ 真 MySQL 上的行为由迁移 `b1c2d3e4f5a6` / `a7b8c9d0e1f2` 定义，这两条腿**逐字复刻**
    它们（改一边必须同改另一边）。
    """
    from octoever.models.base import Base

    eng = _engine(tmp_path)
    try:
        Base.metadata.create_all(bind=eng, checkfirst=True)
        assert U.ensure_alert_channels_scope(eng) == []
        assert U.ensure_alert_history_rule_id_width(eng) == []
    finally:
        eng.dispose()


# ── 挂载点 ────────────────────────────────────────────────────────────


def test_init_meta_db_creates_them_even_when_alembic_managed(tmp_path, monkeypatch):
    """🔴 本文件的存在理由：**有 `alembic_version` 时 `create_all` 被跳过**。

    这正是事故现场 —— 版本表在、迁移没跑、`create_all` 不执行 ⇒ 只能靠 `ensure_*`。
    少了任何一条挂载（`models/base.py` 里删掉一个 try 块），这条就红。
    """
    from octoever.models import base as B

    eng = _engine(tmp_path)
    try:
        with eng.begin() as conn:
            conn.execute(text("CREATE TABLE alembic_version "
                              "(version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
            conn.execute(text("INSERT INTO alembic_version VALUES ('a1b2c3d4e5f6')"))
        # 真实现场里语义三表早就在了（它们比版本号还老）⇒ 这里也造一张，
        # 否则补列腿没有对象可补（`_ensure_columns` 自省不存在的表会抛，
        # 那条 warning 是**正常的**，不是本用例要证明的东西）。
        _legacy_metrics_table(eng)

        monkeypatch.setattr(B, "_meta_engine", eng, raising=False)
        B.init_meta_db()

        insp = inspect(eng)
        tables = set(insp.get_table_names())
        assert {"api_key_usage", "data_assets", "data_lineage_edges",
                "semantic_revisions"} <= tables, f"缺表：{tables}"
        # semantic_metrics 由同一轮 ensure 建出来，两列必须齐
        metric_cols = {c["name"] for c in insp.get_columns("semantic_metrics")}
        assert {"definition", "published"} <= metric_cols
    finally:
        eng.dispose()


# ── 变异清单（跑法：python scripts/mutate.py tests/test_ensure_schema_backfills.py） ──

MUTATIONS = [
    ("FS-1 `file_shares` 建表腿从 `init_meta_db` 里摘掉（函数写了、没人调 —— 零报错）",
     "src/octoever/models/base.py",
     "    try:\n"
     "        from .utilities import ensure_file_shares_table\n"
     "        ensure_file_shares_table(engine)\n",
     "    try:\n"
     "        pass\n",
     "tests/test_ensure_schema_backfills.py::test_init_meta_db_calls_the_file_shares_leg"),

    ("FS-2 建表腿直接 `return False`（幂等契约还绿，表永远建不出来）",
     "src/octoever/models/utilities.py",
     '    inspector = sa_inspect(engine)\n'
     '    if "file_shares" in inspector.get_table_names():\n'
     '        return False\n',
     "    return False\n",
     "tests/test_ensure_schema_backfills.py::test_file_shares_table_created_and_idempotent"),
]

"""`d2e3f4a5b6c8` —— 血缘唯一键从五列搬到 `ref_key`（sha256）。

为什么要有这批用例：`e7c8d9f0a1b2` 那个五列唯一索引在 MySQL 上**从来没建出来过**
（4736 字节 > InnoDB 3072 上限），SQLite 又把这件事盖住了。下面每一条都在钉
"补列 / 回填 / 建索引"这三步里**会静默错**的地方：

1. 回填算法必须与 `admin/lineage.py::lineage_ref_key` 逐字节一致（迁移里是冻结副本）；
2. 旧库可能有**同身份多行**（索引从没生效过）⇒ 不许删数据、不许硬建索引炸掉；
3. 旧形状索引（如果某台 SQLite 库上真建过）必须被替换，⛔ 不能同名并存；
4. 兜底腿（`models/utilities.py::ensure_lineage_ref_key`）与迁移腿必须同构。

⚠️ `alembic/env.py` 会**无条件**覆盖 URL ⇒ 必须改 `settings` 本身。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_PARENT_REV = "d9e8f7a6b5c4"
_EDGES_REV = "e7c8d9f0a1b2"
_HEAD_REV = "d2e3f4a5b6c8"
_TABLE = "data_lineage_edges"
_UX_NAME = "ux_data_lineage_identity"


def _frozen_module():
    """迁移里那份冻结的哈希实现（按文件路径载入，⛔ 不靠包名猜）。"""
    path = ALEMBIC_DIR / "versions" / "d2e3f4a5b6c8_add_lineage_ref_key.py"
    spec = importlib.util.spec_from_file_location("_lineage_ref_key_migration", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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


def _legacy_db(tmp_path, name: str = "legacy.db") -> str:
    """停在"建表完成、还没 ref_key"的库（= 真实存量库的形状）。"""
    url = f"sqlite:///{tmp_path / name}"
    _make_parent_shaped(url)
    _upgrade(url, _EDGES_REV)
    return url


def _insert_edge(url: str, edge_id: str, *, tenant: str = "default",
                 kind: str = "extraction", from_ref: str = "crawl:cs1",
                 to_ref: str = "asset:ds1:.t1", task: str = "task1",
                 ref_key: str | None = None) -> None:
    """插一行。`ref_key=None` = 只插旧形状的列（存量库还没有这一列）。

    ⚠️ 列加上之后，**不写 `ref_key` 就等于写空串**（列有 `DEFAULT ''`），
    而 app 的写入口永远会带哈希 ⇒ 要验"唯一索引真的挡住重复身份"必须显式给值。
    """
    cols = ("id, tenant_id, from_ref, to_ref, edge_kind, task_id, run_id, "
            " column_map, status, created_at, updated_at")
    vals = ":id, :tenant, :f, :t, :kind, :task, '', '', 'active', NULL, NULL"
    params = {"id": edge_id, "tenant": tenant, "f": from_ref, "t": to_ref,
              "kind": kind, "task": task}
    if ref_key is not None:
        cols += ", ref_key"
        vals += ", :k"
        params["k"] = ref_key
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(f"INSERT INTO {_TABLE} ({cols}) VALUES ({vals})"), params)
    finally:
        eng.dispose()


def _fx(url: str) -> tuple[dict[str, list], dict[str, str]]:
    eng = create_engine(url)
    try:
        insp = inspect(eng)
        idx = {i["name"]: list(i["column_names"]) for i in insp.get_indexes(_TABLE)}
        with eng.connect() as conn:
            rows = conn.execute(text(
                f"SELECT id, ref_key FROM {_TABLE}")).fetchall()
        return idx, {r.id: r.ref_key for r in rows}
    finally:
        eng.dispose()


def test_live_algorithm_matches_frozen_copy():
    """🔴 改了 `lineage_ref_key` 就必须同步迁移里的冻结副本（否则新旧身份对不上）。"""
    from octoever.admin.lineage import lineage_ref_key

    frozen = _frozen_module()._ref_key
    cases = [
        ("default", "extraction", "crawl:cs1", "asset:ds1:.t1", "task1"),
        ("", "", "", "", ""),
        # 分隔符撞车：`from_ref` 自带冒号，用 ':' 拼就会和下一组算出同一个键
        ("t", "k", "a:b", "c", "d"),
        ("t", "k", "a", "b:c", "d"),
        ("  t  ", " k ", " a ", "b", " "),   # 两侧空白按约定先 strip
        ("租户", "crawl_landing", "file:中文.pdf", "asset:x:.表", "任务"),
    ]
    for case in cases:
        assert frozen(*case) == lineage_ref_key(*case), case


def test_backfill_matches_live_algorithm_and_unique_index_lands(tmp_path):
    url = _legacy_db(tmp_path)
    _insert_edge(url, "e1")
    _insert_edge(url, "e2", to_ref="asset:ds1:.t2")

    _upgrade(url, _HEAD_REV)

    from octoever.admin.lineage import lineage_ref_key

    idx, keys = _fx(url)
    assert idx[_UX_NAME] == ["tenant_id", "ref_key"]
    assert keys["e1"] == lineage_ref_key("default", "extraction", "crawl:cs1",
                                         "asset:ds1:.t1", "task1")
    assert keys["e2"] == lineage_ref_key("default", "extraction", "crawl:cs1",
                                         "asset:ds1:.t2", "task1")
    assert keys["e1"] != keys["e2"]


def test_unique_index_actually_blocks_duplicate_identity(tmp_path):
    """索引在 SQLite 上可建 ≠ 语义对：这条钉住"同一身份的第二行进不来"。"""
    from octoever.admin.lineage import lineage_ref_key

    url = _legacy_db(tmp_path)
    _insert_edge(url, "e1")
    _upgrade(url, _HEAD_REV)

    dup_key = lineage_ref_key("default", "extraction", "crawl:cs1",
                              "asset:ds1:.t1", "task1")
    with pytest.raises(IntegrityError):
        _insert_edge(url, "e2", ref_key=dup_key)


def test_existing_duplicate_identities_are_kept_and_index_is_skipped(tmp_path):
    """🔴 旧库可能真有重复（索引从没生效过）⇒ 保留两行、只告警，⛔ 不删数据。"""
    url = _legacy_db(tmp_path)
    _insert_edge(url, "dup1")
    _insert_edge(url, "dup2")          # 五列完全相同

    _upgrade(url, _HEAD_REV)

    idx, keys = _fx(url)
    assert _UX_NAME not in idx
    assert len(keys) == 2, "⛔ 迁移不许替人删行"
    assert keys["dup1"] == keys["dup2"]


def test_old_five_column_index_is_replaced(tmp_path):
    """某台 SQLite 库上真建过旧形状索引 ⇒ 必须被替换，⛔ 不能同名并存。"""
    url = _legacy_db(tmp_path)
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(
                f"CREATE UNIQUE INDEX {_UX_NAME} ON {_TABLE} "
                "(tenant_id, edge_kind, from_ref, to_ref, task_id)"))
    finally:
        eng.dispose()

    _upgrade(url, _HEAD_REV)

    idx, _ = _fx(url)
    assert idx[_UX_NAME] == ["tenant_id", "ref_key"]


def test_utilities_leg_matches_migration_leg(tmp_path):
    """兜底腿（`ensure_lineage_ref_key`）与迁移腿产出同构、回填同值。"""
    mig_url = _legacy_db(tmp_path, "mig.db")
    run_url = _legacy_db(tmp_path, "run.db")
    for url in (mig_url, run_url):
        _insert_edge(url, "e1")
        _insert_edge(url, "e2", task="task2")

    _upgrade(mig_url, _HEAD_REV)

    from sqlalchemy import create_engine as _ce

    from octoever.models.utilities import ensure_lineage_ref_key

    eng = _ce(run_url)
    try:
        acts = ensure_lineage_ref_key(eng)
        # 幂等：第二次什么都不做
        assert ensure_lineage_ref_key(eng) == []
    finally:
        eng.dispose()
    assert {"add_column", "backfill", "create_unique_index"} <= set(acts)

    assert _fx(mig_url) == _fx(run_url)


# ── 变异装置（`scripts/mutate.py tests/test_alembic_lineage_ref_key_migration.py`）──
# ⚠️ 本器用 `ast.literal_eval` 读清单 ⇒ 这里的路径**必须是字面量**，⛔ 不能用变量。
MUTATIONS = [
    ("M1 冻结副本换分隔符（新旧身份算不成同一个键）",
     "alembic/versions/d2e3f4a5b6c8_add_lineage_ref_key.py",
     '_KEY_SEP = "\\x1f"', '_KEY_SEP = ":"',
     "tests/test_alembic_lineage_ref_key_migration.py::test_live_algorithm_matches_frozen_copy"),
    ("M2 迁移不回填（ref_key 全是空串，唯一索引形同虚设）",
     "alembic/versions/d2e3f4a5b6c8_add_lineage_ref_key.py",
     'sa.text(f"UPDATE {_EDGES} SET ref_key = :k WHERE id = :id"),',
     'sa.text(f"UPDATE {_EDGES} SET ref_key = ref_key WHERE id = :id"),',
     "tests/test_alembic_lineage_ref_key_migration.py"
     "::test_backfill_matches_live_algorithm_and_unique_index_lands"),
    ("M3 无视重复硬建索引（在真实存量库上直接炸）",
     "alembic/versions/d2e3f4a5b6c8_add_lineage_ref_key.py",
     "        if dup:", "        if False:",
     "tests/test_alembic_lineage_ref_key_migration.py"
     "::test_existing_duplicate_identities_are_kept_and_index_is_skipped"),
    ("M4 兜底腿回填成空串（与迁移腿算出两种身份）",
     "src/octoever/models/utilities.py",
     '{"k": lineage_ref_key(r.tenant_id, r.edge_kind, r.from_ref,\n'
     '                                      r.to_ref, r.task_id), "id": r.id},',
     '{"k": "", "id": r.id},',
     "tests/test_alembic_lineage_ref_key_migration.py::test_utilities_leg_matches_migration_leg"),
    ("M5 兜底腿永不建唯一索引",
     "src/octoever/models/utilities.py",
     "            Index(_LINEAGE_UX_NAME, t.c.tenant_id, t.c.ref_key, unique=True)"
     ".create(engine)\n"
     "            actions.append(\"create_unique_index\")",
     "            actions.append(\"create_unique_index\")",
     "tests/test_alembic_lineage_ref_key_migration.py::test_utilities_leg_matches_migration_leg"),
]

"""站内通知中心 的 alembic 迁移 —— `user_notifications` 建表。

六个场景（**建表类**迁移与「加列」类的差别见下）：

| # | 场景 | 断言 |
|---|---|---|
| 1 | 表不存在 ⇒ upgrade | 表在、11 列齐全、唯一约束在、三个索引在 |
| 2 | 升级后的空表 + 可空性 | 0 行；只有 `read_at`/`created_at` 可空，其余 NOT NULL |
| 3 | 🔴「重启了新代码但没跑迁移」（**常态**） | 先跑运行期守卫建表、再 upgrade ⇒ 不抛，形状一字不改 |
| 3b | 唯一约束**真的咬人** | 裸 SQL 插两行同键 ⇒ 第二行 `IntegrityError` |
| 4 | 两条腿（运行期建表 vs 迁移）schema 同构 | 列集合 / 可空性 / 索引名三者都相等 |
| 5 | DDL 与模型的三个常量 | `_TABLE` / `_UNIQUE_NAME` / `_INDEX_NAME` 逐个 `==` |
| 6 | `downgrade` 真的丢表；**表不在**时也安静返回 | 降完表没了；裸库（stamp 在前、表不存在）不抛 |

⚠️ 「表已存在 ⇒ upgrade 整体跳过」在场景 3 里断言（那里是通过**真 alembic**跑的）。
本文件**没有任何一处直接调迁移模块的 `upgrade()`/`downgrade()`** —— 见场景 6 里那段教训。

🔴 **本文件刻意没有 `_LEGACY_DDL`**（与 `test_alembic_api_keys_migration.py` 的差别）：
加列类迁移的「父版本形状」= 当前形状**减去**本迁移的列，所以要手写一份存量 DDL；
**建表类没有「减去」这一步 —— 父版本形状就是「表不存在」，而那是免费的**
（`_stamp_at` 造出来的库本来就没有这张表）。
⚠️ 反过来写一份「父版本 DDL 常量」是有害的：它是下次改这张表时会**静默漂移**的东西
（没人会记得去改它，而它只在场景 3 里被间接用到）。

🔴 **为什么 `upgrade(_TARGET_REV)` 而不是 `head`**：见
`test_alembic_api_keys_migration.py` 文件头那段 —— 链会继续长，跑 head 会溢出到
别的迁移、撞不存在的表。本用例的最小库里**只有 `alembic_version` 一张表**。
"""

from __future__ import annotations

import importlib.util
import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

#: 本迁移的 `down_revision`（挂起唤醒批那一笔）。
_DOWN_REV = "a8b9c0d1e2f3"

#: 本迁移自己的 revision（`_DOWN_REV` 的**子**）。升级只跑到这里。
_TARGET_REV = "b9c0d1e2f3a4"

_MIGRATION_FILE = "alembic/versions/b9c0d1e2f3a4_add_user_notifications_table.py"

_TABLE = "user_notifications"

_COLS = (
    "id", "tenant_id", "owner_user_id", "kind", "task_id", "ref_id",
    "title", "body", "dedupe_key", "read_at", "created_at",
)

_INDEXES = {
    "ix_user_notifications_tenant_id",
    "ix_user_notifications_kind",
    "ix_user_notifications_owner_created",
}

#: 唯一约束名（模型与迁移必须**同名** —— 见场景 5）。
_UNIQUE_NAME = "uq_user_notifications_dedupe"

#: 允许为 NULL 的**只有两列**。**其余九列一律 NOT NULL**：
#: ⚠️ `dedupe_key` 若可空，MySQL 唯一索引里 NULL 互不相等 ⇒ 幂等**形同虚设**；
#: ⚠️ `read_at` 若写成 `NOT NULL DEFAULT '1970-01-01'`，所有行一出生就是**已读**
#: ⇒ 铃铛永远是 0（一条不报错的失效）。
#: 🔴 `body` **不在**这个集合里：第一版我把它当可空（迁移那条腿）写，而模型那条腿
#: （`Mapped[str]`）建出来是 NOT NULL ⇒ 被 `test_the_two_legs_build_the_same_shape`
#: 当场逮住。判据是**模型**（运行期守卫建的就是它），迁移跟着模型走。
_NULLABLE = {"read_at", "created_at"}


# ═══════════════════════════════════════════════════════════
#  脚手架
# ═══════════════════════════════════════════════════════════

def _url(tmp: str) -> str:
    return f"sqlite:///{Path(tmp) / 'meta.db'}"


def _stamp_at(url: str, version: str = _DOWN_REV) -> None:
    """预建 `alembic_version` 并 stamp 到 `version`（**不**建业务表）。

    ⚠️ 建表类迁移的「父版本形状」就是「表不存在」⇒ 这里不需要 `pre_create`
    这个开关（加列类那个文件有，因为它要造出「当前形状减去新列」）。

    `version` 只在场景 6 里传 `_TARGET_REV`（「版本号说已升过、表却不在」——
    专门用来逼 `downgrade()` 的守卫）。
    """
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE alembic_version "
            "(version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                     {"v": version})
    eng.dispose()


def _run_downgrade(url: str) -> None:
    """`command.downgrade` 到 `_DOWN_REV`，库在 `settings` 那一侧换（同 `_run_upgrade`）。"""
    from octoever.config import settings

    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        command.downgrade(_cfg(), _DOWN_REV)
    finally:
        settings.meta_database_url = old


def _cfg() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    return cfg


def _run_upgrade(url: str) -> None:
    from octoever.config import settings

    cfg = _cfg()
    on_path = {r.revision for r in
               __import__("alembic.script", fromlist=["ScriptDirectory"])
               .ScriptDirectory.from_config(cfg).walk_revisions("base", "heads")}
    assert _TARGET_REV in on_path, (
        f"{_TARGET_REV} 不在通向 head 的链上 —— 这一笔被摘了或链分叉了：{sorted(on_path)}")
    # ⚠️ `env.py` **无条件覆盖**你传的 URL（读的是 `settings.meta_database_url`），
    # 所以必须从 settings 这一侧换库（本仓为此踩过「把 DDL 打进真实库」）。
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        command.upgrade(cfg, _TARGET_REV)
    finally:
        settings.meta_database_url = old


def _shape(engine) -> tuple[set[str], dict[str, bool], set[str]]:
    """`(列名集合, {列: 可空}, 索引名集合)` —— 两条腿的对比就靠它。"""
    insp = inspect(engine)
    cols = {c["name"]: bool(c["nullable"]) for c in insp.get_columns(_TABLE)}
    idx = {ix["name"] for ix in insp.get_indexes(_TABLE)}
    return set(cols), cols, idx


def _migration_module():
    """按**文件路径**导入迁移模块（`alembic/versions/` 不是包）。"""
    spec = importlib.util.spec_from_file_location(
        "mig_user_notifications", ROOT / _MIGRATION_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ═══════════════════════════════════════════════════════════
#  1. 全新库
# ═══════════════════════════════════════════════════════════

def test_upgrade_creates_the_table_with_columns_and_indexes():
    """全新库：表 + 11 列 + 三个索引 + 唯一约束名都在。

    变异：漏一个 `create_index` / 漏一列 ⇒ 对应断言红。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = _url(tmp)
        _stamp_at(url)
        _run_upgrade(url)

        eng = create_engine(url)
        insp = inspect(eng)
        assert _TABLE in insp.get_table_names()

        cols = {c["name"] for c in insp.get_columns(_TABLE)}
        assert set(_COLS) <= cols, f"缺列：{set(_COLS) - cols}"

        idx = {ix["name"] for ix in insp.get_indexes(_TABLE)}
        assert _INDEXES <= idx, f"缺索引：{_INDEXES - idx}"

        # ⚠️ 唯一约束在 SQLite 里走 `get_unique_constraints`（MySQL 走
        # `get_indexes` 的 unique 标志）⇒ 两条都查。**行为**断言在同文件的
        # `test_the_unique_constraint_really_bites` 里，那条才是真判据。
        uniques = {u["name"] for u in insp.get_unique_constraints(_TABLE)}
        assert _UNIQUE_NAME in uniques, f"唯一约束不在：{uniques}"
        eng.dispose()


def test_the_unique_constraint_really_bites():
    """🔴 幂等靠的是**库**的唯一约束，不是「先 SELECT 再 INSERT」（那是 TOCTOU）。

    直接裸 SQL 插两行同 `(tenant, owner, dedupe_key)` ⇒ 第二行必须被拒。

    变异：模型/迁移里的 `UniqueConstraint` 去掉 ⇒ 裸插成功 ⇒ 本条红
    （而仓库层的幂等用例仍会绿 —— 它们靠同一张表，但插两行的那条路径不同）。
    """
    from sqlalchemy.exc import IntegrityError

    with tempfile.TemporaryDirectory() as tmp:
        url = _url(tmp)
        _stamp_at(url)
        _run_upgrade(url)

        eng = create_engine(url)
        row = ("INSERT INTO user_notifications "
               "(id, tenant_id, owner_user_id, kind, task_id, ref_id, title, "
               " body, dedupe_key, read_at, created_at) "
               "VALUES (:i, 'default', 'alice', 'completed', 't1', '', 'x', "
               "        '', :k, NULL, NULL)")
        # 第一行**单独提交** —— 否则第二行的回滚会把它一起抹掉，于是「剩几行」测不出东西。
        with eng.begin() as conn:
            conn.execute(text(row), {"i": "n00000000001", "k": "terminal:t1"})
        try:
            with eng.begin() as conn:
                conn.execute(text(row), {"i": "n00000000002", "k": "terminal:t1"})
        except IntegrityError:
            pass  # 正是期望
        else:
            raise AssertionError("同键的第二行被存进去了 —— 幂等键的唯一约束没生效")

        with eng.begin() as conn:
            n = conn.execute(text(f"SELECT COUNT(*) FROM {_TABLE}")).scalar()
        assert n == 1, f"期望只留下先插的那 1 行，实得 {n}"
        eng.dispose()


# ═══════════════════════════════════════════════════════════
#  2. 空表与可空性
# ═══════════════════════════════════════════════════════════

def test_the_fresh_table_is_empty_and_has_the_right_nullability():
    """升级后表为空；两列可空、其余九列 NOT NULL。

    🔴 `read_at` 可空是**语义**（NULL = 未读），不是疏忽：写成
    `NOT NULL DEFAULT '1970-01-01'` 会让每一条通知一出生就是已读 ⇒ 铃铛永远是 0。
    🔴 `dedupe_key` NOT NULL 是**幂等的前提**（MySQL 唯一索引里 NULL 互不相等）。

    变异：把 `read_at` 改成 NOT NULL（或给它一个默认值）⇒ 本条红。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = _url(tmp)
        _stamp_at(url)
        _run_upgrade(url)

        eng = create_engine(url)
        insp = inspect(eng)
        with eng.begin() as conn:
            assert conn.execute(text(f"SELECT COUNT(*) FROM {_TABLE}")).scalar() == 0

        nullable = {c["name"]: bool(c["nullable"]) for c in insp.get_columns(_TABLE)}
        assert {c for c, isnull in nullable.items() if isnull} == _NULLABLE, (
            f"可空列集合不符：实得 {sorted(c for c, i in nullable.items() if i)}，"
            f"期望 {sorted(_NULLABLE)}")
        eng.dispose()


# ═══════════════════════════════════════════════════════════
#  3. 🔴「重启了新代码但没跑迁移」—— 常态，不是异常
# ═══════════════════════════════════════════════════════════

def test_upgrade_skips_when_the_runtime_guard_already_created_the_table():
    """🔴 运行期守卫先建过表 ⇒ 迁移必须**安静跳过**（不撞 SQLite/MySQL 的 1050）。

    这条是**常态**：`init_meta_db()` 每次启动都跑守卫，而生产上 stamp 长期落后
    ⇒ 「表已存在、版本号还没到」是绝大多数部署在升级那一刻的真实状态。
    守卫没了的话，失败信息（「table already exists」）完全不指向真因。

    变异：去掉 `upgrade()` 里的 `_has_table` 守卫 ⇒ 本条红。
    """
    from octoever.models.utilities import ensure_user_notifications_table

    with tempfile.TemporaryDirectory() as tmp:
        url = _url(tmp)
        _stamp_at(url)

        eng = create_engine(url)
        assert ensure_user_notifications_table(eng) is not False, "首次应真的建表"
        before = _shape(eng)
        eng.dispose()

        _run_upgrade(url)          # ← 不应抛

        eng = create_engine(url)
        assert _shape(eng) == before, "跳过时形状被改动了（列/可空性/索引）"
        eng.dispose()


# ═══════════════════════════════════════════════════════════
#  4. 两条腿 schema 同构
# ═══════════════════════════════════════════════════════════

def test_the_two_legs_build_the_same_shape():
    """运行期建表（`create_all`，模型那条腿）与迁移那条腿：**逐项相同**。

    两者的漂移是**静默**的：本地起得来（守卫建表）、只有真正跑迁移的库才会缺列/缺索引。
    ⚠️ 建表类迁移漏**索引**与漏**列**是同一族错误 ⇒ 索引名也必须比
    （加列类那批只需比列）。

    变异：只改模型不改迁移（或反之）—— 比如把 `Index("ix_…_owner_created")` 从模型里删掉
    ⇒ 两条腿的索引集合不同 ⇒ 本条红。
    """
    from octoever.models.base import Base
    from octoever.models.notifications import UserNotification  # noqa: F401  注册到 metadata

    with tempfile.TemporaryDirectory() as tmp:
        url = _url(tmp)
        # 第一腿：模型（`create_all`，就是 `init_meta_db` 在非 alembic 库上走的那条）
        eng_model = create_engine(url)
        Base.metadata.create_all(bind=eng_model)
        model_shape = _shape(eng_model)
        eng_model.dispose()

        # 第二腿：迁移（全新库）
        with tempfile.TemporaryDirectory() as tmp2:
            url2 = _url(tmp2)
            _stamp_at(url2)
            _run_upgrade(url2)
            eng_mig = create_engine(url2)
            mig_shape = _shape(eng_mig)
            eng_mig.dispose()

    assert model_shape[0] == mig_shape[0], (
        f"列集合不同：模型独有 {model_shape[0] - mig_shape[0]}，"
        f"迁移独有 {mig_shape[0] - model_shape[0]}")
    assert model_shape[1] == mig_shape[1], (
        f"可空性不同：模型 {model_shape[1]} vs 迁移 {mig_shape[1]}")
    assert model_shape[2] == mig_shape[2], (
        f"索引名不同：模型独有 {model_shape[2] - mig_shape[2]}，"
        f"迁移独有 {mig_shape[2] - model_shape[2]}")


# ═══════════════════════════════════════════════════════════
#  5. 常量（DDL 与模型逐字一致）
# ═══════════════════════════════════════════════════════════

def test_the_migration_constants_match_the_model():
    """迁移里那三个常量必须与模型**同名** —— 它们是名字，不是可以各写一份的自由值。

    为什么要单拎出来：上面那条比的是**建出来的对象**，比不出「名字对不对」
    （两条腿各建一个同名对象的话反而相等）。而名字漂了之后，`downgrade` 与
    「按名字找约束」的东西会在很久以后才出问题。

    变异：迁移里把索引名写成 `ix_…_owner_time` ⇒ 本条红。
    """
    from octoever.models.notifications import UserNotification

    mod = _migration_module()
    assert mod._TABLE == UserNotification.__tablename__

    model_uniques = {c.name for c in UserNotification.__table__.constraints if c.name}
    model_indexes = {i.name for i in UserNotification.__table__.indexes}

    assert mod._UNIQUE_NAME in model_uniques, (
        f"唯一约束名对不上：迁移 {mod._UNIQUE_NAME!r} vs 模型 {sorted(model_uniques)}")
    assert mod._INDEX_NAME in model_indexes, (
        f"复合索引名对不上：迁移 {mod._INDEX_NAME!r} vs 模型 {sorted(model_indexes)}")
    assert {mod._INDEX_NAME} | _INDEXES >= model_indexes, (
        f"模型里有迁移没建的索引：{model_indexes - _INDEXES}")


# ═══════════════════════════════════════════════════════════
#  6. 幂等与 downgrade
# ═══════════════════════════════════════════════════════════

def test_downgrade_really_drops_the_table_and_is_guarded_on_a_bare_db():
    """`downgrade` **真的丢表**；而版本号说已升过、表却不在时，它必须安静返回。

    ⚠️ 只降这一条、不 `downgrade base`（链上别的迁移在本最小库里没有它们要的表）。

    🔴 **两半都走真 alembic** —— 迁移模块里的 `upgrade()`/`downgrade()` 是**给人
    （`command.*`）调的**，不能当普通函数直接调：函数体第一句 `_has_table()` 里
    的 `op.get_bind()` 在 alembic 上下文之外**恒为 `None`**
    ⇒ `AttributeError: 'NoneType' object has no attribute 'get_bind'`，
    而那个报错与「守卫在不在」**毫无关系**。
    （第一版就是直接调 `mod.upgrade()` / `mod.downgrade()`，两条都炸在这里；
    同一个原因还让「表已存在 ⇒ upgrade 跳过」跟着一起炸 ⇒ 那条改由场景 3 承担，
    那里 `command.upgrade` 是真的会去跑 `upgrade()` 的。）
    ⇒ **要逼守卫，就得让 alembic 去调它**：把版本号写成 `_TARGET_REV`、表不在，
    然后 `downgrade` 到 `_DOWN_REV`。

    变异：去掉 `downgrade()` 的 `_has_table` 守卫 ⇒ 后半段抛
    `no such table`（或 `OperationalError`）⇒ 本条红。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = _url(tmp)
        _stamp_at(url)
        _run_upgrade(url)

        eng = create_engine(url)
        assert _TABLE in inspect(eng).get_table_names()
        eng.dispose()

        _run_downgrade(url)

        eng = create_engine(url)
        assert _TABLE not in inspect(eng).get_table_names(), "downgrade 之后表还在"
        eng.dispose()

    # 🔴 裸库：版本号说「已经升到本迁移了」，但**表不在**（e.g. 有人手工 drop）
    #    ⇒ 守卫必须让它安静返回，而不是 `no such table`。
    with tempfile.TemporaryDirectory() as tmp:
        url = _url(tmp)
        _stamp_at(url, version=_TARGET_REV)
        _run_downgrade(url)          # ← 不应抛
        eng = create_engine(url)
        # ⚠️ 落点是 `_DOWN_REV` **不是空**（链上还有父版本）—— 断言钉在这里，
        #    顺带证明 alembic **真的跑了这一步**（而不是悄悄没动）。
        with eng.begin() as conn:
            v = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert v == _DOWN_REV, f"降过之后版本号应为 {_DOWN_REV}，实得 {v!r}"
        eng.dispose()


def test_single_head_after_migration():
    """🔴 迁移写完之后**必须只有一个 head**。

    ⚠️ **断言「恰好一个」，⛔ 不写死哈希**：写死的话每加一个新迁移都会红，
    而红的原因与「有没有分叉」无关（head 只是正常前移）。
    """
    from alembic.script import ScriptDirectory

    heads = ScriptDirectory.from_config(_cfg()).get_heads()
    assert len(heads) == 1, f"head 不止一个（迁移链分叉了）：{heads}"


def test_this_migration_descends_from_the_await_batch():
    """本迁移必须挂在挂起唤醒批那一笔**之后**（而不是旁支）。

    单 head 只能证明「没分叉」，证明不了**接对了位置**。
    """
    from alembic.script import ScriptDirectory

    rev = ScriptDirectory.from_config(_cfg()).get_revision(_TARGET_REV)
    assert rev.down_revision == _DOWN_REV


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
# 原先散在 `/tmp/mut_notify_mig.py`。收编时**一字未改**（锚点全部现查仍然唯一、13 条全红）。
#
# 🔴 这批的形状是「**一条变异钉两条腿里的一条**」，所以多条只打一边也能红 —— 那正是本批
#    的主题：`user_notifications` 有**两条建表腿**（alembic 迁移 + 模型元数据兜底），
#    只改一条 ⇒ 两条腿 schema 漂开。m10/m11/m12 打**模型**、m4~m9 打**迁移**，
#    判据里专门有一条 `test_the_two_legs_build_the_same_shape` 就是为此立的。
# 🔴 red 是**列表**（多条判据同时该红）⇒ 装置会**先只跑点名的那几条**，全红即判过。
MUTATIONS = [
    ("m1 去掉 upgrade 的表守卫",
     "alembic/versions/b9c0d1e2f3a4_add_user_notifications_table.py",
     "    if _has_table():\n        return\n\n    op.create_table(",
     "    op.create_table(",
     ["tests/test_alembic_user_notifications_migration.py::test_upgrade_skips_when_the_runtime_guard_already_created_the_table"]),

    ("m2 去掉 downgrade 的表守卫",
     "alembic/versions/b9c0d1e2f3a4_add_user_notifications_table.py",
     "    if not _has_table():\n        return\n    op.drop_table(_TABLE)",
     "    op.drop_table(_TABLE)",
     ["tests/test_alembic_user_notifications_migration.py::test_downgrade_really_drops_the_table_and_is_guarded_on_a_bare_db"]),

    ("m3 downgrade 不真的丢表",
     "alembic/versions/b9c0d1e2f3a4_add_user_notifications_table.py",
     "    op.drop_table(_TABLE)",
     "    pass",
     ["tests/test_alembic_user_notifications_migration.py::test_downgrade_really_drops_the_table_and_is_guarded_on_a_bare_db"]),

    ("m4 漏建复合索引",
     "alembic/versions/b9c0d1e2f3a4_add_user_notifications_table.py",
     '    op.create_index(_INDEX_NAME, _TABLE,\n                    ["tenant_id", "owner_user_id", "created_at"])\n',
     "",
     ["tests/test_alembic_user_notifications_migration.py::test_upgrade_creates_the_table_with_columns_and_indexes",
      "tests/test_alembic_user_notifications_migration.py::test_the_two_legs_build_the_same_shape"]),

    ("m5 漏建 dedupe_key 列",
     "alembic/versions/b9c0d1e2f3a4_add_user_notifications_table.py",
     '        sa.Column("dedupe_key", sa.String(64), nullable=False),\n',
     "",
     ["tests/test_alembic_user_notifications_migration.py::test_upgrade_creates_the_table_with_columns_and_indexes"]),

    ("m6 dedupe_key 写成可空",
     "alembic/versions/b9c0d1e2f3a4_add_user_notifications_table.py",
     '        sa.Column("dedupe_key", sa.String(64), nullable=False),',
     '        sa.Column("dedupe_key", sa.String(64), nullable=True),',
     ["tests/test_alembic_user_notifications_migration.py::test_the_fresh_table_is_empty_and_has_the_right_nullability"]),

    ("m7 read_at 写成 NOT NULL",
     "alembic/versions/b9c0d1e2f3a4_add_user_notifications_table.py",
     '        sa.Column("read_at", sa.DateTime(), nullable=True),',
     '        sa.Column("read_at", sa.DateTime(), nullable=False, server_default="1970-01-01 00:00:00"),',
     ["tests/test_alembic_user_notifications_migration.py::test_the_fresh_table_is_empty_and_has_the_right_nullability"]),

    ("m8 迁移里去掉了唯一约束",
     "alembic/versions/b9c0d1e2f3a4_add_user_notifications_table.py",
     '        sa.UniqueConstraint("tenant_id", "owner_user_id", "dedupe_key",\n                            name=_UNIQUE_NAME),\n',
     "",
     ["tests/test_alembic_user_notifications_migration.py::test_the_unique_constraint_really_bites",
      "tests/test_alembic_user_notifications_migration.py::test_upgrade_creates_the_table_with_columns_and_indexes"]),

    ("m9 迁移里索引名写错",
     "alembic/versions/b9c0d1e2f3a4_add_user_notifications_table.py",
     '_INDEX_NAME = "ix_user_notifications_owner_created"',
     '_INDEX_NAME = "ix_user_notifications_owner_time"',
     ["tests/test_alembic_user_notifications_migration.py::test_the_migration_constants_match_the_model",
      "tests/test_alembic_user_notifications_migration.py::test_upgrade_creates_the_table_with_columns_and_indexes"]),

    ("m10 模型 body 改成可空（两条腿漂开）",
     "src/octoever/models/notifications.py",
     '    body: Mapped[str] = mapped_column(Text, default="")',
     '    body: Mapped[str | None] = mapped_column(Text, default=None)',
     ["tests/test_alembic_user_notifications_migration.py::test_the_two_legs_build_the_same_shape"]),

    ("m11 模型里删掉复合索引（两条腿漂开）",
     "src/octoever/models/notifications.py",
     '        Index("ix_user_notifications_owner_created",\n              "tenant_id", "owner_user_id", "created_at"),\n',
     "",
     ["tests/test_alembic_user_notifications_migration.py::test_the_two_legs_build_the_same_shape"]),

    ("m12 模型里唯一约束改名（常量对不上）",
     "src/octoever/models/notifications.py",
     'name="uq_user_notifications_dedupe"),',
     'name="uq_user_notifications_dupe"),',
     ["tests/test_alembic_user_notifications_migration.py::test_the_migration_constants_match_the_model"]),

    ("m13 down_revision 接错位置",
     "alembic/versions/b9c0d1e2f3a4_add_user_notifications_table.py",
     "down_revision: Union[str, Sequence[str], None] = 'a8b9c0d1e2f3'",
     "down_revision: Union[str, Sequence[str], None] = 'f1a2b3c4d5e6'",
     ["tests/test_alembic_user_notifications_migration.py::test_this_migration_descends_from_the_await_batch"]),
]

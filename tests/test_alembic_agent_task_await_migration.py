"""`a8b9c0d1e2f3` —— `agent_tasks` 补四列（第六态 `waiting_event` 的「在等什么」+「在场」）。

六个场景，与 `test_alembic_agent_turn_rounds_migration.py`（`rounds` 那条腿）**逐条同构**：

1. **存量库**（停在 `f1a2b3c4d5e6`、`agent_tasks` 还没有这四列）⇒ upgrade 后四列都在。
2. 🔴 **存量行读出来必须是 `''` / `NULL`**，且这两个取值**各自有含义**、不许被"编一个"：
   - `await_kind == ''` = 这个任务**没在等任何东西**（不是"在等一个空的东西"）；
   - `last_viewed_at IS NULL` = **从没有人看过这条任务** ⇒ 通知判定为**推**（见
     `alerts/task_notice.py::_stale`）。若 DDL 给它编一个像事实的默认值
     （`'1970-01-01'` 或建表时刻），读侧会把它当成"最后一次在场"⇒ **静默失声**：
     用户对着屏幕干等，通知却判定他在看、于是不推 —— 这正是本批最坏的失效形态。
   与 `rounds` 拒绝 `'[]'`、`total_timeout_ms` 拒绝"按当前配置编一个"是同一条纪律。
3. **「重启了新代码但没跑迁移」**（常态）：`ensure_agent_task_tables` 已经补过这四列，
   再跑迁移必须**静默跳过**，不许撞 duplicate column。
4. **两条腿 schema 同构** —— 不但列名相同，🔴 **可空性也必须相同**
   （`rounds` 那条腿的 docstring 记着 `trace` 那个历史分歧就是这么活下来的）。
5. **两条腿的 DDL 逐字一致**（读不出**默认值**的那条盲区由它补上）。
6. **表不存在时整体跳过**（裸库/未建表的库上这条也要跑得完）、**downgrade 有破坏性**。

⚠️ 本文件**不整链重放**：链上有 MySQL-only 语法（见 memory「隔离验证 alembic 迁移」），
所以临时库造在本迁移的 `down_revision` 上、只跑这一条。

⚠️ **父版本形状怎么造**：本迁移是 `f1a2b3c4d5e6` 的**直接子节点**，而全仓只有这一条迁移
动过这四列 ⇒ 「`ensure_agent_task_tables` 当前建出来的表 **减去**这四列」**逐字**就是
父版本形状。⛔ 不手抄一份 DDL 常量：那种夹具会在下次给 `agent_tasks` 加列时**静默漂移**
（而漂移的方向恰好是"夹具比真实父版本多了列"，测出来的东西就不是存量库了）。

⚠️ `alembic/env.py` 会**无条件**把 URL 覆盖成 `settings.meta_database_url`
⇒ 必须改 `settings` 本身，光给 `Config` 设 URL 没用（`_upgrade` 里那两行）。
"""

from __future__ import annotations

import importlib.util
import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from tests.test_alembic_agent_turn_timeout_migration import (
    ALEMBIC_DIR,
    ROOT,
    _stamp_at,
)

#: 本迁移的父版本（**现查** `alembic heads` 的那个，不是抄来的常量）
_DOWN_REV = "f1a2b3c4d5e6"
_NEW_REV = "a8b9c0d1e2f3"
_MIGRATION_FILE = (
    ALEMBIC_DIR / "versions" / "a8b9c0d1e2f3_add_agent_task_await_columns.py"
)

_TASK = "agent_tasks"

#: 本迁移补的四列。⚠️ 顺序与迁移里的 DDL 元组一致（两名两时可读性）
_NEW_COLS = ("await_kind", "await_ref", "await_deadline", "last_viewed_at")
_NOT_NULL_COLS = ("await_kind", "await_ref")
_NULLABLE_COLS = ("await_deadline", "last_viewed_at")


def _stamp_at_parent(url: str) -> None:
    """造一个**真的停在 `f1a2b3c4d5e6`** 的库（存量库 = 有 `agent_tasks`、没这四列）。

    做法：先用 timeout 那份夹具造到 `d4e5f6a7b8c9`（`tenants` + `agent_conversations`
    + `agent_turns` + `alembic_version`），再手工走两步把 `agent_turns` 长到父版本形状
    （`total_timeout_ms` → `rounds`），然后**用运行期那条腿**建出 agent 三张表，
    最后把这四列**摘掉** —— 见模块 docstring：这就是父版本形状，且不会漂移。
    """
    from octoever.models.utilities import ensure_agent_task_tables

    _stamp_at(url)
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(
                "ALTER TABLE agent_turns ADD COLUMN total_timeout_ms INTEGER NOT NULL DEFAULT 0"
            ))
            conn.execute(text("ALTER TABLE agent_turns ADD COLUMN rounds JSON"))
            conn.execute(text("UPDATE alembic_version SET version_num = :v"),
                         {"v": _DOWN_REV})
        # 建出 agent 三张表（当前模型形状 ⇒ 含这四列）
        ensure_agent_task_tables(eng)
        # 摘掉这四列 = 父版本形状。⚠️ 摘之前先自证它们在（不然夹具本身就是错的）
        assert set(_NEW_COLS) <= _cols(url), (
            "夹具自证失败：`ensure_*` 没把这四列建出来（模型的形状变了？）")
        with eng.begin() as conn:
            for col in _NEW_COLS:
                conn.execute(text(f"ALTER TABLE {_TASK} DROP COLUMN {col}"))
    finally:
        eng.dispose()


def _seed_existing_task(url: str) -> None:
    """插一条**加这四列之前**的任务行 —— 「存量行读出来是什么」的判别力全在这里。

    ⚠️ 在 upgrade **之前**插：`NOT NULL` 列在 SQLite 上加得进来是因为带了默认值，
    而"存量行会被回填成什么"正是本文件要钉的东西。
    ⚠️ `answer` / `unfinished` 也要给值：它们是 `NOT NULL` 且只有**Python 侧**默认值
    （`mapped_column(default="")` 只在 ORM 插入时生效），裸 SQL 插不进去。
    """
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text(
            "INSERT INTO agent_tasks (id, tenant_id, username, conversation_id, question, "
            "status, control_req, owner_instance, iters, resume_count, answer, unfinished) "
            "VALUES ('k00000000001', 'default', 'alice', 'c00000000001', '问', 'running', "
            "'', 'i-1', 1, 0, '', '')"
        ))
    eng.dispose()


def _cols(url: str, table: str = _TASK) -> set[str]:
    eng = create_engine(url)
    try:
        return {c["name"] for c in inspect(eng).get_columns(table)}
    finally:
        eng.dispose()


def _nullability(url: str, table: str = _TASK) -> dict[str, bool]:
    """列名 → 可空性。与列名集合**正交**，必须单独断言（理由见模块 docstring 第 4 条）。"""
    eng = create_engine(url)
    try:
        return {c["name"]: bool(c["nullable"]) for c in inspect(eng).get_columns(table)}
    finally:
        eng.dispose()


def _seeded_row(url: str) -> dict:
    eng = create_engine(url)
    try:
        with eng.connect() as conn:
            row = conn.execute(text(
                f"SELECT {', '.join(_NEW_COLS)} FROM {_TASK} WHERE id = 'k00000000001'"
            )).mappings().one()
            return dict(row)
    finally:
        eng.dispose()


def _upgrade(url: str, target: str = _NEW_REV) -> None:
    from octoever.config import settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        command.upgrade(cfg, target)
    finally:
        settings.meta_database_url = old


def _downgrade(url: str, target: str) -> None:
    from octoever.config import settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        command.downgrade(cfg, target)
    finally:
        settings.meta_database_url = old


def _migration_module():
    """按**文件路径**导入这条迁移（`versions/` 不是包，没有 `__init__.py`）。"""
    spec = importlib.util.spec_from_file_location("_mig_a8b9c0d1e2f3", _MIGRATION_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ═══════════════════════════════════════════════════════════
# 0. 接在对的位置上（单 head 由别的文件全仓断言，这里只钉「接对了父」）
# ═══════════════════════════════════════════════════════════

def test_new_migration_descends_from_the_previous_head():
    """单 head 只能证明「没分叉」，证明不了**新迁移接对了位置**。

    ⚠️ 这条不是形式主义：本迁移第一版的 `revision` 号抄成了 `a7b8c9d0e1f2`，
    而那正是 8 月那条 `widen_alert_history_rule_id` 已经占用的号 ⇒ `alembic heads`
    报 `Revision ... is present more than once`、`upgrade head` **直接拒绝执行**。
    父版本号这一行是对的，错的是**自己的号**。
    """
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    rev = ScriptDirectory.from_config(cfg).get_revision(_NEW_REV)
    assert rev.down_revision == _DOWN_REV


# ═══════════════════════════════════════════════════════════
# 1 / 2. 存量库补四列，且存量行读成 '' / NULL（= 那两个取值各自有含义）
# ═══════════════════════════════════════════════════════════

def test_upgrade_adds_the_four_columns_to_an_existing_table():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at_parent(url)
        assert not (set(_NEW_COLS) & _cols(url)), (
            "夹具本身就不该有这四列（否则测的不是存量库）")

        _upgrade(url)

        assert set(_NEW_COLS) <= _cols(url)


def test_existing_rows_read_as_empty_string_and_null_which_are_meaningful():
    """🔴 存量行 = `await_kind=''` / `await_ref=''` / 两个时间列 `NULL`。

    **为什么这条有判别力**（两个方向都写下来，因为它们是同一个决定的正面与背面）：

    - `await_kind` 若写成可空、存量行被判成 `NULL`：判"在不在等"的那句
      `if row.await_kind:` 恰好仍把 `NULL` 当"没在等"，**读起来一样** ——
      但"没有这个信息"与"明确知道它没在等"从此分不开，将来任何 `is not None`
      的写法都会静默改语义。⇒ 两个字符串列 `NOT NULL DEFAULT ''`，与模型一致。
    - `last_viewed_at` 若被编上默认值（`'1970-01-01'`、建表时刻、任何东西）：
      `_stale()` 拿到的就是一个"最后一次在场时间" ⇒ 老任务一律被判**在场**
      ⇒ **通知静默失声**。所以这一列**必须可空、且回填成 `NULL`**。

    变异：DDL 写成 `last_viewed_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00'`
    ⇒ 下面第一个断言红；写成 `await_kind VARCHAR(32) NULL` ⇒ 第三个断言红。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at_parent(url)
        _seed_existing_task(url)

        _upgrade(url)

        row = _seeded_row(url)
        assert row["last_viewed_at"] is None, (
            "`last_viewed_at` 被填了一个值 —— 「从未有人看过」这个信息本来就不存在，"
            "编一个像事实的时间戳会让通知判定成「他在看」⇒ 静默失声")
        assert row["await_deadline"] is None, "等待截止必须可空（NULL = 无截止）"
        assert row["await_kind"] == "", (
            "存量任务没在等任何东西，这一列必须是空串（不是 NULL —— 模型是 NOT NULL）")
        assert row["await_ref"] == ""
        nullability = _nullability(url)
        for col in _NOT_NULL_COLS:
            assert nullability[col] is False, f"{col} 必须 NOT NULL（与模型一致）"
        for col in _NULLABLE_COLS:
            assert nullability[col] is True, (
                f"{col} 必须可空（NULL 本身就是有意义的取值）")


# ═══════════════════════════════════════════════════════════
# 3. 「重启了新代码但没跑迁移」⇒ 必须静默跳过
# ═══════════════════════════════════════════════════════════

def test_upgrade_skips_when_ensure_already_added_them():
    """🔴 这条兜底腿**每天都在跑**（`init_meta_db()` 无条件调），所以这个场景是常态。

    失败形态很响（MySQL 1060 duplicate column）但**发生在生产启动时**，
    而单跑迁移的开发机上永远看不到。
    """
    from octoever.models.utilities import ensure_agent_task_tables

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at_parent(url)

        eng = create_engine(url)
        try:
            # 三张表都在 ⇒ 返回值是空的（建表那半没干活），但四列被补上了
            assert ensure_agent_task_tables(eng) == [], "表都在，不该报「已创建」"
            assert set(_NEW_COLS) <= _cols(url), "这条腿应该补上这四列"
            assert ensure_agent_task_tables(eng) == [], "二次调用应同样返回空"
        finally:
            eng.dispose()
        before = _cols(url)

        _upgrade(url)  # 不应抛「duplicate column」

        assert _cols(url) == before


# ═══════════════════════════════════════════════════════════
# 4 / 5. 两条腿 schema 同构（列名 + 可空性）· 且 DDL 逐字一致
# ═══════════════════════════════════════════════════════════

def test_both_legs_produce_the_same_column_set_and_nullability():
    """腿 A = 运行时 `ensure_*`（真实启动路径）；腿 B = 迁移。两条腿必须一致。

    ⚠️ 这条在**两条腿不同步**时才会红 —— 例如只改了 DDL 常量忘了改模型，或反之。
    而这四列是 ORM 映射列（**必定进 SELECT**）⇒ 缺任何一列 = 1054，
    `AgentTaskStore` 的**每一次**查询都撞 ⇒ 智能调度整页 500。
    """
    from octoever.models.agent import AgentTask
    from octoever.models.utilities import ensure_agent_task_tables

    for col in _NEW_COLS:
        assert col in {c.name for c in AgentTask.__table__.columns}, (
            f"ORM 模型没声明 {col} —— 两条腿不同步")
    assert AgentTask.__table__.c["await_kind"].nullable is False
    assert AgentTask.__table__.c["await_ref"].nullable is False
    assert AgentTask.__table__.c["await_deadline"].nullable is True
    assert AgentTask.__table__.c["last_viewed_at"].nullable is True

    with tempfile.TemporaryDirectory() as tmp:
        # 腿 A：`ensure_*` 在**父版本形状**的库上跑（= 真实启动路径）
        url_a = f"sqlite:///{Path(tmp) / 'a.db'}"
        _stamp_at_parent(url_a)
        eng_a = create_engine(url_a)
        try:
            ensure_agent_task_tables(eng_a)
        finally:
            eng_a.dispose()

        # 腿 B：迁移
        url_b = f"sqlite:///{Path(tmp) / 'b.db'}"
        _stamp_at_parent(url_b)
        _upgrade(url_b)

        assert _cols(url_a) == _cols(url_b), (
            f"两条腿的列不一致：仅 ensure_* 有 {_cols(url_a) - _cols(url_b)}，"
            f"仅迁移有 {_cols(url_b) - _cols(url_a)}")
        assert _nullability(url_a) == _nullability(url_b), (
            "两条腿的可空性不一致（`rounds` 那条腿记着 `trace` 就是这么残留至今的）")


def test_the_ddl_is_byte_identical_to_the_runtime_leg():
    """🔴 迁移里的四条 DDL 与 `models/utilities.py` 那四个常量**逐字一致**。

    这条与上面那条**不重复**：上面比的是"最终 schema"，读不出**默认值** ——
    而"`await_kind` 的回填值必须是 `''`、`last_viewed_at` 必须无默认"正是本迁移
    唯一有判别力的东西（见第 2 个场景）。
    """
    from octoever.models.utilities import (
        _TASK_AWAIT_DEADLINE_DDL,
        _TASK_AWAIT_KIND_DDL,
        _TASK_AWAIT_REF_DDL,
        _TASK_LAST_VIEWED_DDL,
    )

    mod = _migration_module()
    assert mod._AWAIT_KIND_DDL == _TASK_AWAIT_KIND_DDL
    assert mod._AWAIT_REF_DDL == _TASK_AWAIT_REF_DDL
    assert mod._AWAIT_DEADLINE_DDL == _TASK_AWAIT_DEADLINE_DDL
    assert mod._LAST_VIEWED_DDL == _TASK_LAST_VIEWED_DDL


# ═══════════════════════════════════════════════════════════
# 6. 表不存在 ⇒ 整体跳过；downgrade 有破坏性
# ═══════════════════════════════════════════════════════════

def test_upgrade_and_downgrade_are_noops_without_the_table():
    """裸库 / 未建 `agent_tasks` 的库上，这条迁移仍要**跑得完**。

    为什么这条不是凑数：本迁移的第一行就是 `if not _has_table(_TASK): return`，
    而去掉它之后 `_columns()` 会在**缺表**的库上直接抛 `NoSuchTableError` ——
    `alembic upgrade head` 在那种库上就断在这里（而链上别的迁移都能跑完）。
    ⚠️ 夹具就是 `_stamp_at` 本身：它建的库里恰好**没有** `agent_tasks`
    （三张 agent 表由 `bb22cc33dd44` 建，而它停在 `d4e5f6a7b8c9` 之前的那一格）。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        assert _TASK not in inspect(create_engine(url)).get_table_names()

        _upgrade(url)                       # 不抛
        assert _TASK not in inspect(create_engine(url)).get_table_names()

        _downgrade(url, _DOWN_REV)          # 同样不抛


def test_downgrade_drops_the_four_columns():
    """⚠️ 本仓惯例：回退版本时**只回代码、别跑 downgrade** —— 删掉 `await_ref` 会让
    「那一刻在等哪条采集」永久失去可判性（等待中的任务再也接不回去），而
    `last_viewed_at` 没有别处备份。

    这条用例只证明 downgrade **能**跑（迁移链是双向闭合的），⛔ 不是叫人去跑它。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at_parent(url)
        _upgrade(url)
        assert set(_NEW_COLS) <= _cols(url)

        _downgrade(url, _DOWN_REV)

        assert not (set(_NEW_COLS) & _cols(url))

# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
# 原先住在 `/tmp/mut_alembic.py`（跑一次整份判据 ~数秒，8 条）。
#
# 🔴 本组钉的是**「两条腿」那条不变式**（设计稿 ③）：迁移 `a8b9c0d1e2f3` 与运行期兜底腿
#    `models/utilities.py::ensure_*` 必须产出**同一形状**的列 —— R1/R2 打 DDL 字面量、
#    R5/R6 打「两条腿/模型」那半，四条各从一个方向逼近同一件事。
#    ⚠️ R5 与 R6 **必须分别留着**：R5 动的是运行期那条腿（漏列），R6 动的是 ORM 模型
#    （把可空列写成 NOT NULL）—— 只留一条的话，另一条腿上同一个 bug 就没人守了
#    （本仓真踩过：**两条腿 schema 漂移**）。
# 🔴 R8 改的是 `down_revision` ⇒ 新迁移接成**旁支**。这条只有在 alembic 真去算图时才会红，
#    ⛔ 别因为「改一个字符串而已」把它删掉。
# 收编时一字未改（锚点现查 8/8 唯一，red 8/8 唯一命中）：`MIG`/`UTIL`/`MODEL` 三个名字
# 本来就是裸相对路径串，只是原样搬进来。
MUTATIONS = [
    ('R1 `last_viewed_at` 编一个像事实的默认值（通知会静默失声）', 'alembic/versions/a8b9c0d1e2f3_add_agent_task_await_columns.py', [
        ('_LAST_VIEWED_DDL = ("last_viewed_at", "DATETIME NULL")',
         '_LAST_VIEWED_DDL = ("last_viewed_at", "DATETIME NOT NULL DEFAULT \'1970-01-01 00:00:00\'")'),
     ], 'tests/test_alembic_agent_task_await_migration.py::test_existing_rows_read_as_empty_string_and_null_which_are_meaningful'),
    ('R2 `await_kind` 改成可空（存量行变 NULL，与模型不一致）', 'alembic/versions/a8b9c0d1e2f3_add_agent_task_await_columns.py', [
        ('_AWAIT_KIND_DDL = ("await_kind", "VARCHAR(32) NOT NULL DEFAULT \'\'")',
         '_AWAIT_KIND_DDL = ("await_kind", "VARCHAR(32) NULL")'),
     ], 'tests/test_alembic_agent_task_await_migration.py::test_existing_rows_read_as_empty_string_and_null_which_are_meaningful'),
    ('R3 去掉缺表守卫（裸库上 upgrade 直接抛）', 'alembic/versions/a8b9c0d1e2f3_add_agent_task_await_columns.py', [
        ('    if not _has_table(_TASK):\n        return\n    existing = _columns(_TASK)\n    for col, ddl in (_AWAIT_KIND_DDL, _AWAIT_REF_DDL, _AWAIT_DEADLINE_DDL,\n                     _LAST_VIEWED_DDL):',
         '    existing = _columns(_TASK)\n    for col, ddl in (_AWAIT_KIND_DDL, _AWAIT_REF_DDL, _AWAIT_DEADLINE_DDL,\n                     _LAST_VIEWED_DDL):'),
     ], 'tests/test_alembic_agent_task_await_migration.py::test_upgrade_and_downgrade_are_noops_without_the_table'),
    ('R4 迁移不做存在性守卫（撞 duplicate column）', 'alembic/versions/a8b9c0d1e2f3_add_agent_task_await_columns.py', [
        ('        if col not in existing:\n            op.execute(f"ALTER TABLE {_TASK} ADD COLUMN {col} {ddl}")',
         '        op.execute(f"ALTER TABLE {_TASK} ADD COLUMN {col} {ddl}")'),
     ], 'tests/test_alembic_agent_task_await_migration.py::test_upgrade_skips_when_ensure_already_added_them'),
    ('R5 运行期那条腿漏掉 `last_viewed_at`（两条腿 schema 分叉）', 'src/octoever/models/utilities.py', [
        ('                     _TASK_AWAIT_KIND_DDL, _TASK_AWAIT_REF_DDL, _TASK_AWAIT_DEADLINE_DDL,\n                     _TASK_LAST_VIEWED_DDL])',
         '                     _TASK_AWAIT_KIND_DDL, _TASK_AWAIT_REF_DDL, _TASK_AWAIT_DEADLINE_DDL])'),
     ], 'tests/test_alembic_agent_task_await_migration.py::test_both_legs_produce_the_same_column_set_and_nullability'),
    ('R6 模型把 `last_viewed_at` 写成 NOT NULL', 'src/octoever/models/agent.py', [
        ('    last_viewed_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)',
         '    last_viewed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=None)'),
     ], 'tests/test_alembic_agent_task_await_migration.py::test_both_legs_produce_the_same_column_set_and_nullability'),
    ('R7 downgrade 不删（回退链断掉）', 'alembic/versions/a8b9c0d1e2f3_add_agent_task_await_columns.py', [
        ('        if col in existing:\n            op.execute(f"ALTER TABLE {_TASK} DROP COLUMN {col}")',
         '        if False:\n            op.execute(f"ALTER TABLE {_TASK} DROP COLUMN {col}")'),
     ], 'tests/test_alembic_agent_task_await_migration.py::test_downgrade_drops_the_four_columns'),
    ('R8 `down_revision` 接错位置（旁支、不是父版本的子节点）', 'alembic/versions/a8b9c0d1e2f3_add_agent_task_await_columns.py', [
        ("down_revision: Union[str, Sequence[str], None] = 'f1a2b3c4d5e6'",
         "down_revision: Union[str, Sequence[str], None] = 'f1d2e3f4a5b6'"),
     ], 'tests/test_alembic_agent_task_await_migration.py::test_new_migration_descends_from_the_previous_head'),
]

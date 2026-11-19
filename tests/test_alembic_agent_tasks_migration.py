"""阶段 2 智能体驾驶舱地基的 alembic 迁移 —— 三张新表 + `agent_turns` 补两列。

五个场景，对应真实部署顺序：

1. **全新库**：从 `a1b2c3d4e5f7` 升上来 ⇒ 三张表 + 各索引 + `agent_turns` 两列齐全。
2. **「重启了新代码但没跑迁移」**（这是常态，不是异常）：`ensure_agent_task_tables` /
   `ensure_agent_turn_task_columns` 已经在启动时做过一遍，此时再跑迁移 ⇒ **静默跳过**。
3. **两条腿 schema 同构**：走 `ensure_*` 建的库与走迁移建的库，列集合与索引集合必须一致。
4. 🔴 **存量行的补列默认值**：`task_id` 必须是 `''`、`max_iters` 必须是 `0`（= 未知）。
   这是「`ALTER TABLE ADD COLUMN NOT NULL` 必须带 `DEFAULT`」那条的**唯一判别力** ——
   不带默认值时 MySQL/SQLite 的填充值是实现细节，而 `max_iters` 填错会**污染复盘分桶**。
5. **downgrade 有破坏性**（删列 + 删表，断点快照一去不返）。

⚠️ 本文件**不整链重放**：链上的 `461650d6ae07` 用了 MySQL-only 语法，SQLite 上跑不通
（见 memory「隔离验证 alembic 迁移」）。所以只把临时库造在 `down_revision` 上、单跑这一条。

⚠️ **不写依赖 FK CASCADE 的用例**：三张新表都刻意没有外键（同 `agent_turns.conversation_id`），
SQLite 默认 `PRAGMA foreign_keys=OFF` ⇒ 那种用例在 MySQL 上绿、SQLite 上留孤儿，是空用例。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

#: 本迁移的 `down_revision`（⑤ P1 那条，上一任 head）。
_DOWN_REV = "a1b2c3d4e5f7"
_NEW_REV = "bb22cc33dd44"

_TASK_COLS = {"id", "tenant_id", "username", "conversation_id", "question", "status",
              "control_req", "owner_instance", "answer", "unfinished", "iters",
              "resume_count", "created_at", "updated_at"}
_CHK_COLS = {"id", "tenant_id", "task_id", "payload", "created_at"}
_DEC_COLS = {"id", "tenant_id", "task_id", "grant_id", "tool", "args", "status",
             "decided_by", "decided_at", "created_at"}

_TASK_INDEXES = {"ix_agent_tasks_tenant_id", "ix_agent_tasks_username",
                 "ix_agent_tasks_conversation_id", "ix_agent_tasks_status",
                 "ix_agent_tasks_owner_status"}
_CHK_INDEXES = {"ix_agent_task_checkpoints_tenant_id", "ix_agent_task_checkpoints_task"}
_DEC_INDEXES = {"ix_agent_task_decisions_tenant_id", "ix_agent_task_decisions_task_id",
                "ix_agent_task_decisions_status", "ix_agent_task_decisions_task_status"}

#: 本批给 `agent_turns` 补的两列（`task_id` 还带一个索引）
_TURN_NEW_COLS = {"task_id", "max_iters"}
_TURN_NEW_INDEX = "ix_agent_turns_task_id"

#: 🔴 `ensure_agent_turn_task_columns` 至今补的**全部**列（跨多条迁移）。
#: ⚠️ 它比 `_TURN_NEW_COLS` **宽**，两者不可互换：`_TURN_NEW_COLS` 是**这一条迁移**
#: （`bb22cc33dd44`）的判据（用在「这条迁移补了哪些列」那几处断言上），
#: 而这个常量只用于断言**该函数的返回值**（它是个跨迁移的累计动作）。
#: 🆕 `total_timeout_ms` 由 `e5f6a7b8c9d0` 补上、`rounds` 由 `f1a2b3c4d5e6`
#: 补上、`scenario_ids` 由 `c1d2e3f4a5b6` 补上、`skill_versions` 由
#: `d2e3f4a5b6c7` 补上 —— 后四者的三条腿同构由各自的迁移用例单独钉着。
#: ⚠️ **以后每加一条补列迁移，这里都要补一项**：本文件的断言是**精确相等**
#: （`== _ENSURE_TURN_COLS`），漏补的表现是这条老用例红在一个与它无关的迁移上。
_ENSURE_TURN_COLS = _TURN_NEW_COLS | {"total_timeout_ms", "rounds", "scenario_ids",
                                      "skill_versions", "charts", "graphs"}

#: `aa11bb22cc33` 建出来的 `agent_conversations` / `agent_turns`（**加两列之前**的形状）。
#: 必须逐字模拟，否则测的不是「存量表」—— 而**新代码的建表会自带那两列**
#: （`AgentTurn` 模型已经声明了它们），所以「补列」这条腿只有在这张**遗表**上才有事可做。
_LEGACY_CONV_DDL = (
    "CREATE TABLE agent_conversations ("
    "id VARCHAR(12) NOT NULL PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL, "
    "username VARCHAR(64) NOT NULL, title VARCHAR(200), seq INTEGER NOT NULL, "
    "created_at DATETIME, updated_at DATETIME)"
)
_LEGACY_TURN_DDL = (
    "CREATE TABLE agent_turns ("
    "id VARCHAR(12) NOT NULL PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL, "
    "conversation_id VARCHAR(12) NOT NULL, seq INTEGER NOT NULL, question TEXT, answer TEXT, "
    "trace JSON, unfinished VARCHAR(512), iters INTEGER, elapsed_ms INTEGER, created_at DATETIME)"
)


def _create_legacy_turn_table(url: str) -> None:
    """只建那张**阶段 1 形状**的 `agent_turns`（没有 `task_id` / `max_iters`）。"""
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text(_LEGACY_TURN_DDL))
    eng.dispose()


#: `aa11bb22cc33` 建出来的那 5 个索引。**必须一起预建** ——
#: 腿 B 只跑本迁移（`aa11bb22cc33` 不重放），少了它们，「两条腿索引同构」会误报成
#: 本批改动引入的缺陷（实测踩过：`agent_conversations` 报「仅 ensure_* 有 2 个索引」）。
_LEGACY_INDEXES = (
    ("ix_agent_conversations_tenant_id", "agent_conversations", "tenant_id"),
    ("ix_agent_conversations_username", "agent_conversations", "username"),
    ("ix_agent_turns_tenant_id", "agent_turns", "tenant_id"),
    ("ix_agent_turns_conversation_id", "agent_turns", "conversation_id"),
    ("ix_agent_turns_conv_seq", "agent_turns", "conversation_id, seq"),
)


def _stamp_at(url: str) -> None:
    """预建存量 schema + alembic_version，并 stamp 到 `down_revision`。

    ⚠️ `agent_turns` / `agent_conversations` 必须预建 —— 前者本迁移要对它
    `ALTER TABLE ADD COLUMN`，后者在同一条迁移链的更前面（`aa11bb22cc33`）。
    一个**真的**停在 `a1b2c3d4e5f7` 的库必然有这两张表（连索引），所以这不是"为了迁就实现"，
    而是把夹具补成它声称要模拟的那个状态。`tenants` 同理（`f6a7b8c9d0e1` 会自省它）。
    """
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE tenants ("
            "tenant_id VARCHAR(64) NOT NULL PRIMARY KEY, name VARCHAR(128) NOT NULL DEFAULT '', "
            "description VARCHAR(512) NOT NULL DEFAULT '', database_url VARCHAR(512) NOT NULL DEFAULT '', "
            "config JSON, features JSON, skill_packs JSON, mcp_ext JSON, "
            "created_at DATETIME, updated_at DATETIME)"
        ))
        conn.execute(text(_LEGACY_CONV_DDL))
        conn.execute(text(_LEGACY_TURN_DDL))
        for name, table, cols in _LEGACY_INDEXES:
            conn.execute(text(f"CREATE INDEX {name} ON {table} ({cols})"))
        conn.execute(text(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
        ))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                     {"v": _DOWN_REV})
    eng.dispose()


def _seed_legacy_turn(url: str) -> None:
    """插一条**阶段 2 之前**的存量轮次行 —— 补列默认值的判别力全在这里。"""
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text(
            "INSERT INTO agent_turns (id, tenant_id, conversation_id, seq, question, answer, "
            "unfinished, iters) VALUES ('t00000000001', 'default', 'c00000000001', 1, "
            "'问', '答', '', 3)"
        ))
    eng.dispose()


def _upgrade(url: str, target: str = _NEW_REV) -> None:
    """🔴 `alembic/env.py:26-31` 会**无条件**把 URL 覆盖成 `settings.meta_database_url`，
    所以必须改 settings 本身 —— 光给 `Config` 设 URL 是没用的（会被覆盖掉）。

    ⚠️ 目标写**本迁移的 revision 号**而不是 `head`：写 `head` 时，后来新增的迁移会被一并重放，
    于是每次都有人要给夹具补一张新表（`test_alembic_agent_conversations_migration.py`
    的 `tenants` 就是这么来的）。本文件只想验这一条。
    """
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


def _inspect(url: str):
    return inspect(create_engine(url))


def test_upgrade_creates_three_tables_and_turn_columns():
    """全新库：三张表 + 各索引 + `agent_turns` 两列齐全。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _upgrade(url)

        insp = _inspect(url)
        names = set(insp.get_table_names())
        assert {"agent_tasks", "agent_task_checkpoints", "agent_task_decisions"} <= names, \
            f"缺表：{names}"

        for table, want in (("agent_tasks", _TASK_COLS),
                            ("agent_task_checkpoints", _CHK_COLS),
                            ("agent_task_decisions", _DEC_COLS)):
            got = {c["name"] for c in insp.get_columns(table)}
            assert want <= got, f"{table} 缺列：{want - got}"

        for table, want in (("agent_tasks", _TASK_INDEXES),
                            ("agent_task_checkpoints", _CHK_INDEXES),
                            ("agent_task_decisions", _DEC_INDEXES)):
            got = {ix["name"] for ix in insp.get_indexes(table)}
            assert want <= got, f"{table} 缺索引：{want - got}"

        turn_cols = {c["name"] for c in insp.get_columns("agent_turns")}
        assert _TURN_NEW_COLS <= turn_cols, f"agent_turns 缺列：{_TURN_NEW_COLS - turn_cols}"
        turn_idx = {ix["name"] for ix in insp.get_indexes("agent_turns")}
        assert _TURN_NEW_INDEX in turn_idx, f"agent_turns 缺索引：{_TURN_NEW_INDEX}"


def test_legacy_rows_get_honest_column_defaults():
    """🔴 存量行补列后的值必须是 `task_id=''` / `max_iters=0`（= 未知）。

    这是「`ADD COLUMN NOT NULL` 必须带 `DEFAULT`」那条的判别力所在：
    ① `max_iters` 若回填成**当前配置**就是编数据（那正是这一列要消灭的错数）⇒ 必须 0；
    ② 若哪天有人给这列改成 `DEFAULT 4` 之类「看起来合理」的值，本用例必须红。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _seed_legacy_turn(url)
        _upgrade(url)

        eng = create_engine(url)
        with eng.begin() as conn:
            row = conn.execute(text(
                "SELECT task_id, max_iters, seq, iters FROM agent_turns "
                "WHERE id = 't00000000001'"
            )).one()
        eng.dispose()

        assert row[0] == "", f"存量行的 task_id 必须是空串（= 不属于任何任务），实得 {row[0]!r}"
        assert row[1] == 0, (
            f"存量行的 max_iters 必须是 0（= 未知，**刻意不回填**），实得 {row[1]!r} —— "
            "填一个猜测值会让复盘拿到一个看起来精确的错数"
        )
        # 原有列不受影响（补列不该动存量数据）
        assert (row[2], row[3]) == (1, 3)


def test_upgrade_skips_when_everything_already_exists():
    """存量库（新代码先启动、`ensure_*` 先跑过）：迁移必须**安静跳过**。"""
    from octoever.models.utilities import (
        ensure_agent_task_tables,
        ensure_agent_turn_task_columns,
    )

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)

        eng = create_engine(url)
        try:
            # ⚠️ 这**四条**是 `ensure_agent_task_tables` 今天建的**全集**（顺序同模型导入序）。
            # 🔴 第四张 `agent_policy_hits` 是批 11 加的：它与前三张**同属任务族**
            # （`task_id` 是它的主维度、迁移也挂在同一条链上）⇒ 走**同一条兜底腿**。
            # ⚠️ 往这条腿里加表 ⇒ 这行会红，那是**设计**：逼你把新表补进来，
            # 而不是让"兜底腿建了哪些表"悄悄与迁移链分叉（分叉 = 重启后表不存在）。
            assert ensure_agent_task_tables(eng) == [
                "agent_tasks", "agent_task_checkpoints", "agent_task_decisions",
                "agent_policy_hits"]

            # ⚠️ 存量库的 `agent_turns` 是本文件用裸 DDL 建的（阶段 1 形状）⇒ 这条腿要补列。
            # 它必须在 `ensure_agent_task_tables` **之后**跑，与 `base.py` 的调用顺序一致。
            # ⚠️ 断言用 `_ENSURE_TURN_COLS`（跨迁移累计），不是 `_TURN_NEW_COLS`
            # —— 后者是**这一条迁移**的判据，本函数现在还补着后加的列。
            assert set(ensure_agent_turn_task_columns(eng)) == _ENSURE_TURN_COLS
        finally:
            eng.dispose()

        _upgrade(url)  # 不应抛「table already exists」/「duplicate column」

        insp = _inspect(url)
        assert _TASK_COLS <= {c["name"] for c in insp.get_columns("agent_tasks")}
        assert _TURN_NEW_COLS <= {c["name"] for c in insp.get_columns("agent_turns")}


def test_both_legs_produce_the_same_schema():
    """🔴 两条腿（`ensure_*` / 迁移）产出的**列与索引集合**必须一致。

    这是 `ix_agent_tasks_owner_status` / `ix_agent_task_checkpoints_task` 那几个索引
    声明在**模型** `__table_args__` 里的理由：只写在迁移里的话，
    「重启了新代码但没跑迁移」的库会缺这些索引 —— **正确性不受影响，但查询变慢、
    且 `task_id` 那个唯一约束会缺**（缺了就能为同一任务写下多条断点，恢复时不知认哪条）。

    🔴 **腿 B 必须升到 `head`（不是本迁移的 revision 号）** —— 这条用例比的是
    「两条腿**整体**是否同构」，而 `ensure_*` 是**跨迁移累计**的。钉在 `bb22cc33dd44`
    上只能证明"这一条迁移的范围里同构"；后来任何一条针对这几张表的迁移都会**静默**
    让这条用例失去覆盖（本文件其余用例钉 revision 号是对的 —— 它们验的是**单条**迁移；
    🆕 实测：`total_timeout_ms` 落地时，腿 A 有、腿 B 没有 ⇒ 这条用例红，
    这正是它该有的反应）。
    """
    from octoever.models.utilities import (
        ensure_agent_conversation_tables,
        ensure_agent_task_tables,
        ensure_agent_turn_task_columns,
    )

    tables = ("agent_conversations", "agent_turns", "agent_tasks",
              "agent_task_checkpoints", "agent_task_decisions")

    with tempfile.TemporaryDirectory() as tmp:
        # 腿 A：真实启动路径（三个 ensure_* 全跑，顺序与 base.py 一致）
        url_a = f"sqlite:///{Path(tmp) / 'a.db'}"
        eng_a = create_engine(url_a)
        try:
            ensure_agent_conversation_tables(eng_a)
            ensure_agent_turn_task_columns(eng_a)
            ensure_agent_task_tables(eng_a)
        finally:
            eng_a.dispose()
        insp_a = _inspect(url_a)

        # 腿 B：迁移（升到 head —— 见 docstring）
        url_b = f"sqlite:///{Path(tmp) / 'b.db'}"
        _stamp_at(url_b)
        _upgrade(url_b, "head")
        insp_b = _inspect(url_b)

        for table in tables:
            sa_cols = {c["name"] for c in insp_a.get_columns(table)}
            mig_cols = {c["name"] for c in insp_b.get_columns(table)}
            assert sa_cols == mig_cols, (
                f"{table} 两条腿的列不一致：仅 ensure_* 有 {sa_cols - mig_cols}，"
                f"仅迁移有 {mig_cols - sa_cols}"
            )
            sa_idx = {ix["name"] for ix in insp_a.get_indexes(table)}
            mig_idx = {ix["name"] for ix in insp_b.get_indexes(table)}
            assert sa_idx == mig_idx, (
                f"{table} 两条腿的索引不一致：仅 ensure_* 有 {sa_idx - mig_idx}，"
                f"仅迁移有 {mig_idx - sa_idx}"
            )


def test_downgrade_is_destructive():
    """降级删表 + 删列；再升回来**存量行不回来**（钉死「回退只回代码，别跑 downgrade」）。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _seed_legacy_turn(url)
        _upgrade(url)

        eng = create_engine(url)
        with eng.begin() as conn:
            conn.execute(text(
                "INSERT INTO agent_tasks (id, tenant_id, username, conversation_id, question, "
                "status, control_req, owner_instance, iters, resume_count) VALUES "
                "('k00000000001', 'default', 'alice', 'c00000000001', '问', 'paused', '', 'i-1', 1, 0)"
            ))
            conn.execute(text(
                "INSERT INTO agent_task_checkpoints (id, tenant_id, task_id, payload) "
                "VALUES ('p00000000001', 'default', 'k00000000001', '{}')"
            ))
        eng.dispose()

        _downgrade(url, _DOWN_REV)

        insp = _inspect(url)
        names = set(insp.get_table_names())
        for t in ("agent_tasks", "agent_task_checkpoints", "agent_task_decisions"):
            assert t not in names, f"downgrade 应删掉 {t}"
        turn_cols = {c["name"] for c in insp.get_columns("agent_turns")}
        assert not (_TURN_NEW_COLS & turn_cols), f"downgrade 应删掉 {_TURN_NEW_COLS}"
        # ⚠️ 存量轮次行**本身**还在（downgrade 只删列，不删 `agent_turns` 表）
        eng = create_engine(url)
        with eng.begin() as conn:
            n = conn.execute(text("SELECT COUNT(*) FROM agent_turns")).scalar()
        eng.dispose()
        assert n == 1, "downgrade 不该删掉阶段 1 的轮次行（它只删这一批的列）"

        _upgrade(url)
        insp = _inspect(url)
        assert _TURN_NEW_COLS <= {c["name"] for c in insp.get_columns("agent_turns")}
        eng = create_engine(url)
        with eng.begin() as conn:
            rows = conn.execute(text("SELECT COUNT(*) FROM agent_tasks")).scalar()
            # ⚠️ 期望 0：断点快照与任务记录是真的被删了，不会自己回来
            back = conn.execute(text(
                "SELECT task_id, max_iters FROM agent_turns WHERE id='t00000000001'")).one()
        eng.dispose()
        assert rows == 0, "downgrade 应真的删表（任务记录与断点快照一去不返）"
        assert (back[0], back[1]) == ("", 0), "再升回来时存量行仍拿到诚实的默认值"


def test_turn_column_adder_is_idempotent():
    """补列守卫连调两次：第二次返回空列表且不抛。

    🔴 **必须在「阶段 1 形状」的表上测**（`_create_legacy_turn_table`）。
    `AgentTurn` 模型**已经声明**了 `task_id` / `max_iters` / `total_timeout_ms` ⇒ 新库走
    `ensure_agent_conversation_tables` 建出来的表**自带这几列**，补列那一步是**空操作**。
    在全新库上测这个函数 = 它什么都没做，用例恒绿、零判别力（本仓的「空用例」陷阱）。
    它真正要防的是：**旧表 + 新代码**（表存在所以建表那条腿跳过，列只能靠这条补）。
    """
    from octoever.models.utilities import ensure_agent_turn_task_columns

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _create_legacy_turn_table(url)

        eng = create_engine(url)
        try:
            assert set(ensure_agent_turn_task_columns(eng)) == _ENSURE_TURN_COLS, \
                "阶段 1 形状的表上，首次调用应真的补上全部这几列"
            assert ensure_agent_turn_task_columns(eng) == [], "二次调用应返回空（已存在）"
        finally:
            eng.dispose()

        # 索引也必须真的建上 —— 缺了它就能为同一任务写下多条断点，恢复时不知认哪条
        insp = _inspect(url)
        assert _TURN_NEW_COLS <= {c["name"] for c in insp.get_columns("agent_turns")}
        assert _TURN_NEW_INDEX in {ix["name"] for ix in insp.get_indexes("agent_turns")}


def test_single_head_after_migration():
    """🔴 迁移写完之后**必须只有一个 head**。

    ⚠️ **断言「恰好一个」，不写死哈希** —— 写死的话每加一个新迁移都会红，
    而红的原因与本用例要防的东西（有没有分叉）无关。
    """
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    heads = ScriptDirectory.from_config(cfg).get_heads()
    assert len(heads) == 1, f"head 不止一个（迁移链分叉了）：{heads}"


def test_new_migration_descends_from_the_previous_head():
    """单 head 只能证明「没分叉」，证明不了**新迁移接对了位置**。"""
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    rev = ScriptDirectory.from_config(cfg).get_revision(_NEW_REV)
    assert rev.down_revision == _DOWN_REV

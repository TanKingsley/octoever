"""`e5f6a7b8c9d0` —— `agent_turns` 补 `total_timeout_ms` 列（统计侧「超时」判据落库）。

五个场景，与 `test_alembic_agent_tasks_migration.py`（`max_iters` 那条腿）**逐条同构**：

1. **存量库**（停在 `d4e5f6a7b8c9`、`agent_turns` 还没有这一列）⇒ upgrade 后列在。
2. 🔴 **存量行的默认值必须是 `0`**，且 `0` 的含义是**未知**（不是"预算为 0"，更不是
   按当前配置编出来的那个数）。这是「`ALTER TABLE ADD COLUMN NOT NULL` 必须带
   `DEFAULT`」那条的**唯一判别力** —— 填错会让复盘拿到一个**看起来精确的错数**。
3. **「重启了新代码但没跑迁移」**（常态）：`ensure_agent_turn_task_columns` 已经补过，
   再跑迁移必须**静默跳过**，不许撞 duplicate column。
4. **两条腿 schema 同构**：`ensure_*` 建的库与迁移建的库，`agent_turns` 的列集合一致。
5. **downgrade 有破坏性**（删列，那一轮当时的预算一去不返）。

⚠️ 本文件**不整链重放**：链上的 `461650d6ae07` 用了 MySQL-only 语法，SQLite 上跑不通
（见 memory「隔离验证 alembic 迁移」）。所以只把临时库造在 `down_revision` 上、单跑这一条。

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

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "d4e5f6a7b8c9"
_NEW_REV = "e5f6a7b8c9d0"
_MIGRATION_FILE = ALEMBIC_DIR / "versions" / "e5f6a7b8c9d0_add_agent_turn_total_timeout.py"

_COL = "total_timeout_ms"

#: `bb22cc33dd44` 之后、本迁移之前的 `agent_turns`（**有** `task_id`/`max_iters`、
#: **没有** `total_timeout_ms`）。必须逐字模拟，否则测的不是「存量表」。
_STAGE2_TURN_DDL = (
    "CREATE TABLE agent_turns ("
    "id VARCHAR(12) NOT NULL PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL, "
    "conversation_id VARCHAR(12) NOT NULL, seq INTEGER NOT NULL, question TEXT, answer TEXT, "
    "trace JSON, unfinished VARCHAR(512), iters INTEGER, elapsed_ms INTEGER, "
    "task_id VARCHAR(12) NOT NULL DEFAULT '', max_iters INTEGER NOT NULL DEFAULT 0, "
    "created_at DATETIME)"
)
_LEGACY_CONV_DDL = (
    "CREATE TABLE agent_conversations ("
    "id VARCHAR(12) NOT NULL PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL, "
    "username VARCHAR(64) NOT NULL, title VARCHAR(200), seq INTEGER NOT NULL, "
    "created_at DATETIME, updated_at DATETIME)"
)
_LEGACY_INDEXES = (
    ("ix_agent_conversations_tenant_id", "agent_conversations", "tenant_id"),
    ("ix_agent_conversations_username", "agent_conversations", "username"),
    ("ix_agent_turns_tenant_id", "agent_turns", "tenant_id"),
    ("ix_agent_turns_conversation_id", "agent_turns", "conversation_id"),
    ("ix_agent_turns_conv_seq", "agent_turns", "conversation_id, seq"),
    ("ix_agent_turns_task_id", "agent_turns", "task_id"),
)


def _stamp_at(url: str) -> None:
    """预建一个**真的停在 `d4e5f6a7b8c9`** 的库：三张表 + 存量索引 + `alembic_version`。

    ⚠️ 一个真的停在那里的库必然有这些表与索引（它们由更前面的迁移建出），所以预建
    不是"迁就实现"，而是把夹具补成它声称要模拟的那个状态 —— 与
    `test_alembic_agent_tasks_migration.py::_stamp_at` 同一条理由。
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
        conn.execute(text(_STAGE2_TURN_DDL))
        for name, table, cols in _LEGACY_INDEXES:
            conn.execute(text(f"CREATE INDEX {name} ON {table} ({cols})"))
        conn.execute(text(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
        ))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                     {"v": _DOWN_REV})
    eng.dispose()


def _seed_stage2_turn(url: str) -> None:
    """插一条**加这一列之前**的轮次行 —— 「默认值是什么」的判别力全在这里。"""
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text(
            "INSERT INTO agent_turns (id, tenant_id, conversation_id, seq, question, answer, "
            "unfinished, iters, elapsed_ms, task_id, max_iters) VALUES "
            "('t00000000001', 'default', 'c00000000001', 1, '问', '答', '', 3, 4000, '', 5)"
        ))
    eng.dispose()


def _cols(url: str, table: str = "agent_turns") -> set[str]:
    return {c["name"] for c in inspect(create_engine(url)).get_columns(table)}


def _value_of_seeded_row(url: str):
    eng = create_engine(url)
    try:
        with eng.connect() as conn:
            return conn.execute(text(
                f"SELECT {_COL} FROM agent_turns WHERE id = 't00000000001'")).scalar()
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
    spec = importlib.util.spec_from_file_location("_mig_e5f6a7b8c9d0", _MIGRATION_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ═══════════════════════════════════════════════════════════
# 1 / 2. 存量库补列，且默认值必须是 0（= 未知）
# ═══════════════════════════════════════════════════════════

def test_upgrade_adds_the_column_to_a_stage2_table():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        assert _COL not in _cols(url), "夹具本身就不该有这一列（否则测的不是存量库）"

        _upgrade(url)

        assert _COL in _cols(url)


def test_existing_rows_get_zero_which_means_unknown():
    """🔴 **刻意的默认值**：`0`，**不是** NULL、**不是**当前配置的那个预算。

    为什么这条有判别力：`loop.py` / `agent/stats.py` 两侧都把 `<= 0` 当**未知**
    （不参与超时比较、计入 `timeout_unknown`）。若这里填成"当前配置值"，
    存量行会**看起来**都判得了，而判定结果是**编出来的** —— 复盘时
    「这批历史行里一次超时都没有」会变成一个**假的**结论。

    变异：DDL 写成 `INT NULL` ⇒ `_value_of_seeded_row` 得 None ⇒ 红；
    DDL 写成 `INT NOT NULL DEFAULT 300000` ⇒ 得 300000 ⇒ 红。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _seed_stage2_turn(url)

        _upgrade(url)

        assert _value_of_seeded_row(url) == 0, (
            "存量行的默认值不是 0 —— 读侧把 `<= 0` 当未知，填别的值会让它"
            "看起来判得了，而那个判定是编出来的")


# ═══════════════════════════════════════════════════════════
# 3. 「重启了新代码但没跑迁移」⇒ 必须静默跳过
# ═══════════════════════════════════════════════════════════

def test_upgrade_skips_when_ensure_already_added_it():
    """🔴 这条兜底腿**每天都在跑**（`init_meta_db()` 无条件调），所以这个场景是常态。

    失败形态很响（MySQL 1060 duplicate column）但**发生在生产启动时**，
    而单跑迁移的开发机上永远看不到。
    """
    from octoever.models.utilities import ensure_agent_turn_task_columns

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)

        eng = create_engine(url)
        try:
            # ⚠️ 断言的是**列表**（顺序 = `models/utilities.py` 里那条 ensure 列表的顺序）：
            # 这个函数是**跨迁移累加器**，后面的迁移每加一列都要在这里补一项
            # （`rounds` 由 `f1a2b3c4d5e6` 加、`scenario_ids` 由 `c1d2e3f4a5b6` 加、
            #   `skill_versions` 由 `d2e3f4a5b6c7` 加）。
            assert ensure_agent_turn_task_columns(eng) == [_COL, "rounds", "scenario_ids",
                                                          "skill_versions"], (
                "stage2 形状的表上，这条腿应该只补这些列（另两列已存在）")
            assert ensure_agent_turn_task_columns(eng) == [], "二次调用应返回空（已存在）"
        finally:
            eng.dispose()
        before = _cols(url)

        _upgrade(url)  # 不应抛「duplicate column」

        assert _cols(url) == before


# ═══════════════════════════════════════════════════════════
# 4. 两条腿 schema 同构（+ DDL 逐字一致）
# ═══════════════════════════════════════════════════════════

def test_both_legs_produce_the_same_column_set():
    """腿 A = 运行时 `ensure_*`（真实启动路径）；腿 B = 迁移。列集合必须一致。

    ⚠️ 这条在**两条腿不同步**时才会红 —— 例如只改了 DDL 常量忘了改模型，
    或反之（`total_timeout_ms` 是 ORM 映射列，**必定**进 SELECT ⇒
    模型有、库里没有 = 阶段 1 统计直接 1054，**整个驾驶舱打不开**）。
    """
    from octoever.models.agent import AgentTurn
    from octoever.models.utilities import ensure_agent_turn_task_columns

    assert _COL in {c.name for c in AgentTurn.__table__.columns}, (
        "ORM 模型没声明这一列 —— 两条腿不同步")

    with tempfile.TemporaryDirectory() as tmp:
        url_a = f"sqlite:///{Path(tmp) / 'a.db'}"
        _stamp_at(url_a)
        eng_a = create_engine(url_a)
        try:
            ensure_agent_turn_task_columns(eng_a)
        finally:
            eng_a.dispose()

        url_b = f"sqlite:///{Path(tmp) / 'b.db'}"
        _stamp_at(url_b)
        # 🔴 **`"head"` 而不是默认的 `_NEW_REV`**：腿 A 是 `ensure_*`，它补的是
        # **今天**的全部列；腿 B 只升到本文件自己那条迁移的话，后面迁移加的列
        # （`rounds` / 提示词历史那批）就只在 A 那边 ⇒ 这条断言会红在一个
        # **与本迁移无关**的原因上。要钉的是「两条腿同构」，所以腿 B 也必须到 head。
        _upgrade(url_b, "head")

        assert _cols(url_a) == _cols(url_b), (
            f"两条腿的列不一致：仅 ensure_* 有 {_cols(url_a) - _cols(url_b)}，"
            f"仅迁移有 {_cols(url_b) - _cols(url_a)}")


def test_the_ddl_is_byte_identical_to_the_runtime_leg():
    """🔴 迁移里的 DDL 与 `models/utilities.py::_TURN_TOTAL_TIMEOUT_DDL` **逐字一致**。

    这条与上面那条**不重复**：上面比的是"最终列名集合"，读不出**默认值**
    （`INT NOT NULL DEFAULT 0` 与 `INT NOT NULL DEFAULT 999` 列名集合一样）。
    而默认值正是这个迁移唯一有判别力的东西（见第 2 个场景）。
    """
    from octoever.models.utilities import _TURN_TOTAL_TIMEOUT_DDL

    assert _migration_module()._TOTAL_TIMEOUT_DDL == _TURN_TOTAL_TIMEOUT_DDL


# ═══════════════════════════════════════════════════════════
# 5. downgrade 有破坏性
# ═══════════════════════════════════════════════════════════

def test_downgrade_drops_the_column():
    """⚠️ 本仓惯例：回退版本时**只回代码、别跑 downgrade** —— 这一列没有别处备份。

    这条用例只证明 downgrade **能**跑（迁移链是双向闭合的），⛔ 不是叫人去跑它。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _upgrade(url)
        assert _COL in _cols(url)

        _downgrade(url, _DOWN_REV)

        assert _COL not in _cols(url)

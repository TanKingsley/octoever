"""`f1a2b3c4d5e6` —— `agent_turns` 补 `rounds` 列（Trace 面板按轮显示「这一轮想干什么」）。

五个场景，与 `test_alembic_agent_turn_timeout_migration.py`（`total_timeout_ms` 那条腿）
**逐条同构**，但**第 2 条的判据正好相反**（那条要 `0`，这条要 `NULL`）：

1. **存量库**（停在 `b8c9d0e1f2a3`、`agent_turns` 还没有这一列）⇒ upgrade 后列在。
2. 🔴 **存量行必须读成 `NULL`**（= 「当时模型说了什么」这个信息**不存在**）。
   这一条是本文件唯一有判别力的地方：`JSON NOT NULL DEFAULT '[]'` 会让复盘读到
   「每一轮模型都没说话」这个**看起来是事实**的错结论 —— 与 `total_timeout_ms`
   用 `0` 当未知是**同一条纪律的两个方向**（那边要消灭"看起来精确的错数"）。
3. **「重启了新代码但没跑迁移」**（常态）：`ensure_agent_turn_task_columns` 已经补过，
   再跑迁移必须**静默跳过**，不许撞 duplicate column。
4. **两条腿 schema 同构** —— 不但列名相同，🔴 **可空性也必须相同**
   （`trace` 那个历史分歧就是这么活下来的：那两列今天列名集合一样，可空性不同）。
5. **downgrade 有破坏性**（删列，那一轮当时的说明一去不返）。

⚠️ 本文件**不整链重放**：链上有 MySQL-only 语法（见 memory「隔离验证 alembic 迁移」），
所以临时库造在本迁移的 `down_revision` 上、只跑这一条。
⚠️ `_stamp_at` 直接从 timeout 那份夹具复用（它造到 `d4e5f6a7b8c9`），再由
`_stamp_at_parent` 手工长到父版本形状。**只长 `agent_turns` 那一处**：本迁移只 ALTER
这张表，父版本另外建的表（`agent_prompt_history`）在这里建不建都不影响判据。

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
#: 🆕 提示词历史那条 `b8c9d0e1f2a3` 与本条同批落地，两条都还没提交 ⇒
#: 这个常量在提交前可能被别人再顶一格，届时它会红在一个**与本迁移无关**的
#: 原因上（`upgrade` 跑不动 / 版本号对不上），而不是静默测错东西。
_DOWN_REV = "b8c9d0e1f2a3"
_NEW_REV = "f1a2b3c4d5e6"
_MIGRATION_FILE = ALEMBIC_DIR / "versions" / "f1a2b3c4d5e6_add_agent_turn_rounds.py"

_COL = "rounds"

#: **跨迁移累加器**：本迁移之后，`agent_turns` 上还会被补上的列（按 ensure 列表的顺序）。
#: 🔴 `ensure_agent_turn_task_columns` 是**一个**函数、一次补齐**所有**还没落地的列 ——
#: 所以每落一笔新迁移，本文件里那两处"这条腿补了哪些列"的期望都要在这里补一项，
#: 否则它会红在一个**与本迁移无关**的原因上（`test_alembic_agent_turn_timeout_migration.py`
#: 里早就写着这条规矩，本文件这次才补上）。
#: ⚠️ 与「⛔ 别写 `upgrade head`」是同一族纪律的**另一面**：head 会让腿 B 多跑几笔，
#: 这里是腿 A 永远补到**代码当下**的形状 —— 两边都得把"之后的变化"显式写出来。
_LATER_COLS: tuple[str, ...] = ("scenario_ids", "skill_versions")


def _stamp_at_parent(url: str) -> None:
    """造一个**真的停在 `b8c9d0e1f2a3`** 的库（存量库 = 有前三列、没有 `rounds`）。

    做法：先用 timeout 那份夹具造到 `d4e5f6a7b8c9`，再手工走一步
    `e5f6a7b8c9d0`（就是 `agent_turns.total_timeout_ms` 那一列）并把版本号抬到父版本
    —— 而不是 `_upgrade(url, _DOWN_REV)`：那会**真的跑两条迁移**，
    夹具本身就变成了被测对象的一部分（本文件要单独钉这一条）。
    """
    _stamp_at(url)
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(
                "ALTER TABLE agent_turns ADD COLUMN total_timeout_ms INTEGER NOT NULL DEFAULT 0"
            ))
            conn.execute(text("UPDATE alembic_version SET version_num = :v"),
                         {"v": _DOWN_REV})
    finally:
        eng.dispose()


def _seed_existing_turn(url: str) -> None:
    """插一条**加这一列之前**的轮次行 —— 「存量行读出来是什么」的判别力全在这里。"""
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


def _nullable(url: str, col: str = _COL, table: str = "agent_turns") -> bool:
    """这一列在库里是不是可空 —— 与列名集合**正交**，必须单独断言。

    🔴 为什么非要这一条：本仓的 `trace` 就是一例活证据 —— 它由 `create_all` 建出来时
    是 `NOT NULL`，而补列那条腿只能加出可空列，两者今天**列名集合一样**、
    可空性不同，没有任何一条用例拦得住。`rounds` 的 `Mapped[list | None]`
    正是为躲这件事写的；写成 `Mapped[list]` 会推导成 `NOT NULL`，届时这里必红。
    """
    for c in inspect(create_engine(url)).get_columns(table):
        if c["name"] == col:
            return bool(c["nullable"])
    raise AssertionError(f"{table} 没有 {col} 这一列")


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
    spec = importlib.util.spec_from_file_location("_mig_f1a2b3c4d5e6", _MIGRATION_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ═══════════════════════════════════════════════════════════
# 1 / 2. 存量库补列，且存量行必须读成 NULL（= 没有这个信息）
# ═══════════════════════════════════════════════════════════

def test_upgrade_adds_the_column_to_an_existing_table():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at_parent(url)
        assert _COL not in _cols(url), "夹具本身就不该有这一列（否则测的不是存量库）"

        _upgrade(url)

        assert _COL in _cols(url)


def test_existing_rows_read_as_null_which_means_unknown():
    """🔴 **刻意的「没有默认值」**：存量行是 `NULL` —— 不是 `'[]'`、更不是别的什么。

    为什么这条有判别力：这一列是**纯展示**的，读侧 `list(row.rounds or [])` 把
    `NULL` 兜成 `[]`（面板渲染成"这一轮没说话"）。若 DDL 写成
    `JSON NOT NULL DEFAULT '[]'`，**读起来完全一样** —— 但复盘的人从此拿到的是
    「**每一轮**模型都没说话」这个**假的**结论，而真话是「那时根本没记这件事」。
    与 `total_timeout_ms` 拒绝"按当前配置编一个预算"是同一条纪律。

    变异：DDL 写成 `JSON NOT NULL DEFAULT '[]'` ⇒ 得 `'[]'` ⇒ 红；
    DDL 写成 `JSON DEFAULT '[]'`（可空但带默认，存量行被填上）⇒ 同样得 `'[]'` ⇒ 红。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at_parent(url)
        _seed_existing_turn(url)

        _upgrade(url)

        assert _value_of_seeded_row(url) is None, (
            "存量行被填了一个值 —— 「当时模型说了什么」这个信息本来就不存在，"
            "编一个空数组会让复盘读到「每一轮都没说话」这个看起来是事实的错结论")
        assert _nullable(url) is True, "这一列必须可空（存量行就是 NULL）"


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
        _stamp_at_parent(url)

        eng = create_engine(url)
        try:
            # ⚠️ 断言的是**列表**（顺序 = `models/utilities.py` 里那条 ensure 列表的顺序）：
            # 父版本形状的表上，**本迁移这一列**与**它之后的列**都还没落 —— 后者在
            # `_LATER_COLS` 里显式列着（见那个常量的注释）。
            assert ensure_agent_turn_task_columns(eng) == [_COL, *_LATER_COLS], (
                "父版本形状的表上，这条腿应该只补本迁移这一列及其后的列")
            assert ensure_agent_turn_task_columns(eng) == [], "二次调用应返回空（已存在）"
        finally:
            eng.dispose()
        before = _cols(url)

        _upgrade(url)  # 不应抛「duplicate column」

        assert _cols(url) == before


# ═══════════════════════════════════════════════════════════
# 4. 两条腿 schema 同构（列名 + 可空性）
# ═══════════════════════════════════════════════════════════

def test_both_legs_produce_the_same_column_set_and_nullability():
    """腿 A = 运行时 `ensure_*`（真实启动路径）；腿 B = 迁移。两条腿必须一致。

    ⚠️ 这条在**两条腿不同步**时才会红 —— 例如只改了 DDL 常量忘了改模型，或反之。
    而 `rounds` 是 ORM 映射列（**必定进 SELECT**）⇒ 模型有、库里没有 = 一次查询
    直接 1054/OperationalError，整个会话记录打不开。

    🔴 除了列名，**可空性也要比**：模型写成 `Mapped[list]` 会被推导成 `NOT NULL`，
    而两条 ALTER 腿只能加出可空列 —— 只比列名的话这种分歧**静默出货**
    （`trace` 就是这样残留至今的）。
    """
    from octoever.models.agent import AgentTurn
    from octoever.models.utilities import ensure_agent_turn_task_columns

    assert _COL in {c.name for c in AgentTurn.__table__.columns}, (
        "ORM 模型没声明这一列 —— 两条腿不同步")
    assert AgentTurn.__table__.c[_COL].nullable is True, (
        "模型把这一列写成了 NOT NULL（`Mapped[list]`）—— 而库里两条腿只加得出可空列")

    with tempfile.TemporaryDirectory() as tmp:
        url_a = f"sqlite:///{Path(tmp) / 'a.db'}"
        _stamp_at_parent(url_a)
        eng_a = create_engine(url_a)
        try:
            ensure_agent_turn_task_columns(eng_a)
        finally:
            eng_a.dispose()

        url_b = f"sqlite:///{Path(tmp) / 'b.db'}"
        _stamp_at_parent(url_b)
        _upgrade(url_b)

        # 腿 A 是运行时那条（永远补到**代码当下**），腿 B 钉在本迁移 ⇒ A 必然多出
        # `_LATER_COLS` 那几列。**整表比**照旧（比只比 `_COL` 强：`agent_turns` 上
        # 任何**其它**列的 DDL 漂移仍然会在这里红），只是把"之后的变化"减掉。
        assert _cols(url_a) == _cols(url_b) | set(_LATER_COLS), (
            f"两条腿的列不一致（差的应当只有 {_LATER_COLS}）："
            f"仅 ensure_* 有 {_cols(url_a) - _cols(url_b) - set(_LATER_COLS)}，"
            f"仅迁移有 {_cols(url_b) - _cols(url_a)}")
        assert _nullable(url_a) == _nullable(url_b), "两条腿的可空性不一致"


def test_the_ddl_is_byte_identical_to_the_runtime_leg():
    """🔴 迁移里的 DDL 与 `models/utilities.py::_TURN_ROUNDS_DDL` **逐字一致**。

    这条与上面那条**不重复**：上面比的是"最终 schema"，读不出**默认值** ——
    而"这一列不许有默认值"正是本迁移唯一有判别力的东西（见第 2 个场景）。
    """
    from octoever.models.utilities import _TURN_ROUNDS_DDL

    assert _migration_module()._ROUNDS_DDL == _TURN_ROUNDS_DDL


# ═══════════════════════════════════════════════════════════
# 5. downgrade 有破坏性
# ═══════════════════════════════════════════════════════════

def test_downgrade_drops_the_column():
    """⚠️ 本仓惯例：回退版本时**只回代码、别跑 downgrade** —— 这一列没有别处备份，
    删掉之后连"未知"都表达不了了（不是丢数据，是丢观测）。

    这条用例只证明 downgrade **能**跑（迁移链是双向闭合的），⛔ 不是叫人去跑它。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at_parent(url)
        _upgrade(url)
        assert _COL in _cols(url)

        _downgrade(url, _DOWN_REV)

        assert _COL not in _cols(url)

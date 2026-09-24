"""智能调度会话表的 alembic 迁移 —— 建表 + 索引 + 运行期建表守卫。

三个场景，对应三种真实部署顺序：

1. **全新库**：从 `e0f1a2b3c4d5` 升到 head ⇒ 两张表 + 五个索引齐全。
2. **「重启了新代码但没跑迁移」**（这是常态，不是异常）：`ensure_agent_conversation_tables`
   已经在启动时建过表了，此时再跑迁移 ⇒ 必须**静默跳过**，不撞 MySQL 1050。
3. **两条腿 schema 同构**：走 `ensure_*` 建的库与走迁移建的库，**索引集合必须一致**。
   这条是 `ix_agent_turns_conv_seq` 那个复合索引**声明在模型里**的理由 ——
   只写在迁移里的话，第 2 种部署顺序下就会缺这个索引，且不会报任何错。

⚠️ 本文件**不写依赖 FK CASCADE 的用例**：`agent_turns.conversation_id` 刻意没有外键
（`ensure_*` 逐表建表时父表缺失会 FK 报错；SQLite 默认 `PRAGMA foreign_keys=OFF`，
级联静默失效 ⇒ 那种用例在 MySQL 上绿、SQLite 上留孤儿，是空用例）。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

#: 本迁移的 `down_revision`（④ 技能包那条，当前 head）。
_DOWN_REV = "e0f1a2b3c4d5"
_NEW_REV = "aa11bb22cc33"

_CONV_COLS = {"id", "tenant_id", "username", "title", "seq", "created_at", "updated_at"}
_TURN_COLS = {"id", "tenant_id", "conversation_id", "seq", "question", "answer",
              "trace", "unfinished", "iters", "elapsed_ms", "created_at"}

_CONV_INDEXES = {"ix_agent_conversations_tenant_id", "ix_agent_conversations_username"}
_TURN_INDEXES = {"ix_agent_turns_tenant_id", "ix_agent_turns_conversation_id",
                 "ix_agent_turns_conv_seq"}


def _stamp_at(url: str) -> None:
    """预建存量 schema + alembic_version，并 stamp 到 down_revision。

    ⚠️ **不能整链重放**：链上的 `461650d6ae07` 用了 MySQL-only 语法，SQLite 上跑不通
    （见 memory「隔离验证 alembic 迁移」）。所以只把临时库造在 `down_revision` 上，
    单跑这一条。

    ⚠️ `tenants` 必须预建（哪怕本迁移一个字都不碰它）：`_upgrade` 走的是 **`head`**，
    而 head 会随着新迁移往后走 —— ⑤ 那条（`f6a7b8c9d0e1`）要 `sa.inspect(tenants)`
    去自省列。一个**真的**停在 `e0f1a2b3c4d5` 的库必然有这张表（它在链的最前面建的），
    所以这不是"为了迁就实现"，而是把夹具补成它声称要模拟的那个状态。
    与 `test_alembic_skill_packs_migration.py::_LEGACY_DDL` 同款做法。
    """
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE tenants ("
            "tenant_id VARCHAR(64) NOT NULL PRIMARY KEY, name VARCHAR(128) NOT NULL DEFAULT '', "
            "description VARCHAR(512) NOT NULL DEFAULT '', database_url VARCHAR(512) NOT NULL DEFAULT '', "
            "config JSON, features JSON, skill_packs JSON, created_at DATETIME, updated_at DATETIME)"
        ))
        conn.execute(text(
            "CREATE TABLE alembic_version "
            "(version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
        ))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                     {"v": _DOWN_REV})
    eng.dispose()


def _upgrade(url: str, target: str = "head") -> None:
    """🔴 `alembic/env.py:26-31` 会**无条件**把 URL 覆盖成 `settings.meta_database_url`，
    所以必须改 settings 本身 —— 光给 `Config` 设 URL 是没用的（会被覆盖掉）。"""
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


def test_upgrade_creates_both_tables_with_indexes():
    """全新库：两张表 + 五个索引齐全。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _upgrade(url)

        insp = inspect(create_engine(url))
        names = set(insp.get_table_names())
        assert {"agent_conversations", "agent_turns"} <= names, f"缺表：{names}"

        conv_cols = {c["name"] for c in insp.get_columns("agent_conversations")}
        assert _CONV_COLS <= conv_cols, f"agent_conversations 缺列：{_CONV_COLS - conv_cols}"

        turn_cols = {c["name"] for c in insp.get_columns("agent_turns")}
        assert _TURN_COLS <= turn_cols, f"agent_turns 缺列：{_TURN_COLS - turn_cols}"

        conv_idx = {ix["name"] for ix in insp.get_indexes("agent_conversations")}
        assert _CONV_INDEXES <= conv_idx, f"缺索引：{_CONV_INDEXES - conv_idx}"

        turn_idx = {ix["name"] for ix in insp.get_indexes("agent_turns")}
        assert _TURN_INDEXES <= turn_idx, f"缺索引：{_TURN_INDEXES - turn_idx}"


def test_upgrade_skips_when_tables_already_exist():
    """存量库（新代码先启动、`ensure_*` 先跑过）：迁移必须**安静跳过**。"""
    from octoever.models.utilities import ensure_agent_conversation_tables

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)

        eng = create_engine(url)
        try:
            assert ensure_agent_conversation_tables(eng) == ["agent_conversations", "agent_turns"]
        finally:
            eng.dispose()

        _upgrade(url)  # 不应抛「table already exists」

        insp = inspect(create_engine(url))
        assert _CONV_COLS <= {c["name"] for c in insp.get_columns("agent_conversations")}
        assert _TURN_COLS <= {c["name"] for c in insp.get_columns("agent_turns")}


def test_both_legs_produce_the_same_index_set():
    """🔴 两条腿（`ensure_*` / 迁移）产出的索引集合必须一致。

    这是 `ix_agent_turns_conv_seq` 声明在**模型** `__table_args__` 里的理由：
    若只写在迁移里，「重启了新代码但没跑迁移」的库会缺这个索引 ——
    **正确性不受影响，但查询变慢，且两路 schema 不一致**，排查时没人会想到。

    🆕 **阶段 2 起本用例覆盖 `agent_tasks` 三张表与 `agent_turns` 的两列**：
    腿 A 走的是**真实启动路径**（`base.py` 里那三个 `ensure_*` 按顺序全跑），
    腿 B 升到 head。⚠️ 腿 A 少跑一个 `ensure_*` 就会让这条红 —— 那是**对的**，
    别用「把断言放宽成子集」来止红：这条的全部价值就是守住「两条腿同构」。
    """
    from octoever.models.utilities import (
        ensure_agent_conversation_tables,
        ensure_agent_task_tables,
        ensure_agent_turn_task_columns,
    )

    # 🔴 三个 `ensure_*` 的顺序**必须**是「先建会话表 → 再补列 → 再建任务表」，
    # 与 `models/base.py` 的调用顺序一致（补列那条的自省需要表已存在）。
    with tempfile.TemporaryDirectory() as tmp:
        # 腿 A：ensure_*
        url_a = f"sqlite:///{Path(tmp) / 'a.db'}"
        eng_a = create_engine(url_a)
        try:
            ensure_agent_conversation_tables(eng_a)
            ensure_agent_turn_task_columns(eng_a)
            ensure_agent_task_tables(eng_a)
        finally:
            eng_a.dispose()
        insp_a = inspect(create_engine(url_a))

        # 腿 B：迁移
        url_b = f"sqlite:///{Path(tmp) / 'b.db'}"
        _stamp_at(url_b)
        _upgrade(url_b)
        insp_b = inspect(create_engine(url_b))

        for table in ("agent_conversations", "agent_turns", "agent_tasks",
                      "agent_task_checkpoints", "agent_task_decisions"):
            sa_idx = {ix["name"] for ix in insp_a.get_indexes(table)}
            mig_idx = {ix["name"] for ix in insp_b.get_indexes(table)}
            assert sa_idx == mig_idx, (
                f"{table} 两条腿的索引不一致：仅 ensure_* 有 {sa_idx - mig_idx}，"
                f"仅迁移有 {mig_idx - sa_idx}"
            )
            # 列也要同构（漏一列不会有任何报错，只会在运行期 1054）
            sa_cols = {c["name"] for c in insp_a.get_columns(table)}
            mig_cols = {c["name"] for c in insp_b.get_columns(table)}
            assert sa_cols == mig_cols, (
                f"{table} 两条腿的列不一致：仅 ensure_* 有 {sa_cols - mig_cols}，"
                f"仅迁移有 {mig_cols - sa_cols}"
            )


def test_downgrade_drops_tables_and_upgrade_restores_them():
    """降级删表；再升回来，且**存量行不丢**（这条只在「先升-再降-再升」里才测得出来）。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _upgrade(url)

        eng = create_engine(url)
        with eng.begin() as conn:
            # ⚠️ 裸 SQL 必须显式给 `seq`：它是 NOT NULL 且**没有库级默认**
            # （`default=0` 是 ORM 的客户端默认，只对 ORM 的 INSERT 生效）
            conn.execute(text(
                "INSERT INTO agent_conversations (id, tenant_id, username, title, seq) "
                "VALUES ('c00000000001', 'default', 'alice', '首问', 1)"
            ))
            conn.execute(text(
                "INSERT INTO agent_turns (id, tenant_id, conversation_id, seq, question, answer) "
                "VALUES ('t00000000001', 'default', 'c00000000001', 1, '问', '答')"
            ))
        eng.dispose()

        _downgrade(url, _DOWN_REV)
        insp = inspect(create_engine(url))
        assert "agent_conversations" not in insp.get_table_names()
        assert "agent_turns" not in insp.get_table_names()

        _upgrade(url)
        eng = create_engine(url)
        with eng.begin() as conn:
            n = conn.execute(text("SELECT COUNT(*) FROM agent_conversations")).scalar()
            m = conn.execute(text("SELECT COUNT(*) FROM agent_turns")).scalar()
        eng.dispose()
        # ⚠️ 这里**期望 0**：downgrade 是真的删表，存量行不会自己回来。
        # 断言它 = 钉死「downgrade 有破坏性」这个事实，别让后来人以为它无损。
        assert (n, m) == (0, 0), "downgrade 应真的删表（本仓惯例：回退只回代码，别跑 downgrade）"


def test_ensure_agent_conversation_tables_is_idempotent():
    """运行期守卫连调两次：第二次返回空列表且不抛。"""
    from octoever.models.utilities import ensure_agent_conversation_tables

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        eng = create_engine(url)
        try:
            assert ensure_agent_conversation_tables(eng) == [
                "agent_conversations", "agent_turns"], "首次应真的建两张表"
            assert ensure_agent_conversation_tables(eng) == [], "二次调用应返回空（已存在）"
        finally:
            eng.dispose()

        insp = inspect(create_engine(url))
        assert _TURN_INDEXES <= {ix["name"] for ix in insp.get_indexes("agent_turns")}


def test_single_head_after_migration():
    """🔴 迁移写完之后**必须只有一个 head**。

    ⚠️ **断言「恰好一个」，不写死哈希** —— 写死的话每加一个新迁移都会红，
    而红的原因与本用例要防的东西（有没有分叉）无关。
    「新迁移接没接对位置」由下面那条单独守，各管一件事。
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

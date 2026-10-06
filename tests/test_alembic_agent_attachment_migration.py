"""`e6f7a8b9c0d1` —— 建会话附件 `agent_attachments`（A1a）。

五个场景（照 `test_alembic_agent_memory_migration.py` 的同款姿势）：

1. **裸库** ⇒ upgrade 后表在，且**列集合与索引名集合**都与模型逐字一致。
2. 🔴 **「重启了新代码但没跑迁移」**（常态）：`ensure_agent_attachment_table` 已经建过
   ⇒ 再跑迁移必须**静默跳过**，不许撞 "table already exists"。
3. **两条腿 schema 同构**（比列集合 + 索引名集合）。
4. **downgrade 能跑**。
5. **接在上一任 head 后面**（单 head 只能证明没分叉，证明不了接对位置）。

🔴 **本表入 30 天 TTL**（`agent/retention.py` 逐表点名清理）—— ⚠️ 与
`agent_memories` **刻意相反**（那张是长期资产、不入 TTL，见它的用例顶部那段）。
本文件**不测 TTL**（那是 TTL 自己那批的活），只在此记一笔：⛔ 免得下一个人
照着记忆那条用例的注释以为"附件也不该进 TTL"。
⚠️ A1a 只建表，**接线在 A1b** —— 本文件绿**不代表**附件已经被 TTL 清理覆盖。

🔴 **索引那条断言是本文件最值钱的一条**：模型上共三个索引，但只有两个在
`__table_args__` 里（`ix_agent_attachments_tenant_id` 来自列上的 `index=True`）
⇒ "照 `__table_args__` 数索引"会**漏掉**它，而两条腿分叉**没有任何红灯**能查出来。

⚠️ 本文件**不整链重放**：链上有 MySQL-only 语法（见 memory「隔离验证 alembic 迁移」）。
所以只把临时库造在 `down_revision` 上、单跑这一条。
⚠️ 本表**没有外键** ⇒ 夹具不需要预建任何邻居表。

⚠️ `alembic/env.py` 会**无条件**把 URL 覆盖成 `settings.meta_database_url`
⇒ 必须改 `settings` 本身，光给 `Config` 设 URL 没用。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from octoever.models.agent_attachment import AgentAttachment

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "d5e6f7a8b9c0"
_NEW_REV = "e6f7a8b9c0d1"
#: 🆕 2026-10-07「卸下」那条（`detached_at`）—— 它也**是本文件里"迁移腿 == 模型"那两条
#: 用例的目标版本**：模型长了一列，跑的迁移就必须跟到那一列（见 `_upgrade` 的默认值）。
#: ⚠️ 将来再加一条"给本表补列"的迁移，**这两个常量要一起抬到新的 head** ——
#: 不抬的话那两条用例会红，而红的原因是**模型比迁移新**（那正是它们要抓的东西）。
_DETACH_REV = "e8f9a0b1c2d3"
_DETACH_DOWN = "e6f7a8b9c0d1"

_TABLE = AgentAttachment.__tablename__


def _stamp_at(url: str) -> None:
    """预建一个真的停在 `d5e6f7a8b9c0` 的库。

    🔴 只要 `alembic_version` 一张表 —— 本迁移建的表**没有外键**
    （`models/agent_attachment.py` 顶部那条：删除是**两段式**的，靠 DB 级联就没有
    "两段"可言了）⇒ 不需要任何邻居表。
    """
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(
                "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
            ))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                         {"v": _DOWN_REV})
    finally:
        eng.dispose()


def _tables(url: str) -> set[str]:
    eng = create_engine(url)
    try:
        return set(inspect(eng).get_table_names())
    finally:
        eng.dispose()


def _cols(url: str, table: str) -> set[str]:
    eng = create_engine(url)
    try:
        return {c["name"] for c in inspect(eng).get_columns(table)}
    finally:
        eng.dispose()


def _indexes(url: str, table: str) -> set[str]:
    eng = create_engine(url)
    try:
        return {i["name"] for i in inspect(eng).get_indexes(table)}
    finally:
        eng.dispose()


def _upgrade(url: str, target: str = _DETACH_REV) -> None:
    """跑迁移到 `target`（**默认跑到当前的 head**）。

    🔴 默认值必须是 **head**（⛔ 不是某一条中间版本）：本文件头两条用例的判据是
    "**迁移腿的终态**与模型逐字一致"，而模型是跟着 head 走的 ——
    默认值钉在中间某条上的话，模型一长列、那两条就会红，而红的是**用例自己没跟上**，
    看起来却像"迁移漏了一列"（这次的现场：`detached_at`）。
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


# ═══════════════════════════════════════════════════════════
# 1. 裸库建表（列 + 索引都与模型同构）
# ═══════════════════════════════════════════════════════════

def test_upgrade_creates_the_attachment_table():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        assert _tables(url) == {"alembic_version"}, "夹具本身就不该有这张表"

        _upgrade(url)

        assert _TABLE in _tables(url), f"{_TABLE} 没建出来"
        assert _cols(url, _TABLE) == {c.name for c in AgentAttachment.__table__.columns}, (
            "迁移那条腿的列集合与模型不一致 —— 两条腿分叉，而**没有任何红灯**")


# ═══════════════════════════════════════════════════════════
# 2. 「重启了新代码但没跑迁移」⇒ 必须静默跳过
# ═══════════════════════════════════════════════════════════

def test_upgrade_skips_when_the_ensure_leg_already_created_it():
    """🔴 这条兜底腿**每天都在跑**（`init_meta_db()` 无条件调），所以这个场景是常态。

    ⚠️ 与记忆那张表**同一处境、相反表象**：记忆缺表是**静默**的（两条路 fail-quiet），
    附件缺表是「点上传报 500」—— 更响，但那个 500 指不到缺表
    ⇒ 这条腿照样不可省（理由见 `ensure_agent_attachment_table` 的 docstring）。
    """
    from octoever.models.utilities import ensure_agent_attachment_table

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)

        eng = create_engine(url)
        try:
            assert ensure_agent_attachment_table(eng) is True
            assert ensure_agent_attachment_table(eng) is False, "二次调用应是 no-op"
        finally:
            eng.dispose()

        # 表已在 ⇒ 这条迁移必须静默跳过（哨兵就是"它没抛"）
        _upgrade(url)
        assert _TABLE in _tables(url)


# ═══════════════════════════════════════════════════════════
# 3. 两条腿 schema 同构（列集合 + 索引名集合）
# ═══════════════════════════════════════════════════════════

def test_both_legs_produce_the_same_schema():
    """🔴 兜底腿（`__table__.create`）与迁移腿（`op.create_table` + `create_index`）
    必须产出**逐字相同**的列与索引 —— 否则"有没有跑迁移"会让两个库形状不同。

    🔴 **索引这一条尤其容易漏**：`ix_agent_attachments_tenant_id` 来自列上的
    `index=True`，它**不在** `__table_args__` 里 ⇒ 照 `__table_args__` 数索引的写法
    会把这条腿写漏，而 `__table__.create` 照建不误 ⇒ **只有本用例能发现**。
    """
    from octoever.models.utilities import ensure_agent_attachment_table

    with tempfile.TemporaryDirectory() as tmp:
        mig_url = f"sqlite:///{Path(tmp) / 'mig.db'}"
        ens_url = f"sqlite:///{Path(tmp) / 'ens.db'}"
        _stamp_at(mig_url)
        _upgrade(mig_url)

        eng = create_engine(ens_url)
        try:
            ensure_agent_attachment_table(eng)
        finally:
            eng.dispose()

        assert _cols(mig_url, _TABLE) == _cols(ens_url, _TABLE), "两条腿的列不一致"
        assert _indexes(mig_url, _TABLE) == _indexes(ens_url, _TABLE), (
            "两条腿的索引不一致 —— 模型里 `index=True` / `__table_args__` 的索引"
            "经 `__table__.create` 会带上，迁移那条腿必须逐一同构")

        # 🔴 顺带把"三个索引一个都不能少"钉死：上面那条比的是**两边相等**，
        # 两边**同时**漏掉一个也会绿（比如有人把迁移和模型一起改漏）。
        assert _indexes(ens_url, _TABLE) == {
            "ix_agent_attachments_tenant_id",
            "ix_agent_attachments_tenant_conv",
            "ix_agent_attachments_tenant_user",
        }, "索引集合变了 —— 若是刻意增删，三处（模型 / 迁移 / 本断言）要同改"


# ═══════════════════════════════════════════════════════════
# 4. downgrade 能跑
# ═══════════════════════════════════════════════════════════

def test_downgrade_drops_the_attachment_table():
    """⚠️ 本仓惯例是**回退只回代码**，⛔ 别真去 downgrade。这里只保证脚本本身能跑。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _upgrade(url)

        _downgrade(url, _DOWN_REV)

        assert _TABLE not in _tables(url), "downgrade 之后这张表还在"


# ═══════════════════════════════════════════════════════════
# 5. 接在上一任 head 后面
# ═══════════════════════════════════════════════════════════

def test_new_migration_descends_from_the_previous_head():
    """单 head（别处那条用例）只能证明"没分叉"，证明不了**新迁移接对了位置**。"""
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    sd = ScriptDirectory.from_config(cfg)
    assert sd.get_revision(_NEW_REV).down_revision == _DOWN_REV
    assert len(sd.get_heads()) == 1, f"head 不止一个（迁移链分叉了）：{sd.get_heads()}"


# ═══════════════════════════════════════════════════════════
# 6. 🆕 `e8f9a0b1c2d3` —— 给同一张表补 `detached_at`（「卸下」）
# ═══════════════════════════════════════════════════════════
#
# 背景（用户 2026-10-07 报的）：对话屏输入框上方那排 chip 上的「清空」把文件**真删了**，
# 而用户在那一排上读到的是"把这些收起来"。缺的不是按钮，是**一个状态**：
# `NULL` = 挂着（存量行的正确语义 ⇒ 零回填）、非空 = 卸下。
# ⚠️ 两个版本常量定义在文件头部（`_DETACH_REV` / `_DETACH_DOWN`）—— 因为
# `_upgrade` 的默认值是它们，定义在下面会 `NameError`。


def _load_migration(stem: str):
    """按**路径**加载迁移模块（`alembic/versions/` 不是包，⛔ 不能 import）。"""
    import importlib.util

    path = ALEMBIC_DIR / "versions" / f"{stem}.py"
    spec = importlib.util.spec_from_file_location(stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_detached_ddl_is_written_the_same_on_both_legs():
    """🔴 两条腿的 DDL 必须**逐字一致**（不只是"列名一样"）。

    `DATETIME NULL` 里的 `NULL`、以及**没有 `DEFAULT`**，都是语义：
    可空 ⇒ 存量行天然是"挂着的"（零回填、零行为变更）；而那正是这一列的全部设计。
    一边写 `NOT NULL DEFAULT 0` 另一边写 `NULL`，两个库的形状就分叉了，且**没有红灯** ——
    读侧会把"从没卸过"与"卸于某个假时间点"混成一个值。

    变异：把任一边的 `"DATETIME NULL"` 改成 `"DATETIME"` ⇒ 变红。
    """
    from octoever.models import utilities as U

    mig = _load_migration(f"{_DETACH_REV}_add_agent_attachment_detached")
    assert tuple(mig._ATT_DETACHED_DDL) == tuple(U._ATT_DETACHED_DDL), (
        "迁移那条腿与兜底腿的 DDL 分叉了")
    # 🔴 顺带把 DDL 本身钉死：上面那条比的是"两边相等"，**两边一起改**也会绿。
    assert tuple(U._ATT_DETACHED_DDL) == ("detached_at", "DATETIME NULL"), (
        "DDL 变了 —— 模型 / 迁移 / 兜底 三处要同改（本断言也要同改）")


def test_the_detached_column_is_added_to_a_legacy_table():
    """现场形状：表已经在、但**没有** `detached_at`。

    ⚠️ 这个形状只能这样造：兜底腿走 `__table__.create`，它照**今天的**模型建表
    ⇒ 一建就带上了那一列。而**迁移腿**（父版本 `e6f7a8b9c0d1`）的建表语句里是
    **显式的列清单快照**（不含本列）⇒ 跑到父版本正好得到一张"老表"。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _upgrade(url, _DETACH_DOWN)
        assert _TABLE in _tables(url)
        assert "detached_at" not in _cols(url, _TABLE), (
            "父版本的建表语句里已经有这一列了？那本用例就测不到「老表 + 新迁移」这条路")

        _upgrade(url, _DETACH_REV)

        assert "detached_at" in _cols(url, _TABLE)


def test_the_detached_column_migration_skips_when_the_ensure_leg_already_added_it():
    """🔴 「重启了新代码但没跑迁移」在本仓是**常态**（现场：`alembic_version` 停在
    `e7f8a9b0c1d2`，而 head 已经到 `e6f7a8b9c0d1`，中间压着 5 条）
    ⇒ 兜底腿早就把这一列补上了，这时迁移必须**静默跳过**。

    变异：删掉迁移里那句 `if col not in _columns(_TABLE):` 守卫
    ⇒ 撞 "duplicate column name" ⇒ 变红。
    """
    from octoever.models.utilities import (
        ensure_agent_attachment_columns,
        ensure_agent_attachment_table,
    )

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _upgrade(url, _DETACH_DOWN)

        eng = create_engine(url)
        try:
            assert ensure_agent_attachment_table(eng) is False, "表早就在了"
            assert ensure_agent_attachment_columns(eng) == ["detached_at"]
            assert ensure_agent_attachment_columns(eng) == [], "二次调用应是 no-op"
        finally:
            eng.dispose()

        _upgrade(url, _DETACH_REV)          # 哨兵就是"它没抛"
        assert "detached_at" in _cols(url, _TABLE)


def test_the_detached_column_downgrade_drops_only_that_column():
    """⚠️ 本仓惯例是**回退只回代码**，这里只保证脚本本身能跑、且⛔ 不顺手删表。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _upgrade(url, _DETACH_REV)

        _downgrade(url, _DETACH_DOWN)

        assert _TABLE in _tables(url), "downgrade 把整张表删了"
        assert "detached_at" not in _cols(url, _TABLE)

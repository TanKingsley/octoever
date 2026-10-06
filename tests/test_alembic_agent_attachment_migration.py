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

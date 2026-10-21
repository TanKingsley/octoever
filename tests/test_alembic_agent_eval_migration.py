"""`e7f8a9b0c1d2` —— 建效果评估四张表（批 12）。

四个场景（照 `test_alembic_agent_prompt_history_migration.py` 的同款姿势）：

1. **裸库** ⇒ upgrade 后四张表都在，且**列集合与索引名集合**都与模型逐字一致
   （索引写在模型列定义 / `__table_args__` 里 ⇒ 兜底腿会带上，迁移那条腿必须同构，
   否则"走兜底的库"与"走迁移的库"结构不一致，而**没有任何红灯**）。
2. 🔴 **「重启了新代码但没跑迁移」**（常态）：`ensure_agent_eval_tables` 已经建过
   ⇒ 再跑迁移必须**静默跳过**，不许撞 "table already exists"。
3. **两条腿 schema 同构**（逐表比列集合 + 索引名集合）。
4. **downgrade 能跑**（四张表都删掉）。

🔴 **这四张表都不入 TTL**（`agent/retention.py`）：评估集是长期资产，
被现有 30 天口径清掉等于评估体系归零。本文件不测 TTL（那是 TTL 自己那批的用例），
只在此记一笔 —— ⛔ 免得下一个人以为"忘了加进 TTL"是漏的。

⚠️ 本文件**不整链重放**：链上有 MySQL-only 语法（见 memory「隔离验证 alembic 迁移」）。
所以只把临时库造在 `down_revision` 上、单跑这一条。
⚠️ 四张表**没有外键**（理由见 `models/agent_eval.py`）⇒ 夹具不需要预建任何邻居表。

⚠️ `alembic/env.py` 会**无条件**把 URL 覆盖成 `settings.meta_database_url`
⇒ 必须改 `settings` 本身，光给 `Config` 设 URL 没用。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from octoever.models.agent_eval import (
    AgentConfigChange,
    AgentEvalCase,
    AgentEvalItem,
    AgentEvalRun,
    AgentEvalSet,
)

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "d2e3f4a5b6c7"
#: ⚠️ **不是**本条迁移自己的 revision（`e7f8a9b0c1d2`），而是**当下 head**。
#: 理由：下面那条"两条腿 schema 同构"是拿**模型**当参照的，模型会随后续迁移长列
#: （🆕 人工评分三列 = `a9b8c7d6e5f4`）。若这里钉在旧 revision，模型一长列这条
#: 就会红在一个**与本迁移无关**的原因上。⇒ 每加一条改 `agent_eval_*` 的迁移，
#: 把这里抬到新 head（与 `test_alembic_agent_turn_rounds_migration.py` 的
#: `_LATER_COLS` 是同一族纪律的两面）。
_NEW_REV = "a9b8c7d6e5f4"

#: **本条迁移**（`e7f8a9b0c1d2`）建的四张表。⚠️ 用它去核"这条迁移建了什么"。
_MODELS = (AgentEvalSet, AgentEvalCase, AgentEvalRun, AgentEvalItem)

#: 🔴 **兜底腿**（`ensure_agent_eval_tables`）今天建的**全集** —— ⚠️ 与 `_MODELS`
#: **刻意不是同一个集合**：批 14b 起那条腿还建 `agent_config_changes`（第五张，
#: 在 `agent_eval.py` 里，但**不在** `agent_eval_*` 前缀下，判据是读者与生命周期）。
#: 🔴 **别把两者合并**（我第一版就是那么改的，当场打红两条）：
#: `test_upgrade_creates_all_four_tables` 与 `test_both_legs_produce_the_same_schema`
#: 测的是**这条迁移**，而兜底腿**比它多一张** ⇒ 合并后那两条必然红。
#: 🔴 往这条腿里加表 ⇒ `test_upgrade_skips_...` 会红，那是**设计**：逼新表当场补进来。
#: **批 14b 加 `agent_config_changes` 时就漏了这一步**（`0f2a7868` 起它一直是红的，
#: 直到批 11 顺手补上）⇒ 以后见到这条红，先看是不是又有人加表忘了补。
_ENSURE_TABLES = {m.__tablename__ for m in _MODELS} | {AgentConfigChange.__tablename__}


def _stamp_at(url: str) -> None:
    """预建一个真的停在 `d2e3f4a5b6c7` 的库。

    🔴 只要 `alembic_version` 一张表 —— 本迁移建的四张表**没有外键**
    （`models/agent_eval.py` 顶部那条：逐表 `__table__.create` 不拓扑排序，
    加 FK 会让 MySQL 上"父表缺失"直接报错）⇒ 不需要任何邻居表。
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
# 1. 裸库建四张表（列 + 索引都与模型同构）
# ═══════════════════════════════════════════════════════════

def test_upgrade_creates_all_four_tables():
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        assert _tables(url) == {"alembic_version"}, "夹具本身就不该有这四张表"

        _upgrade(url)

        missing = {m.__tablename__ for m in _MODELS} - _tables(url)
        assert not missing, f"这些表没建出来：{sorted(missing)}"


# ═══════════════════════════════════════════════════════════
# 2. 「重启了新代码但没跑迁移」⇒ 必须静默跳过
# ═══════════════════════════════════════════════════════════

def test_upgrade_skips_when_the_ensure_leg_already_created_them():
    """🔴 这条兜底腿**每天都在跑**（`init_meta_db()` 无条件调），所以这个场景是常态。

    失败形态很响（`table already exists`）但**发生在生产启动时**，
    而单跑迁移的开发机上永远看不到。
    """
    from octoever.models.utilities import ensure_agent_eval_tables

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)

        eng = create_engine(url)
        try:
            created = ensure_agent_eval_tables(eng)
            # ⚠️ 核的是**兜底腿的全集**（`_ENSURE_TABLES`），⛔ 不是 `_MODELS`
            # —— 后者只是本条迁移建的四张（见上面那段）。
            assert set(created) == _ENSURE_TABLES
            assert ensure_agent_eval_tables(eng) == [], "二次调用应是 no-op"
        finally:
            eng.dispose()

        # 表已在 ⇒ 这条迁移必须静默跳过（哨兵就是"它没抛"）
        _upgrade(url)
        assert set(inspect(create_engine(url)).get_table_names()) >= {
            m.__tablename__ for m in _MODELS
        }


# ═══════════════════════════════════════════════════════════
# 3. 两条腿 schema 同构（列集合 + 索引名集合）
# ═══════════════════════════════════════════════════════════

def test_both_legs_produce_the_same_schema():
    """🔴 兜底腿（`__table__.create`）与迁移腿（`op.create_table` + `create_index`）
    必须产出**逐字相同**的列与索引 —— 否则"有没有跑迁移"会让两个库形状不同，
    而**没有任何红灯**能查出来（`test_agent_prod` 那种是另一回事）。
    """
    from octoever.models.utilities import ensure_agent_eval_tables

    with tempfile.TemporaryDirectory() as tmp:
        mig_url = f"sqlite:///{Path(tmp) / 'mig.db'}"
        ens_url = f"sqlite:///{Path(tmp) / 'ens.db'}"
        _stamp_at(mig_url)
        _upgrade(mig_url)

        eng = create_engine(ens_url)
        try:
            ensure_agent_eval_tables(eng)
        finally:
            eng.dispose()

        for m in _MODELS:
            t = m.__tablename__
            assert _cols(mig_url, t) == _cols(ens_url, t), f"{t} 两条腿的列不一致"
            assert _indexes(mig_url, t) == _indexes(ens_url, t), (
                f"{t} 两条腿的索引不一致 —— 模型里 `index=True` / `__table_args__` 的索引"
                "经 `__table__.create` 会带上，迁移那条腿必须逐一同构")


# ═══════════════════════════════════════════════════════════
# 4. downgrade 能跑
# ═══════════════════════════════════════════════════════════

def test_downgrade_drops_all_four_tables():
    """⚠️ 本仓惯例是**回退只回代码**，⛔ 别真去 downgrade。这里只保证脚本本身能跑。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _upgrade(url)

        _downgrade(url, _DOWN_REV)

        left = _tables(url) & {m.__tablename__ for m in _MODELS}
        assert not left, f"downgrade 之后还剩：{sorted(left)}"

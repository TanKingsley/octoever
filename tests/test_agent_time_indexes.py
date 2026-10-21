"""P1-8：两张 agent 表的时间列索引 —— 运行期兜底那条腿。

迁移腿与「两条腿同构」由 `test_alembic_agent_tasks_migration.py::
test_both_legs_produce_the_same_schema` 覆盖（那个用例升到 `head`，会自动带上本批迁移）。
本文件只钉**另一件事**：`ensure_agent_time_indexes` 在**表已存在但没索引**的库上
真的把索引补出来，且第二次调用不再动手。

🔴 为什么这条必须单独测：`create_all` / `__table__.create` 只建缺失的表、**从不给
已有表补索引**。「重启了新代码但没跑迁移」是本仓常态 ⇒ 那些库只能靠这条兜底。
缺索引不报错，只让按时间窗的查询随历史变慢 —— 没有用例的话，"补了"与"没补"看起来一样。
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, inspect, text

from octoever.models.agent import AgentConversation, AgentTurn
from octoever.models.utilities import ensure_agent_time_indexes

EXPECTED = {
    "agent_turns": "ix_agent_turns_created_at",
    "agent_conversations": "ix_agent_conversations_updated_at",
}


@pytest.fixture
def legacy_engine(tmp_path):
    """造一个「老库」：两张表在，但**没有**本批那两个索引（模拟上线前的库）。"""
    eng = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    AgentConversation.__table__.create(eng)
    AgentTurn.__table__.create(eng)
    for table, idx in EXPECTED.items():
        if idx in {i["name"] for i in inspect(eng).get_indexes(table)}:
            with eng.begin() as conn:
                conn.execute(text(f"DROP INDEX {idx}"))
    yield eng
    eng.dispose()


def _index_names(eng, table: str) -> set[str]:
    return {i["name"] for i in inspect(eng).get_indexes(table)}


def test_backfills_missing_indexes_on_an_existing_table(legacy_engine):
    """🔴 老库跑一次启动兜底 ⇒ 两个索引都在。

    变异：把 `ensure_agent_time_indexes` 函数体改成 `return []`（或从
    `base.init_meta_db` 里去掉那次调用）⇒ 红。
    """
    for table, idx in EXPECTED.items():
        assert idx not in _index_names(legacy_engine, table), f"前置没造出来（{idx} 还在）"

    created = ensure_agent_time_indexes(legacy_engine)

    assert set(created) == set(EXPECTED.values()), f"应补两个索引：{created}"
    for table, idx in EXPECTED.items():
        assert idx in _index_names(legacy_engine, table), f"{table} 缺 {idx}"


def test_is_idempotent(legacy_engine):
    """第二次启动 ⇒ 一个都不再建（`CREATE INDEX` 重复执行会撞 1061）。"""
    first = ensure_agent_time_indexes(legacy_engine)
    second = ensure_agent_time_indexes(legacy_engine)
    assert set(first) == set(EXPECTED.values())
    assert second == [], f"重复补建了：{second}"


def test_missing_tables_are_skipped_not_raised(tmp_path):
    """表还不存在 ⇒ 跳过、不抛（顺序上它排在建表腿之后；那条腿自己会带着索引建）。"""
    eng = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    try:
        assert ensure_agent_time_indexes(eng) == []
    finally:
        eng.dispose()

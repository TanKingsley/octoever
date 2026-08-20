"""
ensure_schema_indexed 一致性加固测试 —— 索引与库表不一致时自动清空重建。

覆盖场景：
- 进程首次查询（_SCHEMA_INDEXED 未置位）→ 重建
- 索引与库一致 → 不重建（无多余开销）
- 库新增/删除表 → 检测到不一致 → 重建
- 库无表但索引有残留 → 清空索引
"""

import pytest

from octoever.api import deps
from octoever.db.connector import TableInfo


def _make_table(name: str) -> TableInfo:
    return TableInfo(name=name, columns=[], foreign_keys=[])


class FakeSchemaRetriever:
    """记录调用行为的假检索器，不接触真实 Chroma。"""

    def __init__(self, indexed: set[str]):
        self._indexed = set(indexed)
        self.rebuild_calls = 0
        self.clear_calls = 0

    def get_indexed_table_names(self) -> set[str]:
        return set(self._indexed)

    async def rebuild_index(self, tables: list[TableInfo]) -> None:
        self._indexed = {t.name for t in tables}
        self.rebuild_calls += 1

    def clear_index(self) -> None:
        self._indexed = set()
        self.clear_calls += 1


class FakeConnector:
    def __init__(self, table_names: list[str]):
        self._tables = [_make_table(n) for n in table_names]

    def get_all_tables_info(self) -> list[TableInfo]:
        return self._tables


@pytest.fixture(autouse=True)
def _reset_index_flag(monkeypatch):
    """每个测试前清空 _SCHEMA_INDEXED，避免跨测试污染。"""
    deps._SCHEMA_INDEXED.clear()
    yield
    deps._SCHEMA_INDEXED.clear()


@pytest.mark.asyncio
async def test_first_query_indexes(monkeypatch):
    """进程首次查询（flag 未置位）→ 用当前库表重建索引。"""
    retriever = FakeSchemaRetriever(indexed=set())
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default": retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default": FakeConnector(["case_victim", "case_suspect"]))

    result = await deps.ensure_schema_indexed()
    assert result is retriever
    assert retriever.rebuild_calls == 1
    assert retriever._indexed == {"case_victim", "case_suspect"}
    assert deps._SCHEMA_INDEXED.get("default") is True


@pytest.mark.asyncio
async def test_index_matches_db_no_rebuild(monkeypatch):
    """索引与库表一致 → 不触发重建（稳态零开销）。"""
    retriever = FakeSchemaRetriever(indexed={"case_victim", "case_suspect"})
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default": retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default": FakeConnector(["case_victim", "case_suspect"]))
    deps._SCHEMA_INDEXED["default"] = True

    await deps.ensure_schema_indexed()
    assert retriever.rebuild_calls == 0


@pytest.mark.asyncio
async def test_db_added_table_triggers_rebuild(monkeypatch):
    """库新增表 → 索引缺失 → 重建（新增表立即可检索）。"""
    retriever = FakeSchemaRetriever(indexed={"case_victim"})
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default": retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default": FakeConnector(["case_victim", "case_suspect"]))
    deps._SCHEMA_INDEXED["default"] = True

    await deps.ensure_schema_indexed()
    assert retriever.rebuild_calls == 1
    assert retriever._indexed == {"case_victim", "case_suspect"}


@pytest.mark.asyncio
async def test_stale_demo_tables_purged_on_rebuild(monkeypatch):
    """索引残留过期/演示表（orders/users 不在库中）→ 检测不一致 → 重建清除。"""
    retriever = FakeSchemaRetriever(indexed={"orders", "users", "case_victim"})
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default": retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default": FakeConnector(["case_victim", "case_suspect"]))
    deps._SCHEMA_INDEXED["default"] = True

    await deps.ensure_schema_indexed()
    assert retriever.rebuild_calls == 1
    # 重建走 clear+index，残留的 orders/users 被清除
    assert "orders" not in retriever._indexed
    assert "users" not in retriever._indexed
    assert retriever._indexed == {"case_victim", "case_suspect"}


@pytest.mark.asyncio
async def test_empty_db_clears_stale_index(monkeypatch):
    """库无表但索引有残留 → 清空索引而非保留脏数据。"""
    retriever = FakeSchemaRetriever(indexed={"orders", "users"})
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default": retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default": FakeConnector([]))

    await deps.ensure_schema_indexed()
    assert retriever.clear_calls == 1
    assert retriever._indexed == set()
    assert deps._SCHEMA_INDEXED.get("default") is True

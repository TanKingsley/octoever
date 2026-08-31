"""
ensure_schema_indexed 一致性加固测试 —— 索引与库表不一致时自动清空重建。

覆盖场景：
- 进程首次查询（_SCHEMA_INDEXED 未置位）→ 重建
- 索引与库一致 → 不重建（无多余开销）
- 库新增/删除表 → 检测到不一致 → 重建
- 库无表但索引有残留 → 清空索引
"""

import asyncio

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
    """每个测试前清空 _SCHEMA_INDEXED + 换新锁，避免跨测试污染。

    锁须每测换新：pytest-asyncio 每测新建事件循环，模块级 asyncio.Lock 首次
    acquire 即绑定旧循环，跨测复用会抛「bound to a different event loop」。
    """
    deps._SCHEMA_INDEXED.clear()
    deps._SCHEMA_INDEX_LOCK = asyncio.Lock()
    yield
    deps._SCHEMA_INDEXED.clear()
    deps._SCHEMA_INDEX_LOCK = asyncio.Lock()


@pytest.mark.asyncio
async def test_first_query_indexes(monkeypatch):
    """进程首次查询（flag 未置位）→ 用当前库表重建索引。"""
    retriever = FakeSchemaRetriever(indexed=set())
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default", datasource_id=None, db_name=None: retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default", datasource_id=None, db_name=None: FakeConnector(["case_victim", "case_suspect"]))

    result = await deps.ensure_schema_indexed()
    assert result is retriever
    assert retriever.rebuild_calls == 1
    assert retriever._indexed == {"case_victim", "case_suspect"}
    assert deps._SCHEMA_INDEXED.get("default\0\0") is not None


@pytest.mark.asyncio
async def test_index_matches_db_no_rebuild(monkeypatch):
    """索引与库表一致 → 不触发重建（稳态零开销）。"""
    retriever = FakeSchemaRetriever(indexed={"case_victim", "case_suspect"})
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default", datasource_id=None, db_name=None: retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default", datasource_id=None, db_name=None: FakeConnector(["case_victim", "case_suspect"]))
    deps._schema_mark("default\0\0", frozenset({"case_victim", "case_suspect"}))

    await deps.ensure_schema_indexed()
    assert retriever.rebuild_calls == 0


@pytest.mark.asyncio
async def test_db_added_table_triggers_rebuild(monkeypatch):
    """库新增表 → 索引缺失 → 重建（新增表立即可检索）。"""
    retriever = FakeSchemaRetriever(indexed={"case_victim"})
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default", datasource_id=None, db_name=None: retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default", datasource_id=None, db_name=None: FakeConnector(["case_victim", "case_suspect"]))
    deps._schema_mark("default\0\0", frozenset({"case_victim"}))

    await deps.ensure_schema_indexed()
    assert retriever.rebuild_calls == 1
    assert retriever._indexed == {"case_victim", "case_suspect"}


@pytest.mark.asyncio
async def test_stale_demo_tables_purged_on_rebuild(monkeypatch):
    """索引残留过期/演示表（orders/users 不在库中）→ 检测不一致 → 重建清除。"""
    retriever = FakeSchemaRetriever(indexed={"orders", "users", "case_victim"})
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default", datasource_id=None, db_name=None: retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default", datasource_id=None, db_name=None: FakeConnector(["case_victim", "case_suspect"]))
    deps._schema_mark("default\0\0", frozenset({"orders", "users", "case_victim"}))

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
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default", datasource_id=None, db_name=None: retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default", datasource_id=None, db_name=None: FakeConnector([]))

    await deps.ensure_schema_indexed()
    assert retriever.clear_calls == 1
    assert retriever._indexed == set()
    assert deps._SCHEMA_INDEXED.get("default\0\0") is not None


# ---- 业务表白名单（table_scope）过滤 ----

class _ScopeStore:
    """桩 store：返回预置的表范围。"""

    def __init__(self, scope=None):
        self._scope = scope

    def get_table_scope(self, tid, ds_id, db_name=None):
        return self._scope


@pytest.mark.asyncio
async def test_index_respects_table_scope(monkeypatch):
    """配置业务表白名单后，ensure_schema_indexed 只索引范围内表（未勾选表不进检索）。"""
    retriever = FakeSchemaRetriever(indexed={"internal_log"})  # 旧索引含被排除表
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default", datasource_id="ds_a", db_name=None: retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default", datasource_id="ds_a", db_name=None: FakeConnector(["case_info", "case_victim", "internal_log"]))
    import octoever.utils.datasource_store as ds_store_mod
    monkeypatch.setattr(ds_store_mod, "get_datasource_store", lambda: _ScopeStore({"case_info", "case_victim"}))
    deps._schema_mark("default\0ds_a\0", frozenset({"internal_log"}))

    await deps.ensure_schema_indexed("default", "ds_a")
    assert retriever.rebuild_calls == 1
    assert retriever._indexed == {"case_info", "case_victim"}  # internal_log 被排除


@pytest.mark.asyncio
async def test_index_all_tables_without_scope(monkeypatch):
    """未配置范围（store 返回 None）→ 全部表索引，行为不变。"""
    retriever = FakeSchemaRetriever(indexed=set())
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default", datasource_id="ds_a", db_name=None: retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default", datasource_id="ds_a", db_name=None: FakeConnector(["case_info", "internal_log"]))
    import octoever.utils.datasource_store as ds_store_mod
    monkeypatch.setattr(ds_store_mod, "get_datasource_store", lambda: _ScopeStore(None))

    await deps.ensure_schema_indexed("default", "ds_a")
    assert retriever.rebuild_calls == 1
    assert retriever._indexed == {"case_info", "internal_log"}


# ---- D6：TTL 短路径 + 上限逐出 + 并发防双重建 ----

@pytest.mark.asyncio
async def test_ttl_fresh_hit_skips_chroma(monkeypatch):
    """TTL 内表集合未变 → 直接短路，不再调用 get_indexed_table_names（省 Chroma 往返）。"""
    calls = {"n": 0}

    class CountingRetriever(FakeSchemaRetriever):
        def get_indexed_table_names(self):
            calls["n"] += 1
            return set(self._indexed)

    retriever = CountingRetriever(indexed={"case_victim", "case_suspect"})
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default", datasource_id=None, db_name=None: retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default", datasource_id=None, db_name=None: FakeConnector(["case_victim", "case_suspect"]))
    deps._schema_mark("default\0\0", frozenset({"case_victim", "case_suspect"}))

    await deps.ensure_schema_indexed()
    assert retriever.rebuild_calls == 0
    assert calls["n"] == 0  # TTL 内未比对 Chroma


@pytest.mark.asyncio
async def test_ttl_expiry_rechecks(monkeypatch):
    """超 TTL → fresh_hit 失效，重新走比对（表集合一致则仅刷标记，不重建）。"""
    import time as _time
    retriever = FakeSchemaRetriever(indexed={"case_victim", "case_suspect"})
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default", datasource_id=None, db_name=None: retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default", datasource_id=None, db_name=None: FakeConnector(["case_victim", "case_suspect"]))

    deps._SCHEMA_INDEXED["default\0\0"] = (_time.monotonic() - deps._SCHEMA_INDEX_TTL_SECONDS - 1,
                                           frozenset({"case_victim", "case_suspect"}))
    await deps.ensure_schema_indexed()
    assert retriever.rebuild_calls == 0  # 集合一致，过期后重验通过，不重建
    # 重验后重新置位 → fresh_hit 恢复生效
    assert deps._schema_fresh_hit("default\0\0", frozenset({"case_victim", "case_suspect"}))


def test_cap_evicts_oldest():
    """超上限逐出最旧键（dict 保持插入序），不会无限增长。"""
    before = len(deps._SCHEMA_INDEXED)
    try:
        for i in range(deps._SCHEMA_INDEX_MAX_KEYS + 10):
            deps._schema_mark(f"key{i}\0\0", frozenset())
        assert len(deps._SCHEMA_INDEXED) == deps._SCHEMA_INDEX_MAX_KEYS
        # 最旧的 key0 被逐出
        assert f"key0\0\0" not in deps._SCHEMA_INDEXED
    finally:
        deps._SCHEMA_INDEXED.clear()


@pytest.mark.asyncio
async def test_concurrent_first_query_no_double_rebuild(monkeypatch):
    """并发首查（同一 ds_key 两个任务同时进）→ 只重建一次（进程内锁串行）。"""
    import asyncio as _asyncio

    retriever = FakeSchemaRetriever(indexed=set())
    _orig_rebuild = FakeSchemaRetriever.rebuild_index  # 先取原始方法，供 slow 版内部委托

    async def slow_rebuild(self, tables):
        await _asyncio.sleep(0)  # 让出控制权，模拟第二个任务进入
        await _orig_rebuild(self, tables)

    # 只拦 rebuild，让第一次进入后立刻让出，制造并发窗口
    monkeypatch.setattr(FakeSchemaRetriever, "rebuild_index", slow_rebuild)
    monkeypatch.setattr(deps, "get_schema_retriever", lambda tid="default", datasource_id=None, db_name=None: retriever)
    monkeypatch.setattr(deps, "get_connector",
                        lambda tid="default", datasource_id=None, db_name=None: FakeConnector(["case_victim", "case_suspect"]))

    async def call():
        await deps.ensure_schema_indexed()

    await _asyncio.gather(call(), call())
    assert retriever.rebuild_calls == 1

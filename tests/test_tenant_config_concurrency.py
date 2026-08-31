"""Tenant.config 跨 store 并发写测试 —— A3：共享租户锁 + FOR UPDATE 行锁。

背景：source_store / data_source_store / datasource_store 三 store 对同一行
`tenants.config` JSON 各自「深拷贝读→改→整包写回」。此前每 store 只有自身实例的
threading 锁：跨 store / 跨进程无互斥 → 并发写不同 key 互相覆盖（lost update）。
修复 = 公共 TenantConfigStoreMixin：`_config_locked` 按租户共享 RLock（跨 store/实例）
+ `_get_config` 加 `with_for_update()`（MySQL 行锁跨进程）+ `_save_config` 深拷贝写回。

SQLite 下 with_for_update 是无 op，跨 store 串行化靠共享 RLock —— 本文件即验证这条
进程内防线（生产 MySQL 下 FOR UPDATE 补齐跨进程）。并发用例用「慢 _get_config」拉宽
窗口：无共享锁时两线程都读到旧 config、后写覆盖先写 → 必丢一个 key；有共享锁时第二
线程阻塞到第一线程提交后读新 config → 两个 key 都保留。
"""

import threading
import time

import pytest

TENANT = "default"


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=TENANT, name=TENANT, database_url=""))
        session.commit()
    finally:
        session.close()


def _raw_tenant_config() -> dict:
    """直读 Tenant.config（不经 store，避免读侧与断言互相影响）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        row = session.query(Tenant).filter(Tenant.tenant_id == TENANT).first()
        return dict(row.config) if row and isinstance(row.config, dict) else {}
    finally:
        session.close()


class TestSharedLockWiring:
    def test_shared_per_tenant_lock_across_store_types(self):
        """三 store 同一租户拿到同一把锁（跨 store 串行化的前提）。"""
        from octoever.crawl.data_source_store import DataSourceStore
        from octoever.crawl.source_store import CrawlSourceStore
        from octoever.utils.datasource_store import DatasourceStore
        from octoever.utils.tenant_config_store import _get_tenant_lock
        l0 = CrawlSourceStore().tenant_write_lock(TENANT)
        assert DataSourceStore().tenant_write_lock(TENANT) is l0
        assert DatasourceStore().tenant_write_lock(TENANT) is l0
        assert _get_tenant_lock(TENANT) is l0
        assert CrawlSourceStore().tenant_write_lock("other") is not l0  # 按租户隔离

    def test_get_config_uses_for_update(self):
        """_get_config 走 FOR UPDATE（MySQL 跨进程行锁；SQLite 下无 op）。"""
        from octoever.crawl.source_store import CrawlSourceStore
        store = CrawlSourceStore()

        class FakeQuery:
            for_update = False

            def filter(self, *a, **k):
                return self

            def with_for_update(self):
                type(self).for_update = True
                return self

            def first(self):
                return None

        class FakeSession:
            def query(self, *a, **k):
                return FakeQuery()

        assert store._get_config(FakeSession(), TENANT) == {}
        assert FakeQuery.for_update

    def test_save_config_deepcopies(self):
        """_save_config 深拷贝写回：改原 cfg 不影响已落库值（防 SQLAlchemy 静默不落库）。"""
        from octoever.crawl.source_store import CrawlSourceStore
        store = CrawlSourceStore()

        class FakeRow:
            def __init__(self):
                self.config = None
                self.updated_at = None

        class FakeSession:
            committed = False

            def commit(self):
                type(self).committed = True

        row = FakeRow()
        session = FakeSession()
        cfg = {"crawl_sources": [{"id": "cs_x", "name": "n"}], "nested": {"a": [1]}}
        store._save_config(session, row, cfg)
        assert session.committed
        cfg["nested"]["a"].append(2)                     # 改原 cfg（浅拷贝会连坐）
        cfg["crawl_sources"][0]["name"] = "changed"
        assert row.config["nested"]["a"] == [1]
        assert row.config["crawl_sources"][0]["name"] == "n"


class TestCrossStoreConcurrency:
    def test_cross_store_concurrent_writes_no_lost_update(self, monkeypatch):
        """两个不同 store 类型并发写同一租户 → 各自 key 都保留（共享锁串行化读改写）。"""
        from octoever.crawl.data_source_store import get_data_source_store
        from octoever.crawl.source_store import CrawlSourceStore, get_crawl_source_store

        src_store = get_crawl_source_store()
        ds_store = get_data_source_store()
        assert src_store is not ds_store  # 不同 store 实例（模拟跨 store 并发）

        entered = threading.Event()
        orig = CrawlSourceStore._get_config

        def slow_get(self, session, tenant_id):
            cfg = orig(self, session, tenant_id)
            entered.set()        # 已读到共享 config（此刻另一线程会读到同一份旧值）
            time.sleep(0.1)      # 持锁慢写，拉宽「读改写」窗口
            return cfg

        monkeypatch.setattr(CrawlSourceStore, "_get_config", slow_get)

        src_item = {"name": "并发源A", "type": "list_page",
                    "seeds": ["https://example.com/a"], "allowed_domains": ["example.com"]}
        ds_item = {"name": "并发台账B", "domain": "example.com"}
        results = {}

        def t1():
            results["src"] = src_store.create(TENANT, src_item, "creator")

        def t2():
            results["ds"] = ds_store.create(TENANT, ds_item, "creator")

        th1 = threading.Thread(target=t1)
        th1.start()
        assert entered.wait(2), "线程1未进入读改写临界区"
        th2 = threading.Thread(target=t2)
        th2.start()
        th2.join()
        th1.join()

        assert results["src"] and results["ds"]
        cfg = _raw_tenant_config()
        assert [s.get("name") for s in cfg["crawl_sources"]] == ["并发源A"]
        assert [d.get("name") for d in cfg["data_sources"]] == ["并发台账B"]

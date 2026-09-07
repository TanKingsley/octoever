"""爬虫存储生命周期（B5-A）——任务台账 TTL（A①）+ chroma 孤儿集合日扫（A②）。

meta 库由 conftest 自动重定向到临时 SQLite 并在每个测试前清空，此处与 test_crawl_scheduler
同风格补回 default 租户行。

A① runs_store.cleanup_expired_tasks 口径（保守，破坏性默认关 ttl<=0 全跳过）：
- crawl_runs：非 running + finished_at 超期才删；continuous=1 常驻父行其源仍 approved+enabled
  （在用持续任务）→ 保留；父行删除级联删其轮次账本；
- crawl_run_rounds：超期收尾轮次独立裁剪（running 轮 finished_at=None 不动）；
- crawl_seen：只清「源已不在 approved+enabled」的残留基线（含删源路径漏清的 ghost）；在用增量
  源基线**绝不**按时间裁剪（first_seen_at 只在插入时写、重抓不刷新，裁剪会让全站当新 URL 重抓）。

A② retention.sweep_orphan_chroma_collections：只删集合名带缓存后缀 + 内嵌 `ds_<12hex>` 段且该
ds 已不在存活集的缓存集合（误删仅重建）；business_docs/fewshot 用户数据不匹配后缀永不删。
"""

from __future__ import annotations

import datetime as _dt

import pytest

from octoever.crawl.runs_store import cleanup_expired_tasks
from octoever.crawl.source_store import get_crawl_source_store

STORE = "default"


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每个测试先清空 meta 库（autouse），此处补回 default 租户行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=STORE, name=STORE, database_url=""))
        session.commit()
    finally:
        session.close()


# ── 数据构造 helpers（直接 ORM insert 以控制历史时间戳）──

def _ago(days: int) -> _dt.datetime:
    return _dt.datetime.now() - _dt.timedelta(days=days)  # noqa: DTZ005  # 与实现同用本地时


def _add_run(*, source_id: str, status: str = "success", finished_ago: int | None = 60,
             continuous: int = 0) -> int:
    """插一条 crawl_runs 行。finished_ago=None = running（finished_at 空）。返回 run_id。"""
    from octoever.models.base import get_meta_session
    from octoever.models.crawl import CrawlRun
    session = get_meta_session()
    try:
        r = CrawlRun(
            tenant_id=STORE, source_id=source_id, source_name="测试源",
            status=status, trigger="schedule",
            started_at=_ago((finished_ago or 60) + 1),
            finished_at=None if finished_ago is None else _ago(finished_ago),
            fetched=5, produced=3, continuous=continuous,
        )
        session.add(r)
        session.commit()
        session.refresh(r)
        return r.id
    finally:
        session.close()


def _add_round(*, run_id: int, source_id: str, finished_ago: int | None = 60) -> int:
    from octoever.models.base import get_meta_session
    from octoever.models.crawl import CrawlRound
    session = get_meta_session()
    try:
        r = CrawlRound(
            tenant_id=STORE, run_id=run_id, source_id=source_id, source_name="测试源",
            round_no=1, trigger="schedule", status="success",
            started_at=_ago((finished_ago or 60) + 1),
            finished_at=None if finished_ago is None else _ago(finished_ago),
            fetched=5, produced=3,
        )
        session.add(r)
        session.commit()
        return r.id
    finally:
        session.close()


def _add_seen(source_id: str, url: str, seen_ago: int) -> int:
    from octoever.models.base import get_meta_session
    from octoever.models.crawl import CrawlSeen
    session = get_meta_session()
    try:
        r = CrawlSeen(tenant_id=STORE, source_id=source_id, url=url, first_seen_at=_ago(seen_ago))
        session.add(r)
        session.commit()
        return r.id
    finally:
        session.close()


def _count_rows(model, **filters) -> int:
    from octoever.models.base import get_meta_session
    session = get_meta_session()
    try:
        q = session.query(model)
        for k, v in filters.items():
            q = q.filter(getattr(model, k) == v)
        return int(q.count() or 0)
    finally:
        session.close()


def _mk_source_item(name: str, enabled: bool = True) -> dict:
    return {
        "name": name, "type": "list_page",
        "seeds": ["https://example.gov.cn/list"],
        "allowed_domains": ["example.gov.cn"],
        "parse": {"selector": "li.item a", "content_selector": "", "pagination": ""},
        "fields": ["title", "url"],
        "schedule": {"type": "manual"},
        "enabled": enabled,
    }


def _active_source(name: str) -> str:
    """approved + enabled 源 → 返回 source_id（在用持续任务 / 在用增量源判定）。"""
    store = get_crawl_source_store()
    src = store.create(STORE, _mk_source_item(name), "tester")
    store.submit(STORE, src["id"])
    store.finish_check(STORE, src["id"], {"ok": True, "items": []})
    store.approve(STORE, src["id"], "super")
    return src["id"]


def _inactive_source(name: str) -> str:
    """draft（未批准）源 → source_id（停用/非启用：TTL 可清其残留）。"""
    store = get_crawl_source_store()
    src = store.create(STORE, _mk_source_item(name, enabled=False), "tester")
    return src["id"]


def _rows_remain(model, **filters) -> int:
    return _count_rows(model, **filters)


# ───────────────────────── A① 任务台账 TTL ─────────────────────────

class TestCleanupExpiredTasks:
    def test_ttl_disabled_is_noop(self):
        """ttl<=0（默认 0=不删）→ 原样返回 (0,0,0)，存量一条不动。"""
        r1 = _add_run(source_id="src_x", finished_ago=60)
        _add_seen("src_x", "https://a/x1", seen_ago=60)
        assert cleanup_expired_tasks(STORE, 0) == (0, 0, 0)
        assert cleanup_expired_tasks(STORE, -1) == (0, 0, 0)
        from octoever.models.crawl import CrawlRun, CrawlSeen
        assert _count_rows(CrawlRun, id=r1) == 1
        assert _count_rows(CrawlSeen) == 1

    def test_deletes_expired_finished_keeps_running_and_active_continuous(self):
        """超期收尾非持续行删；running 不动；在用持续父行保留（源仍在 approved+enabled）。"""
        active_src = _active_source("在用持续源")
        draft_src = _inactive_source("停用源")
        # 非持续收尾 60d → 删
        r_plain = _add_run(source_id=active_src, finished_ago=60)
        # running 行 → 留
        r_running = _add_run(source_id=active_src, status="running", finished_ago=None)
        # 在用持续父行（源 approved+enabled）超期 → 留（finished_at 每轮刷新，此处人为拨旧防回归）
        r_cont_active = _add_run(source_id=active_src, finished_ago=60, continuous=1)
        # 停用源的持续父行超期 → 删（+ 级联删其轮次账本）
        r_cont_orphan = _add_run(source_id=draft_src, finished_ago=60, continuous=1)
        # 账本：孤儿父行轮次 → 级联删；在用持续父行下旧轮 → 独立裁剪；running 轮 → 留
        round_orphan = _add_round(run_id=r_cont_orphan, source_id=draft_src, finished_ago=60)
        round_active = _add_round(run_id=r_cont_active, source_id=active_src, finished_ago=60)
        round_running = _add_round(run_id=r_cont_active, source_id=active_src, finished_ago=None)

        assert cleanup_expired_tasks(STORE, 30) == (2, 1, 0)

        from octoever.models.crawl import CrawlRound, CrawlRun
        assert _count_rows(CrawlRun, id=r_plain) == 0
        assert _count_rows(CrawlRun, id=r_running) == 1
        assert _count_rows(CrawlRun, id=r_cont_active) == 1  # 在用持续父行保活
        assert _count_rows(CrawlRun, id=r_cont_orphan) == 0
        assert _count_rows(CrawlRound, id=round_orphan) == 0   # 级联
        assert _count_rows(CrawlRound, id=round_active) == 0   # 独立裁剪
        assert _count_rows(CrawlRound, id=round_running) == 1  # running 轮不动

    def test_seen_prunes_only_inactive_source_baseline(self):
        """crawl_seen：在用增量源基线绝不按时间裁剪；停用源/ghost 残留才清。"""
        active_src = _active_source("在用增量源")
        draft_src = _inactive_source("停用源")
        _add_seen(active_src, "https://a/old", seen_ago=60)   # 在用源旧基线 → 留
        _add_seen(active_src, "https://a/new", seen_ago=5)    # 在用源新基线 → 留
        _add_seen(draft_src, "https://d/old", seen_ago=60)    # 停用源旧基线 → 清
        _add_seen("ghost_src", "https://g/old", seen_ago=60)  # 删源路径漏清的 ghost → 清
        _add_seen("ghost_src", "https://g/new", seen_ago=5)   # ghost 新基线（<cutoff 才清）→ 留

        assert cleanup_expired_tasks(STORE, 30) == (0, 0, 2)

        from octoever.models.crawl import CrawlSeen
        assert _rows_remain(CrawlSeen, source_id=active_src) == 2
        assert _rows_remain(CrawlSeen, source_id=draft_src) == 0
        assert _rows_remain(CrawlSeen, source_id="ghost_src") == 1


# ───────────────────────── A② chroma 孤儿集合日扫 ─────────────────────────

class _CollectionObj:
    """1.5+ chroma list_collections 返回的 Collection 形态（含 .name）。"""

    def __init__(self, name: str):
        self.name = name


class _FakeChromaClient:
    """假 chroma client：list 可返回 str 或 Collection 对象（版本容错），记录被删集合。"""

    def __init__(self, names: list, *, as_str: bool = False):
        self._names = list(names)
        self._as_str = as_str
        self.deleted: list[str] = []

    def list_collections(self):
        return list(self._names) if self._as_str else [_CollectionObj(n) for n in self._names]

    def delete_collection(self, name):
        self.deleted.append(name)


class _NoListChromaClient:
    """真正没有 list_collections 属性的桩 client（模拟 _StubClient）。"""

    def __init__(self):
        self.deleted: list[str] = []

    def delete_collection(self, name):
        self.deleted.append(name)


class TestSweepOrphanChroma:
    def _run(self, monkeypatch, client, live=None):
        import octoever.retention as retention_mod
        monkeypatch.setattr(retention_mod, "_live_datasource_ids", lambda: set(live or []))
        monkeypatch.setattr("octoever.chroma.get_chroma_client", lambda: client)
        return retention_mod.sweep_orphan_chroma_collections(), client

    def test_drops_only_orphaned_ds_cache_collections(self, monkeypatch):
        """命中 ds_<12hex> + 缓存后缀 + ds 不在存活集 → 删；存活/无 ds 段/业务集不动。"""
        live = {"ds_aaaaaaaaaaaa"}  # 存活 ds
        names = [
            # 真实命名 {tenant}_{ds_id 或 default}{scope}_{suffix}；ds_id 带 ds_ 前缀
            "t_ds_aaaaaaaaaaaa_db1_table_schemas",   # ds 存活 → 留
            "t_ds_bbbbbbbbbbbb_db1_sql_cache",       # ds 孤儿 → 删
            "t_ds_cccccccccccc_default_table_schemas",  # ds 孤儿 → 删
            "t_default_default_table_schemas",       # 无 ds 段（空间默认库占位）→ 不动
            "t_business_docs",                       # 用户数据 → 永不删
            "t_fewshot_examples",                    # 用户数据 → 永不删
            "t_ds_dddddddddddd_custom_index",        # 后缀不匹配 → 不动
        ]
        (dropped, dropped_names), client = self._run(monkeypatch, _FakeChromaClient(names), live)
        assert dropped == 2
        assert sorted(dropped_names) == sorted(
            ["t_ds_bbbbbbbbbbbb_db1_sql_cache", "t_ds_cccccccccccc_default_table_schemas"])
        assert sorted(client.deleted) == sorted(dropped_names)

    def test_str_collection_form_also_matched(self, monkeypatch):
        """0.6.x 版 list_collections 返回纯 str 名 → 同样命中删除（版本容错）。"""
        names = ["t_ds_eeeeeeeeeeee_db1_sql_cache", "t_ds_ffffffffffff_db1_sql_cache"]
        (dropped, dropped_names), _client = self._run(
            monkeypatch, _FakeChromaClient(names, as_str=True), {"ds_eeeeeeeeeeee"})
        assert dropped == 1
        assert dropped_names == ["t_ds_ffffffffffff_db1_sql_cache"]

    def test_no_list_collections_skips(self, monkeypatch):
        """客户端缺 list_collections（_StubClient / 桩）→ 跳过，不崩、不删。"""
        (dropped, dropped_names), _client = self._run(monkeypatch, _NoListChromaClient(), set())
        assert (dropped, dropped_names) == (0, [])

    def test_client_none_skips(self, monkeypatch):
        (dropped, dropped_names), _client = self._run(monkeypatch, None, set())
        assert (dropped, dropped_names) == (0, [])

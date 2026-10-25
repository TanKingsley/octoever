"""智能提取存储生命周期（B5-A④）——任务/结果台账 TTL + extract_result_* 自动表保留。

- cleanup_expired_tasks：删超期收尾 extraction_tasks（级联 extraction_results / 审核记录）；
  保留 running、常驻定时父行（exec_settings.schedule_type != "once"，删了会断调度源）。
- cleanup_expired_auto_tables：对租户落库引擎扫 `extract_result_{YYYYMMDD}` 自动表，日期早于
  保留窗口的 DROP；固定 target_table / 用户自建表不匹配正则不删。
- run_daily：extraction scheduler 每日入口（settings 门控两块的编排）。

meta 库由 conftest 重定向临时 SQLite 并每测试清空；extraction/review store 模块级单例缓存
conftest 清不掉 → 每测试 autouse 清 _stores，保证 store 从 DB 全新加载。业务库引擎走
monkeypatch get_connector（与 test_extraction_persist_drift 同法，文件库非 :memory:）。
"""

from __future__ import annotations

import datetime as _dt
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine

from octoever.extraction.retention import (
    cleanup_expired_auto_tables,
    cleanup_expired_tasks,
    run_daily,
)


def _ago(days: int) -> _dt.datetime:
    return _dt.datetime.now() - _dt.timedelta(days=days)  # noqa: DTZ005  # 与实现同用本地时


@pytest.fixture(autouse=True)
def _reset_store_caches():
    """extraction/review store 模块级单例跨测试残留 → 每测试清空（conftest 只清 DB 表）。"""
    import octoever.extraction.store as _es
    import octoever.review.store as _rs
    _es._stores.clear()
    _rs._stores.clear()
    yield
    _es._stores.clear()
    _rs._stores.clear()


@pytest.fixture(autouse=True)
def _seed_tenants():
    """补回各测试用到的租户行（含 meta 清空后）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        for tid in ("default", "t_ret_a", "t_ret_b"):
            session.add(Tenant(tenant_id=tid, name=tid, database_url=""))
        session.commit()
    finally:
        session.close()


def _patch_connector(monkeypatch, engine):
    """把租户落库引擎重定向到指定文件 sqlite（retention 运行期取用，patch 模块属性即生效）。"""
    import octoever.db.tenant_connector as tc
    monkeypatch.setattr(
        tc, "get_connector",
        lambda tenant_id, datasource_id=None: SimpleNamespace(engine=engine),
    )


def _patch_datasources_empty(monkeypatch):
    """datasource_store.list 置空（本批用例只扫默认库引擎；多 ds 去重分支另有实测）。"""
    import octoever.utils.datasource_store as ds_mod
    monkeypatch.setattr(
        ds_mod, "get_datasource_store",
        lambda: SimpleNamespace(list=lambda tenant_id: []),
    )


# ── ORM 直插 helpers（控制历史时间戳 / 手动 id）──

def _add_task(tenant: str, tid: str, *, status: str = "success",
              finished_ago: int | None = 60, exec_settings: dict | None = None) -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.extraction import ExtractionTask as ET
    session = get_meta_session()
    try:
        session.add(ET(
            id=tid, tenant_id=tenant, name="抽取任务",
            exec_settings=exec_settings or {},
            status=status,
            started_at=_ago((finished_ago or 60) + 1),
            finished_at=None if finished_ago is None else _ago(finished_ago),
        ))
        session.commit()
    finally:
        session.close()


def _add_result(tenant: str, rid: str, task_id: str) -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.extraction import ExtractionResult as ER
    session = get_meta_session()
    try:
        session.add(ER(id=rid, tenant_id=tenant, task_id=task_id, task_type="extraction"))
        session.commit()
    finally:
        session.close()


def _add_review(tenant: str, rid: str, task_id: str) -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.review import ReviewRecord as RRec
    session = get_meta_session()
    try:
        session.add(RRec(id=rid, tenant_id=tenant, task_id=task_id, result_id=""))
        session.commit()
    finally:
        session.close()


def _count(model, tenant: str | None = None, **filters) -> int:
    from octoever.models.base import get_meta_session
    session = get_meta_session()
    try:
        q = session.query(model)
        if tenant is not None:
            q = q.filter(model.tenant_id == tenant)
        for k, v in filters.items():
            q = q.filter(getattr(model, k) == v)
        return int(q.count() or 0)
    finally:
        session.close()


# ───────────────────────── 任务台账 TTL ─────────────────────────

class TestCleanupExpiredTasks:
    def test_ttl_disabled_is_noop(self):
        """ttl<=0（默认 0=不删）→ 原样返回 {tasks:0,results:0}，存量不动。"""
        _add_task("t_ret_a", "t-old", finished_ago=60)
        _add_result("t_ret_a", "r-old", "t-old")
        assert cleanup_expired_tasks("t_ret_a", 0) == {"tasks": 0, "results": 0}
        assert cleanup_expired_tasks("t_ret_a", -1) == {"tasks": 0, "results": 0}
        from octoever.models.extraction import ExtractionResult as ER
        from octoever.models.extraction import ExtractionTask as ET
        assert _count(ET, id="t-old") == 1
        assert _count(ER, id="r-old") == 1

    def test_removes_expired_once_cascades_results_and_review(self):
        """超期收尾 once 任务 → 删任务 + 级联结果/审核；running、常驻定时父行、新任务保留。"""
        T = "t_ret_a"
        _add_task(T, "once-old", finished_ago=60)              # 超期 once → 删
        _add_result(T, "r1", "once-old")
        _add_result(T, "r2", "once-old")
        _add_review(T, "rv1", "once-old")                      # 级联审核
        # 常驻定时父行（各 schedule_type）超期 → 保留（删了会断调度源）
        for sched in ("hourly", "daily", "weekly", "cron"):
            _add_task(T, f"parent-{sched}", finished_ago=60,
                      exec_settings={"schedule_type": sched})
        _add_task(T, "running", status="running", finished_ago=None)  # running → 保留
        _add_task(T, "fresh", finished_ago=5)                         # 新任务 → 保留

        from octoever.extraction.store import get_extraction_store
        store = get_extraction_store(T)
        store.list_tasks(limit=9999)               # 触发懒加载，填 _tasks
        assert "once-old" in store._tasks          # 内存缓存含待删任务
        assert cleanup_expired_tasks(T, 30) == {"tasks": 1, "results": 2}

        from octoever.models.extraction import ExtractionResult as ER
        from octoever.models.extraction import ExtractionTask as ET
        from octoever.models.review import ReviewRecord as RRec
        assert _count(ET, id="once-old") == 0
        assert _count(ER, tenant=T, task_id="once-old") == 0
        assert _count(RRec, tenant=T, task_id="once-old") == 0
        assert "once-old" not in store._tasks       # 内存缓存已同步 pop
        for sched in ("hourly", "daily", "weekly", "cron"):
            assert _count(ET, id=f"parent-{sched}") == 1
        assert _count(ET, id="running") == 1
        assert _count(ET, id="fresh") == 1


# ───────────────────────── 自动结果表保留 ─────────────────────────

class TestCleanupAutoTables:
    def _patch_db(self, monkeypatch, engine):
        _patch_connector(monkeypatch, engine)
        _patch_datasources_empty(monkeypatch)

    def test_drops_only_expired_auto_tables(self, tmp_path, monkeypatch):
        """只删 `extract_result_{8位日期}` 且日期早于保留窗口；未来/非匹配名/用户表不动。"""
        db_file = tmp_path / "auto.db"
        engine = create_engine(f"sqlite:///{db_file}")
        with engine.begin() as c:
            c.execute(sa.text("CREATE TABLE extract_result_20200101 (id INTEGER PRIMARY KEY)"))
            c.execute(sa.text("CREATE TABLE extract_result_20200102_ab12cd (id INTEGER PRIMARY KEY)"))
            c.execute(sa.text("CREATE TABLE extract_result_20991231 (id INTEGER PRIMARY KEY)"))
            c.execute(sa.text("CREATE TABLE extract_result_20991231_ab12cd (id INTEGER PRIMARY KEY)"))
            c.execute(sa.text("CREATE TABLE extract_result_manual (id INTEGER PRIMARY KEY)"))
            c.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        self._patch_db(monkeypatch, engine)

        # 🔴 带本任务标记的形态（`_YYYYMMDD_<token>`）也必须回收：漏了就是**一天一天堆下去**。
        assert cleanup_expired_auto_tables("t_ret_a", 30) == 2
        tables = set(sa.inspect(engine).get_table_names())
        assert "extract_result_20200101" not in tables      # 早于窗口 → DROP
        assert "extract_result_20200102_ab12cd" not in tables  # 带标记的老表 → 也 DROP
        assert "extract_result_20991231" in tables          # 未来日期 → 保留
        assert "extract_result_20991231_ab12cd" in tables   # 带标记的未来 → 保留
        assert "extract_result_manual" in tables            # 非 8 位日期 → 保留
        assert "users" in tables                            # 用户表 → 绝不误删

    def test_ttl_disabled_keeps_tables(self, tmp_path, monkeypatch):
        db_file = tmp_path / "keep.db"
        engine = create_engine(f"sqlite:///{db_file}")
        with engine.begin() as c:
            c.execute(sa.text("CREATE TABLE extract_result_20200101 (id INTEGER PRIMARY KEY)"))
        self._patch_db(monkeypatch, engine)
        assert cleanup_expired_auto_tables("t_ret_a", 0) == 0
        assert "extract_result_20200101" in set(sa.inspect(engine).get_table_names())

    def test_scans_each_reachable_engine_by_url_dedup(self, tmp_path, monkeypatch):
        """默认库 + 各平台数据源引擎全枚举（url 去重防同库重复扫）。"""
        import octoever.db.tenant_connector as tc
        import octoever.utils.datasource_store as ds_mod
        db_a = tmp_path / "auto_a.db"
        db_b = tmp_path / "auto_b.db"
        eng_a = create_engine(f"sqlite:///{db_a}")
        eng_b = create_engine(f"sqlite:///{db_b}")
        for eng, old_tbl in ((eng_a, "extract_result_20200101"), (eng_b, "extract_result_20200101")):
            with eng.begin() as c:
                c.execute(sa.text(f"CREATE TABLE {old_tbl} (id INTEGER PRIMARY KEY)"))
        # 两 ds 指向同一引擎 → url 去重只扫一次；另一引擎指向 eng_b
        ds_store = SimpleNamespace(list=lambda tenant_id: [
            {"id": "ds_aaaaaaaaaaaa", "name": "A"},
            {"id": "ds_bbbbbbbbbbbb", "name": "B"},
        ])
        monkeypatch.setattr(ds_mod, "get_datasource_store", lambda: ds_store)

        def _get(tenant_id, datasource_id=None):
            if datasource_id == "ds_aaaaaaaaaaaa":
                return SimpleNamespace(engine=eng_a)
            return SimpleNamespace(engine=eng_b)

        monkeypatch.setattr(tc, "get_connector", _get)
        assert cleanup_expired_auto_tables("t_ret_b", 30) == 2


# ───────────────────────── run_daily 编排 ─────────────────────────

class TestRunDaily:
    def test_orchestrates_both_blocks(self, tmp_path, monkeypatch):
        """settings 门控两块：过期任务台账删 + 过期自动表 drop。"""
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "extraction_tasks_ttl_days", 30)
        monkeypatch.setattr(_config.settings, "extraction_auto_table_ttl_days", 30)
        T = "t_ret_a"
        _add_task(T, "once-old", finished_ago=60)
        _add_result(T, "r1", "once-old")
        _add_task(T, "parent", finished_ago=60, exec_settings={"schedule_type": "daily"})
        engine = create_engine(f"sqlite:///{tmp_path / 'daily.db'}")
        with engine.begin() as c:
            c.execute(sa.text("CREATE TABLE extract_result_20200101 (id INTEGER PRIMARY KEY)"))
        _patch_connector(monkeypatch, engine)
        _patch_datasources_empty(monkeypatch)

        out = run_daily(T)
        assert out["tasks"].get("tasks") == 1
        assert out["auto_tables"] == 1


# ---------------------------------------------------------------- 变异

MUTATIONS = [
    ("MA3 自动表匹配器不认本任务标记（带标记的表一天一天堆下去、永不回收）",
     "src/octoever/extraction/retention.py",
     'r"^extract_result_(\\d{8})(?:_[a-z0-9]{1,12})?$"',
     'r"^extract_result_(\\d{8})$"',
     "tests/test_extraction_retention.py::TestCleanupAutoTables::test_drops_only_expired_auto_tables"),
]

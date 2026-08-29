"""爬虫任务表 crawl_runs 测试 —— runs_store + 立即抓取落库（persist）+ /crawl/tasks 路由。

- 存储：meta 库（conftest 临时 SQLite）crawl_runs 表；
- 落库：monkeypatch get_connector 到临时 SQLite 落库表 + _ensure_crawl_landing_queryable 空操作；
- 路由：TestClient + JWT；run 端点后台任务由 TestClient 事件循环驱动，轮询 DB 等完成。
"""

import asyncio
import time
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine

from octoever.crawl.persist import persist_crawl_results
from octoever.crawl.runs_store import finish_run, get_run, list_runs, start_run
from octoever.crawl.source_store import get_crawl_source_store


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每个测试先清空 meta 库，此处补回 default 租户行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()


def _patch_connector(monkeypatch, engine):
    monkeypatch.setattr(
        "octoever.db.tenant_connector.get_connector",
        lambda tid, datasource_id=None: SimpleNamespace(engine=engine),
    )


def _patch_landing(monkeypatch):
    from octoever.extraction import engine_persist

    async def _noop(*a, **k):
        pass

    monkeypatch.setattr(engine_persist, "_ensure_crawl_landing_queryable", _noop)


def _approved_source(**overrides):
    """建草稿源 → 提交 → 自动检查通过 → 批准（approved + enabled）。"""
    store = get_crawl_source_store()
    item = {
        "name": "测试源", "type": "list_page",
        "seeds": ["https://example.gov.cn/list"],
        "allowed_domains": ["example.gov.cn"],
        "schedule": {"type": "manual"},
        "output": {"target_table": "crawl_landing", "datasource_id": "", "conflict_strategy": "skip"},
    }
    item.update(overrides)
    src = store.create("default", item, "tester")
    store.submit("default", src["id"])
    store.finish_check("default", src["id"], {"ok": True, "items": [], "reject_reason": ""})
    store.approve("default", src["id"], "super")
    return store.get("default", src["id"])


_FAKE_ITEMS = [
    {"ref": "crawl:https://example.gov.cn/a", "content": "内容甲", "_crawled_at": "2026-08-29 10:00:00",
     "_url": "https://example.gov.cn/a", "_title": "标题甲"},
    {"ref": "crawl:https://example.gov.cn/b", "content": "内容乙", "_crawled_at": "2026-08-29 10:00:00",
     "_url": "https://example.gov.cn/b", "_title": "标题乙"},
]


# ───────────────────────── 存储：start / finish / list / get ─────────────────────────

class TestRunsStore:
    def test_start_finish_lifecycle(self):
        rid = start_run("default", "cs_x", "源X", "manual")
        assert get_run("default", rid)["status"] == "running"
        assert get_run("default", rid)["trigger"] == "manual"
        finish_run(rid, status="success", fetched=5, produced=3,
                   target_table="t1", datasource_id="ds_d")
        r = get_run("default", rid)
        assert r["status"] == "success" and r["fetched"] == 5 and r["produced"] == 3
        assert r["target_table"] == "t1" and r["datasource_id"] == "ds_d" and r["finished_at"]

    def test_list_order_and_source_filter(self):
        r1 = start_run("default", "cs_a", "源A", "manual")
        r2 = start_run("default", "cs_b", "源B", "schedule")
        finish_run(r1, status="success", fetched=1, produced=1)
        all_r = list_runs("default")
        assert [x["id"] for x in all_r] == [r2, r1]  # started_at 倒序（同秒按 id 倒序）
        assert [x["id"] for x in list_runs("default", source_id="cs_a")] == [r1]
        assert get_run("default", 999999) is None
        assert get_run("other", r1) is None

    def test_finish_unknown_id_noop(self):
        finish_run(999999, status="success", fetched=0, produced=0)  # 不抛


# ───────────────────────── 落库：persist_crawl_results 三策略 + 快照 ─────────────────────────

class TestPersist:
    def _landing(self, tmp_path):
        return create_engine(f"sqlite:///{tmp_path}/landing.db")

    def _run(self, tmp_path, monkeypatch, source, items):
        engine = self._landing(tmp_path)
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)
        result = asyncio.run(persist_crawl_results("default", source, items, task_id="42"))
        return result, engine

    def test_skip_strategy_idempotent(self, tmp_path, monkeypatch):
        src = _approved_source(output={"target_table": "crawl_landing", "conflict_strategy": "skip"})
        result, engine = self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        assert result["rows"] == 2 and result["saved"] == 2
        assert result["target_table"] == "crawl_landing"
        assert result["snapshot_id"] is not None  # 版本快照写下
        # 再跑一次：source_ref 已存在 → 全部跳过，不重复
        result2, _ = self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        assert result2["saved"] == 0
        n = engine.connect().execute(sa.text("SELECT count(*) FROM crawl_landing")).scalar()
        assert n == 2

    def test_overwrite_updates_existing(self, tmp_path, monkeypatch):
        src = _approved_source(output={"target_table": "crawl_landing", "conflict_strategy": "overwrite"})
        self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        changed = [{**_FAKE_ITEMS[0], "content": "内容甲-改"}, _FAKE_ITEMS[1]]
        result, engine = self._run(tmp_path, monkeypatch, src, changed)
        assert result["saved"] == 2  # 更新已有 + 新增
        rows = dict(engine.connect().execute(
            sa.text("SELECT source_ref, content FROM crawl_landing")).fetchall())
        assert rows["crawl:https://example.gov.cn/a"] == "内容甲-改"

    def test_append_duplicates(self, tmp_path, monkeypatch):
        src = _approved_source(output={"target_table": "crawl_landing", "conflict_strategy": "append"})
        self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        n = _landing_rows(tmp_path)
        assert n == 4

    def test_no_items_no_write(self, tmp_path, monkeypatch):
        src = _approved_source(output={"target_table": "crawl_landing"})
        result, _ = self._run(tmp_path, monkeypatch, src, [])
        assert result["saved"] == 0 and result["rows"] == 0

    def test_target_table_defaults_to_source_id(self, tmp_path, monkeypatch):
        src = _approved_source(output={"target_table": ""})
        result, engine = self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        assert result["target_table"] == src["id"]
        tables = engine.connect().execute(
            sa.text("SELECT name FROM sqlite_master WHERE type='table'")).scalars().all()
        assert src["id"] in tables


def _landing_rows(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/landing.db")
    return engine.connect().execute(sa.text("SELECT count(*) FROM crawl_landing")).scalar()


# ───────────────────────── 路由：/crawl/tasks + run 端点 ─────────────────────────

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-crawlruns"


class TestRoutes:
    def _users(self):
        from octoever.auth.user_store import UserStore
        UserStore().create("runs_ed", "RunsEd@12345", "default", role="editor")
        UserStore().create("runs_vw", "RunsVw@12345", "default", role="viewer")

    def _token(self, user):
        from octoever.auth.jwt_handler import create_token
        return create_token(user, "default", "editor" if user.startswith("runs_ed") else "viewer")

    def _client(self):
        from octoever.main import app
        from fastapi.testclient import TestClient
        return TestClient(app)

    def test_tasks_list_and_detail(self, _jwt_secret):
        self._users()
        rid = start_run("default", "cs_a", "源A", "manual")
        finish_run(rid, status="success", fetched=2, produced=2, target_table="t1")
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        lst = c.get("/api/v1/crawl/tasks", headers=h).json()
        assert len(lst) == 1 and lst[0]["id"] == rid and lst[0]["status"] == "success"
        det = c.get(f"/api/v1/crawl/tasks/{rid}", headers=h)
        assert det.status_code == 200 and det.json()["target_table"] == "t1"
        assert c.get("/api/v1/crawl/tasks/999999", headers=h).status_code == 404
        assert c.get("/api/v1/crawl/tasks").status_code == 401

    def test_run_endpoint_persists_task_row(self, _jwt_secret, tmp_path, monkeypatch):
        """立即抓取 → 后台任务写 crawl_runs 行（trigger=manual）+ 落库表 + 版本快照。"""
        self._users()
        engine = create_engine(f"sqlite:///{tmp_path}/run_e2e.db")
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)

        async def _fake_run_crawl(source, **kw):
            # 注意：不能写 `kw.get("stats") or {}` —— 空 dict 为假值会新建一个临时 dict，
            # 对 stats 的写入就落不到 runner 持有的那个 stats 上了（fetched 恒 0 的经典坑）。
            stats = kw.get("stats")
            stats["fetched"] = 2
            return list(_FAKE_ITEMS)

        from octoever.crawl import engine as crawl_engine
        monkeypatch.setattr(crawl_engine, "run_crawl", _fake_run_crawl)

        src = _approved_source(output={"target_table": "crawl_landing", "conflict_strategy": "skip"})
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_ed')}"}
        r = c.post(f"/api/v1/crawl/sources/{src['id']}/run", headers=h)
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "started" and body["run_id"]

        # 后台任务完成 → 轮询 DB 等任务行回写
        run = None
        for _ in range(60):
            run = get_run("default", body["run_id"])
            if run and run["status"] != "running":
                break
            time.sleep(0.05)
        assert run is not None and run["status"] == "success"
        assert run["trigger"] == "manual" and run["fetched"] == 2 and run["produced"] == 2
        assert run["target_table"] == "crawl_landing"
        # 落库表有行 + 版本快照写下（task_id 对齐 run_id 血缘）
        n = engine.connect().execute(sa.text("SELECT count(*) FROM crawl_landing")).scalar()
        assert n == 2
        from octoever.models.base import get_meta_session
        session = get_meta_session()
        try:
            v = session.execute(sa.text(
                "SELECT source_id, task_id, row_count FROM crawl_versions WHERE tenant_id='default'"
            )).first()
        finally:
            session.close()
        assert v is not None and v[0] == src["id"] and v[1] == str(body["run_id"]) and v[2] == 2

    def test_run_requires_approved_enabled(self, _jwt_secret):
        self._users()
        store = get_crawl_source_store()
        src = store.create("default", {"name": "草稿源", "type": "single_page",
                                       "seeds": ["https://example.gov.cn/1"],
                                       "allowed_domains": ["example.gov.cn"]}, "tester")
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_ed')}"}
        assert c.post(f"/api/v1/crawl/sources/{src['id']}/run", headers=h).status_code == 400

    def test_run_409_when_running(self, _jwt_secret):
        self._users()
        src = _approved_source()
        from octoever.crawl import runner
        runner._run_state[src["id"]] = {"running": True}
        try:
            c = self._client()
            h = {"Authorization": f"Bearer {self._token('runs_ed')}"}
            assert c.post(f"/api/v1/crawl/sources/{src['id']}/run",
                          headers=h).status_code == 409
        finally:
            runner._run_state.pop(src["id"], None)

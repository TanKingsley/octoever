"""任务优雅暂停（paused）—— 状态回写 + POST /tasks/{run_id}/pause + 与「终止」的意图判别。

背景（2026-09-10 用户提问「运行的好好的，没有优雅暂停的手段吗」）：
收手机制本就存在（引擎页边界检查 → CrawlCancelled → _persist_partial 把已抓部分落库），
缺的只是**语义与出口** —— 本次加 status=paused 与暂停路由，任务历史可点「继续」。

语义要点（本文件锁住的性质）：
- paused 与 cancelled **共用同一套收手机制**，只差 runner 里一个意图标记；
- paused 是终局态：不触发失败告警、不布防自动重试（告警/重试谓词都只认 status=="error"）；
- 「继续」= 对该源重新发起一次采集（等价「立即抓取」），**不是游标续跑**，故后端无 resume 路由；
- 持续任务（continuous）不支持暂停（父行会被下一 tick 刷回 running）→ 409。

测试分层（重要）：TestClient 未走 `with` 时**每个请求各起一个事件循环**，跨请求存活的
后台任务会被 asyncio.CancelledError 收走。故「等真实收手信号」的引擎假件只能在
**单个 async 测试**里用 `await launch_run(...)` 驱动；路由层则直接造行 + 手挂信号来验证。
"""

import asyncio
import time

import pytest
from sqlalchemy import create_engine, text

from octoever.crawl.runs_store import finish_run, get_run, start_run
from octoever.crawl.source_store import get_crawl_source_store

T = "default"

_FAKE_ITEMS = [
    {"ref": "crawl:https://example.gov.cn/a", "content": "内容甲", "_crawled_at": "2026-09-10 10:00:00",
     "_url": "https://example.gov.cn/a", "_title": "标题甲"},
    {"ref": "crawl:https://example.gov.cn/b", "content": "内容乙", "_crawled_at": "2026-09-10 10:00:00",
     "_url": "https://example.gov.cn/b", "_title": "标题乙"},
]


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每个测试先清空 meta 库，此处补回 default 租户行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id=T, name=T, database_url=""))
    session.commit()
    session.close()


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-crawlpause"


def _patch_connector(monkeypatch, engine):
    from types import SimpleNamespace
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
        "name": "暂停测试源", "type": "list_page",
        "seeds": ["https://example.gov.cn/list"],
        "allowed_domains": ["example.gov.cn"],
        "schedule": {"type": "manual"},
        "output": {"target_table": "crawl_landing", "datasource_id": "", "conflict_strategy": "skip"},
    }
    item.update(overrides)
    src = store.create(T, item, "tester")
    store.submit(T, src["id"])
    store.finish_check(T, src["id"], {"ok": True, "items": [], "reject_reason": ""})
    store.approve(T, src["id"], "super")
    return store.get(T, src["id"])


def _patch_waiting_engine(monkeypatch, stats_fetched=3):
    """让 run_crawl **等真实收手信号**再抛 CrawlCancelled —— 驱动
    request_signal → Event → 引擎页边界抛出 的完整链路，而不是直接注入异常。"""
    from octoever.crawl import engine as crawl_engine
    from octoever.crawl.engine import CrawlCancelled

    async def _fake_run_crawl(source, **kw):
        kw.get("stats")["fetched"] = stats_fetched
        ev = kw.get("cancel_event")
        for _ in range(2000):
            if ev is not None and ev.is_set():
                e = CrawlCancelled()
                e.items = list(_FAKE_ITEMS)   # 收手前已抓部分挂到异常（v0.50）
                raise e
            await asyncio.sleep(0.005)
        raise AssertionError("等待收手信号超时：信号链路未打通")

    monkeypatch.setattr(crawl_engine, "run_crawl", _fake_run_crawl)


def _patch_instant_engine(monkeypatch):
    """立即跑完的假引擎（只验证路由/守卫，不需要真实收手信号）。"""
    from octoever.crawl import engine as crawl_engine

    async def _fake(source, **kw):
        kw.get("stats")["fetched"] = 1
        return []

    monkeypatch.setattr(crawl_engine, "run_crawl", _fake)


async def _await_terminal(run_id, timeout=8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = get_run(T, run_id)
        if run and run["status"] != "running":
            return run
        await asyncio.sleep(0.02)
    return get_run(T, run_id)


class _Routes:
    """TestClient + JWT 脚手架（与 test_crawl_runs.TestRoutes 同款）。"""

    def _users(self):
        from octoever.auth.user_store import UserStore
        UserStore().create("pause_ed", "PauseEd@12345", T, role="editor")
        UserStore().create("pause_vw", "PauseVw@12345", T, role="viewer")

    def _token(self, user):
        from octoever.auth.jwt_handler import create_token
        return create_token(user, T, "editor" if user.startswith("pause_ed") else "viewer")

    def _client(self):
        from octoever.main import app
        from fastapi.testclient import TestClient
        return TestClient(app)

    def _headers(self, user="pause_ed"):
        return {"Authorization": f"Bearer {self._token(user)}"}


# ───────────────────────── 生命周期：暂停写 paused / 终止写 cancelled ─────────────────────────

class TestPauseLifecycle:
    """单 async 测试内用 `await launch_run` 驱动 —— 事件循环跨越整个测试存活。"""

    async def test_pause_writes_paused_status(self, tmp_path, monkeypatch):
        """暂停 → status=paused + error=已暂停，且已抓部分照常落库（与终止同款 _persist_partial）。"""
        from octoever.crawl import runner
        engine = create_engine(f"sqlite:///{tmp_path}/pause.db")
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)
        _patch_waiting_engine(monkeypatch, stats_fetched=3)

        src = _approved_source()
        rid = (await runner.launch_run(src, T, trigger="manual"))["run_id"]
        await asyncio.sleep(0.05)                    # 让后台任务真的进到引擎里等信号

        assert await runner.request_signal(rid, "pause") is True
        run = await _await_terminal(rid)
        assert run is not None and run["status"] == "paused", run
        assert run["error"] == "已暂停，可继续"
        assert run["finished_at"], "paused 是终局态：finished_at 必须已置"
        assert run["fetched"] == 3, "收手时补抓已抓页数"
        assert run["produced"] == 2, "已抓部分产出回填（_persist_partial）"
        n = engine.connect().execute(text("SELECT count(*) FROM crawl_landing")).scalar()
        assert n == 2, "暂停前已抓部分已落库"

    async def test_stop_still_writes_cancelled(self, tmp_path, monkeypatch):
        """意图判别不串台：同一套机制下走 stop 仍写 cancelled，绝不写成 paused。"""
        from octoever.crawl import runner
        engine = create_engine(f"sqlite:///{tmp_path}/stop.db")
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)
        _patch_waiting_engine(monkeypatch, stats_fetched=1)

        src = _approved_source()
        rid = (await runner.launch_run(src, T, trigger="manual"))["run_id"]
        await asyncio.sleep(0.05)

        assert await runner.request_signal(rid, "stop") is True
        run = await _await_terminal(rid)
        assert run is not None and run["status"] == "cancelled", run
        assert run["error"] == "已手动终止"

    async def test_signal_state_cleaned_after_terminal(self, tmp_path, monkeypatch):
        """收手意图随 run 一起清理：终局后两个键都不得残留
        （run_id 不复用 → _pause_intent 残留即单调泄漏）。"""
        from octoever.crawl import runner
        engine = create_engine(f"sqlite:///{tmp_path}/leak.db")
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)
        _patch_waiting_engine(monkeypatch)

        src = _approved_source()
        rid = (await runner.launch_run(src, T, trigger="manual"))["run_id"]
        await asyncio.sleep(0.05)
        await runner.request_signal(rid, "pause")
        await _await_terminal(rid)
        await asyncio.sleep(0.05)                    # 让 finally 里的清理跑完

        assert rid not in runner._pause_intent, "_pause_intent 残留 run_id（泄漏）"
        assert rid not in runner._cancel_by_run_id

    async def test_request_signal_unknown_run_is_false(self):
        """本进程无该 run 的信号 → request_signal 返回 False（路由据此给 409），
        且**不得**留下意图标记（否则 pause 落在 finally 之后即泄漏）。"""
        from octoever.crawl import runner
        assert await runner.request_signal(987654321, "pause") is False
        assert 987654321 not in runner._pause_intent


# ───────────────────────── 终局态性质：不告警 / 不布防重试 ─────────────────────────

class TestPausedIsTerminalQuiet:
    async def test_paused_does_not_alert_or_schedule_retry(self, tmp_path, monkeypatch):
        """paused 不发失败告警、不布防自动重试 —— 告警/重试谓词都只认 status=='error'。
        谓词本身无需改动，本测试是把该性质**锁住**（改坏即红）。"""
        from octoever.crawl import runner
        engine = create_engine(f"sqlite:///{tmp_path}/quiet.db")
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)
        _patch_waiting_engine(monkeypatch)

        called: list = []

        async def _rec(*a, **k):
            called.append(a)

        monkeypatch.setattr(runner, "_send_failure_alert", _rec)

        src = _approved_source()
        rid = (await runner.launch_run(src, T, trigger="manual"))["run_id"]
        await asyncio.sleep(0.05)
        await runner.request_signal(rid, "pause")
        run = await _await_terminal(rid)
        assert run["status"] == "paused"
        await asyncio.sleep(0.1)                     # 给 create_task 出去的机会（谓词被改坏就会命中）
        assert called == [], "paused 不得触发失败告警"
        assert run["next_retry_at"] == "", "paused 不得布防自动重试（只 error 布防）"


# ───────────────────────── 路由层：信号置位 + 权限边界 ─────────────────────────

class TestPauseRoutes(_Routes):
    def test_pause_route_sets_signal_and_intent(self, _jwt_secret):
        """路由把信号置位并在意图集合里记一笔（与 stop 的唯一差别就是这一笔）。"""
        from octoever.crawl import runner
        rid = start_run(T, "cs_a", "源A", "manual")     # 直接造 running 行
        ev = asyncio.Event()
        runner._cancel_by_run_id[rid] = ev
        try:
            self._users()
            c = self._client()
            r = c.post(f"/api/v1/crawl/tasks/{rid}/pause", headers=self._headers())
            assert r.status_code == 200
            # 与 stop 的 "stopping" 同款：已受理、引擎在页边界才收手，由轮询收敛
            assert r.json() == {"status": "pausing", "run_id": rid}
            assert ev.is_set(), "收手信号必须已置位"
            assert rid in runner._pause_intent, "暂停意图必须已记录（终局回写据此区分 paused）"
        finally:
            runner._cancel_by_run_id.pop(rid, None)
            runner._pause_intent.discard(rid)

    def test_stop_route_does_not_record_pause_intent(self, _jwt_secret):
        """stop 只置位、不记暂停意图 → 终局仍写 cancelled（防串台）。"""
        from octoever.crawl import runner
        rid = start_run(T, "cs_a", "源A", "manual")
        ev = asyncio.Event()
        runner._cancel_by_run_id[rid] = ev
        try:
            self._users()
            c = self._client()
            assert c.post(f"/api/v1/crawl/tasks/{rid}/stop",
                          headers=self._headers()).json()["status"] == "stopping"
            assert ev.is_set()
            assert rid not in runner._pause_intent
        finally:
            runner._cancel_by_run_id.pop(rid, None)
            runner._pause_intent.discard(rid)

    def test_unknown_run_and_permissions(self, _jwt_secret):
        self._users()
        c = self._client()
        assert c.post("/api/v1/crawl/tasks/999999/pause", headers=self._headers()).status_code == 404
        assert c.post("/api/v1/crawl/tasks/1/pause").status_code == 401

        rid = start_run(T, "cs_a", "源A", "manual")
        finish_run(rid, status="success", fetched=1, produced=1)
        assert c.post(f"/api/v1/crawl/tasks/{rid}/pause",
                      headers=self._headers("pause_vw")).status_code == 403
        # 行非 running 且本进程无信号 → 409「任务未在运行中」
        assert c.post(f"/api/v1/crawl/tasks/{rid}/pause",
                      headers=self._headers()).status_code == 409

    def test_other_tenant_run_is_404(self, _jwt_secret):
        """跨租户按 id 暂停必须 404（run_id 全局自增，不校验归属即可越权操作他空间任务）。"""
        from octoever.models.base import get_meta_session
        from octoever.models.core import Tenant
        s = get_meta_session()
        s.add(Tenant(tenant_id="other", name="other", database_url=""))
        s.commit()
        s.close()
        rid = start_run("other", "cs_x", "别家源", "manual")
        self._users()
        c = self._client()
        assert c.post(f"/api/v1/crawl/tasks/{rid}/pause", headers=self._headers()).status_code == 404

    def test_running_row_without_local_signal_is_409(self, _jwt_secret):
        """行是 running 但本进程无信号（其它副本执行 / 崩溃残留）→ 409，文案说清是跨实例问题。"""
        rid = start_run(T, "cs_a", "源A", "manual")   # 直接建 running 行，无进程内 Event
        self._users()
        c = self._client()
        r = c.post(f"/api/v1/crawl/tasks/{rid}/pause", headers=self._headers())
        assert r.status_code == 409
        assert "其它服务实例" in r.json()["detail"]

    def test_continuous_run_pause_rejected(self, _jwt_secret):
        """持续任务不支持暂停：父行会被下一 tick 的 start_continuous_round 刷回 running，
        暂停只会被静默复活 → 409 并指向「终止」。"""
        from octoever.models.base import get_meta_session
        from octoever.models.crawl import CrawlRun
        s = get_meta_session()
        row = CrawlRun(tenant_id=T, source_id="cs_cont", source_name="持续源",
                       status="running", trigger="schedule", continuous=1, rounds=2)
        s.add(row)
        s.commit()
        rid = row.id
        s.close()
        self._users()
        c = self._client()
        r = c.post(f"/api/v1/crawl/tasks/{rid}/pause", headers=self._headers())
        assert r.status_code == 409
        assert "持续任务不支持暂停" in r.json()["detail"]


# ───────────────────────── 「继续」的诚实口径 ─────────────────────────

class TestResumeSemantics(_Routes):
    def test_resume_reuses_run_route_not_cursor(self, _jwt_secret, monkeypatch):
        """轻量语义：「继续」= 对该源重新发起一次采集（POST /sources/{id}/run），
        后端**没有** resume 路由 —— 真续跑靠源级「增量」开关（crawl_seen 跳过已抓 URL）。"""
        _patch_instant_engine(monkeypatch)
        src = _approved_source()
        # 直接造一条 paused 终局行（不依赖后台任务收手）
        rid = start_run(T, src["id"], src["name"], "manual")
        finish_run(rid, status="paused", fetched=3, produced=2)
        assert get_run(T, rid)["status"] == "paused"

        self._users()
        c = self._client()
        h = self._headers()

        # 后端无 resume 路由（404 = 未注册；405 = 路径存在但方法不符 —— 都不该出现 200）
        assert c.post(f"/api/v1/crawl/tasks/{rid}/resume", headers=h).status_code in (404, 405)

        # 「继续」等价「立即抓取」：源 run 端点起一条全新任务行，与暂停行无血缘
        body = c.post(f"/api/v1/crawl/sources/{src['id']}/run", headers=h).json()
        assert body["status"] == "started"
        assert body["run_id"] != rid, "继续是新起一条任务行，不改写暂停行"
        assert get_run(T, rid)["status"] == "paused", "暂停行不得被继续动作改写"

    def test_resume_of_disabled_source_is_400(self, _jwt_secret, monkeypatch):
        """暂停后源被停用/删除 → 「继续」走既有 run 端点守卫 400，不静默从头抓。"""
        _patch_instant_engine(monkeypatch)
        src = _approved_source()
        get_crawl_source_store().update(T, src["id"], {"enabled": False})
        self._users()
        c = self._client()
        r = c.post(f"/api/v1/crawl/sources/{src['id']}/run", headers=self._headers())
        assert r.status_code == 400

    def test_source_payload_exposes_incremental_for_honest_label(self, _jwt_secret):
        """前端「继续」按钮要如实标注能否跳过已抓 URL，依赖源 API 透出 incremental
        （后端 source_store 单一事实源；前端不新造字段）。"""
        self._users()
        _approved_source(name="全量源", incremental=False)
        _approved_source(name="增量源", incremental=True, type="list_page")
        c = self._client()
        arr = c.get("/api/v1/crawl/sources", headers=self._headers()).json()
        by = {s["name"]: s for s in arr}
        assert by["全量源"]["incremental"] is False
        assert by["增量源"]["incremental"] is True
        assert by["增量源"]["type"] == "list_page"

"""D3-b：联动链路的读面与操作面 —— 链路视图 / 消费方 / 重放 / 合批窗口。

这一批钉的是**接口契约里会被"看起来正常"掩盖的几条**：

1. 🔴 重放**不清零 `attempts`**：清零 = 无限重放，一条坏快照能烧穿模型账单。
2. 🔴 `done` 的重放必须显式 `confirm`：它会覆盖结果表同 `source_ref` 的行。
3. 🔴 `pending/claimed` 不能重放（409）：那是在跑的批次，重放等于同一份数据跑两遍。
4. 🔴 窗口是**租户级**且 `0` 是合法值（立即触发）—— `x or default` 会把 0 静默吃掉。
5. 🔴 消费方列表只认 `consume_mode = landing`：`recrawl` 任务进列表 = "看似绑上、各跑各的"。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest

from octoever.crawl.settings import (
    effective_handoff_window,
    set_handoff_window,
)
from octoever.extraction.store import ExtractionTask, get_extraction_store
from octoever.models.base import get_meta_session
from octoever.models.crawl import CrawlHandoff

TENANT = "default"


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        if not session.query(Tenant).filter(Tenant.tenant_id == TENANT).first():
            session.add(Tenant(tenant_id=TENANT, name=TENANT, database_url=""))
            session.commit()
    finally:
        session.close()


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-handoff-api"


_USERS = {"ho_sa": "super_admin", "ho_ad": "admin", "ho_an": "analyst",
          "ho_ed": "editor", "ho_vw": "viewer"}


def _users():
    from octoever.auth.user_store import UserStore
    for u, role in _USERS.items():
        try:
            UserStore().create(u, "Hand@12345", TENANT, role=role)
        except Exception:
            pass


def _h(user):
    from octoever.auth.jwt_handler import create_token
    return {"Authorization": f"Bearer {create_token(user, TENANT, _USERS[user])}"}


def _client():
    from fastapi.testclient import TestClient
    from octoever.main import app
    return TestClient(app)


def _landing_task(source_id: str, *, mode: str = "landing") -> ExtractionTask:
    t = ExtractionTask(
        name=f"联动任务 {uuid.uuid4().hex[:6]}", config_id="cfg1", model_id="mdl1",
        source={"type": "crawl", "crawl_source_ids": [source_id], "consume_mode": mode},
        exec_settings={"save_to_db": True}, created_by="tester",
    )
    return get_extraction_store(TENANT).create_task(t)


def _add_row(*, run_id: str = "42", source_id: str = "cs1", task_id: str = "et1",
             status: str = "pending", attempts: int = 0, reason: str = "",
             snapshot_id: int = 1, rows_new: int = 3, age_seconds: int = 0) -> int:
    now = datetime.now() - timedelta(seconds=age_seconds)
    session = get_meta_session()
    try:
        row = CrawlHandoff(
            tenant_id=TENANT, source_id=source_id, source_name="源", run_id=run_id,
            snapshot_id=snapshot_id, target_table="t", datasource_id="",
            rows_new=rows_new, status=status, extraction_task_id=task_id,
            attempts=attempts, reason=reason,
            claimed_at=now if status == "claimed" else None,
            finished_at=now if status in ("done", "failed", "dropped", "cancelled") else None,
            created_at=now, updated_at=now,
        )
        session.add(row)
        session.commit()
        return int(row.id)
    finally:
        session.close()


def _get_row(handoff_id: int) -> CrawlHandoff:
    session = get_meta_session()
    try:
        return session.query(CrawlHandoff).filter(CrawlHandoff.id == handoff_id).first()
    finally:
        session.close()


class _FakeSourceStore:
    def __init__(self, found: bool = True):
        self.found = found

    def get(self, tenant_id, source_id):
        return {"id": source_id, "name": "源"} if self.found else None


# ═══════════════ 合批窗口：租户级 + 0 是合法值 ═══════════════

class TestHandoffWindow:
    def test_default_when_no_override(self):
        win = effective_handoff_window(TENANT)
        from octoever.config import settings
        assert win == {"min_batch": settings.crawl_handoff_min_batch,
                       "min_wait_seconds": settings.crawl_handoff_min_wait_seconds}

    def test_override_roundtrip_keeps_zero_wait(self):
        """🔴 0 秒（立即触发）必须原样存回：`x or default` 会静默变成 300。"""
        set_handoff_window(TENANT, min_batch=5, min_wait_seconds=0)
        assert effective_handoff_window(TENANT) == {"min_batch": 5, "min_wait_seconds": 0}

    def test_partial_update_keeps_other_key(self):
        set_handoff_window(TENANT, min_batch=5, min_wait_seconds=0)
        set_handoff_window(TENANT, min_batch=7)          # 只改批大小
        assert effective_handoff_window(TENANT) == {"min_batch": 7, "min_wait_seconds": 0}

    def test_invalid_values_rejected(self):
        with pytest.raises(ValueError):
            set_handoff_window(TENANT, min_batch=0, min_wait_seconds=10)
        with pytest.raises(ValueError):
            set_handoff_window(TENANT, min_batch=10, min_wait_seconds=-1)
        with pytest.raises(ValueError):
            set_handoff_window(TENANT, min_batch="abc", min_wait_seconds=10)


class TestHandoffWindowRoute:
    def test_admin_writes_viewer_reads(self, _jwt_secret):
        _users()
        c = _client()
        r = c.put("/api/v1/crawl/config/handoff",
                  json={"min_batch": 6, "min_wait_seconds": 0}, headers=_h("ho_ad"))
        assert r.status_code == 200 and r.json()["min_wait_seconds"] == 0
        got = c.get("/api/v1/crawl/config/handoff", headers=_h("ho_vw")).json()
        assert got["min_batch"] == 6 and got["min_wait_seconds"] == 0
        assert got["limits"]["min_batch"][0] == 1

    def test_editor_forbidden(self, _jwt_secret):
        _users()
        c = _client()
        r = c.put("/api/v1/crawl/config/handoff", json={"min_batch": 6}, headers=_h("ho_ed"))
        assert r.status_code == 403

    def test_bad_value_is_400(self, _jwt_secret):
        _users()
        c = _client()
        r = c.put("/api/v1/crawl/config/handoff", json={"min_batch": 0}, headers=_h("ho_ad"))
        assert r.status_code == 400
        assert "min_batch" in r.json()["detail"]


# ═══════════════ 链路视图 ═══════════════

class TestRunHandoffs:
    def test_returns_rows_with_task_name(self, _jwt_secret):
        _users()
        t = _landing_task("cs1")
        _add_row(run_id="42", task_id=t.id, status="done")
        _add_row(run_id="42", task_id="missing_task", status="failed", reason="快照已过期")
        _add_row(run_id="99", task_id=t.id)                      # 别的 run 不串味

        r = _client().get("/api/v1/crawl/runs/42/handoffs", headers=_h("ho_vw"))
        assert r.status_code == 200
        rows = r.json()["handoffs"]
        assert len(rows) == 2
        assert rows[0]["extraction_task_name"] == t.name
        assert rows[1]["reason"] == "快照已过期"
        assert rows[1]["extraction_task_name"] == ""             # 任务没了不编名字

    def test_unknown_run_is_404(self, _jwt_secret):
        _users()
        r = _client().get("/api/v1/crawl/runs/777/handoffs", headers=_h("ho_vw"))
        assert r.status_code == 404


# ═══════════════ 消费方 ═══════════════

class TestSourceConsumers:
    def test_only_landing_and_recent_five(self, _jwt_secret, monkeypatch):
        _users()
        c = _client()                       # 先 import 应用（crawl.routes 单独导入会撞循环）
        monkeypatch.setattr("octoever.crawl.routes._store",
                            lambda: _FakeSourceStore(found=True))
        landing = _landing_task("cs_x", mode="landing")
        _landing_task("cs_x", mode="recrawl")                    # ⛔ 不进列表
        for i in range(7):
            _add_row(source_id="cs_x", task_id=landing.id, run_id=str(100 + i),
                     status="done", age_seconds=i)

        r = c.get("/api/v1/crawl/sources/cs_x/consumers", headers=_h("ho_vw"))
        assert r.status_code == 200
        j = r.json()
        assert [c["id"] for c in j["consumers"]] == [landing.id]
        recent = j["consumers"][0]["recent"]
        assert len(recent) == 5
        assert recent[0]["run_id"] == "106"                      # 最新在前（取最近 5 条）
        assert j["trigger"]["run_statuses"] == ["success", "partial"]

    def test_missing_source_is_404(self, _jwt_secret, monkeypatch):
        _users()
        c = _client()
        monkeypatch.setattr("octoever.crawl.routes._store",
                            lambda: _FakeSourceStore(found=False))
        r = c.get("/api/v1/crawl/sources/nope/consumers", headers=_h("ho_vw"))
        assert r.status_code == 404


# ═══════════════ 重放 ═══════════════

class TestReplay:
    def test_failed_replay_resets_status_but_keeps_attempts(self, _jwt_secret):
        _users()
        hid = _add_row(status="failed", attempts=2, reason="模型超时")
        r = _client().post(f"/api/v1/crawl/handoffs/{hid}/replay", headers=_h("ho_an"))
        assert r.status_code == 200 and r.json()["status"] == "pending"
        row = _get_row(hid)
        assert row.status == "pending"
        assert row.attempts == 2                                 # 🔴 不清零
        assert row.reason == "" and row.finished_at is None and row.claimed_at is None

    def test_done_requires_confirm(self, _jwt_secret):
        _users()
        hid = _add_row(status="done", attempts=1)
        c = _client()
        r = c.post(f"/api/v1/crawl/handoffs/{hid}/replay", headers=_h("ho_an"))
        assert r.status_code == 400 and "confirm" in r.json()["detail"]
        assert _get_row(hid).status == "done"                    # 未确认不动
        r2 = c.post(f"/api/v1/crawl/handoffs/{hid}/replay",
                    json={"confirm": True}, headers=_h("ho_an"))
        assert r2.status_code == 200 and _get_row(hid).status == "pending"

    def test_pending_and_claimed_are_conflict(self, _jwt_secret):
        _users()
        c = _client()
        for i, st in enumerate(("pending", "claimed")):
            hid = _add_row(status=st, run_id=f"st_{i}")
            assert c.post(f"/api/v1/crawl/handoffs/{hid}/replay",
                          headers=_h("ho_an")).status_code == 409

    def test_missing_is_404(self, _jwt_secret):
        _users()
        r = _client().post("/api/v1/crawl/handoffs/999999/replay", headers=_h("ho_an"))
        assert r.status_code == 404

    def test_editor_cannot_replay(self, _jwt_secret):
        """重放会真的再跑一遍模型 ⇒ 与「创建提取任务」同档（analyst）。"""
        _users()
        hid = _add_row(status="failed")
        r = _client().post(f"/api/v1/crawl/handoffs/{hid}/replay", headers=_h("ho_ed"))
        assert r.status_code == 403


class TestLandingTaskCreation:
    """landing 任务「创建即执行」的陷阱。

    缺事件指针时 `_read_landing` 走第 3 档「读整张落地表」⇒ 用户在向导里点一次
    「创建并执行」，就会把该落地表的历史全量提取一遍（又慢又烧模型）。landing 是
    **事件驱动的模板**，创建时⛔ 不能自己起跑；要回填历史由用户显式「运行」。
    """

    @staticmethod
    def _source(sid="cs_create"):
        from octoever.crawl.source_store import get_crawl_source_store
        try:
            return get_crawl_source_store().create(TENANT, {
                "name": "创建测试源", "type": "single_page",
                "seeds": ["https://example.com/a"], "allowed_domains": ["example.com"],
            }, "tester")
        except Exception:
            return {"id": sid, "name": "创建测试源"}

    @staticmethod
    def _body(sid, mode):
        return {
            "name": f"创建测试 {mode}", "config_id": "cfg1", "model_id": "mdl1",
            "source": {"type": "crawl", "crawl_source_ids": [sid], "consume_mode": mode},
            # call_mode=sync 让「该不该起跑」当场可数：异步分支走 `create_task`，
            # 响应返回前不保证已执行 ⇒ 那一条会退化成偶发假绿。
            "exec_settings": {"save_to_db": True, "conflict_strategy": "overwrite",
                              "call_mode": "sync",
                              "schedule_type": "once", "schedule_cron": ""},
        }

    @staticmethod
    def _spy(monkeypatch):
        """⛔ 别真跑引擎：只数 `run_task` 被调了几次（它就是"N 倍 token"的直接判据）。"""
        from octoever.extraction.engine import ExtractionEngine
        calls: list[str] = []

        async def fake_run(self, task_id, **kw):
            calls.append(task_id)
            return None

        async def fake_count(self, task):
            return 0

        monkeypatch.setattr(ExtractionEngine, "run_task", fake_run)
        monkeypatch.setattr(ExtractionEngine, "_count_source", fake_count)
        return calls

    def test_landing_task_does_not_start_a_run(self, _jwt_secret, monkeypatch):
        _users()
        src = self._source()
        calls = self._spy(monkeypatch)
        r = _client().post("/api/v1/extraction/tasks",
                           json=self._body(src["id"], "landing"), headers=_h("ho_an"))
        assert r.status_code == 200, r.text
        assert calls == [], "landing 任务创建时就起跑 ⇒ 会把落地表历史全量提取一遍"
        assert r.json().get("waiting_trigger") is True, "界面要能如实说「在等事件」"

    def test_recrawl_task_still_starts_a_run(self, _jwt_secret, monkeypatch):
        """反向判据：⛔ 别把「创建即执行」整体关掉 —— 只有 landing 例外。"""
        _users()
        src = self._source()
        calls = self._spy(monkeypatch)
        r = _client().post("/api/v1/extraction/tasks",
                           json=self._body(src["id"], "recrawl"), headers=_h("ho_an"))
        assert r.status_code == 200, r.text
        assert len(calls) == 1
        assert "waiting_trigger" not in r.json()


# ═══════════════ 在采集源这一侧直接接入 / 解除消费方 ═══════════════

class _ApprovedStore:
    """只喂给 `crawl.routes._store`：绑定要求源已审批 + 已启用。"""

    def __init__(self, status: str = "approved", enabled: bool = True):
        self.status = status
        self.enabled = enabled

    def get(self, tenant_id, source_id):
        return {"id": source_id, "name": "源", "status": self.status, "enabled": self.enabled}


class TestConsumerBinding:
    @staticmethod
    def _task(*, sources=("csA",), mode="recrawl", sched="daily", cron="0 3 * * *"):
        t = ExtractionTask(
            name=f"绑定测试 {uuid.uuid4().hex[:6]}", config_id="cfg1", model_id="mdl1",
            source={"type": "crawl", "crawl_source_ids": list(sources), "consume_mode": mode},
            exec_settings={"save_to_db": True, "schedule_type": sched, "schedule_cron": cron},
            created_by="tester",
        )
        return get_extraction_store(TENANT).create_task(t)

    def test_bind_switches_to_landing_and_keeps_other_sources(self, _jwt_secret, monkeypatch):
        _users()
        monkeypatch.setattr("octoever.crawl.routes._store", lambda: _ApprovedStore())
        t = self._task(sources=["csOther", "csA"])
        r = _client().post("/api/v1/crawl/sources/csA/consumers",
                           json={"extraction_task_id": t.id}, headers=_h("ho_ad"))
        assert r.status_code == 200, r.text
        got = get_extraction_store(TENANT).get_task(t.id)
        assert got.source["consume_mode"] == "landing"
        # 别的源不能丢：一条任务可以同时消费多个采集源
        assert got.source["crawl_source_ids"] == ["csOther", "csA"]

    def test_bind_clears_schedule(self, _jwt_secret, monkeypatch):
        """🔴 事件 + 日历双触发 = 成倍烧模型 token（与新建任务的硬校验同口径）。"""
        _users()
        monkeypatch.setattr("octoever.crawl.routes._store", lambda: _ApprovedStore())
        t = self._task()
        r = _client().post("/api/v1/crawl/sources/csA/consumers",
                           json={"extraction_task_id": t.id}, headers=_h("ho_ad"))
        assert r.status_code == 200, r.text
        got = get_extraction_store(TENANT).get_task(t.id)
        assert got.exec_settings["schedule_type"] == "once"
        assert got.exec_settings["schedule_cron"] == ""
        assert r.json().get("cleared_schedule") is True

    def test_candidates_report_binding(self, _jwt_secret, monkeypatch):
        _users()
        monkeypatch.setattr("octoever.crawl.routes._store", lambda: _ApprovedStore())
        t = self._task(sources=["csB"], mode="recrawl")
        _client().post("/api/v1/crawl/sources/csB/consumers",
                       json={"extraction_task_id": t.id}, headers=_h("ho_ad"))
        r = _client().get("/api/v1/crawl/sources/csB/consumers", headers=_h("ho_vw"))
        assert r.status_code == 200, r.text
        row = next(c for c in r.json()["candidates"] if c["id"] == t.id)
        assert row["bound"] is True
        # 同一个任务在**别的源**上不是"已接入" —— 只判 landing 会把两者混为一谈
        r2 = _client().get("/api/v1/crawl/sources/csA/consumers", headers=_h("ho_vw"))
        row2 = next(c for c in r2.json()["candidates"] if c["id"] == t.id)
        assert row2["bound"] is False

    def test_unbind_last_source_falls_back_to_recrawl(self, _jwt_secret, monkeypatch):
        _users()
        monkeypatch.setattr("octoever.crawl.routes._store", lambda: _ApprovedStore())
        t = self._task(sources=["csA"], mode="landing")
        r = _client().delete("/api/v1/crawl/sources/csA/consumers/" + t.id, headers=_h("ho_ad"))
        assert r.status_code == 200, r.text
        got = get_extraction_store(TENANT).get_task(t.id)
        assert got.source["crawl_source_ids"] == []
        assert got.source["consume_mode"] == "recrawl"

    def test_draft_source_can_bind(self, _jwt_secret, monkeypatch):
        """🔴 新建源是 draft，但用户要「建源时就先配好联动」⇒ 绑定必须放行。

        代价是消费方在源审批+启用前一直等待 —— 所以响应必须如实回吐源的状态，
        界面才说得出「联动暂不会触发」。
        """
        _users()
        monkeypatch.setattr("octoever.crawl.routes._store",
                            lambda: _ApprovedStore(status="draft", enabled=False))
        t = self._task()
        r = _client().post("/api/v1/crawl/sources/csA/consumers",
                           json={"extraction_task_id": t.id}, headers=_h("ho_ad"))
        assert r.status_code == 200, r.text
        assert r.json()["source_status"] == "draft"
        assert r.json()["source_enabled"] is False
        assert get_extraction_store(TENANT).get_task(t.id).source["consume_mode"] == "landing"

    def test_candidate_endpoint_without_source(self, _jwt_secret):
        """新建源还没有 id ⇒ 选择器走**不绑源**的候选接口。"""
        _users()
        t = self._task(sources=["csZ"], mode="recrawl")
        r = _client().get("/api/v1/crawl/handoff/candidates", headers=_h("ho_vw"))
        assert r.status_code == 200, r.text
        row = next(c for c in r.json()["candidates"] if c["id"] == t.id)
        assert row["bound"] is False

    def test_bind_requires_admin(self, _jwt_secret, monkeypatch):
        _users()
        monkeypatch.setattr("octoever.crawl.routes._store", lambda: _ApprovedStore())
        t = self._task()
        r = _client().post("/api/v1/crawl/sources/csA/consumers",
                           json={"extraction_task_id": t.id}, headers=_h("ho_ed"))
        assert r.status_code in (401, 403)

    def test_non_crawl_task_rejected(self, _jwt_secret, monkeypatch):
        _users()
        monkeypatch.setattr("octoever.crawl.routes._store", lambda: _ApprovedStore())
        t = ExtractionTask(
            name=f"文件任务 {uuid.uuid4().hex[:6]}", config_id="cfg1", model_id="mdl1",
            source={"type": "file_upload", "file_ids": []}, exec_settings={}, created_by="tester",
        )
        t = get_extraction_store(TENANT).create_task(t)
        r = _client().post("/api/v1/crawl/sources/csA/consumers",
                           json={"extraction_task_id": t.id}, headers=_h("ho_ad"))
        assert r.status_code == 400


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────

MUTATIONS = [
    # 重放允许在跑的批次 ⇒ 同一份数据跑两遍（模型成本翻倍）。
    ("HA1 在跑批次可重放", "src/octoever/crawl/handoff.py",
     '        if status in ("pending", "claimed"):\n'
     '            return {"ok": False, "error": "in_flight", "status": status}',
     '        if False:\n'
     '            return {"ok": False, "error": "in_flight", "status": status}',
     "tests/test_crawl_handoff_api.py::TestReplay::test_pending_and_claimed_are_conflict"),
    # done 不需确认即可重放 ⇒ 静默覆盖结果表同 source_ref 的行。
    ("HA2 done 免确认重放", "src/octoever/crawl/handoff.py",
     '        if status == "done" and not confirm_done:',
     "        if False:",
     "tests/test_crawl_handoff_api.py::TestReplay::test_done_requires_confirm"),
    # attempts 清零 ⇒ 无限重放。
    ("HA3 重放清零重试次数", "src/octoever/crawl/handoff.py",
     '        row.status = "pending"\n        row.claimed_at = None',
     '        row.status = "pending"\n        row.attempts = 0\n        row.claimed_at = None',
     "tests/test_crawl_handoff_api.py::TestReplay::test_failed_replay_resets_status_but_keeps_attempts"),
    # 窗口读取忽略租户覆盖 ⇒ 管理员改了不生效（"设了 0 还在等 5 分钟"）。
    ("HA4 窗口覆盖不生效", "src/octoever/crawl/settings.py",
     '        "min_batch": _int_or(raw.get("min_batch"), default["min_batch"]),',
     '        "min_batch": default["min_batch"],',
     "tests/test_crawl_handoff_api.py::TestHandoffWindow::test_override_roundtrip_keeps_zero_wait"),
    # `or` 吞掉 0 ⇒ 立即触发配不出来。
    ("HA5 窗口把 0 当缺键", "src/octoever/crawl/settings.py",
     '    if value is None or value == "":',
     "    if not value:",
     "tests/test_crawl_handoff_api.py::TestHandoffWindow::test_override_roundtrip_keeps_zero_wait"),
    # 迷你状态不限条数 ⇒ 面板随 TTL 内数据量线性变长。
    ("HA6 最近状态不限条数", "src/octoever/crawl/handoff.py",
     "        if len(bucket) < per_task:",
     "        if True:",
     "tests/test_crawl_handoff_api.py::TestSourceConsumers::test_only_landing_and_recent_five"),
    # landing 创建即起跑 ⇒ 点一次「创建并执行」就把整张落地表历史提取一遍。
    ("HA7 landing 创建即起跑", "src/octoever/api/routes_extraction_task.py",
     '    if not is_landing and (schedule_type == "once" or not schedule_type):',
     '    if schedule_type == "once" or not schedule_type:',
     "tests/test_crawl_handoff_api.py::TestLandingTaskCreation::test_landing_task_does_not_start_a_run"),
    # 接入时不清定时 ⇒ landing 任务同时按日历跑，事件 + 日历双触发、成倍烧 token。
    ("HA8 接入不清定时", "src/octoever/crawl/handoff.py",
     '    new_es["schedule_cron"] = ""',
     '    new_es["schedule_cron"] = es.get("schedule_cron") or ""',
     "tests/test_crawl_handoff_api.py::TestConsumerBinding::test_bind_clears_schedule"),
]

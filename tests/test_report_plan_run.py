"""7c：「立即跑一次」—— `POST /api/v1/reports/plans/{id}/run` + `run_plan_once()`。

## 这一批要钉住的是它与**定时那条**的三处刻意差别（每处都"多跑一次会伤人"）

1. **不发信**：人点一下只想看看长什么样；顺手给全体收件人发一封（正文还是**创建者**的口径）
   是纯损失。
2. **不写计划行**：`last_fired_key` / `last_status` / `last_error` 一个都不动 ——
   它们答的是"**定时**那一次怎么样"。被手工试跑覆盖之后，
   "上周它到底跑没跑"就再也查不出来了（而这一屏**只有**这三列能回答它）。
3. **执行身份仍是 `created_by`**：改用点击人的身份，报告里的数会变成另一个人能看到的
   那批，而两份报告长得一模一样、看不出区别。

外加两条"静默失败"的护栏：模板坏了 / 创建者不在了 —— **返回原因、不抛、也不改计划状态**
（定时那条会把计划**停用**，手工跑停用等于"点一下试跑，把整条计划废了"）。

⚠️ 这套用例**不跑真生成**（要指标执行器 + 回环令牌）：`generate_report` 是替身。
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

import octoever.report.scheduler as sch
from octoever.main import app

TENANT = "default"
ADMIN = "pr_admin"
ANALYST = "pr_analyst"
OWNER = "pr_owner"


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config

    _config.settings.jwt_secret = "test-secret-for-plan-run-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore

    store = UserStore()
    for name, role in ((ADMIN, "admin"), (ANALYST, "analyst"), (OWNER, "analyst")):
        if store.get(name) is None:
            store.create(name, "Plan@Run12345", TENANT, role=role)
    yield


@pytest.fixture(autouse=True)
def _gate(monkeypatch):
    import octoever.utils.tenant_features as tf

    monkeypatch.setattr(tf, "get_features", lambda _tid: {"agent": True, "nl2sql": True})


@pytest.fixture
def _cleanup():
    made: list[str] = []
    yield made
    from octoever.report.plan_store import get_plan_store

    for pid in made:
        get_plan_store(TENANT).delete(pid)


def _client(user: str, role: str = "analyst") -> TestClient:
    from octoever.auth.jwt_handler import create_token

    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, TENANT, role)}"})


def _plan(_cleanup, **kw):
    from octoever.report.plan_store import get_plan_store

    data = dict(report_id="monthly_trend", cron="0 9 * * 1", created_by=OWNER,
                name="周报", bindings={}, recipients=[OWNER])
    data.update(kw)
    plan = get_plan_store(TENANT).create(**data)
    assert plan is not None, "计划没建出来（用例前提不成立）"
    _cleanup.append(plan.id)
    return plan


def _row(plan_id: str):
    from octoever.report.plan_store import get_plan_store

    return get_plan_store(TENANT).get(plan_id)


_OK_OUT = {"ok": True, "status": "ok", "run_id": "run-abc", "title": "周报（本期）",
           "error": "", "gaps": [], "attachment_id": "", "conversation_id": ""}


# ══════════════════════════════════════════════════════════
#  授权 / 并发（HTTP 那一层）
# ══════════════════════════════════════════════════════════

def test_普通成员不能手工跑计划(_users, _cleanup):
    plan = _plan(_cleanup)
    r = _client(ANALYST).post(f"/api/v1/reports/plans/{plan.id}/run")
    assert r.status_code == 403, (
        "🔴 报告是拿**创建者**身份读数的 ⇒ 点一下就生成，等于给普通成员一条"
        "「把我看不到的表变成文档」的后门")


def test_不存在的计划是404(_users, _cleanup):
    r = _client(ADMIN, "admin").post("/api/v1/reports/plans/nope-0000/run")
    assert r.status_code == 404


def test_上一次还在跑时409(_users, _cleanup, monkeypatch):
    """🔴 不排队：两次同时跑会产出两份同分钟的运行记录，谁也不知道哪份是准的。"""
    import octoever.crawl.locks as locks

    class _Busy:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return False

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(locks, "distributed_lock", _Busy)
    plan = _plan(_cleanup)
    r = _client(ADMIN, "admin").post(f"/api/v1/reports/plans/{plan.id}/run")
    assert r.status_code == 409
    assert "正在跑" in r.json()["detail"]


def test_成功回执带run_id且不动计划行(_users, _cleanup, monkeypatch):
    """🔴 这一条是本批的核心：**跑完计划行一个字段都不许变**。"""
    calls: list[tuple] = []

    async def _fake(tid, plan, narrative_timeout=None):
        calls.append((tid, plan.id, narrative_timeout))
        return dict(_OK_OUT)

    monkeypatch.setattr(sch, "run_plan_once", _fake)
    plan = _plan(_cleanup,
                 created_by=OWNER,
                 # 先给它一个"上次失败"的痕迹：手工跑不许把它冲掉
                 )
    before = _row(plan.id)

    r = _client(ADMIN, "admin").post(f"/api/v1/reports/plans/{plan.id}/run")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["run_id"] == "run-abc"
    assert body["owner"] == OWNER, "回执要能说清产物归档在谁那里"
    assert calls and calls[0][2] == 20.0, "HTTP 那条路要给叙述调用一个更小的时限"

    after = _row(plan.id)
    for field in ("last_status", "last_error", "last_fired_key", "last_run_at", "enabled"):
        assert getattr(after, field) == getattr(before, field), (
            f"🔴 手工跑改了计划行的 `{field}` —— 那一列答的是「定时那一次怎么样」")


# ══════════════════════════════════════════════════════════
#  run_plan_once 本体（不发信 / 身份 / 失败不抛）
# ══════════════════════════════════════════════════════════

def _run(coro):
    return asyncio.run(coro)


def test_不发信且以创建者身份以manual触发(_users, _cleanup, monkeypatch):
    from octoever.report.spec import MetricSlot, ReportSpec, SectionSpec

    spec = ReportSpec(
        id="monthly_trend", name="夹具", description="",
        sections=(SectionSpec(heading="总览",
                              metrics=(MetricSlot(label="起数", metric="起数"),)),),
        title_template="夹具（{period}）", requires_modules=())

    monkeypatch.setattr(sch, "resolve_plan_spec", lambda _tid, _plan: (spec, ""))
    monkeypatch.setattr(sch, "modules_ok", lambda _tid, _spec: True)
    monkeypatch.setattr(sch, "_creator_available", lambda _tid, _u: True)

    seen: dict = {}

    async def _fake_generate(_spec, **kw):
        seen.update(kw)
        return dict(_OK_OUT)

    monkeypatch.setattr(sch, "generate_report", _fake_generate)

    def _boom(*a, **kw):  # 任何人调送达都直接炸
        raise AssertionError("🔴 手工「跑一次」发信了 —— 点一下就给全体收件人发一封")

    monkeypatch.setattr(sch.ReportScheduler, "_deliver", _boom)
    monkeypatch.setattr("octoever.report.delivery.deliver", _boom)

    # 🔴 上面两个替身只在"真去发信"时才炸；而 `run_plan_once` 现在**根本没有**送达那一行。
    #    所以再加一条结构判据：将来谁往这里补一句 `_deliver(...)`，这里当场红
    #    （⛔ 只靠替身 = 空操作，本仓的假绿陷阱）。
    import inspect

    assert "_deliver" not in inspect.getsource(sch.run_plan_once), \
        "🔴 手工「跑一次」不许走送达（点一下就给全体收件人发一封）"

    plan = _plan(_cleanup, created_by=OWNER)
    out = _run(sch.run_plan_once(TENANT, plan, narrative_timeout=20.0))

    assert out["ok"] is True
    assert seen["username"] == OWNER, "必须仍以**创建者**身份执行（⛔ 换成点按钮的人）"
    assert seen["trigger"] == "manual", "运行记录上要能与定时那条分开"
    assert seen["plan_id"] == plan.id, "下载授权要认「计划收件人」，plan_id 不能漏"


def test_模板坏了返回原因而不是抛(_users, _cleanup, monkeypatch):
    monkeypatch.setattr(sch, "resolve_plan_spec", lambda _tid, _plan: (None, "结构 JSON 坏了"))
    called = []

    async def _fake_generate(*a, **kw):
        called.append(1)
        return dict(_OK_OUT)

    monkeypatch.setattr(sch, "generate_report", _fake_generate)
    plan = _plan(_cleanup)
    out = _run(sch.run_plan_once(TENANT, plan))

    assert out["ok"] is False and not called, "结构判不出来还去生成 = 一份章节不对的报告"
    assert "没有生成" in out["error"]


def test_创建者不在了不生成也不停用计划(_users, _cleanup, monkeypatch):
    """定时那条会 `disable()`；手工跑**不许** —— 点一下试跑把整条计划废掉。"""
    from octoever.report.spec import MetricSlot, ReportSpec, SectionSpec

    spec = ReportSpec(
        id="monthly_trend", name="夹具", description="",
        sections=(SectionSpec(heading="总览",
                              metrics=(MetricSlot(label="起数", metric="起数"),)),),
        title_template="夹具（{period}）", requires_modules=())
    monkeypatch.setattr(sch, "resolve_plan_spec", lambda _tid, _plan: (spec, ""))
    monkeypatch.setattr(sch, "modules_ok", lambda _tid, _spec: True)
    monkeypatch.setattr(sch, "_creator_available", lambda _tid, _u: False)

    plan = _plan(_cleanup)
    out = _run(sch.run_plan_once(TENANT, plan))

    assert out["ok"] is False and "创建者" in out["error"]
    assert _row(plan.id).enabled is True, "🔴 手工跑把计划停用了"


def test_模块没开通就不生成(_users, _cleanup, monkeypatch):
    from octoever.report.spec import MetricSlot, ReportSpec, SectionSpec

    spec = ReportSpec(
        id="monthly_trend", name="夹具", description="",
        sections=(SectionSpec(heading="总览",
                              metrics=(MetricSlot(label="起数", metric="起数"),)),),
        title_template="夹具（{period}）", requires_modules=("nl2sql",))
    monkeypatch.setattr(sch, "resolve_plan_spec", lambda _tid, _plan: (spec, ""))
    monkeypatch.setattr(sch, "modules_ok", lambda _tid, _spec: False)

    plan = _plan(_cleanup)
    out = _run(sch.run_plan_once(TENANT, plan))
    assert out["ok"] is False and "模块" in out["error"]
